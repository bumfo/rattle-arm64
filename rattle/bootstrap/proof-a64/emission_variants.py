#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""emission_variants.py OUT [floats | words | linker] [BATCH..]: checks that the contracts of the emission functions
refuse wrong code. OUT is a folder that tree.sh made, and RATTLE and ANTT are set as for prove.py. A batch changes each of
several functions of a64.rt in one place, and exactly those must be refused. `floats` does this with a64/floats.rt and
`linker` with the crate object. `words` changes the crate aarch64: all its functions at once, each in the same way."""

import os
import re
import subprocess
import sys

OUT = os.path.abspath(sys.argv[1])
BACKEND = OUT + "/rattle/compiler/backend/"

# The function, its text there, and what stands in its place.
VARIANTS = [
    [('reg', 'Register::Rdi => 4,', 'Register::Rdi => 9,'),
     ('word_of', 'low + 0xFFFF_FFFF_0000_0000', 'low + 0xFFFF_FFFE_0000_0000'),
     ('materialize', 'count_pieces(0, value) < count_pieces(0xFFFF', 'count_pieces(0, value) <= count_pieces(0xFFFF'),
     ('fill', '    }\n    fill(out, d, ones, value, index + 1, left - 1);\n}\n\n// ---- Addresses', '    }\n    fill(out, d, ones, value, index, left - 1);\n}\n\n// ---- Addresses'),
     ('add_offset', 'move_by(out, takes, d, d, size % 4096, false)', 'move_by(out, takes, d, n, size % 4096, false)'),
     ('access', 'size % unit == 0 && size / unit < 4096', 'size / unit < 4096'),
     ('base_only', 'if !is_sp(at.base) && size_of(at.offset) == 0', 'if size_of(at.offset) == 0'),
     ('pair_place', 'size < 1024 {', 'size < 2048 {'),
     ('zero_extend', 'Bits32 => word(out, a::mov_w(d, d)),', 'Bits32 => word(out, a::mov(d, d)),'),
     ('sum_number', 'if subtracts != is_below_zero(number)', 'if subtracts == is_below_zero(number)'),
     ('compare', 'a::subs(a::ZR, reg(r), m)', 'a::adds(a::ZR, reg(r), m)'),
     ('alu_words', 'AluOp::Sbb => word(out, a::sbcs(d, d, m))', 'AluOp::Sbb => word(out, a::adcs(d, d, m))'),
     ('multiply_wide', '    word(out, a::mul(0, 0, m));\n    copy(out, 2, X16);', '    copy(out, 2, X16);\n    word(out, a::mul(0, 0, m));'),
     ('divide', 'a::b_cond(a::NE, 5 * 4)', 'a::b_cond(a::NE, 4 * 4)'),
     ('division_step', 'a::csinc_w(X12, a::ZR, a::ZR, a::LO)', 'a::csinc_w(X12, a::ZR, a::ZR, a::HS)'),
     ('shift_by', 'ShiftOp::Sar => word(out, a::asr(d, d, count))', 'ShiftOp::Sar => word(out, a::lsr(d, d, count))'),
     ('condition_code', 'Condition::Below => a::LO,\n        Condition::AboveOrEqual => a::HS', 'Condition::Below => a::HS,\n        Condition::AboveOrEqual => a::HS'),
     ('set', 'a::bfm(plain(r), X16, 0, 7)', 'a::bfm(plain(r), X16, 0, 0)'),
     ('choose', 'a::csel(d, s, d,', 'a::csel(d, d, s,'),
     ('locked', 'LockedOp::Swap => word(out, a::swpal(', 'LockedOp::Swap => word(out, a::ldaddal('),
     ('exchange', '    word(out, a::eor(X9, 0, 0));\n    word(out, a::add(X17, number(base), X9));\n', '    word(out, a::add_number(X17, number(base), 0, false));\n'),
     ('return_to_caller', 'Spot::Named(Register::Rsp), 8, false);\n    word(out, a::ret', 'Spot::Named(Register::Rsp), 16, false);\n    word(out, a::ret'),
     ('relative', 'from_last.wrapping_add(1 << 27) >= 1 << 28', 'from_last.wrapping_add(1 << 27) >= 1 << 29'),
     ('load_acquire', 'a::ldar(log_of(width), t, number(base))', 'a::load_scaled(log_of(width), t, number(base), 0)'),
     ('store_release', 'a::stlr(log_of(width), t, number(base))', 'a::store_scaled(log_of(width), t, number(base), 0)'),
     ('push_link', 'a::store_scaled(3, 30, X16, 0)', 'a::store_scaled(3, 29, X16, 0)'),
     ('add_borrow', 'a::csel(d, X16, d, a::LO)', 'a::csel(d, X16, d, a::HS)'),
     ('write', 'Ud2 => word(out, a::udf(0))', 'Ud2 => word(out, a::NOP)'),
     ('lower_atomic', 'Mov(r, Mem(at)) => load_acquire(out, r, Bits64, at)', 'Mov(r, Mem(at)) => load(out, r, Bits64, at)'),
    ],
    [('plain', 'if is_sp(r) { a::refuse() } else { reg(r) }', 'reg(r)'),
     ('size_of', '0xFFFF_FFFF - low + 1', '0xFFFF_FFFF - low'),
     ('start_filling', 'first_piece(out, d, ones, it, index);', 'first_piece(out, d, ones, it, 0);'),
     ('access', 'size < 256 || is_below && size == 256', 'size <= 256'),
     ('access_units', 'a::store_scaled(log, t, n, units)', 'a::store_scaled(log, n, t, units)'),
     ('readable', '        from_sp(out, scratch);\n        return Spot::Spare(scratch);\n    }\n    Spot::Named(r)', '        return Spot::Spare(scratch);\n    }\n    Spot::Named(r)'),
     ('alu_words', '            word(out, a::ands(a::ZR, d, d));\n', ''),
     ('sign_extend', 'a::sbfm(d, d, 0, last_bit(width))', 'a::ubfm(d, d, 0, last_bit(width))'),
     ('is_small', 'size % 4096 == 0 && size < 1 << 24', 'size < 1 << 24'),
     ('division_step', 'a::csel(2, X11, 2, a::NE)', 'a::csel(2, X11, 2, a::EQ)'),
     ('divide_signed', 'copy(out, 0, X16);\n}\n\n/// Here', 'copy(out, 0, 2);\n}\n\n/// Here'),
     ('exchange', 'a::casal(log_of(width), X16, X17, r)', 'a::casal(log_of(width), X16, number(base), r)'),
     ('relative', 'a::b_cond(opposite(condition), 8)', 'a::b_cond(opposite(condition), 4)'),
     ('move_wide', 'a::ldp_q(V30, V31', 'a::ldp_q(V31, V30'),
     ('pop_link', 'a::load_scaled(3, 30, X16, 0)', 'a::load_scaled(3, 30, X16, 1)'),
     ('opposite', 'Condition::Less => a::GE', 'Condition::Less => a::GT'),
     ('count_low_zeros', 'a::rbit(X16, plain(s))', 'a::rbit(X16, plain(d))'),
     ('multiply', 'a::mul(d, d, number(m))', 'a::mul(d, number(m), number(m))'),
     ('load', 'access(out, true, width, X16, at);\n        to_sp(out, X16);', 'access(out, true, width, X16, at);'),
     ('constant', 'materialize(out, Spot::Spare(X16), value);\n        to_sp(out, X16);', 'materialize(out, Spot::Named(d), value);'),
     ('copy_register', 'if is_sp(d) || is_sp(s) {', 'if is_sp(d) {'),
     ('write', 'ShiftImm(op, r, count) => shift_by(out, op, r, count as u32 % 64)', 'ShiftImm(op, r, count) => shift_by(out, op, r, count as u32 % 32)'),
    ],
    [('exchange', 'Bits16 => word(out, a::cmp_w_extended(X16, 0, 2))', 'Bits16 => word(out, a::cmp_w_extended(X16, 0, 1))'),
     ('relative', 'let from_last = distance.wrapping_add(4);', 'let from_last = distance;'),
     ('locked', 'LockedOp::Add => word(out, a::ldaddal(log, r, number(base), r))', 'LockedOp::Add => word(out, a::ldaddal(3, r, number(base), r))'),
     ('add_or_subtract', 'sum_number(out, subtracts, reg(r), r, n)', 'sum_number(out, subtracts, reg(r), Register::Rax, n)'),
     ('alu_with', '        alu_words(out, op, Spot::Spare(X16), m);\n        to_sp(out, X16);', '        to_sp(out, X16);\n        alu_words(out, op, Spot::Spare(X16), m);'),
     ('operand', 'Mem(at) => access(out, true, Bits64, scratch, at)', 'Mem(at) => access(out, true, Bits32, scratch, at)'),
     ('return_to_caller', 'word(out, a::ret(X17))', 'word(out, a::br(X17))'),
     ('to_symbol', 'a::b_cond(opposite(condition), 16)', 'a::b_cond(opposite(condition), 12)'),
     ('to_label', 'object::Field::Branch(true)', 'object::Field::Branch(false)'),
     ('room', '{\n    word(out, a::NOP);\n    word(out, a::NOP);\n    word(out, a::NOP);\n}', '{\n    word(out, a::NOP);\n    word(out, a::NOP);\n}'),
    ],
    [('to_symbol', 'object::Field::Page(plain(r) as u8), 0)', 'object::Field::Page(reg(r) as u8), 0)'),
     ('to_label', '            word(out, a::NOP);\n            object::Field::Branch19', '            object::Field::Branch19'),
    ],
    [('to_symbol', '(object::Field::Jump, 4)', '(object::Field::Jump, 0)'),
     ('to_label', 'object::Field::Branch19(condition_code(condition)', 'object::Field::Branch19(opposite(condition)'),
    ],
]

FLOATS = [
    [('write', 'a::fcmp(is_double(precision), vec(x), vec(y))', 'a::fcmp(is_double(precision), vec(y), vec(x))'),
     ('is_double', 'Precision::Single => false', 'Precision::Single => true'),
     ('count_ones', '    word(out, a::addv_8b(V16, V16));\n', ''),
     ('float', 'a::fsub(p, d, d, m)', 'a::fsub(p, d, m, d)'),
     ('float_to_int', '    word(out, a::frint64z(p, V16, vec(x)));\n    word(out, a::fcvtzs(p, plain(r), V16));', '    word(out, a::fcvtzs(p, plain(r), vec(x)));'),
     ('signs', 'a::ushr_2d(V29, V31, 63)', 'a::ushr_2d(V29, V31, 62)'),
    ],
    [('write', 'a::fmadd(is_double(precision), s, vec(x), vec(y), s)', 'a::fmadd(is_double(precision), s, vec(x), s, vec(y))'),
     ('count_ones', 'a::fmov_to_d(V16, plain(s))', 'a::fmov_to_d(V16, plain(d))'),
     ('float', 'Rounding::TowardNegative => 1', 'Rounding::TowardNegative => 2'),
     ('float_to_int', 'a::frint64z(p, V16, vec(x))', 'a::frint(p, 3, V16, vec(x))'),
     ('signs', 'a::umov_d(X17, V28, 1)', 'a::umov_d(X17, V28, 0)'),
    ],
    [('write', 'a::cmeq_2d(V31, V31, V29)', 'a::cmeq_2d(V31, V31, V28)'),
     ('float', 'a::fsqrt(p, d, m)', 'a::fsqrt(p, d, d)'),
     ('float_to_int', 'a::fcvtzs(p, plain(r), V16)', 'a::fcvtzs(true, plain(r), V16)'),
     ('signs', 'a::add_shifted(d, X16, X17, 3)', 'a::add_shifted(d, X17, X16, 3)'),
    ],
    [('write', 'a::fcvt(is_double(to), vec(x), vec(y))', 'a::fcvt(!is_double(to), vec(x), vec(y))')],
    [('write', 'word(out, a::fmov_from_s(plain(r), vec(x)))', 'word(out, a::fmov_from_d(plain(r), vec(x)))')],
]

# The same for the crate object, which fills in the words when it links.
LINKER = [
    [('gets_there', 'distance(place, target) % 4 == 0 && ', ''),
     ('fill_far', 'overwrite(bytes, offset + 8, branch(calls, last, target))', 'overwrite(bytes, offset + 8, branch(calls, place, target))'),
     ('fill_a64', 'aarch64::b_cond(aarch64::opposite(condition), 8)', 'aarch64::b_cond(condition, 8)'),
     ('pages', '(target / 4096).wrapping_sub(place / 4096)', '(target.wrapping_sub(place) / 4096)'),
     ('add_low', '(target % 4096) as u32', '(target % 2048) as u32'),
     ('branch', 'if calls { aarch64::bl(distance) } else { aarch64::b(distance) }', 'if calls { aarch64::b(distance) } else { aarch64::bl(distance) }'),
    ],
    [('gets_there', 'reaches(place, target, 1 << 27)', 'reaches(place, target, 1 << 28)'),
     ('fill_far', 'if calls { aarch64::blr(16) } else { aarch64::br(16) }', 'aarch64::br(16)'),
     ('fill_a64', 'if reaches(place, target, 1 << 20)', 'if reaches(place, target, 1 << 21)'),
    ],
]

def refused(crate, answers):
    """The functions of which a goal is open, or an answer is wrong."""
    name = crate.split("/")[-1]
    log = "%s/proofs/compiler/backend/%s/%s.theorem.log" % (OUT, crate, name)
    if os.path.exists(log):
        os.remove(log)
    prove = [sys.executable, OUT + "/rattle/bootstrap/darwin/prove.py", "--work", OUT + "/proofs"]
    subprocess.run([*prove, "//compiler/backend/" + crate], stdout=subprocess.DEVNULL)
    text = open(log).read()
    names = set(re.findall(r"error: `([\w-]+)` has goals", text))
    path = BACKEND + crate + "/proofs/" + answers
    lines = open(path).read().split("\n")
    for number in re.findall(re.escape(answers) + r":(\d+):", text):
        above = [m for m in (re.match(r"pub ((?:a64-(?:floats-)?|relocation-)?\w+)-", it) for it in lines[: int(number)]) if m]
        names.add(above[-1].group(1))
    return names


def report(what, changed, names):
    wrong = sorted(changed - names)
    others = sorted(names - changed)
    print("%s: %d wrong functions, %d refused" % (what, len(changed), len(changed & names)))
    if wrong:
        print("  not refused:", *wrong)
    if others:
        print("  refused though right:", *others)
    return not wrong and not others


def batch(number, variants, crate, file, answers, prefix):
    path = BACKEND + crate + file
    right = text = open(path).read()
    for name, old, new in variants:
        assert text.count(old) == 1, (name, old)
        text = text.replace(old, new)
    try:
        open(path, "w").write(text)
        names = {it[len(prefix):] for it in refused(crate, answers) if it.startswith(prefix)}
    finally:
        open(path, "w").write(right)
    return report("batch %d" % number, {name for name, _, _ in variants}, names)


def flip(bit):
    def change(body):
        found = re.search(r"0x[0-9A-F_]{9}\b", body)
        if not found:
            return body
        digits = "%08X" % (int(found.group(0).replace("_", ""), 16) ^ 1 << bit)
        return body[: found.start()] + "0x" + digits[:4] + "_" + digits[4:] + body[found.end() :]

    return change


def shift(body):
    return re.sub(r"<< (5|10|12|16|21|22)\)", lambda it: "<< %d)" % (int(it.group(1)) + 1), body, count=1)


def exchange(body):
    found = re.search(r"\((\w+), (\w+), (\w+)(, \w+)?\)\n}", body)
    if not found or found.group(2) == found.group(3):
        return body
    a, b, c, d = found.groups()
    return body[: found.start()] + "(%s, %s, %s%s)\n}" % (a, c, b, d or "") + body[found.end() :]


def words(what, change):
    path = BACKEND + "aarch64/src/lib.rt"
    right = open(path).read()
    parts, changed = [], set()
    for part in re.split(r"(?=^(?:pub )?fn )", right, flags=re.M):
        found, start = re.match(r"(?:pub )?fn (\w+)", part), part.find("\n{\n")
        # `udf` has its opcode, zero, only in the test of its range.
        if found and start >= 0 and "ensures" in part[:start] and change(part[start:]) != part[start:] \
                and found.group(1) != "udf":
            changed.add(found.group(1))
            part = part[:start] + change(part[start:])
        parts.append(part)
    try:
        open(path, "w").write("".join(parts))
        names = refused("aarch64", "Answers.antt")
    finally:
        open(path, "w").write(right)
    return report(what, changed, names)


rest = sys.argv[2:]
if rest == ["words"]:
    results = [words("bit 23 of the opcode", flip(23)), words("bit 29 of the opcode", flip(29)),
               words("a field one bit too high", shift), words("the first two registers exchanged", exchange)]
elif rest[:1] == ["floats"]:
    results = [batch(int(it), FLOATS[int(it)], "x86/assembler", "/src/a64/floats.rt", "Answers/Floats.antt", "a64-floats-")
               for it in rest[1:] or range(len(FLOATS))]
elif rest == ["linker"]:
    results = [batch(number, it, "object", "/src/relocation.rt", "Answers/Relocation.antt", "relocation-")
               for number, it in enumerate(LINKER)]
else:
    results = [batch(int(it), VARIANTS[int(it)], "x86/assembler", "/src/a64.rt", "Answers/Emission.antt", "a64-")
               for it in rest or range(len(VARIANTS))]
sys.exit(not all(results))
