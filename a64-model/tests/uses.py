#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares A64.Meaning.Uses with a processor: runs instructions twice, the second time with one register changed.
Usage: uses.py FOLDER PROCESSOR [N [SEED]], with processor.c compiled, and N words of each form, which is 1 by default.

What differs after the two runs must come from the changed register by the lists. That is also proved for the model. And
each register that is listed for something must make a difference there in some case, which isn't proved: a register that
is listed for nothing would give the memory order a dependency that the processor doesn't have. For this second part,
the script takes words whose registers differ from one another."""

import collections
import concurrent.futures
import os
import random
import subprocess
import sys

import forms
import hardware
import terms
import words

USES = """from A64.Encoding.Instruction use decode
from A64.Machine.State use Flags
from A64.Meaning.Integer use flags_of
from A64.Meaning.Uses use Register, Stored, Uses, Written, counted, uses
from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Option use Option, none, some

abbrev Plain : Type 0
Plain =
    List Register × List (List Register × List Register)
    × List (Register × List Register × List Register × List ℕ) × List Register

unfoldable stored_of : List Stored → List (List Register × List Register)
stored_of [] = []
stored_of (d ∷ ds) = (d.from, d.picked_by) ∷ stored_of ds

unfoldable results_of : Flags → List Written → List (Register × List Register × List Register × List ℕ)
results_of f [] = []
results_of f (w ∷ ws) = (w.to, counted f w.from, w.picked_by, w.loaded) ∷ results_of f ws

unfoldable plain : Flags → Uses → Plain
plain f u = (u.address, stored_of u.stored, results_of f u.results, u.target)

-- For words and flags.
unfoldable all : List (ℕ × ℕ) → List (Option Plain)
all [] = []
all ((word, bits) ∷ rest) =
    elim (decode word) [ none ↦ none | some i ↦ some (plain (flags_of bits) (uses i)) ] ∷ all rest

unfoldable every : List (Option Plain)
every = all %s
"""

# How often a register that is listed is changed, and one that isn't.
LISTED, UNLISTED = 12, 1
REGISTERS = [("general", i) for i in range(31) if i != 18] + [("vector", i) for i in range(32)] + [
    ("sp",), ("flag_n",), ("flag_z",), ("flag_c",), ("flag_v",), ("fpsr",)]
# The bit of each flag in `Machine.nzcv`.
FLAGS = {"flag_n": 8, "flag_z": 4, "flag_c": 2, "flag_v": 1}


def uses_of(folder, some, part=150):
    """For each word with its flags: address, stored, results and target."""
    def one(at):
        text = USES % hardware.antt_list([f"({word}, {flags})" for word, flags in some[at:at + part]])
        found = terms.normal_form(os.path.join(folder, f"uses{at // part}"), "Uses", text, "every")
        return [None if u == ("none",) else flat(u[1], 4) for u in found]

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        return [u for found in pool.map(one, range(0, len(some), part)) for u in found]


def flat(term, count):
    """The parts of a product of `count` types."""
    parts = []
    while count > 1:
        parts.append(term[1])
        term, count = term[2], count - 1
    return *parts, term


def plain(uses):
    """The four parts of what `uses_of` gives for a word, without the term's marks for pairs."""
    address, stored, results, target = uses
    return address, [flat(d, 2) for d in stored], [flat(w, 4) for w in results], target


def read(m, register):
    name, *number = register
    if name == "general":
        return m.x[number[0]]
    if name in FLAGS:
        return m.nzcv & FLAGS[name] != 0
    return m.v[number[0]] if number else {"sp": m.sp, "fpsr": m.fpsr}[name]


def write(m, register, value):
    name, *number = register
    if name == "general":
        m.x[number[0]] = value & hardware.M64
    elif name == "vector":
        m.v[number[0]] = value & (1 << 128) - 1
    elif name == "sp":
        m.sp = value & hardware.M64
    elif name in FLAGS:
        m.nzcv = m.nzcv | FLAGS[name] if value else m.nzcv & ~FLAGS[name]
    else:
        m.fpsr = value


def copy(m):
    return hardware.Machine(m.x, m.sp, m.pc, m.nzcv, m.v, m.window, m.word, fpcr=m.fpcr, fpsr=m.fpsr)


