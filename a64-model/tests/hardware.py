#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares what the model says about instructions with what a processor does.

  hardware.py make FOLDER CASES [N [SEED [PART...]]]   N random cases of each form of the parts integer, memory,
                                             vector and float, or of all
  hardware.py special FOLDER CASES           all combinations of special numbers in the lanes of vectors and in floats
  processor CASES RESULTS                    runs them. Compile processor.c on the Mac to test
  hardware.py compare FOLDER CASES RESULTS [wrong]

`compare` has AnTT compute each case with Alone.antt. It compares all registers but x18, and 64 bytes of memory around
what the instruction accesses. No processor shows in what order and by which kinds of requests an instruction asks memory
for that, so the model's requests are compared with `requests` below, which reads them from the word by itself. With `wrong`, one thing in each result is changed first, and each change must be found."""

import collections
import concurrent.futures
import itertools
import os
import random
import struct
import sys

import forms
import terms
import words

HALF, DATA_SIZE = 0x8000000, 0x10000
CODE = 0x7200000000
DATA = CODE + HALF
WINDOW, WINDOW_SIZE = DATA + DATA_SIZE // 2, 64
END = DATA + DATA_SIZE + HALF
M64 = (1 << 64) - 1

MACHINE = struct.Struct("<IIQ31Q5Q64Q64s")
GROUP = 50  # so many cases have the same registers, but for those that a case needs otherwise


class Machine:
    def __init__(self, x, sp, pc, nzcv, v, window, word=0, signal=0, syndrome=0, fpcr=0, fpsr=0):
        self.word, self.signal, self.syndrome = word, signal, syndrome
        self.x, self.sp, self.pc, self.nzcv = list(x), sp, pc, nzcv
        self.fpcr, self.fpsr, self.v, self.window = fpcr, fpsr, list(v), window

    def pack(self):
        halves = [h for v in self.v for h in (v & M64, v >> 64)]
        return MACHINE.pack(self.word, self.signal, self.syndrome, *self.x, self.sp, self.pc, self.nzcv, self.fpcr,
                            self.fpsr, *halves, self.window)

    @staticmethod
    def unpack(data):
        word, signal, syndrome, *rest = MACHINE.unpack(data)
        x, (sp, pc, nzcv, fpcr, fpsr), halves = rest[:31], rest[31:36], rest[36:100]
        v = [low | high << 64 for low, high in zip(halves[::2], halves[1::2])]
        return Machine(x, sp, pc, nzcv, v, rest[100], word, signal, syndrome, fpcr, fpsr)


def read(path):
    with open(path, "rb") as f:
        data = f.read()
    return [Machine.unpack(data[i:i + MACHINE.size]) for i in range(0, len(data), MACHINE.size)]


# ## Making cases

CORNERS = [0, 1, 2, 3, 7, 8, 31, 32, 33, 63, 64, 0x7F, 0x80, 0xFF, 0x7FFF, 0x8000, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000,
           0x80000001, 0xFFFFFFFF, 0x100000000, M64 >> 1, 1 << 63, M64, M64 - 1, (1 << 63) + 1, M64 ^ 0xFFFFFFFF,
           M64 ^ 0x7FFFFFFF, 0x00FF00FF00FF00FF, 0x5555555555555555]


def any_word(r):
    kind = r.randrange(8)
    if kind < 3:
        return r.getrandbits(64)
    if kind < 6:
        return r.choice(CORNERS)
    if kind == 6:
        return r.getrandbits(r.randrange(1, 65))
    return -r.getrandbits(r.randrange(1, 64)) & M64


