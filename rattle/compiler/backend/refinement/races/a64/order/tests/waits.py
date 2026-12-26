#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""waits.py [--x18] PROGRAM.. looks at each word that the compiler has written into a program for the Mac, and says
where one stands that Aarch64/Waiting.antt of the assembler doesn't let run there: behind another word than the one
that it needs, or as the target of a branch. No word may read x18 either, which macOS may change. Each call of a
function of libSystem has to have `dmb ish` directly before the branch and at the return address, since such a
function may order nothing.

It is written from Arm's encodings and shares nothing with the proof; definitions.py compares the two. A place that only
a register gives is not seen. The code has constants too. A place with a word near it that Arm gives to no instruction
is taken for one of them, and only counted, unless it is a call of libSystem.

With --x18 it looks only for words that read x18. That holds of dev's and O3's code too, which don't write by the rules
on order."""

import array
import struct
import sys

ANYTHING, NOTHING, KNOWS, ZEROES, ADDS, COPIES = range(6)
LINK_WAIT = 0xB400003E  # cbz x30, +4
DMB_ISH = 0xD5033BBF
SLOTS = 0x4000  # where a file that dyld starts has the functions' addresses, from its start


def code_of(path):
    """The address of the compiler's code, its words, and where the slots for dyld are. Clang's linker puts the code in
    the section __RATTLE1,__text. The compiler puts it in the segment __CODE when it links by itself, and the file has
    slots."""
    data = open(path, "rb").read()
    magic, _, _, _, count = struct.unpack_from("<5I", data)
    if magic != 0xFEEDFACF:
        sys.exit(f"{path}: no Mach-O file of 64 bits")
    at = 32
    slots, code = range(0), None
    for _ in range(count):
        command, size = struct.unpack_from("<2I", data, at)
        if command == 0x19:
            segment, start, length, *place = struct.unpack_from("<16s4Q", data, at + 8)
            segment = segment.rstrip(b"\0")
            if segment == b"__TEXT":
                image = start
            if segment == b"__DATA_CONST" and start == image + SLOTS:
                slots = range(start, start + length)
            if segment == b"__CODE":
                code = start, *place
            sections = struct.unpack_from("<I", data, at + 64)[0]
            for i in range(sections):
                here = at + 72 + 80 * i
                name, segment, address, length, offset = struct.unpack_from("<16s16sQQI", data, here)
                if segment.rstrip(b"\0") == b"__RATTLE1" and name.rstrip(b"\0") == b"__text":
                    code = address, offset, length
        at += size
    if code is None:
        sys.exit(f"{path}: it has no code of the compiler")
    address, offset, length = code
    return address, array.array("I", data[offset : offset + length // 4 * 4]), slots


def keeps_off(w):
    """Whether the word writes sp or x30, among those that the compiler has."""
    d, n = w & 31, w >> 5 & 31
    top = w >> 24
    if top & 0x1F in (0x0A, 0x0B, 0x10, 0x11, 0x12, 0x13, 0x1A, 0x1B):
        # Data processing. Only and, orr and eor with a number, and add and sub, take 31 for sp.
        return d == 30 or (top & 0x7F in (0x12, 0x32, 0x52) and w >> 23 & 1 == 0 and d == 31)
    if top in (0x18, 0x58, 0x98) or top & 0x3F == 0x08 and w >> 22 & 1:
        # Loads from a place near the code, and those that are ordered or exclusive.
        return d == 30
    if w & 0x5F20FC00 == 0x1E200000 and w >> 16 & 7 in (0, 1, 4, 5, 6) or w & 0x5F260000 == 0x1E000000:
        # Numbers that go from a vector register to a general one.
        return d == 30
    if w & 0xBFE0EC00 == 0x0E002C00:  # smov, umov
        return d == 30
    if top & 0x3B == 0x38 or top & 0x3B == 0x39:
        # Loads and stores of one register: x30 is written by a load, and the base by what writes it back.
        is_vector, opc = w >> 26 & 1, w >> 22 & 3
        writes_back = top & 1 == 0 and w >> 21 & 1 == 0 and w >> 10 & 1 == 1
        return (writes_back and n in (30, 31)) or (not is_vector and opc != 0 and d == 30)
    if top & 0x3A == 0x28:
        # Pairs.
        mode, loads = w >> 23 & 3, w >> 22 & 1
        writes_back = mode in (1, 3)
        return (writes_back and n in (30, 31)) or (
            w >> 26 & 1 == 0 and loads == 1 and 30 in (d, w >> 10 & 31)
        )
    return False


def awaits(w):
    d, n, m = w & 31, w >> 5 & 31, w >> 16 & 31
    if w & 0xFF9FFC1F == 0xD61F0000:  # br, blr, ret
        return (ANYTHING, 0) if n in (30, 31) else (KNOWS, n)
    if w & 0x3F800000 == 0x11000000:  # add, sub with a number
        if d == 31:
            return (ANYTHING, 0) if n == 31 else (KNOWS, n)
        if d == 30:
            return NOTHING, 0
        return (KNOWS, 16) if d == 16 and n == 16 else (ANYTHING, 0)
    if w & 0x3FE00000 == 0x0B200000 and d == 31:  # add, sub with an extended register
        return (KNOWS, m) if n == 31 and m != 31 else (NOTHING, 0)
    if w & 0xFF200000 == 0x8B000000 and d == 17 and m == 9:  # whatever the shift
        return ZEROES, 0
    if w & 0xFFE0FFE0 == 0xAA0003E0 and d == 16 and m == 0:
        return ADDS, 0
    if w & 0x3FA07C00 == 0x08A07C00:  # cas
        return (COPIES, 0) if m == 16 and n == 17 else (NOTHING, 0)
    if w & 0xFFE07C10 == 0xBA000400 or w & 0xFFFFBC1F == 0x3A00080D:  # rmif, setf
        return NOTHING, 0
    if w & 0xFFC00000 == 0xF9400000:  # ldr x
        return ANYTHING, 0
    if w & 0x1F000000 == 0x10000000:  # adr, adrp
        return ANYTHING, 0
    if w & 0xFE000000 == 0xA8000000 and n == 31:  # stp, ldp of x at sp
        return ANYTHING, 0
    return (NOTHING if keeps_off(w) else ANYTHING), 0


def loads_link(w):
    """ldr x30, or an ldp with it."""
    if w & 0xFFC0001F == 0xF940001E:
        return True
    return w & 0xFE400000 == 0xA8400000 and 30 in (w & 31, w >> 10 & 31)


def gives(w, n):
    d, m = w & 31, w >> 5 & 31
    if w & 0x3F800000 == 0x31000000 and m == 31:  # adds, subs from sp
        return d == n
    if w & 0x3F800000 == 0x11000000:
        return d == m == n == 16
    if w & 0x1F000000 == 0x10000000:
        return d == n
    return w & 0x7E000000 == 0x34000000 and d == n and n != 31  # cbz, cbnz


def is_met(need, n, w):
    if need == KNOWS:
        return gives(w, n)
    if need == ZEROES:
        return w == 0xCA000009  # eor x9, x0, x0
    if need == ADDS:
        return w & 0xFFFFFC1F == 0x8B090011  # add x17, _, x9
    return need == COPIES and w == 0xAA0003F0  # mov x16, x0


def target(w):
    """How many words on it goes, or None."""
    if w & 0x7C000000 == 0x14000000:
        far, bits = w & 0x3FFFFFF, 26
    elif w & 0xFF000010 == 0x54000000 or w & 0x7E000000 == 0x34000000:
        far, bits = w >> 5 & 0x7FFFF, 19
    elif w & 0x7E000000 == 0x36000000:
        far, bits = w >> 5 & 0x3FFF, 14
    else:
        return None
    return far - (1 << bits) if far >> bits - 1 else far


def reads(w):
    """The general registers that the word reads, among those that the compiler has."""
    d, n, a, m = w & 31, w >> 5 & 31, w >> 10 & 31, w >> 16 & 31
    group = w >> 25 & 15
    if group in (8, 9):
        kind = w >> 23 & 7
        if kind < 2:  # adr, adrp
            return ()
        if kind == 5:  # movk keeps the rest of its register
            return (d,) if w >> 29 & 3 == 3 else ()
        if kind == 6:  # bfm keeps bits
            return (n, d) if w >> 29 & 3 == 1 else (n,)
        return (n, m) if kind == 7 else (n,)
    if group in (10, 11):
        if w & 0x7E000000 in (0x34000000, 0x36000000):  # cbz, cbnz, tbz, tbnz
            return (d,)
        return (n,) if w & 0xFE000000 == 0xD6000000 else ()
    if group in (5, 13):
        if w & 0x5FE00000 == 0x5AC00000 or w & 0x1FE00800 == 0x1A400800:  # one source, and ccmp with a number
            return (n,)
        return (n, m, a) if w & 0x1F000000 == 0x1B000000 else (n, m)
    if group in (4, 6, 12, 14):
        vector, loads = w >> 26 & 1, w >> 22 & 1
        if w & 0x3B000000 == 0x18000000:  # from a place near the code
            return ()
        if w & 0x3F000000 == 0x08000000:  # exclusive, ordered and cas
            return (n, d, m, a) if w >> 21 & 1 or not loads else (n,)
        if w & 0x3A000000 == 0x28000000:  # pairs
            return (n,) if vector or loads else (n, d, a)
        if w & 0x3B200C00 == 0x38200000:  # swp, ldadd and the others
            return (n, m)
        moved = () if vector or w >> 22 & 3 else (d,)
        return (n, m, *moved) if w & 0x3B200C00 == 0x38200800 else (n, *moved)
    # From a general register to a vector register: scvtf, ucvtf and fmov. The others of their kind read a vector
    # register.
    if group in (7, 15) and (w & 0x5F20FC00 == 0x1E200000 or w & 0x5F200000 == 0x1E000000):
        return (n,) if w >> 16 & 7 in (2, 3, 7) else ()
    if w & 0xBFE0FC00 in (0x0E000C00, 0x0E001C00):  # dup, ins
        return (n,)
    return ()


def calls_of_system(start, words, slots):
    """The places where an address is loaded from a slot, and what is wrong with the call after it. The runtime makes
    the slot's address in the register that the function's address comes to, and no other code calls that way."""
    for i in range(2, len(words) - 4):
        w = words[i]
        n = w & 31
        if w & 0xFFC00000 != 0xF9400000 or w >> 5 & 31 != n:  # ldr xn, [xn, ..]
            continue
        page, low = words[i - 2], words[i - 1]
        if page & 0x9F00001F != 0x90000000 | n or low & 0xFFC003FF != 0x91000000 | n << 5 | n:  # adrp xn, add xn, xn
            continue
        far = (page >> 5 & 0x7FFFF) << 2 | page >> 29 & 3
        far -= (far >> 20) << 21
        address = ((start + 4 * (i - 2) >> 12) + far << 12) + (low >> 10 & 0xFFF) + (w >> 10 & 0xFFF) * 8
        call = 0xD63F0000 | n << 5  # blr xn
        if address not in slots and call not in words[i + 1 : i + 5]:
            continue
        # cbz xn, +4 orders the branch and reads no memory.
        if list(words[i + 1 : i + 5]) != [DMB_ISH, 0xB4000020 | n, call, DMB_ISH]:
            yield i, "calls libSystem without dmb ish on both sides"
        else:
            yield i, None


def is_data(words, i):
    return any(w >> 25 & 15 < 4 for w in words[max(i - 8, 0) : i + 9])


def only_x18(path, show=10):
    start, words, _ = code_of(path)
    readers = {w for w in set(words) if 18 in reads(w)}
    found = [i for i, w in enumerate(words) if w in readers]
    wrong = [i for i in found if not is_data(words, i)]
    for i in wrong[:show]:
        print(f"  {start + 4 * i:#x}: {words[i]:08x} reads x18")
    print(f"{path}: {len(words)} words, {len(wrong)} read x18, {len(found) - len(wrong)} places among constants")
    return not wrong


def check(path, show=10):
    start, words, slots = code_of(path)
    counts = {}
    memo = {}
    wrong = []
    needy = set()
    before = 0
    for i, w in enumerate(words):
        need = memo.get(w)
        if need is None:
            need = memo[w] = awaits(w)
        if need[0] != ANYTHING:
            needy.add(i)
            counts[need[0]] = counts.get(need[0], 0) + 1
            if not is_met(need[0], need[1], before):
                wrong.append((i, "needs another word before it"))
        if loads_link(before) and w != LINK_WAIT:
            wrong.append((i, "comes after a load of x30"))
        before = w
    readers = {w for w in memo if 18 in reads(w)}
    wrong += [(i, "reads x18") for i, w in enumerate(words) if w in readers]
    for i, w in enumerate(words):
        far = target(w)
        if far is not None and far != 1 and i + far in needy:
            wrong.append((i, "branches to a word that needs the one before it"))
    found = len(wrong)
    wrong = [(i, why) for i, why in wrong if not is_data(words, i)]
    among = found - len(wrong)
    calls = list(calls_of_system(start, words, slots))
    wrong += [(i, why) for i, why in calls if why]
    names = {NOTHING: "no word of ours", KNOWS: "a known register", ZEROES: "casal's sum",
             ADDS: "casal's copy", COPIES: "casal"}
    print(f"{path}: {len(words)} words,", ", ".join(f"{names[k]} {counts[k]}" for k in sorted(counts)))
    print(f"  {len(calls)} calls of libSystem")
    for i, why in wrong[:show]:
        print(f"  {start + 4 * i:#x}: {words[i]:08x} {why}")
    print(f"  {len(wrong)} wrong, {among} places among constants")
    return not wrong


if __name__ == "__main__":
    look, paths = (only_x18, sys.argv[2:]) if sys.argv[1:2] == ["--x18"] else (check, sys.argv[1:])
    if not paths:
        sys.exit(__doc__)
    sys.exit(0 if all([look(path) for path in paths]) else 1)
