#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""Tests of the order of memory for threads that run instructions of A64, on random programs.

    python3 -I instructions.py --antt ANTT --work DIR [--programs N] [--seed N] [--jobs N]
                               [--litmus FOLDER]
    python3 -I instructions.py --herd HERD7 --litmus FOLDER [--jobs N]

DIR is a new folder for what this writes. A program is made of real instructions: loads and stores of
all sizes, pairs, 16 bytes and lanes, LDAR, LDAPR, STLR, CASAL, SWPAL and LDADDAL, with everything
between them that may order them or not. This script writes each one twice: as assembly, and by its own
reading of Arm's rules as instructions of the small language of `bytes.cpp`. Then

1. clang makes the words, AnTT decodes them and evaluates `ends` of `A64Order/Examples/Listing.antt`
   for each thread and some memories. The ends must be those that `bytes.cpp` finds for the other form.
2. The same with changes to `Arm.antt` and `Code.antt`, each of which must give other ends somewhere. If
   the programs don't show one of them, there are new programs.
3. With --litmus, the programs that herd7 can read are written there, with the ends that `bytes.cpp`
   finds by Arm's axioms. The second command compares them with what herd7 finds, also on another machine.

This is a test, not a proof.
"""

import argparse
import collections
import concurrent.futures
import json
import os
import random
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from herd import by_herd  # noqa: E402
from run import read_normal_form, run  # noqa: E402

MODEL = os.path.join(HERE, "..", "instructions")
MOUNTS = {"std": "../../../antt/lib", "native": "../../../antt/lib/native", "A64": "../../a64/antt",
          "ByteOrder": "../bytes"}
MEMORY, REGISTERS = 16, 48
BASE = 4096  # of memory in the model. In `bytes.cpp` it starts at 0.
BATCH = 100

LOAD, STORE, UPDATE, FENCE, COMPUTE, CBNZ, CHOOSE = range(7)
PLAIN, ACQUIRES, ACQUIRES_PC, RELEASES = 0, 1, 2, 1
CAS, SWP, ADD = range(3)
FIRST, SUM, DIFFER, ZERO, AFTER_SECOND, LOWEST_BIT, ALONE = 0, 2, 3, 4, 6, 7, 8
CONSTANTS = {1: 0x0101010101010101, 2: 0x0202020202020202, 3: 0x0201020102010201}
SIZE_LETTER = {1: "b", 2: "h", 4: "", 8: ""}
FLOAT_LETTER = {1: "b", 2: "h", 4: "s", 8: "d", 16: "q"}


class Full(Exception):
    """No register is left."""


class Kept(dict):
    """A table that also keeps which entry was set last, among several tables."""

    def __init__(self, letter, latest):
        super().__init__()
        self.letter, self.latest = letter, latest

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.latest.append((self.letter, key))


class Thread:
    """`lines` is the assembly, and `code` the same for `bytes.cpp`. A general register that holds a number
    from memory is in `values`, with its register there. A vector register has two there, for its halves,
    which always depend on the same."""

    def __init__(self, r, number):
        self.r, self.number = r, number
        self.lines, self.code = [], []
        self.start = [0] * REGISTERS
        self.next = 1  # Register 0 stays 0.
        self.constants = {n: self.fresh(value) for n, value in CONSTANTS.items()}
        self.one = self.fresh(1)
        self.free = list(range(4, 18)) + list(range(21, 29))
        self.free_vectors = list(range(0, 8))
        self.latest = []
        self.values, self.vectors = Kept("x", self.latest), Kept("v", self.latest)
        self.is_eager = False  # Then it uses what was set last, for most of what it needs.
        self.is_apart = False  # Then it uses nothing that was loaded.
        self.address_waits = False  # Then an address uses what was set last.
        self.wants_half = False  # Then `stp` stores one number that rests on a load, and one that doesn't.
        self.wants_flags = False  # Then it loads bytes, and sets some flags by SETF8 or RMIF.
        self.small_values = set()  # registers with a number below 256
        self.bases = {20: (self.fresh(0), 0)}  # x20 is the start of memory. The second number is the offset.
        self.labels = 0
        # herd7 can't read some instructions. It stores more bytes than STR and STP of B, H and S
        # registers do, and LD1R leaves the upper half of its register at 0 there.
        self.for_herd = True
        self.is_misaligned = False

    # ## The small language

    def fresh(self, value=0):
        if self.next == REGISTERS:
            raise Full
        self.start[self.next] = value
        self.next += 1
        return self.next - 1

    def add(self, kind, how=0, into=0, size=0, base=0, offset=0, first=0, second=0, f=0, target=0,
            joined=0):
        self.code.append([kind, how, into, size, base, offset, first, second, f, target, joined])

    def computed(self, f, first, second=0):
        into = self.fresh()
        self.add(COMPUTE, into=into, first=first, second=second, f=f)
        return into

    def chosen(self, by, first, second):
        """`first` if `by` isn't zero."""
        into = self.fresh()
        self.add(CHOOSE, into=into, first=by, second=first, base=second)
        return into

    # ## Registers

    def general(self):
        if not self.free:
            raise Full
        return self.free.pop(0)

    def vector(self):
        if not self.free_vectors:
            raise Full
        return self.free_vectors.pop(0)

    def line(self, text):
        self.lines.append(text)

    def number_register(self):
        """A register with a number to store, and its register in the small language."""
        if self.is_eager and self.latest and self.r.random() < 0.7:
            return self.loaded()
        if self.values and not self.is_apart and self.r.random() < 0.55:
            n = self.r.choice(list(self.values))
            return n, self.values[n]
        n = self.r.choice(list(self.constants))
        return n, self.constants[n]

    def number_vector(self):
        if self.is_eager and self.latest and self.latest[-1][0] == "v" and self.r.random() < 0.8:
            return self.latest[-1][1], self.vectors[self.latest[-1][1]]
        if self.vectors and not self.is_apart and self.r.random() < 0.6:
            n = self.r.choice(list(self.vectors))
            return n, self.vectors[n]
        n, small = self.number_register()
        return self.moved_to_vector(n, small)

    def moved_to_vector(self, n, small):
        v = self.vector()
        self.line(f"mov v{v}.d[0], x{n}")  # INS: the other half stays, but depends on x{n} too.
        self.vectors[v] = self.computed(FIRST, small), self.computed(ZERO, small)
        return v, self.vectors[v]

    def loaded(self):
        """A register that rests on a load, with its register there. It may come out of a vector register."""
        letter, last = self.latest[-1]
        if self.is_eager and letter == "x":
            return last, self.values[last]
        if self.is_eager or self.vectors and (not self.values or self.r.random() < 0.3):
            v = last if self.is_eager else self.r.choice(list(self.vectors))
            half = self.r.randrange(2)
            n = self.general()
            self.line(f"mov x{n}, v{v}.d[{half}]" if self.r.random() < 0.8 or half else f"fmov x{n}, d{v}")
            self.values[n] = self.computed(FIRST, self.vectors[v][half])
            return n, self.values[n]
        n = self.r.choice(list(self.values))
        return n, self.values[n]

    def zero(self):
        """A zero that depends on a load."""
        n, small = self.loaded()
        z = self.general()
        self.line(self.r.choice([f"eor x{z}, x{n}, x{n}", f"eor w{z}, w{n}, w{n}", f"and x{z}, x{n}, xzr"]))
        return z, self.computed(ZERO, small)

    # ## Between accesses

    def compare(self):
        """CMP, and whether its operands differ."""
        n, small = self.loaded()
        if self.r.random() < 0.6:
            self.line(f"cmp w{n}, #0")
            other = 0
        else:
            m, other = self.number_register()
            self.line(f"cmp w{n}, w{m}")
        # As CMP looks at 32 bits:
        return self.computed(DIFFER, self.computed(SUM, small), self.computed(SUM, other))

    def choice(self):
        differ = self.compare()
        by, condition = differ, "ne"
        if self.wants_flags or self.r.random() < 0.25:
            # Z and N come from another register now. C stays: it is set, since nothing was borrowed from 0.
            small = [n for n in self.values if n in self.small_values]
            if small:
                self.for_herd = False
                n, compared = self.loaded()
                m = self.r.choice(small)
                self.line(f"cmp w{n}, #0")
                if self.r.random() < 0.5:
                    self.line(f"setf8 w{m}")
                    low = self.values[m]
                    # For CS, C is as before, but the model has no dependency through it.
                    by, condition = ((self.computed(DIFFER, low), "ne") if self.r.random() < 0.5
                                     else (self.one, "cs"))
                else:
                    self.line(f"rmif x{m}, #0, #1")
                    by, condition = ((self.computed(LOWEST_BIT, self.values[m]), "vs")
                                     if self.r.random() < 0.5
                                     else (self.computed(ALONE, self.computed(
                                         DIFFER, self.computed(SUM, compared))), "ne"))
        opposite = {"ne": "eq", "cs": "cc", "vs": "vc"}[condition]
        turned = self.r.random() < 0.4
        name = opposite if turned else condition
        kind = self.r.randrange(5)
        if kind == 4 and len(self.free_vectors) >= 3:
            a, (first, _) = self.number_vector()
            b, (second, _) = self.number_vector()
            v = self.vector()
            self.line(f"fcsel d{v}, d{a}, d{b}, {name}")
            low = self.chosen(by, *((second, first) if turned else (first, second)))
            self.vectors[v] = low, self.computed(ZERO, low)
            self.for_herd = False
            return
        n = self.general()
        if kind == 3:
            self.line(f"cset w{n}, {name}")
            self.values[n] = self.chosen(by, *((0, self.one) if turned else (self.one, 0)))
            return
        a, first = self.number_register()
        b, second = self.number_register()
        if kind == 2:
            self.line(f"csinc w{n}, w{a}, w{b}, {name}")
            first, second = self.computed(SUM, first), self.computed(SUM, second, self.one)
        else:
            self.line(f"csel x{n}, x{a}, x{b}, {name}")
        self.values[n] = self.chosen(by, *((second, first) if turned else (first, second)))

    def branch(self):
        """A branch over what comes next. Returns what is to be called behind that."""
        self.labels += 1
        label = f"L{self.number}{self.labels}"
        kind = self.r.randrange(5)
        if kind < 2:
            n, small = self.loaded()
            self.line(f"{['cbnz', 'cbz'][kind]} {self.r.choice('wx') if n in self.small_values else 'x'}{n}, {label}")
            if_set, test = kind == 0, small
        elif kind < 4:
            n, small = self.loaded()
            self.line(f"{['tbnz', 'tbz'][kind - 2]} w{n}, #0, {label}")
            if_set, test = kind == 2, self.computed(LOWEST_BIT, small)
        else:
            test = self.compare()
            if_set = self.r.random() < 0.5
            self.line(f"b.{'ne' if if_set else 'eq'} {label}")
        if not if_set:
            self.add(CBNZ, first=test, target=len(self.code) + 2)
            test = self.one
        jump = len(self.code)
        self.add(CBNZ, first=test)
        before = [dict(it) for it in (self.values, self.vectors, self.bases)]

        def behind():
            self.line(f"{label}:")
            self.code[jump][9] = len(self.code)
            # If what stands between was skipped, new registers are 0, there and in the small language. But
            # a register that has changed isn't what either side says, and a base has to be one.
            for now, then in zip((self.values, self.vectors), before):
                for n in then:
                    if now.get(n) != then[n]:
                        now.pop(n, None)
            self.bases = {n: it for n, it in before[2].items() if self.bases.get(n) == it}

        return behind

    def fence(self, kind=None):
        kinds = ["ish", "ishld", "ishst"]
        how = kinds.index(kind) if kind else self.r.randrange(3)
        self.line(f"dmb {kinds[how]}")
        self.add(FENCE, how)

    def arithmetic(self):
        a, first = self.loaded()
        b, second = self.number_register()
        n = self.general()
        self.line(f"add w{n}, w{a}, w{b}")
        self.values[n] = self.computed(SUM, first, second)

    def return_jump(self):
        """A jump to the next instruction, through a register that rests on a load. It orders nothing."""
        self.for_herd = False
        z, _ = self.zero()
        n = self.general()
        self.labels += 1
        label = f"L{self.number}{self.labels}"
        self.line(f"adr x{n}, {label}")
        self.line(f"add x{n}, x{n}, x{z}")
        self.line(self.r.choice([f"br x{n}", f"ret x{n}", f"blr x{n}"]))
        self.line(f"{label}:")

    def call(self):
        """BL to the next instruction."""
        self.for_herd = False
        self.labels += 1
        label = f"L{self.number}{self.labels}"
        self.line(f"bl {label}")
        self.line(f"{label}:")

    # ## Addresses

    def base(self):
        """A base register, its register in the small language, and its offset from the start of memory."""
        n = self.r.choice(list(self.bases))
        if self.latest and not self.is_apart and self.r.random() < (
                1 if self.address_waits else 0.45 if self.is_eager else 0.3):
            z, zero = self.zero()
            small, offset = self.bases[n]
            if offset % 16 == 0 and self.r.random() < 0.3:
                # Arm's list of registers that carry dependencies doesn't name SP.
                self.for_herd = False
                self.line(f"add sp, x{n}, x{z}")
                return "sp", self.computed(ALONE, small), offset
            m = self.general()
            self.line(f"add x{m}, x{n}, x{z}")
            self.bases[m] = self.computed(AFTER_SECOND, small, zero), offset
            return m, *self.bases[m]
        return n, *self.bases[n]

    def place(self, at, size, is_atomic, is_pair=False):
        """The text of an address with its register and offset in the small language. What the instruction
        writes back to the base is done by the function that is returned."""
        n, small, offset = self.base()
        name = "sp" if n == "sp" else f"x{n}"
        distance = at - offset
        if is_atomic:
            if distance:
                m = self.general()
                self.line(f"add x{m}, {name}, #{distance}" if distance > 0 else f"sub x{m}, {name}, #{-distance}")
                small = self.computed(FIRST, small)
                self.bases[m] = small, at
                name = f"x{m}"
                offset = at
            return f"[{name}]", small, at, lambda: None
        fits = distance % size == 0 if is_pair else True
        ways = ["offset"] if fits else []
        if n not in ("sp", 20) and fits:
            ways.append("before")
        if n not in ("sp", 20) and not distance:
            ways.append("after")
        if n != "sp" and not distance and not is_pair and self.latest and not self.is_apart:
            ways.append("index")
        if not ways:
            m = self.general()
            self.line(f"add x{m}, {name}, #{distance}" if distance > 0 else f"sub x{m}, {name}, #{-distance}")
            self.bases[m] = small, at
            return f"[x{m}]", small, at, lambda: None
        way = self.r.choice(ways + ["offset"] * 2 if "offset" in ways else ways)
        if way == "index":
            z, zero = self.zero()
            both = self.computed(AFTER_SECOND, small, zero)
            log = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}[size]
            text = self.r.choice([f"[{name}, x{z}]", f"[{name}, w{z}, uxtw]"]
                                 + ([f"[{name}, x{z}, lsl #{log}]"] if log else []))
            return text, both, at, lambda: None
        if way == "offset":
            return (f"[{name}, #{distance}]" if distance else f"[{name}]"), small, at, lambda: None

        def written_back(to):
            def do():
                self.bases[n] = self.computed(FIRST, small), to
            return do

        if way == "before":
            return f"[{name}, #{distance}]!", small, at, written_back(at)
        step = self.r.choice([16, -16])
        return f"[{name}], #{step}", small, at, written_back(at + step)

    # ## Accesses

    def access(self, misaligned=0, kind=None):
        """One instruction with one access or several."""
        kind = kind or self.r.choices(["load", "store", "vector load", "vector store", "load pair", "store pair",
                               "vector pair", "ordered load", "release", "update", "lane"],
                              [5, 5, 2, 2, 2, 2, 1, 3, 2, 4, 1])[0]
        getattr(self, kind.replace(" ", "_"))(misaligned)

    def where(self, size, misaligned):
        if size > 1 and self.r.random() < misaligned:
            self.is_misaligned = True
            return self.r.randrange(MEMORY - size + 1)
        return size * self.r.randrange(MEMORY // size)

    def into(self, small, is_byte=False):
        n = self.general()
        self.values[n] = small
        if is_byte:
            self.small_values.add(n)
        return n

    def load(self, misaligned):
        size = 1 if self.wants_flags else self.r.choice([1, 2, 4, 4, 8])
        at = self.where(size, misaligned)
        text, base, offset, behind = self.place(at, size, False)
        into = self.fresh()
        self.add(LOAD, PLAIN, into, size, base, offset)
        # No number here has its highest bit set, so signs make no difference.
        name, letter = self.r.choice(
            {1: [("ldrb", "w"), ("ldrsb", "w"), ("ldrsb", "x")], 2: [("ldrh", "w"), ("ldrsh", "x")],
             4: [("ldr", "w"), ("ldr", "w"), ("ldrsw", "x")], 8: [("ldr", "x")]}[size])
        behind()
        self.line(f"{name} {letter}{self.into(into, size == 1)}, {text}")

    def store(self, misaligned):
        size = self.r.choice([1, 2, 4, 4, 8])
        at = self.where(size, misaligned)
        n, small = self.number_register()
        text, base, offset, behind = self.place(at, size, False)
        self.add(STORE, PLAIN, 0, size, base, offset, small)
        behind()
        self.line(f"str{SIZE_LETTER[size]} {'x' if size == 8 else 'w'}{n}, {text}")

    def both(self, low, high):
        """The halves of a vector register that two loads fill."""
        return self.computed(AFTER_SECOND, low, high), self.computed(AFTER_SECOND, high, low)

    def load_vector(self, size, base, offset, joined=0):
        """The loads for one register, and then its halves."""
        if size < 16:
            low = self.fresh()
            self.add(LOAD, PLAIN, low, size, base, offset, joined=joined)
            return lambda: (low, self.computed(ZERO, low))
        low, high = self.fresh(), self.fresh()
        self.add(LOAD, PLAIN, low, 8, base, offset, joined=joined)
        self.add(LOAD, PLAIN, high, 8, base, offset + 8, joined=1)
        return lambda: self.both(low, high)

    def store_vector(self, size, base, offset, halves, joined=0):
        self.add(STORE, PLAIN, 0, min(size, 8), base, offset, halves[0], joined=joined)
        if size == 16:
            self.add(STORE, PLAIN, 0, 8, base, offset + 8, halves[1], joined=1)

    def vector_load(self, misaligned):
        size = self.r.choice([1, 2, 4, 8, 16, 16, 16])
        at = self.where(size, misaligned)
        text, base, offset, behind = self.place(at, size, False)
        halves = self.load_vector(size, base, offset)
        v = self.vector()
        self.vectors[v] = halves()
        behind()
        self.line(f"ldr {FLOAT_LETTER[size]}{v}, {text}")

    def vector_store(self, misaligned):
        size = self.r.choice([1, 2, 4, 8, 16, 16, 16])
        at = self.where(size, misaligned)
        v, halves = self.number_vector()
        text, base, offset, behind = self.place(at, size, False)
        self.store_vector(size, base, offset, halves)
        behind()
        self.line(f"str {FLOAT_LETTER[size]}{v}, {text}")
        self.for_herd &= size >= 8

    def load_pair(self, misaligned):
        size = self.r.choice([4, 4, 8])
        at = self.where(2 * size, misaligned if size == 4 else 0)
        text, base, offset, behind = self.place(at, size, False, True)
        one, two = self.fresh(), self.fresh()
        self.add(LOAD, PLAIN, one, size, base, offset)
        self.add(LOAD, PLAIN, two, size, base, offset + size, joined=1)
        behind()
        name, letter = self.r.choice([("ldp", "w"), ("ldpsw", "x")]) if size == 4 else ("ldp", "x")
        self.line(f"{name} {letter}{self.into(one)}, {letter}{self.into(two)}, {text}")

    def store_pair(self, misaligned):
        size = self.r.choice([4, 4, 8])
        at = self.where(2 * size, misaligned if size == 4 else 0)
        (n, one), (m, two) = self.number_register(), self.number_register()
        if self.wants_half:
            k = self.r.choice(list(self.constants))
            both = [self.loaded(), (k, self.constants[k])]
            self.r.shuffle(both)
            (n, one), (m, two) = both
        text, base, offset, behind = self.place(at, size, False, True)
        self.add(STORE, PLAIN, 0, size, base, offset, one)
        self.add(STORE, PLAIN, 0, size, base, offset + size, two, joined=1)
        behind()
        letter = "x" if size == 8 else "w"
        self.line(f"stp {letter}{n}, {letter}{m}, {text}")

    def vector_pair(self, misaligned):
        size = self.r.choice([4, 8])
        at = 2 * size * self.r.randrange(MEMORY // (2 * size))
        letter = FLOAT_LETTER[size]
        if self.r.random() < 0.5:
            text, base, offset, behind = self.place(at, size, False, True)
            one = self.load_vector(size, base, offset)
            two = self.load_vector(size, base, offset + size, 1)
            v, w = self.vector(), self.vector()
            self.vectors[v], self.vectors[w] = one(), two()
            behind()
            self.line(f"ldp {letter}{v}, {letter}{w}, {text}")
        else:
            (v, one), (w, two) = self.number_vector(), self.number_vector()
            text, base, offset, behind = self.place(at, size, False, True)
            self.store_vector(size, base, offset, one)
            self.store_vector(size, base, offset + size, two, 1)
            behind()
            self.line(f"stp {letter}{v}, {letter}{w}, {text}")
            self.for_herd &= size >= 8

    def lane(self, misaligned):
        """LD1, ST1 and LD1R with lanes of 8 bytes."""
        at = 8 * self.r.randrange(MEMORY // 8)
        way = self.r.randrange(3)
        index = self.r.randrange(2)
        if way == 0:
            v, halves = self.number_vector()
            text, base, offset, _ = self.place(at, 8, True)
            self.add(STORE, PLAIN, 0, 8, base, offset, halves[index])
            self.line(f"st1 {{v{v}.d}}[{index}], {text}")
            return
        if way == 1:
            text, base, offset, _ = self.place(at, 8, True)
            v, low = self.vector(), self.fresh()
            self.add(LOAD, PLAIN, low, 8, base, offset)
            self.vectors[v] = low, low
            self.line(f"ld1r {{v{v}.2d}}, {text}")
            self.for_herd = False
            return
        v, halves = self.number_vector()
        text, base, offset, _ = self.place(at, 8, True)
        new = self.fresh()
        self.add(LOAD, PLAIN, new, 8, base, offset)
        halves = [new if k == index else halves[k] for k in range(2)]
        self.vectors[v] = self.both(*halves)
        self.line(f"ld1 {{v{v}.d}}[{index}], {text}")

    def ordered_load(self, _):
        size = self.r.choice([1, 2, 4, 4, 8])
        text, base, offset, _ = self.place(self.where(size, 0), size, True)
        how = self.r.choice([ACQUIRES, ACQUIRES_PC])
        into = self.fresh()
        self.add(LOAD, how, into, size, base, offset)
        letter = "x" if size == 8 else "w"
        self.line(f"{'ldar' if how == ACQUIRES else 'ldapr'}{SIZE_LETTER[size]} "
                  f"{letter}{self.into(into, size == 1)}, {text}")

    def release(self, _):
        size = self.r.choice([1, 2, 4, 4, 8])
        n, small = self.number_register()
        text, base, offset, _ = self.place(self.where(size, 0), size, True)
        self.add(STORE, RELEASES, 0, size, base, offset, small)
        self.line(f"stlr{SIZE_LETTER[size]} {'x' if size == 8 else 'w'}{n}, {text}")

    def update(self, _):
        size = self.r.choice([1, 2, 4, 4, 8])
        how = self.r.choice([CAS, CAS, SWP, ADD])
        letter = "x" if size == 8 else "w"
        n, small = self.number_register()
        if how == CAS:
            m = self.general()
            other, first = self.number_register() if self.r.random() < 0.5 else ("zr", 0)
            self.line(f"mov x{m}, x{other}")
            first = self.computed(FIRST, first)
            text, base, offset, _ = self.place(self.where(size, 0), size, True)
            into = self.fresh()
            self.add(UPDATE, CAS, into, size, base, offset, first, small)
            self.line(f"casal{SIZE_LETTER[size]} {letter}{m}, {letter}{n}, {text}")
            self.values[m] = into
            return
        text, base, offset, _ = self.place(self.where(size, 0), size, True)
        into = self.fresh()
        self.add(UPDATE, how, into, size, base, offset, small)
        name = "swpal" if how == SWP else "ldaddal"
        self.line(f"{name}{SIZE_LETTER[size]} {letter}{n}, {letter}{self.into(into, size == 1)}, {text}")

    # ## A whole thread

    def make(self, accesses, misaligned):
        behind = []
        for k in range(accesses):
            if k and (self.values or self.vectors):
                for _ in range(self.r.choice([0, 1, 1, 2])):
                    what = self.r.choices(["branch", "choice", "fence", "arithmetic", "return_jump", "call"],
                                          [4, 5, 2, 1, 1, 0.5])[0]
                    done = getattr(self, what)()
                    if done and self.r.random() < 0.5:
                        done()
                    elif done:
                        behind.append(done)
            elif k and self.r.random() < 0.3:
                self.fence()
            self.access(misaligned)
            if behind and self.r.random() < 0.6:
                behind.pop()()
        return self.finished(behind)

    def finished(self, behind):
        for done in behind:
            done()
        self.shown = dict(self.values)
        for v, halves in self.vectors.items():
            for half in range(2):
                n = self.general()
                self.line(f"mov x{n}, v{v}.d[{half}]")
                self.shown[n] = halves[half]
        return self

    def make_shaped(self):
        """An access, mostly a load, what may order it before another one, and that one."""
        self.is_eager = True
        r = self.r
        loads = ["load", "vector_load", "load_pair", "ordered_load", "update", "lane", "vector_pair"]
        lasts = ["load", "store", "vector_load", "vector_store", "load_pair", "store_pair", "ordered_load",
                 "release", "update", "lane", "vector_pair"]
        stores_behind = False  # A barrier for stores between two of them.
        if r.random() < 0.12:
            first, links, last = r.choice(["release", "store"]), 0, r.choice(["ordered_load", "store", "update"])
            if r.random() < 0.3:
                self.fence()
            elif r.random() < 0.3:
                first, last = "store", "store"
                stores_behind = True
        else:
            first = r.choices(loads, [5, 3, 3, 2, 2, 1, 1])[0]
            links = r.choice([0, 1, 1, 1, 1, 2, 2])
            last = r.choices(lasts, [4, 6, 1, 2, 1, 3, 1, 1, 3, 1, 1])[0]
        kinds = ["branch", "choice", "fence", "arithmetic", "return_jump"]
        weights = [4, 6, 1.5, 1, 1.5]
        if r.random() < 0.15:
            self.wants_flags = True
            first, links, last, weights = "load", 1, r.choice(["load", "store", "store"]), [0, 1, 0, 0, 0]
        if r.random() < 0.06:
            self.wants_half = True
            first, links, last, stores_behind = "load", 0, "store_pair", False
        getattr(self, first)(0)
        if stores_behind:
            self.fence("ishst")
        behind = []
        for _ in range(links):
            what = r.choices(kinds, weights)[0]
            linked = self.latest or what == "fence"
            done = getattr(self, what)() if linked else None
            if done:
                behind.append(done)
            # So that no dependency of the last access hides what this one orders.
            self.is_apart = what in ("branch", "fence", "return_jump") and r.random() < 0.7
            self.is_eager = not self.is_apart
        self.address_waits = links > 0 and what == "choice" and last == "load"
        self.access(0, last)
        return self.finished(behind)

    def make_stores(self, places):
        """Plain stores of one constant to each of these places, for `make_shaped`'s other thread."""
        for at, size in places:
            n = self.r.choice(list(self.constants))
            self.add(STORE, PLAIN, 0, size, self.bases[20][0], at, self.constants[n])
            self.line(f"str{SIZE_LETTER[size]} {'x' if size == 8 else 'w'}{n}, [x20, #{at}]")
        return self.finished([])

    def small_text(self):
        return (" ".join(map(str, self.start)) + " | "
                + " ".join(" ".join(map(str, it)) for it in self.code))


class Program:
    def __init__(self, r, name, accesses, misaligned):
        """`accesses` has their number for each thread, or is `None` for a program of `make_shaped`."""
        self.name = name
        self.is_shaped = accesses is None
        if self.is_shaped:
            first = Thread(r, 0).make_shaped()
            # Stores to what the first access touches and, if the last one loads, to that.
            places = [(it[0], it[5], it[3]) for it in first.code if it[0] in (LOAD, STORE, UPDATE)]
            places = [it[1:] for it in places[:1] + [it for it in places[1:][-1:] if it[0] == LOAD]]
            self.threads = [first, Thread(r, 1).make_stores(places)]
        else:
            self.threads = [Thread(r, t).make(count, misaligned) for t, count in enumerate(accesses)]
        self.for_herd = all(it.for_herd for it in self.threads)
        self.is_misaligned = any(it.is_misaligned for it in self.threads)

    def small_text(self):
        return f"{self.name} | " + " | ".join(it.small_text() for it in self.threads)

    def litmus(self):
        start = ["uint64_t x[2];"]
        columns = []
        for t, thread in enumerate(self.threads):
            start += [f"uint64_t {t}:X{n};" for n in thread.shown]
            start.append(f"{t}:X20=x;")
            start += [f"{t}:X{n}={value};" for n, value in CONSTANTS.items()]
            columns.append([it.upper() for it in thread.lines])
        rows = max(map(len, columns))
        columns = [it + [""] * (rows - len(it)) for it in columns]
        shown = "".join(f"{t}:X{n};" for t, thread in enumerate(self.threads) for n in thread.shown)
        return (f"AArch64 {self.name}\n{{ {' '.join(start)} }}\n"
                + " " + " | ".join(f"P{t}" for t in range(len(columns))) + " ;\n"
                + "".join(f" {' | '.join(row)} ;\n" for row in zip(*columns))
                + f"locations [x[0];x[1];{shown}]\nexists (true)\n")

    def herd_states(self, ends):
        """The ends by `bytes threads`, as herd7 shows them."""
        states = set()
        for end in ends:
            state = [(f"x[{k}]", sum(end[8 * k + j] << 8 * j for j in range(8))) for k in range(2)]
            for t, thread in enumerate(self.threads):
                first = MEMORY + t * (REGISTERS + 1)
                state += [(f"{t}:X{n}", end[first + small]) for n, small in thread.shown.items()]
            states.add(tuple(sorted(state)))
        return states


Case = collections.namedtuple("Case", "program thread messages ends")

HEAD = """use A64.Syntax.Float
use A64.Syntax.Instruction
use A64.Syntax.Integer
use A64.Syntax.Memory
use A64.Syntax.Operand
use A64.Syntax.Vector
from A64.Syntax.Instruction use Instruction
from A64Order.Arm use Runner
from A64Order.Examples.Listing use ends
from A64Order.Examples.Running use code_with, of_instructions
from A64Order.Statement use state_of
from ByteOrder.Promising use Memory, Message
from Prim.Native.Nat use suc, zero, ℕ
from native.Bool use eqb
from std.Bool use cond
from std.List use List, [], map, ◌∷◌

abbrev no_message : Message
no_message = record { by = 99; write = record { at = 0; bytes = 0; value = 0; is_call = false } }

abbrev sent : (by at bytes value : ℕ) → Message
sent by at bytes value =
    record { by = by; write = record { at = at; bytes = bytes; value = value; is_call = false } }

abbrev nth_message : List Message → ℕ → Message
nth_message [] _ = no_message
nth_message (first ∷ _) zero = first
nth_message (_ ∷ rest) (suc time) = nth_message rest time

abbrev size : List Message → ℕ
size [] = 0
size (_ ∷ rest) = suc (size rest)

abbrev at_start : ℕ → ℕ
at_start n = START

abbrev shown : List ℕ → List Runner → List (List ℕ)
shown registers = map λ it. map (state_of it.phase).x registers

-- The thread runs as number 0 to 2, and only its own code is there.
abbrev try : ℕ → List Message → (registers : List ℕ) → List Instruction → List (List ℕ)
try id those registers code =
    let memory : Memory = record {
      length = size those;
      message = nth_message (no_message ∷ those);
      start = λ _. 0;
    } in
    shown registers (ends (code_with (λ _. at_start) (of_instructions [ code, code, code ])) memory id 200)
""".replace("START", "".join(f"cond (eqb n {n}) {value} (" for n, value in {**CONSTANTS, 20: BASE}.items())
            + "0" + ")" * (len(CONSTANTS) + 1)).replace("is_call = false", "is_call = std.Bool.false")


# What is changed, where, from what to what, and whether it must be noticed.
CHANGES = [
    ("a dependency through SP", "Doing.antt", "carries = not (is_sp it.to)", "carries = true", True),
    ("one through a flag that is left alone", "Instructions.antt",
     "record { written = computed flag [ flag ]; carries = false }", "put (computed flag [ flag ])", True),
    ("none through what only chooses", "Arm.antt",
     "by = known_from (cond it.carries (numbers (chosen_by it.written)) []) 0",
     "by = known_from [] 0", True),
    ("a choice as a computation", "Arm.antt",
     "from = λ _. known_from (cond it.carries (sources flags it) []) (content after it.written.to)",
     "from = λ _. known_from (cond it.carries (numbers (chosen_by it.written) ++ sources flags it) []) "
     "(content after it.written.to)", True),
    ("both sides of a choice", "Arm.antt", "numbers (counted flags it.written.from) ++",
     "numbers (all_of it.written.from) ++", True),
    ("a load that doesn't wait for its address", "Arm.antt",
     "bytes (known_from (numbers it.address) address)\nasking it loaded stored (store",
     "bytes (known_from [] address)\nasking it loaded stored (store", True),
    ("a store that doesn't wait for its data", "Arm.antt",
     "(known_from (numbers (deciding it.stored stored ++ storing it.stored stored)) value)",
     "(known_from [] value)", True),
    ("branches that order nothing", "Arm.antt", "      (numbers it.control)", "      []", True),
    ("jumps that order", "Arm.antt", "      (numbers it.control)", "      (numbers it.target)", True),
    ("LDAPR as LDAR", "Arm.antt", "order_of acquires_pc = Small.acquires_pc", "order_of acquires_pc = Small.acquires",
     True),
    ("LDAR as LDR", "Arm.antt", "order_of acquires = Small.acquires", "order_of acquires = Small.plain", True),
    ("STLR as STR", "Arm.antt", "order_of_store releases = Small.releases", "order_of_store releases = Small.plain",
     True),
    ("DMB ISHLD as DMB ISH", "Arm.antt", "fence_of loads = fence Small.loads", "fence_of loads = fence Small.full", True),
    ("DMB ISHST that orders nothing", "Arm.antt", "fence_of stores = fence Small.stores", "fence_of stores = nothing",
     True),
    ("a result that doesn't depend on the load", "Arm.antt", "++ map answer_to it.written.loaded", "++ []", True),
    ("the first store's data for the second", "Code.antt",
     "    inside start loaded (suc stored) (rest tt)", "    inside start loaded stored (rest tt)", True),
    ("the first load's place for the second's answer", "Code.antt",
     "inside start (suc loaded) stored (rest answer)", "inside start loaded stored (rest answer)", True),
    # The first access of the instruction has the same effect.
    ("a start that orders nothing", "Arm.antt", "beginning (acts it) s = jump (known_from (numbers it.needs.address) 0)",
     "beginning (acts it) s = jump (known_from [] 0)", False),
]


MOST_ATTEMPTS = 6  # to notice all changes, each with new programs


def chain(items):
    return "[]" if not items else "(" + " ∷ ".join(items) + " ∷ [])"


class Tests:
    def __init__(self, options):
        self.antt = os.path.abspath(options.antt)
        self.work = os.path.abspath(options.work)
        self.options = options
        self.failures = 0
        os.makedirs(self.work)
        self.bytes = os.path.join(self.work, "bytes")
        subprocess.run(["c++", "-O2", "-std=c++17", f"-DMEMORY_SIZE={MEMORY}", f"-DREGISTER_COUNT={REGISTERS}",
                        "-o", self.bytes, os.path.join(HERE, "bytes.cpp")], check=True)

    # ## Programs

    def random_programs(self, seed):
        r = random.Random(seed)
        programs = []
        while len(programs) < self.options.programs:
            accesses = r.choice([(2, 2), (2, 2), (2, 3), (3, 2), (1, 3), (3, 1), (1, 2, 2), (3, 3)])
            misaligned = r.choice([0, 0, 0, 0.3])
            if r.random() < 0.7:
                accesses = None
            try:
                programs.append(Program(r, f"A{len(programs)}", accesses, misaligned))
            except Full:
                pass
        return programs

    def follow(self, programs):
        """What `bytes.cpp` finds for them. Those that are too large for it are left out."""
        parts = [programs[k::self.options.jobs] for k in range(self.options.jobs)]

        def some(part):
            return run([self.bytes, "threads", f"seed={self.options.seed}", "most_paths=4000",
                        "most_candidates=200000", "memories=4"],
                       input="".join(it.small_text() + "\n" for it in part), check=True).stdout.splitlines()

        self.ends, self.cases, large, different = {}, [], 0, 0
        with concurrent.futures.ThreadPoolExecutor(self.options.jobs) as pool:
            for part, lines in zip(parts, pool.map(some, parts)):
                for program, line in zip(part, lines):
                    fields = line.split("|")
                    assert fields[0].strip() == program.name, line
                    if len(fields) < 4:
                        large += 1
                        continue
                    different += fields[2].strip() != "same"
                    self.ends[program.name] = [tuple(map(int, it.split(","))) for it in fields[1].split()]
                    items = fields[3].split(";")[1:]
                    for t, messages, ends in zip(*[iter(items)] * 3):
                        if program.is_shaped and int(t):
                            continue
                        self.cases.append(Case(
                            program, int(t), [tuple(map(int, it.split(","))) for it in messages.split()],
                            [tuple(map(int, it.split(","))) for it in ends.split()]))
        self.judge(f"bytes.cpp: {len(self.ends)} programs, {large} more are too large. By promises and by the "
                   "axioms", different, False)

    def judge(self, what, differ, should_differ):
        good = (differ > 0) == should_differ
        self.failures += not good
        print(f"{'ok  ' if good else 'FAIL'} {what}: {differ} differ{', and some must' if should_differ else ''}",
              flush=True)

    # ## The model

    def project(self, name, text, model=MODEL):
        folder = os.path.join(self.work, name)
        os.makedirs(folder, exist_ok=True)
        mounts = {key: os.path.realpath(os.path.join(HERE, "..", "instructions", path))
                  for key, path in MOUNTS.items()}
        mounts["A64Order"] = os.path.realpath(model)
        os.makedirs(os.path.join(folder, "src"), exist_ok=True)
        with open(os.path.join(folder, "antt-project.json"), "w") as out:
            json.dump({"name": "InstructionCases", "src": "src", "native-extensions": ["nat"], "mounts": mounts}, out)
        with open(os.path.join(folder, "src", "Lib.antt"), "w") as out:
            out.write("pub mod Cases\n")
        path = os.path.join(folder, "src", "Cases.antt")
        with open(path, "w") as out:
            out.write(text)
        return path

    def normal_form(self, path, name):
        done = run([self.antt, "nf", "--whole", "-j", "1", path, name],
                   env=dict(os.environ, ANTT_CACHE_DIR=os.path.join(self.work, "cache")))
        if done.returncode:
            sys.exit(f"{path}: {done.stdout[:3000]}{done.stderr[:3000]}")
        return done.stdout

    def decode(self, programs):
        """The model's term for each instruction, from the word that clang makes."""
        threads = [it for program in programs for it in program.threads]
        source, target = os.path.join(self.work, "words.s"), os.path.join(self.work, "words.o")
        with open(source, "w") as out:
            out.write(".arch armv8.6-a+flagm\n.arch_extension lse\n.arch_extension rcpc\n")
            for k, thread in enumerate(threads):
                # Labels count on from thread to thread.
                out.write("\n".join(re.sub(r"\bL(\d)", rf"T{k}_\1", it) for it in thread.lines) + "\n")
        subprocess.run(["clang", "-target", "aarch64-linux-gnu", "-c", source, "-o", target], check=True)
        section = run(["objdump", "-s", "-j", ".text", target], check=True).stdout
        # Each line has an address, up to four words, and after two spaces the same as text.
        data = b"".join(bytes.fromhex("".join(line.strip().split("  ")[0].split()[1:]))
                        for line in section.splitlines() if re.match(r"^ [0-9a-f]+ ", line))
        words = [int.from_bytes(data[k:k + 4], "little") for k in range(0, len(data), 4)]
        distinct = sorted(set(words))
        text = ("from A64.Encoding.Instruction use decode\nfrom A64.Syntax.Instruction use Instruction\n"
                "from Prim.Native.Nat use ℕ\nfrom std.List use List, [], map, ◌∷◌\nfrom std.Option use Option\n\n"
                "decoded : List (Option Instruction)\nunfolding decode\n"
                f"decoded = map decode {chain(list(map(str, distinct)))}\n")
        found = self.normal_form(self.project("words", text), "decoded").strip().split(" ∷ ")
        terms = {}
        for word, term in zip(distinct, found):
            match = re.fullmatch(r"\(?std\.Option\.some (.*)", term.strip())
            assert match, f"{word:08x} isn't in the model: {term}"
            terms[word] = match[1]
        at = 0
        for thread in threads:
            count = sum(not it.endswith(":") for it in thread.lines)
            thread.terms = [terms[it] for it in words[at:at + count]]
            at += count
        assert at == len(words), (at, len(words))
        self.words = distinct

    def differences(self, name, cases, model=MODEL):
        """The cases for which AnTT finds other ends than `bytes.cpp`."""
        parts = [cases[k:k + BATCH] for k in range(0, len(cases), BATCH)]

        def some(job):
            number, part = job
            text = [HEAD]
            for k, case in enumerate(part):
                thread = case.program.threads[case.thread]
                those = [f"sent {by} {at + BASE} {size} {value}" for by, at, size, value in case.messages]
                text.append(f"case_{k} : List (List ℕ)\nunfolding ends\ncase_{k} = try {case.thread} {chain(those)} "
                            f"{chain(list(map(str, thread.shown)))} {chain(thread.terms)}\n")
            names = [f"case_{k}" for k in range(len(part))]
            text.append(f"all_cases : List (List (List ℕ))\nunfolding {' '.join(names)}\n"
                        f"all_cases = {chain(names)}\n")
            path = self.project(f"{name}{number}", "\n".join(text), model)
            found = read_normal_form(self.normal_form(path, "all_cases"))
            assert len(found) == len(part)
            different = []
            for case, ends in zip(part, found):
                shown = case.program.threads[case.thread].shown.values()
                if {tuple(end[n] for n in shown) for end in case.ends} != {tuple(it) for it in ends}:
                    different.append(case)
            return different

        with concurrent.futures.ThreadPoolExecutor(self.options.jobs) as pool:
            return [case for part in pool.map(some, enumerate(parts)) for case in part]

    def evaluate(self):
        different = self.differences("cases", self.cases)
        if different:
            case = min(different, key=lambda it: len(it.program.threads[it.thread].lines))
            print(f"{case.program.name}, thread {case.thread}, messages {case.messages}:\n  "
                  + "\n  ".join(case.program.threads[case.thread].lines))
        with_end = sum(bool(it.ends) for it in self.cases)
        several = sum(len(it.ends) > 1 for it in self.cases)
        self.judge(f"{len(self.cases)} threads with a memory by AnTT, {with_end} with an end, {several} with "
                   f"several, {len(self.words)} different words", len(different), False)

    def find_mistakes(self, changes):
        """Makes each of these changes to the model, and returns those that should be noticed and weren't."""
        def tried(job):
            number, (what, name, old, new, shows) = job
            folder = os.path.join(self.work, f"changed{number}")
            shutil.copytree(MODEL, folder)
            with open(os.path.join(folder, "antt-project.json")) as project:
                project = json.load(project)
            project["mounts"] = {key: os.path.realpath(os.path.join(MODEL, path))
                                 for key, path in project["mounts"].items()}
            with open(os.path.join(folder, "antt-project.json"), "w") as out:
                json.dump(project, out)
            path = os.path.join(folder, "A64Order", name)
            with open(path) as source:
                text = source.read()
            assert text.count(old) == 1, f"{what}: {text.count(old)} places"
            with open(path, "w") as out:
                out.write(text.replace(old, new))
            for first in range(0, len(self.cases), BATCH):
                found = self.differences(f"with_change{number}_", self.cases[first:first + BATCH], folder)
                if found:
                    break
            shutil.rmtree(folder)
            return what, found, shows

        missed = []
        for change in changes:
            what, found, shows = tried((CHANGES.index(change), change))
            if shows and not found:
                missed.append(change)
            else:
                self.judge(f"changed: {what}", len(found), shows)
        return missed

    # ## herd7

    def write_litmus(self, programs, folder):
        os.makedirs(folder)
        count = 0
        for program in programs:
            if not program.for_herd:
                continue
            count += 1
            with open(os.path.join(folder, program.name + ".litmus"), "w") as out:
                out.write(program.litmus())
            with open(os.path.join(folder, program.name + ".ends"), "w") as out:
                json.dump([program.is_misaligned, sorted(program.herd_states(self.ends[program.name]))], out)
        print(f"{count} programs for herd7 in {folder}")


def compare_with_herd(herd, folder, jobs):
    """Whether herd7 finds the ends that `write_litmus` has written."""
    counts = collections.Counter()

    def states(path):
        with open(path.replace(".litmus", ".ends")) as ends:
            is_misaligned = json.load(ends)[0]
        # By default herd7 loses bytes that a thread stores twice, if one of the accesses is misaligned.
        options = ["-machsize", "byte"] if is_misaligned else []
        return by_herd(herd, path, options + ["-variant", "mixed,unaligned,neon"])

    paths = sorted(os.path.join(folder, it) for it in os.listdir(folder) if it.endswith(".litmus"))
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for path, theirs in zip(paths, pool.map(states, paths)):
            if theirs is None:
                counts["refused by herd7"] += 1
                continue
            with open(path.replace(".litmus", ".ends")) as ends:
                is_misaligned, ours = json.load(ends)
            ours = {tuple(tuple(it) for it in state) for state in ours}
            verdict = "the same" if ours == theirs else "fewer by herd7" if theirs < ours else "different"
            counts[verdict + (", misaligned" if is_misaligned else "")] += 1
            if verdict == "different" or verdict != "the same" and not is_misaligned:
                print(f"FAIL {path}: {verdict}")
    print(f"herd7, {len(paths)} programs: " + ", ".join(f"{n} {what}" for what, n in sorted(counts.items())))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--antt")
    parser.add_argument("--work")
    parser.add_argument("--programs", type=int, default=400)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--litmus")
    parser.add_argument("--herd")
    options = parser.parse_args()
    if options.herd:
        found = compare_with_herd(options.herd, options.litmus, options.jobs)
        sys.exit(1 if found["different"] or found["fewer by herd7"] or found["different, misaligned"] else 0)
    tests = Tests(options)
    missed = CHANGES
    for attempt in range(MOST_ATTEMPTS):
        programs = tests.random_programs(f"{options.seed}.{attempt}")
        tests.follow(programs)
        programs = [it for it in programs if it.name in tests.ends]
        tests.decode(programs)
        tests.evaluate()
        if options.litmus and not attempt:
            tests.write_litmus(programs, options.litmus)
        missed = tests.find_mistakes(missed)
        if not missed:
            break
        print("not noticed yet: " + ", ".join(it[0] for it in missed))
    for change in missed:
        tests.judge(f"changed: {change[0]}", 0, True)
    print("all as expected" if not tests.failures else f"{tests.failures} not as expected")
    sys.exit(1 if tests.failures else 0)
