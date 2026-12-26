#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Reads a file that the compiler wrote as a description of ../antt/MacOS/File/Plain.antt, and writes it again.

usage: plain.py FILE..    says of each whether it is `encode` of a description that `is_valid` allows

It shares nothing with Plain.antt but what that takes from Apple's headers, and SHA-256 is Python's."""

import hashlib
import re
import struct
import sys
from pathlib import Path

PAGE, BASE = 0x4000, 1 << 32
HERE = Path(__file__).resolve().parent


def padded(data, unit):
    return data + bytes(-len(data) % unit)


def command(number, body):
    body = padded(body, 8)
    return struct.pack("<II", number, 8 + len(body)) + body


def segment(name, address, size, at, file_size, rights):
    return struct.pack("<II16sQQQQIIII", 0x19, 72, name, address, size, at, file_size, rights, rights, 0, 0)


class Plain:
    """constants_at, constants, segments (name, rights as a number, content), zero_pages, imports, slots_in, entry, stack_bytes,
    uuid, identifier, hash_bits"""

    def __init__(self, **fields):
        self.__dict__.update(fields)

    def starts(self):
        """Where each segment begins, and where the last one ends."""
        at = [self.constants_at + len(self.constants)]
        for _, _, content in self.segments:
            at.append(at[-1] + len(content))
        return at


def encode(it):
    starts, count = it.starts(), len(it.imports)
    head, link = starts[0], starts[-1]
    slots = b"".join(struct.pack("<Q", 1 << 63 | (i < count - 1) << 52 | i) for i in range(count))
    contents = [content if i != it.slots_in else slots + content[8 * count:] for i, (_, _, content) in enumerate(it.segments)]
    # dyld_chained_fixups
    segments = 3 + len(it.segments)
    info = (4 + 4 * segments + 7) // 8 * 8
    offsets = [0] * segments
    offsets[2 + it.slots_in] = info
    table = padded(struct.pack(f"<I{segments}I", segments, *offsets), 8) + struct.pack("<IHHQIHH", 24, PAGE, 6, starts[it.slots_in], 0, 1, 0)
    name, entries = b"\0", b""
    for symbol in it.imports:
        entries += struct.pack("<I", 1 | len(name) << 9)
        name += symbol + b"\0"
    at = 32 + len(table)
    fixups = padded(struct.pack("<8I", 0, 32, at, at + len(entries), count, 1, 0, 0) + table + entries + name, 16)
    signed, unit = link + len(fixups), 1 << it.hash_bits
    pieces = (signed + unit - 1) // unit
    directory_size = 88 + len(it.identifier) + 1 + 32 * pieces
    signature_size = (20 + directory_size + 15) // 16 * 16
    commands = [segment(b"__PAGEZERO", 0, BASE, 0, 0, 0), segment(b"__TEXT", BASE, head, 0, head, 5)]
    for i, (title, rights, content) in enumerate(it.segments):
        more = it.zero_pages * PAGE if i == len(it.segments) - 1 else 0
        commands.append(segment(title, BASE + starts[i], len(content) + more, starts[i], len(content), rights))
    size = len(fixups) + signature_size
    commands += [
        segment(b"__LINKEDIT", BASE + link + it.zero_pages * PAGE, (size + PAGE - 1) // PAGE * PAGE, link, size, 1),
        command(0x80000034, struct.pack("<II", link, len(fixups))), command(0x2, bytes(16)), command(0xB, bytes(72)),
        command(0xE, struct.pack("<I", 12) + b"/usr/lib/dyld\0"), command(0x1B, it.uuid),
        command(0x32, struct.pack("<IIII", 1, 0x0E0400, 0x0E0400, 0)), command(0x80000028, struct.pack("<QQ", it.entry, it.stack_bytes)),
        command(0xC, struct.pack("<IIII", 24, 2, 0x05000000, 0x00010000) + b"/usr/lib/libSystem.B.dylib\0"),
        command(0x1D, struct.pack("<II", signed, signature_size))]
    body = b"".join(commands)
    header = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, len(commands), len(body), 0x200085, 0) + body
    it.header_bytes = len(header)
    file = header + bytes(it.constants_at - len(header)) + it.constants + b"".join(contents) + fixups
    directory = struct.pack(">9I4B4I4Q", 0xFADE0C02, directory_size, 0x20400, 0x10002, 88 + len(it.identifier) + 1, 88, 0, pieces,
                            signed, 32, 2, 0, it.hash_bits, 0, 0, 0, 0, 0, 0, head, 1)
    hashes = b"".join(hashlib.sha256(file[i:min(i + unit, signed)]).digest() for i in range(0, signed, unit))
    signature = struct.pack(">5I", 0xFADE0CC0, 20 + directory_size, 1, 0, 20) + directory + it.identifier + b"\0" + hashes
    return file + signature + bytes(signature_size - len(signature))


def read(file):
    """What a plain file says. Of any other this gives nothing useful, and `encode` doesn't give the file again."""
    at, commands = 32, []
    for _ in range(struct.unpack_from("<I", file, 16)[0]):
        number, size = struct.unpack_from("<II", file, at)
        commands.append((number, file[at:at + size]))
        at += size
    found = dict(commands)
    segments = [struct.unpack_from("<16sQQQQI", it, 8) for number, it in commands if number == 0x19]
    head, inner, link = segments[1][4], segments[2:-1], segments[-1]
    fixups_at, fixups_size = struct.unpack_from("<II", found[0x80000034], 8)
    fixups = file[fixups_at:fixups_at + fixups_size]
    _, starts_at, imports_at, names_at, count, *_ = struct.unpack_from("<8I", fixups)
    offsets = struct.unpack_from(f"<{len(segments)}I", fixups, starts_at + 4)
    slots_in, = [i - 2 for i, it in enumerate(offsets) if it]
    names = fixups[names_at:]
    imports = [names[it >> 9:].split(b"\0")[0] for it in struct.unpack_from(f"<{count}I", fixups, imports_at)]
    signed, _ = struct.unpack_from("<II", found[0x1D], 8)
    directory = file[signed + 20:]
    name_at = struct.unpack_from(">I", directory, 20)[0]
    entry, stack = struct.unpack_from("<QQ", found[0x80000028], 8)
    return Plain(constants_at=at, constants=file[at:head], segments=[(n.rstrip(b"\0"), rights, file[o:o + s]) for n, _, _, o, s, rights in inner],
                 zero_pages=(inner[-1][2] - inner[-1][4]) // PAGE, imports=imports, slots_in=slots_in, entry=entry, stack_bytes=stack,
                 uuid=found[0x1B][8:24], identifier=directory[struct.unpack_from(">I", directory, 20)[0] and 88:].split(b"\0")[0],
                 hash_bits=directory[39])


