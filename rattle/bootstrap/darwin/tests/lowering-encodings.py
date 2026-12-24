#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# lowering-encodings.py: checks every function of a64_lower's module `encode` against the words that clang assembles.
#
#   lowering-encodings.py generate FOLDER     writes FOLDER/main.rt, a program that prints the words
#   lowering-encodings.py check FOLDER OUTPUT compares that program's output with clang's words
#   lowering-encodings.py beyond FOLDER       writes FOLDER/main.rt, a program that tries numbers which don't fit
#   lowering-encodings.py stops FOLDER OUTPUT checks that it panics for each, but for the few that fit after all
#
# Each register takes all its values, and each other field its smallest, its largest and some between, while
# the other fields keep one value. `lowering-tests.sh` builds the programs and runs all steps.

import os, re, subprocess, sys

cases = []      # (Rattle expression, A64 code, {field: values}); `{f}` stands for field f in the expression
covered = set()

REGISTERS = list(range(32))
BASE = {'d': 1, 'n': 2, 'm': 3, 'a': 4, 't': 5, 't2': 6, 's': 7}
CONDITIONS = ['eq', 'ne', 'hs', 'lo', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le']
T = ['16b', '8h', '4s', '2d']
HALF = ['8b', '4h', '2s', '1d']
E = 'bhsd'


def case(expression, code, **fields):
    covered.add(re.match(r'(\w+::\w+)', expression).group(1))
    for name in re.findall(r'\{(\w+)\}', expression):
        fields.setdefault(name, REGISTERS)
    cases.append((expression, code, fields))


# In the A64 code: x.. and w.. are general registers with 31 as the zero register, X.. and W.. with 31 as `sp`,
# v, q, d, s, h and b vector registers, each followed by a field's name in braces. Other braces hold Python. `<` and `>` stand
# for the braces around a list of registers.
def text(code, values):
    def register(match):
        kind, value = match.group(1), values[match.group(2)]
        if kind in 'xw':
            return kind + ('zr' if value == 31 else str(value))
        if kind in 'XW':
            return ('sp' if kind == 'X' else 'wsp') if value == 31 else kind.lower() + str(value)
        return kind + str(value)
    code = re.sub(r'\b([xwXWvqdshb])\{(\w+)\}', register, code)
    return re.sub(r'\{([^{}]+)\}', lambda m: str(eval(m.group(1), {'CONDITIONS': CONDITIONS, **values})), code).replace('<', '{').replace('>', '}')


def edges(low, high, step=1):
    middle = (low + high) // 2 // step * step
    return sorted({low, low + step, middle, high - step, high})


# ---- Words.

for wide, r, R, size in (('true', 'x', 'X', 64), ('false', 'w', 'W', 32)):
    pieces = {'bits': [0, 1, 0x1234, 0x8000, 0xffff], 'hw': list(range(size // 16))}
    for name in ('movz', 'movn', 'movk'):
        case(f'words::{name}({wide}, {{d}}, {{bits}}, {{hw}})', f'{name} {r}{{d}}, #{{bits}}, lsl #{{hw*16}}', **pieces)
    for name in ('add', 'sub'):
        for shifted in ('true', 'false'):
            shift = ', lsl #12' if shifted == 'true' else ''
            case(f'words::{name}_number({wide}, {{d}}, {{n}}, {{k}}, {shifted})', f'{name} {R}{{d}}, {R}{{n}}, #{{k}}{shift}',
                 k=edges(0, 4095))
            case(f'words::{name}s_number({wide}, {{d}}, {{n}}, {{k}}, {shifted})', f'{name}s {r}{{d}}, {R}{{n}}, #{{k}}{shift}',
                 k=edges(0, 4095))
        for s in ('', 's'):
            case(f'words::{name}{s}({wide}, {{d}}, {{n}}, {{m}})', f'{name}{s} {r}{{d}}, {r}{{n}}, {r}{{m}}')
            for shift in ('Lsl', 'Lsr', 'Asr'):
                case(f'words::{name}{s}_shifted({wide}, {{d}}, {{n}}, {{m}}, Shift::{shift}, {{k}})',
                     f'{name}{s} {r}{{d}}, {r}{{n}}, {r}{{m}}, {shift.lower()} #{{k}}', k=edges(0, size - 1))
            for extend in ('Uxtb', 'Uxth', 'Uxtw', 'Sxtb', 'Sxth', 'Sxtw') + (('Uxtx', 'Sxtx') if size == 64 else ()):
                case(f'words::{name}{s}_extended({wide}, {{d}}, {{n}}, {{m}}, Extend::{extend}, {{k}})',
                     f'{name}{s} {r if s else R}{{d}}, {R}{{n}}, {"x" if extend[1:] == "xtx" else "w"}{{m}}, {extend.lower()} #{{k}}',
                     k=list(range(5)))
    for name in ('adc', 'adcs', 'sbc', 'sbcs', 'and', 'bic', 'orr', 'orn', 'eor', 'eon', 'ands', 'bics', 'mul', 'udiv', 'sdiv',
                 'lslv', 'lsrv', 'asrv', 'rorv'):
        case(f'words::{name}({wide}, {{d}}, {{n}}, {{m}})', f'{name} {r}{{d}}, {r}{{n}}, {r}{{m}}')
    for name in ('and', 'bic', 'orr', 'orn', 'eor', 'eon', 'ands', 'bics'):
        for shift in ('Lsl', 'Lsr', 'Asr', 'Ror'):
            case(f'words::{name}_shifted({wide}, {{d}}, {{n}}, {{m}}, Shift::{shift}, {{k}})',
                 f'{name} {r}{{d}}, {r}{{n}}, {r}{{m}}, {shift.lower()} #{{k}}', k=edges(0, size - 1))
    case(f'words::mov({wide}, {{d}}, {{m}})', f'mov {r}{{d}}, {r}{{m}}')
    case(f'words::mvn({wide}, {{d}}, {{m}})', f'mvn {r}{{d}}, {r}{{m}}')
    for name in ('madd', 'msub'):
        case(f'words::{name}({wide}, {{d}}, {{n}}, {{m}}, {{a}})', f'{name} {r}{{d}}, {r}{{n}}, {r}{{m}}, {r}{{a}}')
    for name in ('sbfm', 'bfm', 'ubfm'):
        case(f'words::{name}({wide}, {{d}}, {{n}}, {{r}}, {{s}})', f'{name} {r}{{d}}, {r}{{n}}, #{{r}}, #{{s}}',
             r=list(range(size)), s=list(range(size)))
    for name in ('lsl', 'lsr', 'asr', 'ror'):
        case(f'words::{name}({wide}, {{d}}, {{n}}, {{k}})', f'{name} {r}{{d}}, {r}{{n}}, #{{k}}', k=list(range(size)))
    case(f'words::extr({wide}, {{d}}, {{n}}, {{m}}, {{k}})', f'extr {r}{{d}}, {r}{{n}}, {r}{{m}}, #{{k}}', k=list(range(size)))
    for name in ('ubfx', 'sbfx', 'ubfiz', 'bfi', 'bfxil'):
        for start, width in ((0, 1), (0, size), (1, size - 1), (size - 1, 1), (7, 9)):
            case(f'words::{name}({wide}, {{d}}, {{n}}, {start}, {width})', f'{name} {r}{{d}}, {r}{{n}}, #{start}, #{width}')
    case(f'words::sxtb({wide}, {{d}}, {{n}})', f'sxtb {r}{{d}}, w{{n}}')
    case(f'words::sxth({wide}, {{d}}, {{n}})', f'sxth {r}{{d}}, w{{n}}')
    for name in ('rbit', 'rev', 'rev16', 'clz', 'cls'):
        case(f'words::{name}({wide}, {{d}}, {{n}})', f'{name} {r}{{d}}, {r}{{n}}')
    c = list(range(14))
    for name in ('csel', 'csinc', 'csinv', 'csneg'):
        case(f'words::{name}({wide}, {{d}}, {{n}}, {{m}}, {{c}})', f'{name} {r}{{d}}, {r}{{n}}, {r}{{m}}, {{CONDITIONS[c]}}', c=c)
    case(f'words::csetm({wide}, {{d}}, {{c}})', f'csetm {r}{{d}}, {{CONDITIONS[c]}}', c=c)
    case(f'words::cinc({wide}, {{d}}, {{n}}, {{c}})', f'csinc {r}{{d}}, {r}{{n}}, {r}{{n}}, {{CONDITIONS[c^1]}}', c=c)
    flags = list(range(16))
    case(f'words::ccmp({wide}, {{n}}, {{m}}, {{f}}, {{c}})', f'ccmp {r}{{n}}, {r}{{m}}, #{{f}}, {{CONDITIONS[c]}}', c=c, f=flags)
    case(f'words::ccmp_number({wide}, {{n}}, {{k}}, {{f}}, {{c}})', f'ccmp {r}{{n}}, #{{k}}, #{{f}}, {{CONDITIONS[c]}}',
         c=c, f=flags, k=list(range(32)))
    case(f'words::ccmn_number({wide}, {{n}}, {{k}}, {{f}}, {{c}})', f'ccmn {r}{{n}}, #{{k}}, #{{f}}, {{CONDITIONS[c]}}',
         c=c, f=flags, k=list(range(32)))
    mile = [v % 2**32 for v in (0, 4, 8, -4, 2**20 - 4, -2**20)]
    signed = '{k - 2**32 if k >= 2**31 else k}'
    case(f'words::cbz({wide}, {{t}}, {{k}})', f'cbz {r}{{t}}, . + {signed}', k=mile)
    case(f'words::cbnz({wide}, {{t}}, {{k}})', f'cbnz {r}{{t}}, . + {signed}', k=mile)

    # The constants of logical instructions: every element size, run and turn.
    constants = []
    for element in (2, 4, 8, 16, 32, 64):
        if element > size:
            continue
        turns = range(element) if element <= 16 else (0, 1, 5, element // 2, element - 1)
        for ones in range(1, element):
            for turn in turns:
                run = (1 << ones) - 1
                run = (run >> turn | run << (element - turn)) & ((1 << element) - 1)
                constants.append(sum(run << i for i in range(0, size, element)))
    for name in ('and', 'orr', 'eor', 'ands'):
        find = 'bitmask::encode({k})' if size == 64 else 'bitmask::encode_w({k})'
        case(f'words::{name}_mask({wide}, {{d}}, {{n}}, field({find}))', f'{name} {r if name == "ands" else R}{{d}}, {r}{{n}}, #{{k}}',
             k=constants if name == 'and' else constants[::97])

covered |= {'bitmask::encode', 'bitmask::encode_w'}
for name in ('smaddl', 'umaddl'):
    case(f'words::{name}({{d}}, {{n}}, {{m}}, {{a}})', f'{name} x{{d}}, w{{n}}, w{{m}}, x{{a}}')
for name in ('smull', 'umull'):
    case(f'words::{name}({{d}}, {{n}}, {{m}})', f'{name} x{{d}}, w{{n}}, w{{m}}')
for name in ('smulh', 'umulh'):
    case(f'words::{name}({{d}}, {{n}}, {{m}})', f'{name} x{{d}}, x{{n}}, x{{m}}')
case('words::uxtb({d}, {n})', 'uxtb w{d}, w{n}')
case('words::uxth({d}, {n})', 'uxth w{d}, w{n}')
case('words::sxtw({d}, {n})', 'sxtw x{d}, w{n}')
case('words::cset({d}, {c})', 'cset w{d}, {CONDITIONS[c]}', c=list(range(14)))
case('words::CFINV', 'cfinv')
case('words::AXFLAG', 'axflag')
case('words::setf8({n})', 'setf8 w{n}')
case('words::setf16({n})', 'setf16 w{n}')
case('words::rmif({n}, {i}, {k})', 'rmif x{n}, #{i}, #{k}', i=[0, 1, 31, 62, 63], k=[1, 2, 4, 8, 15])
case('words::mrs_nzcv({t})', 'mrs x{t}, nzcv')
case('words::msr_nzcv({t})', 'msr nzcv, x{t}')
near, far = '{k - 2**32 if k >= 2**31 else k}', [v % 2**32 for v in (0, 4, -4, 2**27 - 4, -2**27)]
case('words::b({k})', f'b . + {near}', k=far)
case('words::bl({k})', f'bl . + {near}', k=far)
case('words::b_cond({c}, {k})', 'b.{CONDITIONS[c]} . + ' + near, c=list(range(14)), k=[v % 2**32 for v in (0, 4, -4, 2**20 - 4, -2**20)])
for name in ('tbz', 'tbnz'):
    case(f'words::{name}({{t}}, {{i}}, {{k}})', f'{name} x{{t}}, #{{i}}, . + {near}', i=list(range(64)),
         k=[v % 2**32 for v in (0, 4, -4, 2**15 - 4, -2**15)])
case('words::br({n})', 'br x{n}')
case('words::blr({n})', 'blr x{n}')
case('words::RET', 'ret')
case('words::adr({d}, {k})', f'adr x{{d}}, . + {near}', k=[v % 2**32 for v in (0, 1, 2, 3, 4, -1, 2**20 - 1, -2**20)])
case('words::adrp({d}, {k})', '.inst {0x90000000 | (k & 3) << 29 | (k >> 2 & 0x7ffff) << 5 | d}', k=[0, 1, 2, 3, 4, 2**32 - 1])
case('words::NOP', 'nop')
case('words::DMB_ISH', 'dmb ish')
case('words::ISB', 'isb')
case('words::udf({k})', 'udf #{k}', k=[0, 1, 0xffff])
case('words::brk({k})', 'brk #{k}', k=[0, 1, 0xffff])

# ---- Memory.

accesses = {'STRB': ('strb', 'w', 0), 'STRH': ('strh', 'w', 1), 'STR_W': ('str', 'w', 2), 'STR_X': ('str', 'x', 3),
            'LDRB': ('ldrb', 'w', 0), 'LDRH': ('ldrh', 'w', 1), 'LDR_W': ('ldr', 'w', 2), 'LDR_X': ('ldr', 'x', 3),
            'LDRSB_X': ('ldrsb', 'x', 0), 'LDRSH_X': ('ldrsh', 'x', 1), 'LDRSW': ('ldrsw', 'x', 2),
            'LDRSB_W': ('ldrsb', 'w', 0), 'LDRSH_W': ('ldrsh', 'w', 1)}
for i, letter in enumerate('bhsdq'):
    accesses['STR_' + letter.upper()] = ('str', letter, i)
    accesses['LDR_' + letter.upper()] = ('ldr', letter, i)
sign9, small = '{k - 2**32 if k >= 2**31 else k}', [v % 2**32 for v in (-256, -255, -1, 0, 1, 254, 255)]
for access, (name, r, log) in accesses.items():
    unscaled = name.replace('ldr', 'ldur').replace('str', 'stur')
    t = f'{r}{{t}}'
    case(f'memory::scaled(memory::{access}, {{t}}, {{n}}, {{k}})', f'{name} {t}, [X{{n}}, #{{k << {log}}}]', k=edges(0, 4095))
    case(f'memory::unscaled(memory::{access}, {{t}}, {{n}}, {{k}})', f'{unscaled} {t}, [X{{n}}, #{sign9}]', k=small)
    # The base and the register of these two differ.
    apart = {'t': [v for v in REGISTERS if v != 2], 'n': [v for v in REGISTERS if v != 5]}
    case(f'memory::before(memory::{access}, {{t}}, {{n}}, {{k}})', f'{name} {t}, [X{{n}}, #{sign9}]!', k=small, **apart)
    case(f'memory::after(memory::{access}, {{t}}, {{n}}, {{k}})', f'{name} {t}, [X{{n}}], #{sign9}', k=small, **apart)
    for extend, x in (('Uxtw', 'w'), ('Uxtx', 'x'), ('Sxtw', 'w'), ('Sxtx', 'x')):
        for times in ('true', 'false'):
            if log == 0 and times == 'true':
                continue
            how = 'lsl' if extend == 'Uxtx' else extend.lower()
            how = f', {how} #{log}' if times == 'true' else '' if how == 'lsl' else f', {how}'
            case(f'memory::indexed(memory::{access}, {{t}}, {{n}}, {{m}}, Extend::{extend}, {times})', f'{name} {t}, [X{{n}}, {x}{{m}}{how}]')
    if access in ('LDR_W', 'LDR_X', 'LDRSW', 'LDR_S', 'LDR_D', 'LDR_Q'):
        case(f'memory::literal(memory::{access}, {{t}}, {{k}})', f'{name} {t}, . + {near}', k=[v % 2**32 for v in (0, 4, -4, 2**20 - 4, -2**20)])
case('memory::scaled(memory::PRFM, memory::PLDL1KEEP, {n}, {k})', 'prfm pldl1keep, [X{n}, #{k << 3}]', k=edges(0, 4095))
case('memory::unscaled(memory::PRFM, memory::PLDL1KEEP, {n}, {k})', f'prfum pldl1keep, [X{{n}}, #{sign9}]', k=small)
case('memory::indexed(memory::PRFM, memory::PLDL1KEEP, {n}, {m}, Extend::Uxtx, true)', 'prfm pldl1keep, [X{n}, x{m}, lsl #3]')
for pair, (name, r, log) in {'STP_W': ('stp', 'w', 2), 'LDP_W': ('ldp', 'w', 2), 'LDPSW': ('ldpsw', 'x', 2), 'STP_X': ('stp', 'x', 3),
                             'LDP_X': ('ldp', 'x', 3), 'STP_S': ('stp', 's', 2), 'LDP_S': ('ldp', 's', 2), 'STP_D': ('stp', 'd', 3),
                             'LDP_D': ('ldp', 'd', 3), 'STP_Q': ('stp', 'q', 4), 'LDP_Q': ('ldp', 'q', 4)}.items():
    far = {'k': [(v << log) % 2**32 for v in (-64, -63, -1, 0, 1, 62, 63)]}
    apart = {'t': [v for v in REGISTERS if v not in (2, 6)], 't2': [v for v in REGISTERS if v not in (2, 5)],
             'n': [v for v in REGISTERS if v not in (5, 6)]}
    case(f'memory::pair_at(memory::{pair}, {{t}}, {{t2}}, {{n}}, {{k}})', f'{name} {r}{{t}}, {r}{{t2}}, [X{{n}}, #{near}]', **far, **apart)
    case(f'memory::pair_before(memory::{pair}, {{t}}, {{t2}}, {{n}}, {{k}})', f'{name} {r}{{t}}, {r}{{t2}}, [X{{n}}, #{near}]!', **far, **apart)
    case(f'memory::pair_after(memory::{pair}, {{t}}, {{t2}}, {{n}}, {{k}})', f'{name} {r}{{t}}, {r}{{t2}}, [X{{n}}], #{near}', **far, **apart)
for size in range(4):
    r, suffix = 'x' if size == 3 else 'w', ('b', 'h', '', '')[size]
    case(f'memory::ld1r({size}, {{t}}, {{n}})', f'ld1r <v{{t}}.{T[size]}>, [X{{n}}]')
    for name in ('ld1', 'st1'):
        case(f'memory::{name}_lane({size}, {{t}}, {{i}}, {{n}})', f'{name} <v{{t}}.{E[size]}>[{{i}}], [X{{n}}]', i=list(range(16 >> size)))
    for name in ('ldar', 'ldapr', 'stlr'):
        case(f'memory::{name}({size}, {{t}}, {{n}})', f'{name}{suffix} {r}{{t}}, [X{{n}}]')
    for it, name in (('Add', 'ldaddal'), ('Clear', 'ldclral'), ('Xor', 'ldeoral'), ('Or', 'ldsetal'), ('MaxSigned', 'ldsmaxal'),
                     ('MinSigned', 'ldsminal'), ('MaxUnsigned', 'ldumaxal'), ('MinUnsigned', 'lduminal')):
        case(f'memory::fetch(Fetch::{it}, {size}, {{s}}, {{t}}, {{n}})', f'{name}{suffix} {r}{{s}}, {r}{{t}}, [X{{n}}]')
    case(f'memory::swpal({size}, {{s}}, {{t}}, {{n}})', f'swpal{suffix} {r}{{s}}, {r}{{t}}, [X{{n}}]')
    case(f'memory::casal({size}, {{s}}, {{t}}, {{n}})', f'casal{suffix} {r}{{s}}, {r}{{t}}, [X{{n}}]')

# ---- Floats.


def small_floats(double):
    import struct
    for sign in (1, -1):
        for power in range(-3, 5):
            for part in range(16, 32):
                value = sign * part / 16 * 2.0 ** power
                yield value, struct.unpack('<Q' if double else '<I', struct.pack('<d' if double else '<f', value))[0]


for double, r in (('true', 'd'), ('false', 's')):
    for name in ('fadd', 'fsub', 'fmul', 'fnmul', 'fdiv', 'fmax', 'fmin', 'fmaxnm', 'fminnm'):
        case(f'floats::{name}({double}, {{d}}, {{n}}, {{m}})', f'{name} {r}{{d}}, {r}{{n}}, {r}{{m}}')
    for name in ('fmov', 'fsqrt', 'fabs', 'fneg', 'frintn', 'frintp', 'frintm', 'frintz', 'frinta', 'frint32z', 'frint64z'):
        case(f'floats::{name}({double}, {{d}}, {{n}})', f'{name} {r}{{d}}, {r}{{n}}')
    for name in ('fmadd', 'fmsub', 'fnmadd', 'fnmsub'):
        case(f'floats::{name}({double}, {{d}}, {{n}}, {{m}}, {{a}})', f'{name} {r}{{d}}, {r}{{n}}, {r}{{m}}, {r}{{a}}')
    case(f'floats::fcmp({double}, {{n}}, {{m}})', f'fcmp {r}{{n}}, {r}{{m}}')
    case(f'floats::fcmp_zero({double}, {{n}})', f'fcmp {r}{{n}}, #0.0')
    case(f'floats::fccmp({double}, {{n}}, {{m}}, {{f}}, {{c}})', f'fccmp {r}{{n}}, {r}{{m}}, #{{f}}, {{CONDITIONS[c]}}',
         c=list(range(14)), f=list(range(16)))
    case(f'floats::fcsel({double}, {{d}}, {{n}}, {{m}}, {{c}})', f'fcsel {r}{{d}}, {r}{{n}}, {r}{{m}}, {{CONDITIONS[c]}}', c=list(range(14)))
    for wide, x in (('true', 'x'), ('false', 'w')):
        for name in ('scvtf', 'ucvtf'):
            case(f'floats::{name}({double}, {wide}, {{d}}, {{n}})', f'{name} {r}{{d}}, {x}{{n}}')
            case(f'floats::{name}_divided({double}, {wide}, {{d}}, {{n}}, {{power}})', f'{name} {r}{{d}}, {x}{{n}}, #{{power}}',
                 power=list(range(1, (64 if wide == 'true' else 32) + 1)))
        for name in ('fcvtzs', 'fcvtzu'):
            case(f'floats::{name}({double}, {wide}, {{d}}, {{n}})', f'{name} {x}{{d}}, {r}{{n}}')
    case(f'floats::scvtf_in_place({double}, {{d}}, {{n}})', f'scvtf {r}{{d}}, {r}{{n}}')
    x = 'x' if double == 'true' else 'w'
    case(f'floats::fmov_from_word({double}, {{d}}, {{n}})', f'fmov {r}{{d}}, {x}{{n}}')
    case(f'floats::fmov_to_word({double}, {{d}}, {{n}})', f'fmov {x}{{d}}, {r}{{n}}')
    lanes = '2d' if double == 'true' else '4s'
    for value, bits in small_floats(double == 'true'):
        d = bits % 31
        case(f'floats::fmov_number({double}, {d}, field(vectors::small_float({double}, {bits})))', f'fmov {r}{d}, #{value!r}')
        case(f'vectors::fmov_number({double}, {d}, field(vectors::small_float({double}, {bits})))', f'fmov v{d}.{lanes}, #{value!r}')
    # The names themselves: a sign, three bits for the power of two and four for the part of 16.
    value = '#{(-1) ** (k >> 7) * (16 + k % 16) / 16 * 2.0 ** ((k >> 4 & 3) + (-3 if k & 64 else 1))}'
    case(f'floats::fmov_number({double}, {{d}}, {{k}})', f'fmov {r}{{d}}, {value}', k=list(range(256)))
    case(f'vectors::fmov_number({double}, {{d}}, {{k}})', f'fmov v{{d}}.{lanes}, {value}', k=list(range(256)))
case('floats::fmov_high_from_word({d}, {n})', 'fmov v{d}.d[1], x{n}')
case('floats::fmov_high_to_word({d}, {n})', 'fmov x{d}, v{n}.d[1]')
case('floats::fcvt(true, {d}, {n})', 'fcvt d{d}, s{n}')
case('floats::fcvt(false, {d}, {n})', 'fcvt s{d}, d{n}')
covered.add('vectors::small_float')

# ---- Vectors.

for size in range(4):
    t, h, e, bits = T[size], HALF[size], E[size], 8 << size
    three = ['add', 'sub', 'addp', 'cmeq', 'cmgt', 'cmge', 'cmhi', 'cmhs', 'cmtst', 'sqadd', 'uqadd', 'sqsub', 'uqsub', 'sshl', 'ushl',
             'uzp1', 'uzp2', 'trn1', 'trn2', 'zip1', 'zip2']
    if size < 3:
        three += ['mul', 'mla', 'mls', 'smax', 'umax', 'smin', 'umin', 'uminp', 'umaxp', 'uabd', 'uaba']
    if size in (1, 2):
        three.append('sqdmulh')
    for name in three:
        case(f'vectors::{name}({size}, {{d}}, {{n}}, {{m}})', f'{name} v{{d}}.{t}, v{{n}}.{t}, v{{m}}.{t}')
    for name in ['abs', 'neg'] + (['rev64'] if size < 3 else []) + (['rev32'] if size < 2 else []):
        case(f'vectors::{name}({size}, {{d}}, {{n}})', f'{name} v{{d}}.{t}, v{{n}}.{t}')
    for name in ('cmeq', 'cmlt', 'cmgt'):
        case(f'vectors::{name}_zero({size}, {{d}}, {{n}})', f'{name} v{{d}}.{t}, v{{n}}.{t}, #0')
    for name in ('shl', 'sli'):
        case(f'vectors::{name}({size}, {{d}}, {{n}}, {{k}})', f'{name} v{{d}}.{t}, v{{n}}.{t}, #{{k}}', k=list(range(bits)))
    case(f'vectors::uqshl_number({size}, {{d}}, {{n}}, {{k}})', f'uqshl v{{d}}.{t}, v{{n}}.{t}, #{{k}}', k=list(range(bits)))
    for name in ('sshr', 'ushr', 'ssra', 'usra', 'sri'):
        case(f'vectors::{name}({size}, {{d}}, {{n}}, {{k}})', f'{name} v{{d}}.{t}, v{{n}}.{t}, #{{k}}', k=list(range(1, bits + 1)))
    case(f'vectors::dup({size}, {{d}}, {{n}}, {{i}})', f'dup v{{d}}.{t}, v{{n}}.{e}[{{i}}]', i=list(range(16 >> size)))
    case(f'vectors::dup_scalar({size}, {{d}}, {{n}}, {{i}})', f'mov {e}{{d}}, v{{n}}.{e}[{{i}}]', i=list(range(16 >> size)))
    x = 'x' if size == 3 else 'w'
    case(f'vectors::dup_from_word({size}, {{d}}, {{n}})', f'dup v{{d}}.{t}, {x}{{n}}')
    case(f'vectors::ins({size}, {{d}}, {{i}}, {{n}}, {{j}})', f'mov v{{d}}.{e}[{{i}}], v{{n}}.{e}[{{j}}]',
         i=list(range(16 >> size)), j=list(range(16 >> size)))
    case(f'vectors::ins_from_word({size}, {{d}}, {{i}}, {{n}})', f'mov v{{d}}.{e}[{{i}}], {x}{{n}}', i=list(range(16 >> size)))
    case(f'vectors::umov({size}, {{d}}, {{n}}, {{i}})', f'umov {x}{{d}}, v{{n}}.{e}[{{i}}]', i=list(range(16 >> size)))
    if size < 3:
        case(f'vectors::smov(true, {size}, {{d}}, {{n}}, {{i}})', f'smov x{{d}}, v{{n}}.{e}[{{i}}]', i=list(range(16 >> size)))
    if size < 2:
        case(f'vectors::smov(false, {size}, {{d}}, {{n}}, {{i}})', f'smov w{{d}}, v{{n}}.{e}[{{i}}]', i=list(range(16 >> size)))
    if size == 3:
        continue
    twice = T[size + 1]
    case(f'vectors::shrn({size}, {{d}}, {{n}}, {{k}})', f'shrn v{{d}}.{h}, v{{n}}.{twice}, #{{k}}', k=list(range(1, bits + 1)))
    for high, two, own in (('false', '', h), ('true', '2', t)):
        for name in ('sshll', 'ushll'):
            case(f'vectors::{name}({high}, {size}, {{d}}, {{n}}, {{k}})', f'{name}{two} v{{d}}.{twice}, v{{n}}.{own}, #{{k}}', k=list(range(bits)))
        for name in ('sxtl', 'uxtl'):
            case(f'vectors::{name}({high}, {size}, {{d}}, {{n}})', f'{name}{two} v{{d}}.{twice}, v{{n}}.{own}')
        for name in ('xtn', 'sqxtn', 'sqxtun', 'uqxtn'):
            case(f'vectors::{name}({high}, {size}, {{d}}, {{n}})', f'{name}{two} v{{d}}.{own}, v{{n}}.{twice}')
        for name in ('smull', 'umull', 'smlal', 'umlal', 'saddl', 'uaddl', 'ssubl', 'usubl', 'uabdl', 'uabal'):
            case(f'vectors::{name}({high}, {size}, {{d}}, {{n}}, {{m}})', f'{name}{two} v{{d}}.{twice}, v{{n}}.{own}, v{{m}}.{own}')
        for name in ('saddw', 'uaddw'):
            case(f'vectors::{name}({high}, {size}, {{d}}, {{n}}, {{m}})', f'{name}{two} v{{d}}.{twice}, v{{n}}.{twice}, v{{m}}.{own}')
    for name in ('saddlp', 'uaddlp', 'sadalp', 'uadalp'):
        case(f'vectors::{name}({size}, {{d}}, {{n}})', f'{name} v{{d}}.{twice}, v{{n}}.{t}')
    for name in ('addv', 'umaxv', 'uminv', 'smaxv', 'sminv'):
        case(f'vectors::{name}({size}, {{d}}, {{n}})', f'{name} {e}{{d}}, v{{n}}.{t}')
    for name in ('uaddlv', 'saddlv'):
        case(f'vectors::{name}({size}, {{d}}, {{n}})', f'{name} {E[size + 1]}{{d}}, v{{n}}.{t}')
for name in ('and', 'bic', 'orr', 'orn', 'eor', 'bsl', 'bit', 'bif'):
    case(f'vectors::{name}({{d}}, {{n}}, {{m}})', f'{name} v{{d}}.16b, v{{n}}.16b, v{{m}}.16b')
for name in ('eor3', 'bcax'):
    case(f'vectors::{name}({{d}}, {{n}}, {{m}}, {{a}})', f'{name} v{{d}}.16b, v{{n}}.16b, v{{m}}.16b, v{{a}}.16b')
case('vectors::mov({d}, {n})', 'mov v{d}.16b, v{n}.16b')
case('vectors::mvn({d}, {n})', 'mvn v{d}.16b, v{n}.16b')
case('vectors::cnt({d}, {n})', 'cnt v{d}.16b, v{n}.16b')
case('vectors::cnt_low({d}, {n})', 'cnt v{d}.8b, v{n}.8b')
case('vectors::addv_low({d}, {n})', 'addv b{d}, v{n}.8b')
case('vectors::addp_d({d}, {n})', 'addp d{d}, v{n}.2d')
case('vectors::sdot({d}, {n}, {m})', 'sdot v{d}.4s, v{n}.16b, v{m}.16b')
case('vectors::udot({d}, {n}, {m})', 'udot v{d}.4s, v{n}.16b, v{m}.16b')
case('vectors::uqshl_d({d}, {n}, {k})', 'uqshl d{d}, d{n}, #{k}', k=list(range(64)))
case('vectors::shl_d({d}, {n}, {k})', 'shl d{d}, d{n}, #{k}', k=list(range(64)))
case('vectors::ushr_d({d}, {n}, {k})', 'ushr d{d}, d{n}, #{k}', k=list(range(1, 65)))
case('vectors::ext({d}, {n}, {m}, {k})', 'ext v{d}.16b, v{n}.16b, v{m}.16b, #{k}', k=list(range(16)))
case('vectors::tbl({d}, {n}, {m})', 'tbl v{d}.16b, <v{n}.16b>, v{m}.16b')
case('vectors::tbx({d}, {n}, {m})', 'tbx v{d}.16b, <v{n}.16b>, v{m}.16b')
case('vectors::tbl2({d}, {n}, {m})', 'tbl v{d}.16b, <v{n}.16b, v{(n + 1) % 32}.16b>, v{m}.16b')
byte = list(range(256))
case('vectors::movi_bytes({d}, {k})', 'movi v{d}.16b, #{k}', k=byte)
for name in ('movi', 'mvni'):
    case(f'vectors::{name}_halves({{d}}, {{k}}, {{i}})', f'{name} v{{d}}.8h, #{{k}}, lsl #{{i * 8}}', k=byte, i=[0, 1])
    case(f'vectors::{name}_words({{d}}, {{k}}, {{i}})', f'{name} v{{d}}.4s, #{{k}}, lsl #{{i * 8}}', k=byte, i=[0, 1, 2, 3])
    case(f'vectors::{name}_words_ones({{d}}, {{k}}, {{i}})', f'{name} v{{d}}.4s, #{{k}}, msl #{{i * 8}}', k=byte, i=[1, 2])
mask = '{hex(sum(255 << 8 * i for i in range(8) if k >> i & 1))}'
case('vectors::movi_mask({d}, {k})', 'movi v{d}.2d, #' + mask, k=byte)
case('vectors::movi_mask_low({d}, {k})', 'movi d{d}, #' + mask, k=byte)
for double, t, e, index in (('true', '2d', 'd', [0, 1]), ('false', '4s', 's', [0, 1, 2, 3])):
    for name in ('fadd', 'fsub', 'fmul', 'fdiv', 'fmla', 'fmls', 'faddp', 'fmax', 'fmin', 'fmaxnm', 'fminnm', 'fcmeq', 'fcmge', 'fcmgt'):
        case(f'vectors::{name}({double}, {{d}}, {{n}}, {{m}})', f'{name} v{{d}}.{t}, v{{n}}.{t}, v{{m}}.{t}')
    for name in ('fsqrt', 'fabs', 'fneg', 'frintn', 'frintp', 'frintm', 'frintz', 'frinta', 'frint32z', 'frint64z', 'scvtf', 'ucvtf',
                 'fcvtzs', 'fcvtzu'):
        case(f'vectors::{name}({double}, {{d}}, {{n}})', f'{name} v{{d}}.{t}, v{{n}}.{t}')
    for name in ('fmul', 'fmla', 'fmls'):
        case(f'vectors::{name}_lane({double}, {{d}}, {{n}}, {{m}}, {{i}})', f'{name} v{{d}}.{t}, v{{n}}.{t}, v{{m}}.{e}[{{i}}]', i=index)
case('vectors::fcvtl(false, {d}, {n})', 'fcvtl v{d}.2d, v{n}.2s')
case('vectors::fcvtl(true, {d}, {n})', 'fcvtl2 v{d}.2d, v{n}.4s')
case('vectors::fcvtn(false, {d}, {n})', 'fcvtn v{d}.2s, v{n}.2d')
case('vectors::fcvtn(true, {d}, {n})', 'fcvtn2 v{d}.4s, v{n}.2d')

# ---- Programs.

header = """// Generated by bootstrap/darwin/tests/lowering-encodings.py.

use a64_lower::encode::memory::Fetch;
use a64_lower::encode::words::{Extend, Shift};
use a64_lower::encode::{bitmask, floats, memory, vectors, words};

/// The field of a constant that has to have one.
fn field(found: Option<u32>) -> u32 {
    match found {
        Some(it) => it,
        None => 0xFFFF_FFFF,
    }
}
"""


def base(name, values):
    return BASE[name] if name in BASE and values and BASE[name] in values and len(values) > 16 else values[len(values) // 2]


# Lists the values that each run of a case has: all of one field's, while the others keep theirs.
def runs(fields):
    start = {name: base(name, values) for name, values in fields.items()}
    if not fields:
        yield None, [None], start
    for name, values in fields.items():
        yield name, values, start


def generate(folder):
    os.makedirs(folder, exist_ok=True)
    size = 40
    with open(os.path.join(folder, 'main.rt'), 'w') as f:
        f.write(header)
        for part in range(0, len(cases), size):
            f.write('\nfn part_%d(all: &mut Vec<u32>) {\n' % (part // size))
            for expression, _, fields in cases[part:part + size]:
                for name, values, start in runs(fields):
                    call = expression
                    for other, value in start.items():
                        call = call.replace('{%s}' % other, 'it' if other == name else str(value))
                    if name is None:
                        f.write(f'    all.push({call});\n')
                        continue
                    listed = '0..32' if values == REGISTERS else '[%s]' % ', '.join(map(str, values))
                    f.write(f'    for it in {listed} {{\n        all.push({call});\n    }}\n')
            f.write('}\n')
        f.write('\nfn main() -> u8 {\n    let mut all = Vec::new();\n')
        for part in range(0, len(cases), size):
            f.write('    part_%d(&mut all);\n' % (part // size))
        f.write('    for word in all.iter() {\n        println!("{word:08x}");\n    }\n    0\n}\n')


# Numbers that don't fit in a field: the next ones on either side, the next power of two, one between two multiples, and the
# largest. Those of `fits_after_all` may change only the bits that the field's own do, and for the others the encoder panics.
def beyond(expression, name, values):
    if 'bitmask::encode' in expression and name == 'k':
        return [0]
    signed = [v - 2**32 if v >= 2**31 else v for v in values]
    low, high = min(signed), max(signed)
    step = min((b - a for a, b in zip(sorted(signed), sorted(signed)[1:])), default=1)
    found = {low - step, high + step, 1 << max(high, 0).bit_length(), 2**31 - 1} | ({high - 1} if step > 1 else set())
    return sorted(v % 2**32 for v in found - set(signed))


# Whether an instruction has such a number, though no case has it: a condition that is always true, a mask of no flags, and more
# pages. An encoder that takes another number without a panic writes a wrong field.
def fits_after_all(expression, name, value):
    if name == 'c' or name == 'k' and 'rmif' in expression:
        return value < 16
    return name == 'k' and 'adrp' in expression and (value + 2**20) % 2**32 < 2**21


# The calls with such numbers: expression, field, numbers, and the field's own values with those of the others.
def far_calls():
    for expression, _, fields in cases:
        for name, values, start in runs(fields):
            if name is not None:
                yield expression, name, beyond(expression, name, values), values, start
        # Each case has one size of the lanes, or of the bytes in memory, as a number from 0 to 3.
        # `fmov_number` has a register there.
        if sized := 'fmov_number' not in expression and re.match(r'((?:memory|vectors)::\w+\((?:(?:true|false|Fetch::\w+), )?)([0-3])(, .*)', expression):
            start = {name: 0 if name in 'ij' else base(name, values) for name, values in fields.items()}
            size = int(sized[2])
            yield sized[1] + '{size}' + sized[3], 'size', [4, 2**31 - 1], [size], {**start, 'size': size}


def filled(expression, name, value, start):
    for other, own in start.items():
        expression = expression.replace('{%s}' % other, str(value if other == name else own))
    return expression


def generate_beyond(folder):
    os.makedirs(folder, exist_ok=True)
    calls, size = list(far_calls()), 40
    with open(os.path.join(folder, 'main.rt'), 'w') as f:
        f.write(header)
        f.write("""
unsafe extern "C" {
    fn apart() -> i32;
}

/// Says what a call gave that didn't panic. It runs in a process of its own.
fn tell(call: u32, it: u64, word: u32) -> ! {
    println!("{call} {it} {word:08x}");
    std::process::exit(0)
}
""")
        for part in range(0, len(calls), size):
            f.write('\nfn part_%d() {\n' % (part // size))
            for i, (expression, name, bad, values, start) in enumerate(calls[part:part + size], part):
                f.write('    for it in [%s] {\n' % ', '.join(map(str, bad)))
                f.write(f'        if unsafe {{ apart() }} != 0 {{\n            tell({i}, it as u64, {filled(expression, name, "it", start)});\n        }}\n    }}\n')
                # The words that the field's own values give show which bits are the field's.
                own = dict.fromkeys([min(values), max(values)] + [v for v in values if v and v & (v - 1) == 0] + values[:3])
                f.write('    for it in [%s] {\n        println!("{} of {:08x}", %d, %s);\n    }\n' % (
                    ', '.join(map(str, own)), i, filled(expression, name, 'it', start)))
            f.write('}\n')
        f.write('\nfn main() -> u8 {\n')
        for part in range(0, len(calls), size):
            f.write('    part_%d();\n' % (part // size))
        f.write('    println!("finished");\n    0\n}\n')


def stops(output):
    calls = list(far_calls())
    own, given, lines = {}, [], open(output).read().split('\n')
    if lines[-2:] != ['finished', '']:
        sys.exit('the program did not finish')
    wrong = [line for line in lines if line.startswith('status')]
    for line in lines:
        if match := re.fullmatch(r'(\d+) of (\w{8})', line):
            own.setdefault(int(match[1]), []).append(int(match[2], 16))
        elif match := re.fullmatch(r'(\d+) (\d+) (\w{8})', line):
            given.append((int(match[1]), int(match[2]), int(match[3], 16)))
    for call, value, word in given:
        expression, name, _, _, start = calls[call]
        if not fits_after_all(expression, name, value):
            wrong.append('%s gives %08x, and no panic' % (filled(expression, name, value, start), word))
            continue
        first, bits = own[call][0], 0
        for other in own[call]:
            bits |= first ^ other
        if (word ^ first) & ~bits:
            wrong.append('%s gives %08x, which differs from %08x outside of the field' % (filled(expression, name, value, start), word, first))
    print('\n'.join(wrong[:50]))
    count = sum(len(bad) for _, _, bad, _, _ in calls)
    print('%d calls with a number that no case has: %d panic, %d have one that fits after all, %d are wrong' % (
        count, count - len(given), len(given) - len(wrong), len(wrong)))
    return 1 if wrong else 0


def check(folder, output):
    # Every public function and constant of the module has a case. fields.rt has the tests of the fields.
    source = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../overlay/compiler/backend/a64_lower/src/encode')
    missing = []
    for file in sorted(set(os.listdir(source)) - {'fields.rt'}):
        for name in re.findall(r'^pub (?:const )?fn (\w+)|^pub const (\w+): u32', open(os.path.join(source, file)).read(), re.M):
            name = '%s::%s' % (file[:-3], name[0] or name[1])
            if name not in covered and name != 'memory::PLDL1KEEP':
                missing.append(name)

    wanted = []
    for expression, code, fields in cases:
        for name, values, start in runs(fields):
            for value in values:
                wanted.append((expression, text(code, {**start, **({name: value} if name else {})})))
    with open(os.path.join(folder, 'cases.s'), 'w') as f:
        f.write('.text\n' + ''.join(code + '\n' for _, code in wanted))
    subprocess.run(['clang', '-c', '-target', 'arm64-apple-macos', '-march=armv8.5-a+lse+sha3+dotprod+rcpc', 'cases.s', '-o', 'cases.o'],
                   cwd=folder, check=True)
    dump = subprocess.run(['otool', '-t', 'cases.o'], cwd=folder, capture_output=True, text=True, check=True).stdout
    words = [w for line in dump.splitlines()[2:] for w in line.split()[1:]]
    got = open(output).read().split()
    if not len(words) == len(got) == len(wanted):
        sys.exit('%d words from clang, %d from the program and %d instructions' % (len(words), len(got), len(wanted)))
    wrong = [(it, g, w) for it, g, w in zip(wanted, got, words) if g != w]
    for (expression, code), g, w in wrong[:50]:
        print('wrong: %s\n  %s\n  got %s, want %s' % (expression, code, g, w))
    for name in missing:
        print('without a case: ' + name)
    print('%d instructions of %d functions: %d are wrong' % (len(wanted), len(covered), len(wrong)))
    return 1 if wrong or missing else 0


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'generate':
        generate(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == 'check':
        sys.exit(check(sys.argv[2], sys.argv[3]))
    elif len(sys.argv) == 3 and sys.argv[1] == 'beyond':
        generate_beyond(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == 'stops':
        sys.exit(stops(sys.argv[3]))
    else:
        sys.exit('usage: lowering-encodings.py generate FOLDER | check FOLDER OUTPUT | beyond FOLDER | stops FOLDER OUTPUT')