def any_window(r):
    kind = r.randrange(4)
    if kind == 0:
        return b"".join(any_word(r).to_bytes(8, "little") for _ in range(WINDOW_SIZE // 8))
    return bytes(r.choice((0, 0x7F, 0x80, 0xFF)) if kind == 1 else r.getrandbits(8) for _ in range(WINDOW_SIZE))


def any_machine(r):
    return Machine([any_word(r) for _ in range(31)], any_word(r) & ~15, 0, 0,
                   [any_word(r) | any_word(r) << 64 for _ in range(32)], bytes(WINDOW_SIZE))


# ### Lanes and floats

FRACTION = {32: 23, 64: 52}  # the bits of a float's fraction


def fields(bits):
    """The bits of the fraction, the infinity's word and the sign's bit."""
    fraction = FRACTION[bits]
    return fraction, (1 << bits - 1) - (1 << fraction), 1 << bits - 1


def word_of(value, bits):
    """The word of the float next to a Python number."""
    try:
        return int.from_bytes(struct.pack("<f" if bits == 32 else "<d", value), "little")
    except OverflowError:
        return fields(bits)[1] | (value < 0) << bits - 1


def value_of(word, bits):
    return struct.unpack("<f" if bits == 32 else "<d", word.to_bytes(bits // 8, "little"))[0]


def any_nan(r, bits):
    """A NaN of either kind and sign, with a payload that tells it from others."""
    fraction, infinity, sign = fields(bits)
    payload = r.choice((r.getrandbits(fraction - 1), r.getrandbits(fraction - 1), 0, 1, (1 << fraction - 1) - 1))
    quiet = r.getrandbits(1) << fraction - 1
    return infinity | (quiet | payload or 1) | r.choice((0, sign))


# Around these numbers a conversion to an integer or a rounding to a whole number changes.
LIMITS = [1 << 31, 1 << 32, 1 << 63, 1 << 64, 1 << 23, 1 << 24, 1 << 52, 1 << 53, 1 << 22, 1 << 51]


def corner_float(r, bits):
    fraction, infinity, sign = fields(bits)
    normal = 1 << fraction
    kind = r.randrange(6)
    if kind == 0:
        word = r.choice((0, 0, 1, 2, normal - 1, normal, normal + 1, infinity - 1, infinity, infinity))
    elif kind == 1:
        word = word_of(float(r.choice(LIMITS)), bits) + r.randrange(-2, 3)
    elif kind == 2:
        word = word_of(r.randrange(8) + r.choice((0, 0.25, 0.5, 0.5, 0.75)), bits) + r.choice((0, 0, 1, -1))
    elif kind == 3:
        word = r.randrange(1, 2 * normal)  # subnormal, or the smallest normal ones
    elif kind == 4:
        return any_nan(r, bits)
    elif bits == 64:
        # Around the limits of the other format, and between two of its numbers.
        other = r.choice((r.randrange(1, 1 << 24), r.randrange(0x7F000000, 0x7F800000), r.getrandbits(31) % 0x7F800000))
        word = word_of(value_of(other, 32), 64) + r.choice((0, 1 << 28, (1 << 28) + 1, (1 << 28) - 1, r.getrandbits(29)))
    else:
        word = word_of(r.getrandbits(r.randrange(1, 40)) / 4, bits)
    return max(word, 0) % sign | r.choice((0, sign))


def any_float(r, bits):
    fraction, _, sign = fields(bits)
    kind = r.randrange(8)
    if kind < 4:
        return corner_float(r, bits)
    if kind == 4:
        return r.getrandbits(bits)
    # Near each other, so that sums cancel and products aren't too large.
    middle = (1 << bits - 2 - fraction) - 1
    exponent = middle + r.randrange(-3, 4) if kind < 7 else r.randrange(2 * middle + 1)
    return r.choice((0, sign)) | exponent << fraction | r.choice((r.getrandbits(fraction), r.getrandbits(4), (1 << fraction) - 1 - r.getrandbits(3)))


def related_floats(r, bits, count):
    """The operands of one operation, where the last is the first of a sum with the product of the two before."""
    fraction, infinity, sign = fields(bits)
    kind = r.randrange(5)
    if kind == 2:
        # Two and three NaNs, infinities and zeros together.
        return [r.choice((any_nan(r, bits), any_nan(r, bits), infinity, 0, word_of(1.0, bits))) | r.choice((0, sign))
                for _ in range(count)]
    out = [any_float(r, bits) for _ in range(count)]
    if kind == 0 and count > 1:
        near = out[1] % sign + r.choice((0, 0, 0, 1, -1))
        out[-1] = max(near, 0) % sign | r.choice((0, sign))
        out[2 if count > 2 else 0] = out[-1]
    elif kind == 1 and count > 2:
        # A product that the sum takes away again, or one around the smallest normal number.
        middle = (1 << bits - 2 - fraction) - 1
        e = r.choice((middle + r.randrange(-8, 9), r.randrange(1, 2 * middle)))
        f = r.choice((2 * middle - e, middle + 1 - e + r.randrange(-3, 3), middle + 1 - e - fraction + r.randrange(-3, 3)))
        f = min(max(f, 1), 2 * middle)
        out[1], out[2] = (x << fraction | r.getrandbits(fraction) | r.choice((0, sign)) for x in (e, f))
        x = word_of(value_of(out[1], bits) * value_of(out[2], bits), bits) if bits == 64 else word_of(
            value_of(out[1], 32) * value_of(out[2], 32), 32)
        out[0] = out[-1] = max(x % sign + r.choice((0, 0, 1, -1, 2)), 0) % sign | r.choice((0, sign))
        if count == 4:
            out[1], out[2] = out[1], x if r.randrange(8) == 0 else out[2]
    return out


def any_lane(r, bits):
    """A number of 8, 16, 32 or 64 bits."""
    top = 1 << bits
    kind = r.randrange(4)
    if kind == 0:
        return r.choice((0, 1, 2, top // 2 - 1, top // 2, top // 2 + 1, top - 2, top - 1))
    if kind == 1:
        return r.randrange(-bits - 1, bits + 2) % top
    return r.getrandbits(bits) >> (r.randrange(bits) if kind == 2 else 0)


def related_lanes(r, bits, count):
    out = [any_lane(r, bits) for _ in range(count)]
    if count > 1 and r.randrange(3) == 0:
        p, q = r.sample(range(count), 2)
        out[q] = r.choice((out[p], out[p] + 1, out[p] - 1, -out[p], ~out[p])) % (1 << bits)
    return out


LANES = {"b8": 8, "h16": 16, "s32": 32, "d64": 64, "single": 32, "double": 64}

# The operations on floats by the first word of their terms, but for moves.
ON_FLOATS = {"one", "two", "three", "compare", "compare_zero", "compare_if", "select", "to_integer", "float_three",
             "float_one", "float_by_lane"}
ON_INTEGERS = {"from_integer", "from_fixed", "from_integer_in_place"}


def prepare_vectors(r, m, term):
    """Sets the vector registers of an instruction, and FPCR and FPSR."""
    name, *a = term
    registers = [x[1] for x in a if isinstance(x, tuple) and x[0] == "vec"]
    bits = next((LANES[x[0]] for x in a if isinstance(x, tuple) and x[0] in LANES), r.choice((8, 16, 32, 64)))
    is_float = name in ON_FLOATS and a[0] not in (("scvtf",), ("ucvtf",))
    if name in ("convert", "float_long", "float_narrow"):
        is_float, bits = True, {"convert": 96 - bits, "float_long": 32, "float_narrow": 64}[name]
    if name in ("long", "shift_long", "narrow", "one_same") and r.randrange(2):
        bits = min(64, 2 * bits)
    if name in ("three_same", "one_same", "bitwise") and r.randrange(16) == 0:
        bits = 64
    make = related_floats if is_float else related_lanes
    for i in range(0, 128, bits):
        for n, x in zip(registers, make(r, bits, len(registers))):
            m.v[n] = m.v[n] & ~((1 << bits) - 1 << i) | x << i
    if name == "table":
        m.v[registers[2]] = int.from_bytes(bytes(r.choice((r.randrange(34), r.getrandbits(8))) for _ in range(16)), "little")
    if name in ON_INTEGERS:
        general = [x[1] for x in a if isinstance(x, tuple) and x[0] == "reg"]
        for n in general:
            m.x[n] = any_word(r)
            if r.randrange(2):
                # A number between two floats, or beside such a one.
                high, low = r.getrandbits(24) | 1 << 23, r.randrange(1, 40)
                m.x[n] = ((2 * high + 1 << low) + r.choice((0, 0, 1, -1))) * r.choice((1, -1)) & M64
    if r.randrange(4):
        m.fpsr = 0
    if is_float or name in ON_INTEGERS or name == "float_one":
        # The model is silent for others.
        m.fpcr = m.fpcr if r.randrange(40) == 0 else 0


def operand_bits(term):
    """How wide the lanes or floats are that the instruction reads, and whether they are floats."""
    name, *a = term
    bits = next((LANES[x[0]] for x in a if isinstance(x, tuple) and x[0] in LANES), 64)
    if name in ("convert", "float_long", "float_narrow"):
        return {"convert": 96 - bits, "float_long": 32, "float_narrow": 64}[name], True
    return bits, name in ON_FLOATS and a[0] not in (("scvtf",), ("ucvtf",))


def special_values(bits, is_float, count):
    """Numbers to combine for `count` operands, fewer if there are more operands."""
    top, sign = 1 << bits, 1 << bits - 1
    if not is_float:
        few = [0, 1, sign - 1, sign, sign + 1, top - 1]
        shifts = [2, bits - 1, bits, bits + 1, top - 2, top - bits + 1, top - bits, top - bits - 1, 0x7F, 0x80 % top]
        near = [x + d for k in (22, 23, 24, 31, 32, 51, 52, 53, 62) if k < bits for x in (1 << k, 3 << k - 1, top - (1 << k))
                for d in (-1, 0, 1)]
        return few if count > 2 else few + shifts if count == 2 else sorted({x % top for x in few + shifts + near})
    fraction, infinity, _ = fields(bits)
    quiet, normal = 1 << fraction - 1, 1 << fraction
    # NaNs of both kinds, which differ in sign and payload.
    few = [0, sign, infinity, sign | infinity, infinity | quiet | 0x11, sign | infinity | quiet | 0x22, infinity | 0x33,
           sign | infinity | 0x44, word_of(1.5, bits), word_of(-1.5, bits)]
    more = [1, sign | normal - 1, normal, sign | normal + 1, infinity - 1, sign | infinity - 1, word_of(1.0, bits) + 1]
    if count > 2:
        return few
    if count == 2:
        return few + more
    halves = [word_of(x / 4, bits) for x in range(1, 14)]
    limits = [word_of(float(x), bits) + d for x in LIMITS for d in (-2, -1, 0, 1, 2)]
    between = [word_of(value_of(x, 32), 64) + d for x in (1, 2, 0x7FFFFF, 0x800000, 0x3F800001, 0x7F7FFFFF)
               for d in (0, (1 << 28) - 1, 1 << 28, (1 << 28) + 1)] if bits == 64 else []
    tiny = [word_of(2.0 ** -150, 64), word_of(2.0 ** -150, 64) + 1, word_of(2.0 ** -126, 64) - 1] if bits == 64 else []
    all_ = few + more + [x ^ s for x in halves + limits + between + tiny for s in (0, sign)]
    return list(dict.fromkeys(all_))


def make_special(folder, path, seed):
    """For each form of the instructions on lanes and floats, one word with different registers, and all combinations of
    the special values in the lanes of its operands, the destination's old value included."""
    r = random.Random(seed)
    each_form = [(name, bits, value) for name, allowed, bits, value in forms.read(folder)
                 if allowed and name.strip("(").startswith(("vector", "float"))]
    drawn = [(name, value | r.getrandbits(32) & ~bits) for name, bits, value in each_form for _ in range(40)]
    done, cases = set(), []
    for (form, word), result in zip(drawn, words.decode(folder, [(w, 0) for _, w in drawn])):
        if form in done or result is None:
            continue
        term = result[3]
        registers = [x[1] for x in term[1:] if isinstance(x, tuple) and x[0] == "vec"]
        general = [x[1] for x in term[1:] if isinstance(x, tuple) and x[0] == "reg"]
        if len(set(registers)) < len(registers) or 18 in general or (
                term[0] in ON_INTEGERS and not general and len(registers) < 2):
            continue
        done.add(form)
        bits, is_float = operand_bits(term)
        # A scalar has one lane. Its destination isn't an operand.
        is_scalar = result[0][0] == "float"
        fixed = registers[:1] if is_scalar and term[0] not in ("compare", "compare_zero", "compare_if", "to_integer") else []
        varied = [x for x in registers if x not in fixed]
        shared = any_machine(r)
        combinations = [()]
        if term[0] in ("from_integer", "from_fixed"):
            combinations = [(x,) for x in special_values(64, False, 1) + special_values(32, False, 1)]
        elif varied:
            combinations = list(itertools.product(special_values(bits, is_float, len(varied)), repeat=len(varied)))
        r.shuffle(combinations)
        lanes = 1 if is_scalar else 128 // bits
        for at in range(0, len(combinations), lanes):
            m = Machine(shared.x, shared.sp, CODE + 4 * r.randrange(HALF // 4), r.getrandbits(4), shared.v,
                        bytes(WINDOW_SIZE), word)
            for i, some in enumerate(combinations[at:at + lanes]):
                if term[0] in ("from_integer", "from_fixed"):
                    m.x[general[0]] = some[0]
                    continue
                for n, x in zip(varied, some):
                    m.v[n] = m.v[n] & ~((1 << bits) - 1 << i * bits) | x << i * bits
            cases.append(m)
    with open(path, "wb") as f:
        f.writelines(m.pack() for m in cases)
    print(f"{len(cases)} cases of {len(done)} forms, of {len(each_form)}")


# ### Memory

# How many bytes a constructor of the memory instructions names.
BYTES = {"strb": 1, "ldrb": 1, "ldrsb_x": 1, "ldrsb_w": 1, "strh": 2, "ldrh": 2, "ldrsh_x": 2, "ldrsh_w": 2,
         "str_w": 4, "ldr_w": 4, "ldrsw": 4, "str_x": 8, "ldr_x": 8, "str_b": 1, "ldr_b": 1, "str_h": 2, "ldr_h": 2,
         "str_s": 4, "ldr_s": 4, "str_d": 8, "ldr_d": 8, "str_q": 16, "ldr_q": 16, "stp_w": 4, "ldp_w": 4, "ldpsw": 4,
         "stp_x": 8, "ldp_x": 8, "stp_s": 4, "ldp_s": 4, "stp_d": 8, "ldp_d": 8, "stp_q": 16, "ldp_q": 16, "b8": 1,
         "h16": 2, "s32": 4, "d64": 8}


def signed(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> bits - 1 else value


def extended(extend, value):
    bits = {"b": 8, "h": 16, "w": 32, "x": 64}[extend[3]]
    return signed(value, bits) if extend[0] == "s" else value & (1 << bits) - 1


def prepare(r, m, term):
    """Sets the registers so that the instruction does something of interest at `m.pc`. False if it can't be."""
    name, *a = term
    registers = [x[1] for x in a if isinstance(x, tuple) and x[0] in ("reg", "reg_sp")]
    if 18 in registers:
        return False
    if len(registers) > 1 and r.randrange(3) == 0:
        # Two operands that are related, for flags.
        p, q = registers[-2:]
        m.x[q] = r.choice((m.x[p], m.x[p] + 1, m.x[p] - 1, ~m.x[p], -m.x[p], m.x[p] ^ 1 << 63, m.x[p] ^ 1 << 31)) & M64
    if name in ("branch", "branch_if", "compare_branch", "test_branch"):
        to = m.pc + signed(a[-1], 64)
        if a[-1] == 0 or not (CODE <= to < DATA or DATA + DATA_SIZE <= to < END):
            return False
        if name == "compare_branch" and registers and r.randrange(2):
            m.x[registers[0]] = r.choice((0, 0, 1 << 32, 1 << 63, 1))
    if name == "breakpoint" and 0xB000 <= a[0] < 0xD000:
        return False  # macOS ends the program without a signal for some of these.
    if name == "jump" and registers:
        m.x[registers[0]] = r.choice((CODE, DATA + DATA_SIZE)) + 4 * r.randrange(HALF // 4)
        return m.x[registers[0]] != m.pc
    if name in ("literal", "literal_vector"):
        to, size = signed(a[-1], 64), BYTES[a[0][0]]
        m.pc = WINDOW + 4 * r.randrange((WINDOW_SIZE - size) // 4 + 1) - to
        return CODE <= m.pc < DATA or DATA + DATA_SIZE <= m.pc < END
    base = [x for x in a if isinstance(x, tuple) and x[0] in ("reg_sp", "sp")]
    if name.startswith("prefetch") and r.randrange(2):
        m.sp += r.randrange(16)
    if name in ("scaled", "scaled_vector", "near", "near_vector", "indexed", "indexed_vector", "pair", "pair_vector",
                "load_ordered", "store_release", "compare_swap", "swap", "fetch", "load_all_lanes", "load_lane",
                "store_lane"):
        size = next(BYTES[x[0]] for x in a if isinstance(x, tuple) and x[0] in BYTES)
        whole, offset = size, 0
        is_atomic = name in ("load_ordered", "store_release", "compare_swap", "swap", "fetch")
        if name.startswith("scaled"):
            offset = a[-1] * size
        elif name.startswith("near"):
            offset = 0 if a[1][0] == "after" else signed(a[-1], 64)
        elif name.startswith("pair"):
            whole, offset = 2 * size, 0 if a[1][0] == "after" else signed(a[-1], 64) * size
        elif name.startswith("indexed"):
            if a[3][0] == "reg" and a[3] == ("reg", base[0][-1]):
                return False
            index = m.x[a[3][1]] if a[3][0] == "reg" else 0
            offset = extended(a[4][0], index) * (size if a[5][0] == "true" else 1)
        step = size if is_atomic and r.randrange(8) else 1
        places = list(range(0, WINDOW_SIZE - whole + 1, step))
        if base[0][0] == "sp" and r.randrange(8):
            places = [p for p in places if (WINDOW + p - offset) % 16 == 0]
            if not places:
                return False
        place = r.choice(places)
        address = (WINDOW + place - offset) & M64
        if base[0][0] == "sp":
            m.sp = address
        else:
            m.x[base[0][1]] = address
        if name in ("compare_swap", "fetch") and a[-3][0] == "reg" and a[-3] != ("reg", base[0][-1]):
            # An operand that is near what memory has.
            there = int.from_bytes(m.window[place:place + size], "little")
            high = any_word(r) >> 8 * size << 8 * size
            if r.randrange(2):
                m.x[a[-3][1]] = (there + r.choice((0, 0, 0, 1, -1))) % (1 << 8 * size) | high
    return True


def any_code(r, value, bits):
    """A word of the form that fixes these bits. Often, two fields name the same register, or one is 31."""
    word = r.getrandbits(32)
    fields = [low for low in (0, 5, 10, 16) if bits >> low & 31 == 0]
    if len(fields) > 1 and r.randrange(6) == 0:
        p, q = r.sample(fields, 2)
        word = word & ~(31 << q) | (word >> p & 31) << q
    if fields and r.randrange(6) == 0:
        word |= 31 << r.choice(fields)
    return value | word & ~bits


def make(folder, path, each, seed, which):
    r = random.Random(seed)
    each_form = [(name, bits, value) for name, allowed, bits, value in forms.read(folder)
                 if allowed and name.strip("(").startswith(which)]
    # Not every word can be used, above all of the instructions on memory.
    drawn = [(name, any_code(r, value, bits)) for name, bits, value in each_form
             for _ in range((2 if name.strip("(").startswith(("vector", "float")) else 8) * each)]
    have, cases, left = collections.Counter(), [], collections.Counter()
    r.shuffle(drawn)
    decoded = words.decode(folder, [(w, 0) for _, w in drawn])
    for (form, word), result in zip(drawn, decoded):
        if result is None or have[form] == each:
            continue
        if len(cases) % GROUP == 0:
            shared = any_machine(r)
        for _ in range(20):
            pc = r.choice((CODE, DATA + DATA_SIZE)) + 4 * r.randrange(HALF // 4)
            m = Machine(shared.x, shared.sp, pc, r.getrandbits(4), shared.v, any_window(r), word)
            # The bits of FPCR and FPSR that these processors have: rounding, FZ, DN and AHP, and QC, IDC and the five
            # exceptions of IEEE 754.
            m.fpcr, m.fpsr = r.getrandbits(32) & 0x07C00000, r.getrandbits(32) & 0x0800009F
            if result[0][0] in ("vector", "float"):
                prepare_vectors(r, m, result[3])
            if prepare(r, m, result[3]):
                have[form] += 1
                cases.append(m)
                break
    with open(path, "wb") as f:
        f.writelines(m.pack() for m in cases)
    few = [name for name, _, _ in each_form if have[name] < min(each, 5)]
    print(f"{len(cases)} cases of {len(have)} forms. Fewer than {min(each, 5)} cases: {len(few)} forms {few[:20]}")


# ## Comparing

SILENCE = {1 << 80: "no meaning", 1 << 81: "unpredictable", 1 << 82: "misaligned", 1 << 85: "FPCR isn't 0"}


def kind(case, result):
    """How it ended, and the number of BRK."""
    if result.signal == 5:
        return 1, result.syndrome & 0xFFFF
    if result.pc != case.pc or result.signal not in (4, 10, 11):
        return 0, 0
    return (2 if result.signal == 4 else 3), 0


def requests(word):
    """What an instruction asks of memory, by the diagrams and the text of Arm's manual: the kind, by its number in
    Alone.antt, and the bytes of each access, with the lowest address first."""
    def has(bits, value):
        return word & bits == value

    LOAD, ACQUIRE, ACQUIRE_PC, STORE, RELEASE, UPDATE = range(6)
    size, opc, is_vector = word >> 30, word >> 22 & 3, word >> 26 & 1
    barriers = {0xD5033BBF: 6, 0xD50339BF: 7, 0xD5033ABF: 8, 0xD5033FDF: 9}
    if word in barriers:
        return [(barriers[word], 0)]
    if has(0x3FFFFC00, 0x08DFFC00):  # LDAR
        return [(ACQUIRE, 1 << size)]
    if has(0x3FFFFC00, 0x38BFC000):  # LDAPR
        return [(ACQUIRE_PC, 1 << size)]
    if has(0x3FFFFC00, 0x089FFC00):  # STLR
        return [(RELEASE, 1 << size)]
    is_cas = has(0x3FE0FC00, 0x08E0FC00)  # CASAL
    if is_cas or has(0x3FE08C00, 0x38E00000) or has(0x3FE0FC00, 0x38E08000):  # LDADDAL, SWPAL
        # With the zero register for what was loaded, it doesn't acquire, which no kind of request says.
        loaded = word >> 16 & 31 if is_cas else word & 31
        return [(None if loaded == 31 else UPDATE, 1 << size)]
    if has(0xFFFFF000, 0x4D40C000):  # LD1R
        return [(LOAD, 1 << (word >> 10 & 3))]
    if has(0xBFBF0000, 0x0D000000):  # LD1 and ST1 of one lane, with the opcode in bits 13 to 15
        bytes_ = {0: 1, 2: 2, 4: 8 if word >> 10 & 1 else 4}[word >> 13 & 7]
        return [(LOAD if word >> 22 & 1 else STORE, bytes_)]
    if has(0x3B000000, 0x18000000):  # LDR (literal)
        kind, bytes_, count = LOAD, 4 << size if is_vector else (4, 8, 4)[size], 1
    elif has(0x3A000000, 0x28000000):  # LDP, LDPSW and STP
        kind, bytes_, count = LOAD if word >> 22 & 1 else STORE, 4 << size if is_vector else (4, 4, 8)[size], 2
    elif has(0x3A000000, 0x38000000):  # LDR, STR and the like
        if not is_vector and (size, opc) == (3, 2):  # PRFM
            return []
        is_load = opc & 1 if is_vector else opc > 0
        kind, bytes_, count = LOAD if is_load else STORE, 16 if is_vector and opc > 1 else 1 << size, 1
    else:
        return []
    return [(kind, 8)] * 2 * count if bytes_ == 16 else [(kind, bytes_)] * count


def asks_right(word, asked):
    """Whether these are the model's requests, of which `asked` has the last first, one behind the other in memory."""
    asked = [(kind, address, bytes_) for _, kind, (_, address, bytes_) in reversed(asked)]
    return [(kind, bytes_) for kind, _, bytes_ in asked] == requests(word) and all(
        p[1] + p[2] == q[1] for p, q in zip(asked, asked[1:]))


def antt_list(items):
    return "[ %s ]" % ", ".join(items) if items else "[]"


def changes(old, new, is_general=True):
    """The registers that differ, but for x18, as AnTT writes a list of pairs."""
    return antt_list([f"({i}, {b})" for i, (a, b) in enumerate(zip(old, new)) if a != b and not (is_general and i == 18)])


def judge_part(job):
    folder, pairs = job
    with open(os.path.join(terms.HERE, "Alone.antt")) as f:
        text = [f.read()]
    names = []
    for i, (c, e) in enumerate(pairs):
        if i % GROUP == 0:
            first = c
            text.append(f"abbrev shared{i} : (sp pc nzcv fpcr fpsr : ℕ) → State\n"
                        f"shared{i} = state\n  {antt_list(list(map(str, c.x)))}\n  {antt_list(list(map(str, c.v)))}\n")
            names.append(f"group{i}")
            text.append(f"unfoldable group{i} : List (ℕ × List Asked)\ngroup{i} = [")
        k, code = kind(c, e)
        start = f"(with_registers {changes(first.x, c.x)} {changes(first.v, c.v, False)} " \
                f"(shared{i - i % GROUP} {c.sp} {c.pc} {c.nzcv} {c.fpcr} {c.fpsr}))"
        memory, after = (int.from_bytes(m.window, "little") for m in (c, e))
        is_last = i % GROUP == GROUP - 1 or i == len(pairs) - 1
        text.append(f"  try {c.word} {start} {memory}\n    (expect {k} {code} {changes(c.x, e.x)} "
                    f"{changes(c.v, e.v, False)} {e.sp} {e.pc} {e.nzcv} {e.fpcr} {e.fpsr} {after})"
                    + (" ]\n" if is_last else ","))
    text.append("unfoldable every : List (List (ℕ × List Asked))\nevery = " + antt_list(names) + "\n")
    out = [x for group in terms.normal_form(folder, "Cases", "\n".join(text), "every") for x in group]
    assert len(out) == len(pairs)
    # Where the model says nothing, or the instruction ends in an exception, there are no requests.
    return [bits if bits in SILENCE or kind(c, e)[0] or asks_right(c.word, asked) else bits | 1 << 70
            for (c, e), (_, bits, asked) in zip(pairs, out)]


def judge(folder, pairs, part=1000, jobs=4):
    parts = [(os.path.join(folder, f"part{i // part}"), pairs[i:i + part]) for i in range(0, len(pairs), part)]
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        return [x for result in pool.map(judge_part, parts) for x in result]


def spoil(r, c, e):
    """Changes one thing in the result `e`. Returns the bit that stands for it in Alone.antt's differences."""
    what = r.randrange(9)
    if what < 3:
        i = r.choice([i for i in range(31) if i != 18])
        e.x[i] ^= 1 << r.randrange(64)
        return i
    if what == 3:
        e.sp ^= 1 << r.randrange(64)
        return 31
    if what == 4:
        i = r.randrange(32)
        e.v[i] ^= 1 << r.randrange(128)
        return 32 + i
    if what == 5 and kind(c, e)[0] == 0:
        old = e.pc
        e.pc ^= 1 << r.randrange(2, 64)
        if e.pc != c.pc:
            return 64
        e.pc = old
    if what == 6:
        e.fpsr ^= 1 << r.randrange(32)
        return 67
    if what == 7:
        at = r.randrange(WINDOW_SIZE)
        e.window = e.window[:at] + bytes([e.window[at] ^ 1 << r.randrange(8)]) + e.window[at + 1:]
        return 68
    e.nzcv ^= 1 << r.randrange(4)
    return 65


def differences_of(bits):
    names = [f"x{i}" for i in range(31)] + ["sp"] + [f"v{i}" for i in range(32)] + [
        "pc", "flags", "fpcr", "fpsr", "memory", "how it ends", "requests"] + [""] * 12 + [
        "an access outside the window", "the word, which isn't decoded"]
    return [n for i, n in enumerate(names) if bits >> i & 1]


def compare(folder, cases_path, results_path, wrong):
    cases, results = read(cases_path), read(results_path)
    assert len(cases) == len(results) and all(c.word == e.word for c, e in zip(cases, results))
    r = random.Random(7)
    spoilt = [spoil(r, c, e) if wrong else None for c, e in zip(cases, results)]
    found = judge(folder, list(zip(cases, results)))
    texts = words.decode(folder, [(c.word, 0) for c in cases])
    tally, bad = collections.defaultdict(collections.Counter), 0
    for c, e, bits, spoiled, text in zip(cases, results, found, spoilt, texts):
        name = " ".join(text[0]) if text else "not decoded"
        if text and text[0][0] in ("vector", "float") and isinstance(text[3][1], tuple) and len(text[3][1]) == 1:
            name += " " + text[3][1][0]
        expected = 0 if spoiled is None else 1 << spoiled
        if bits in SILENCE:
            tally[name][SILENCE[bits] + (" with an exception" if kind(c, e)[0] else "")] += 1
        elif bits == expected:
            tally[name]["as expected"] += 1
        else:
            tally[name]["wrong"] += 1
            bad += 1
            if bad <= 40:
                print(f"  {c.word:08x}  {text and text[2]}  pc {c.pc:x}: differs in {differences_of(bits)}, "
                      f"signal {e.signal}" + ("" if spoiled is None else f", spoilt {differences_of(expected)}"))
    total = collections.Counter()
    for name, counts in sorted(tally.items()):
        total += counts
        print(f"  {name}: " + ", ".join(f"{n} {what}" for what, n in counts.items()))
    print(("Results with one change, all of which must be found: " if wrong else "")
          + f"{len(cases)} cases of {len(tally)} constructors: " + ", ".join(f"{n} {w}" for w, n in total.items()))
    return 1 if bad else 0


def main():
    command, folder, *rest = sys.argv[1:]
    if command == "make":
        path, each, seed, *which = rest + ["20", "1"][len(rest) - 1:]
        return make(folder, path, int(each), int(seed), tuple(which) or ("integer", "memory", "vector", "float"))
    if command == "special":
        return make_special(folder, rest[0], 1)
    return compare(folder, rest[0], rest[1], rest[2:] == ["wrong"])


if __name__ == "__main__":
    sys.exit(main())