def listed():
    text = (Path(__file__).resolve().parent / FUNCTIONS).read_text()
    return [it.encode() for it in re.findall(r'^symbol \w+ = "(\w+)"', text, re.M)]


FUNCTIONS = HERE / "../table/src/Function.antt"


def faults_of(it, known):
    """What `is_valid` asks and doesn't find. `encode` has run, which leaves the header's size."""
    starts = it.starts()
    taken = (b"__TEXT", b"__PAGEZERO", b"__LINKEDIT")
    code = [(0, starts[0])] + [(starts[i], starts[i + 1]) for i, (_, rights, _) in enumerate(it.segments) if rights & 4]
    size = len(encode(it)) + it.zero_pages * PAGE
    tests = {
        "zeros after code": it.segments and (not it.zero_pages or not it.segments[-1][1] & 4),
        "the header is short enough": it.header_bytes <= it.constants_at,
        "whole pages": all(at % PAGE == 0 for at in starts) and all(len(c) for _, _, c in it.segments),
        "names": all(0 < len(n) <= 16 and n not in taken for n, _, _ in it.segments),
        "rights": all(r & 1 and r & 6 != 6 for _, r, _ in it.segments),
        "imports": 0 < len(it.imports) <= PAGE // 8 and all(name in known for name in it.imports),
        "slots": it.segments[it.slots_in][1] & 2 and 8 * len(it.imports) <= len(it.segments[it.slots_in][2]),
        "entry": it.entry % 4 == 0 and any(a <= it.entry < b for a, b in code),
        "stack": it.stack_bytes % PAGE == 0 and (it.stack_bytes == 0 or 1 << 21 <= it.stack_bytes <= 1 << 28),
        "identifier": 0 < len(it.identifier),
        "pieces": it.hash_bits in (12, 14),
        "size": size < 1 << 32,
    }
    return [name for name, holds in tests.items() if not holds]


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    wrong = 0
    for name in sys.argv[1:]:
        file = Path(name).read_bytes()
        it = read(file)
        same = encode(it) == file
        faults = faults_of(it, listed())
        wrong += not same or bool(faults)
        print(name, "is plain" if same and not faults else "IS NOT PLAIN", "" if same else "other bytes", *faults,
              f"{len(file)} bytes, {len(it.imports)} imports, entry {it.entry:#x}, stack {it.stack_bytes:#x}, zero pages {it.zero_pages}",
              " ".join(f"{n.decode()}:{'-r'[r & 1]}{'-w'[r >> 1 & 1]}{'-x'[r >> 2 & 1]}:{len(c):#x}" for n, r, c in it.segments))
    sys.exit(bool(wrong))