def changed(r, m, register, uses, term, is_vector):
    """The case `m` with another value in the register. An address stays near, and a place to go to stays in the code."""
    address, _, _, target = uses
    old, result = read(m, register), copy(m)
    for _ in range(100):
        name = register[0]
        # With the instruction's number, or with its number shifted, the result may be 0.
        numbers = [s * n << k & hardware.M64 for n in term if isinstance(n, int) for s in (1, -1) for k in (0, 12)]
        if register in address:
            new = old + r.choice((1, -1)) * r.choice((1, 2, 4, 8, 16, 16, 32))
        elif register in target and term[0] == "jump":
            new = old + 4 * r.randrange(-64, 64)
        elif name == "general":
            new = r.choice((old ^ 1 << r.randrange(64), old ^ 1 << r.randrange(32), hardware.any_word(r), 0, old + 1,
                            *numbers))
        elif name == "vector":
            other = copy(m)
            if is_vector:
                hardware.prepare_vectors(r, other, term)
            new = r.choice((old ^ 1 << r.randrange(128), old ^ 1 << r.randrange(64), other.v[register[1]],
                            other.v[register[1]], hardware.any_word(r) | hardware.any_word(r) << 64))
        elif name == "sp":
            new = r.choice((hardware.any_word(r), 0, *numbers))
        elif name in FLAGS:
            new = not old
        else:
            new = old ^ r.choice((1, 2, 4, 8, 16, 1 << 7, 1 << 27))
        write(result, register, new)
        if read(result, register) != old:
            return result
    raise AssertionError(register)


def lists(uses):
    """What each part of the outcome may come from: pairs of a part and a list of registers."""
    address, stored, results, target = uses
    memory = [r for d in stored for part in d for r in part]
    out = [("memory", address, "address"), ("memory", memory, "stored"), ("pc", target, "target")]
    for to, source, picked, loads in results:
        out += [(to, source, "from"), (to, picked, "picked_by"), (to, address if loads else [], "address")]
    return out


def outcome(result):
    """Each part of the outcome."""
    parts = {register: read(result, register) for register in REGISTERS}
    return parts | {"memory": result.window, "pc": result.pc}


class Tally:
    def __init__(self):
        self.counts, self.wrong = collections.Counter(), 0
        # For each form, the entries of its lists, and those that made a difference.
        self.listed, self.seen = collections.defaultdict(set), collections.defaultdict(set)

    def unseen(self):
        return [form for form in sorted(self.listed) if self.listed[form] - self.seen[form]]


def fill(r, bits):
    """One special number in all lanes."""
    word = r.choice(hardware.special_values(bits, r.randrange(2) == 0 and bits >= 32, 1))
    return sum(word << i for i in range(0, 128, bits))


def special(r, m, term, named):
    """Sets some registers to numbers with which a register matters that otherwise rarely does."""
    general = [x[1] for x in named if x[0] in ("reg", "reg_sp")]
    kind = r.randrange(4)
    if kind == 0 and general:
        m.x[r.choice(general)] = 0
    elif kind == 1 and term[0] == "add_carry" and len(general) > 1:
        # The sum or difference is the greatest or the least number, and so the carry decides about V.
        m.x[general[-1]] = m.x[general[-2]] ^ r.choice((0x7FFFFFFFFFFFFFFF, 0x8000000000000000, 0x7FFFFFFF, 0x80000000))
    elif kind == 2 and term[0] == "compare_if" and term[2][0] == "vec":
        m.v[term[2][1]] = {"single": 0x7F800001, "double": 0x7FF0000000000001}[term[1][0]]


