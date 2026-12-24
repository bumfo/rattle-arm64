#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""link.py OBJECT PROGRAM: makes a program for x86-64 Linux of one object file that needs no other. A Mac has a compiler for that
system, and no linker."""

import os
import struct
import sys

BASE, PAGE = 0x400000, 0x1000
KIND, FLAGS, AT, LENGTH, LINK, INFO, ALIGN = 1, 2, 4, 5, 6, 7, 8  # the fields of a section
SYMBOLS, RELOCATIONS, ZEROS = 2, 4, 8  # kinds of sections
WRITABLE, LOADED = 1, 2  # flags


def round_up(value, to):
    return -(-value // to) * to


def main(object_path, program_path):
    data = open(object_path, "rb").read()
    if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", data, 18)[0] != 62:
        sys.exit("error: this is no object file for x86-64")
    offset, (size, number) = struct.unpack_from("<Q", data, 40)[0], struct.unpack_from("<2H", data, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, offset + i * size) for i in range(number)]

    # One segment has what is only read or run, and the other what is written. That begins on a new page, and ends with what is
    # zero at the start.
    def order(i):
        return sections[i][FLAGS] & WRITABLE, sections[i][KIND] == ZEROS

    image, places, end = bytearray(PAGE), {}, PAGE
    first_end = None
    for i in sorted((i for i, s in enumerate(sections) if s[FLAGS] & LOADED and s[LENGTH]), key=order):
        s = sections[i]
        if s[FLAGS] & WRITABLE and first_end is None:
            first_end, end = end, round_up(end, PAGE)
            second = end
        start = round_up(end, max(s[ALIGN], 16))
        places[i], end = BASE + start, start + s[LENGTH]
        if s[KIND] != ZEROS:
            image += bytes(start - len(image)) + data[s[AT]:s[AT] + s[LENGTH]]
    image += bytes(max(0, second - len(image)))

    symbols = next(s for s in sections if s[KIND] == SYMBOLS)
    names = sections[symbols[LINK]][AT]

    def symbol(index):
        name, _, _, section, value, _ = struct.unpack_from("<IBBHQQ", data, symbols[AT] + 24 * index)
        text = data[names + name:data.index(b"\0", names + name)].decode()
        return text, places[section] + value if section in places else None

    for s in sections:
        if s[KIND] != RELOCATIONS or s[INFO] not in places:
            continue
        for entry in range(s[AT], s[AT] + s[LENGTH], 24):
            where, about, more = struct.unpack_from("<QQq", data, entry)
            name, value = symbol(about >> 32)
            if value is None:
                sys.exit(f"error: {name} isn't defined")
            value, place, how = value + more, places[s[INFO]] + where, about & 0xFFFFFFFF
            if how in (2, 4):  # R_X86_64_PC32 and R_X86_64_PLT32
                struct.pack_into("<i", image, place - BASE, value - place)
            elif how in (10, 11):  # R_X86_64_32 and R_X86_64_32S
                struct.pack_into("<I", image, place - BASE, value)
            elif how == 1:  # R_X86_64_64
                struct.pack_into("<Q", image, place - BASE, value)
            else:
                sys.exit(f"error: an unknown relocation, {how}")

    entry = dict(symbol(i) for i in range(symbols[LENGTH] // 24))["_start"]
    struct.pack_into("<16sHHIQQQIHHHHHH", image, 0, b"\x7fELF\x02\x01\x01", 2, 62, 1, entry, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", image, 64, 1, 5, 0, BASE, BASE, first_end, first_end, PAGE)
    struct.pack_into("<IIQQQQQQ", image, 120, 1, 6, second, BASE + second, BASE + second, len(image) - second, end - second, PAGE)
    with open(program_path, "wb") as f:
        f.write(image)
    os.chmod(program_path, 0o755)


main(*sys.argv[1:])