def make(folder, r, some_forms, each):
    """Cases, and for each its form, term and lists, the changed register, and whether its registers are distinct."""
    drawn = [(name, hardware.any_code(r, value, bits), r.getrandbits(4)) for name, bits, value in some_forms
             for _ in range(8 + 4 * each)]
    decoded = words.decode(folder, [(w, 0) for _, w, _ in drawn])
    have, cases, what = collections.Counter(), [], []
    for (form, word, flags), result, uses in zip(drawn, decoded, uses_of(folder, [d[1:] for d in drawn])):
        if result is None or have[form] == each:
            continue
        term = result[3]
        named = [x for x in term[1:] if isinstance(x, tuple) and x[0] in ("reg", "reg_sp", "vec", "zr", "sp")]
        distinct = len(set(x[1:] for x in named)) == len(named) and ("zr",) not in named
        # Half of the words may name a register twice, or none.
        if not distinct and have[form] >= each // 2:
            continue
        m = hardware.any_machine(r)
        m.word, m.window = word, hardware.any_window(r)
        m.pc = r.choice((hardware.CODE, hardware.DATA + hardware.DATA_SIZE)) + 4 * r.randrange(1, hardware.HALF // 4 - 1)
        m.nzcv, m.fpsr = flags, r.getrandbits(32) & 0x0800009F if r.randrange(4) == 0 else 0
        is_vector = result[0][0] in ("vector", "float")
        if is_vector:
            hardware.prepare_vectors(r, m, term)
            if r.randrange(3) == 0:
                bits = r.choice((8, 16, 32, 64))
                for x in named:
                    if x[0] == "vec":
                        m.v[x[1]] = fill(r, bits)
        special(r, m, term, named)
        if not hardware.prepare(r, m, term):
            continue
        have[form] += 1
        uses = plain(uses)
        reads = {x for _, registers, _ in lists(uses) for x in registers}
        cases.append(m)
        what.append((form, term, uses, None, distinct))
        for register in REGISTERS:
            # A flag has only one other value.
            for _ in range(LISTED if register in reads and register[0] not in FLAGS else UNLISTED):
                cases.append(changed(r, m, register, uses, term, is_vector))
                what.append((form, term, uses, register, distinct))
    return cases, what


def judge(tally, cases, results, what):
    for m, result, (form, term, uses, register, distinct) in zip(cases, results, what):
        ended = hardware.kind(m, result)[0] == 0
        written = [to for to, *_ in uses[2]]
        if register is None:
            before, after, base_ended = outcome(m), outcome(result), ended
            tally.counts["words"] += 1
            for part in REGISTERS if ended else []:
                if part not in written and before[part] != after[part]:
                    tally.wrong += 1
                    print(f"  {m.word:08x} {term}: writes {part}, which isn't listed")
            continue
        if not base_ended:
            tally.counts["exceptions"] += 1
            continue
        tally.counts["changes"] += 1
        may = lists(uses)
        if ended:
            now = outcome(result)
            differing = {part for part in now if now[part] != after[part]}
            if register not in written and now[register] == read(m, register):
                differing.discard(register)
        else:
            differing = {"exit"}
        for part in differing:
            if not any(register in source and (role == "address" if part == "exit" else part == to)
                       for to, source, role in may):
                tally.wrong += 1
                if tally.wrong < 40:
                    print(f"  {m.word:08x} {term}: {register} changes {part}, for which it isn't listed")
        if distinct:
            for to, source, role in may:
                if register in source:
                    # Another word of the form has other registers, but the same places in the lists.
                    entry = (written.index(to) if to in written else to, to[0] if isinstance(to, tuple) else to, role,
                             source.index(register), register[0])
                    tally.listed[form].add(entry)
                    if differing if role == "address" else to in differing:
                        tally.seen[form].add(entry)


def main():
    folder, processor, *rest = sys.argv[1:]
    each, seed = map(int, rest + ["1", "1"][len(rest):])
    r, tally = random.Random(seed), Tally()
    each_form = [(name, bits, value) for name, allowed, bits, value in forms.read(folder) if allowed]
    # Then again, with more words, for the forms where something has made no difference yet.
    for count in (each, 8 * each, 16 * each, 32 * each, 64 * each):
        # About 90 runs for each word, and as many as fit in memory at once.
        part = max(1, 240 // count)
        for at in range(0, len(each_form), part):
            cases, what = make(folder, r, each_form[at:at + part], count)
            paths = [os.path.join(folder, name) for name in ("uses.cases", "uses.results")]
            with open(paths[0], "wb") as f:
                f.writelines(m.pack() for m in cases)
            subprocess.run([processor, *paths], check=True, stdout=subprocess.DEVNULL)
            judge(tally, cases, hardware.read(paths[1]), what)
            for path in paths:
                os.remove(path)
        unseen = tally.unseen()
        each_form = [f for f in each_form if f[0] in unseen]
    counts, listed = tally.counts, tally.listed
    never = [(form, entry) for form in tally.unseen() for entry in sorted(listed[form] - tally.seen[form], key=str)]
    print(f"{counts['words']} words, {counts['changes']} changed registers ({counts['exceptions']} more where the first "
          f"run ended in an exception): {tally.wrong} differences that the lists don't allow")
    print(f"{sum(map(len, listed.values()))} entries in the lists of {len(listed)} forms, of which {len(never)} made no "
          "difference")
    for form, (_, to, role, number, name) in never:
        print(f"  {form}: {to} {role} {number} ({name})")
    return 1 if tally.wrong else 0


if __name__ == "__main__":
    sys.exit(main())
