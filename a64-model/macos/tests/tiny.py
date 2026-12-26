#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Writes a small program: one of ../antt/MacOS/Proofs/{Tiny,Hello,Maps,Threaded}.antt.

It shares nothing with `File/Plain.antt`: it was written from Apple's headers, and takes SHA-256 from Python.
usage: tiny.py OUT [NAME]
       tiny.py --antt [NAME]    prints the bytes as AnTT's list of runs
"""
import hashlib
import os
import struct
import sys

PAGE, BASE = 0x4000, 1 << 32
HEAD, DATA, LINK = 0, PAGE, 2 * PAGE


def padded(data, unit):
    return data + bytes(-len(data) % unit)


def command(number, body):
    body = padded(body, 8)
    return struct.pack("<II", number, 8 + len(body)) + body


def segment(name, address, size, at, file_size, rights):
    return struct.pack("<II16sQQQQIIII", 0x19, 72, name, address, size, at, file_size, rights, rights, 0, 0)


def call(slot):
    """adrp x16, SLOTS; ldr x16, [x16, #8 * slot]; blr x16"""
    return [0xB0000010, 0xF9400210 | slot << 10, 0xD63F0200]


def ordered_call(slot):
    """The same with a `dmb ish` directly before and after the call."""
    return call(slot)[:2] + [0xD5033BBF, 0xD63F0200, 0xD5033BBF]


# In "threaded", whose first instruction is at 0x3f58 of the file.
def adr(register, index, to):
    away = to - (0x3F58 + 4 * index)
    return 0x10000000 | (away & 3) << 29 | (away >> 2 & 0x7FFFF) << 5 | register


def cbnz(index, to):
    """cbnz w0, to the instruction with that number"""
    return 0x35000000 | (to - index) << 5


# The functions that each imports, by their symbols, its instructions, and the data after them.
PROGRAMS = {
    # mov x0, #42, and `_exit`. Its call is ordered as the model asks. Those of the others aren't.
    "tiny": ([b"__exit"], [0xD2800540] + ordered_call(0), b""),
    # mov x0, #1; adr x1, TEXT; mov x2, #4, and `write`; then `_exit` with its result
    "hello": ([b"_write", b"__exit"], [0xD2800020, 0x10000101, 0xD2800082] + call(0) + call(1), b"hi!\n"),
    # `mmap` of a page: mov x0, #0; mov x1, #0x4000; mov x2, #3; mov x3, #0x1002; mov w4, #-1; mov x5, #0
    # tbnz x0, #63 to the last call; mov x8, #42; str x8, [x0]; ldr x0, [x0]; and `_exit` with that
    "maps": ([b"_mmap", b"__exit"],
             [0xD2800000, 0xD2880001, 0xD2800062, 0xD2820043, 0x12800004, 0xD2800005] + call(0)
             + [0xB7F80080, 0xD2800548, 0xF9000008, 0xF9400000] + call(1), b""),
    # A thread that wakes this one, which waits for it. The data page has the attribute at 0x800, the thread's
    # name at 0x900 and the word to wait for at 0xa00.
    # adr x0, ATTRIBUTE, and `pthread_attr_init`; cbnz w0 to the trap
    # adr x0, ATTRIBUTE; mov x1, #2, and `pthread_attr_setdetachstate`
    # adr x0, NAME; adr x1, ATTRIBUTE; adr x2, THREAD; mov x3, #0, and `pthread_create`; cbnz w0 to the second end
    # adr x0, WORD; mov x1, #0; mov x2, #4; mov x3, #0, and `os_sync_wait_on_address`
    # mov x0, #42, and `_exit`; mov x0, #255, and `_exit`; brk #1
    # THREAD: adr x0, WORD; mov w8, #1; stlr w8, [x0]; mov x1, #4; mov x2, #0, and a jump, with no return
    # address of its own, to `os_sync_wake_by_address_all`
    "threaded": ([b"_pthread_attr_init", b"_pthread_attr_setdetachstate", b"_pthread_create",
                  b"_os_sync_wait_on_address", b"_os_sync_wake_by_address_all", b"__exit"],
                 [adr(0, 0, 0x4800)] + call(0) + [cbnz(4, 33)]
                 + [adr(0, 5, 0x4800), 0xD2800041] + call(1)
                 + [adr(0, 10, 0x4900), adr(1, 11, 0x4800), adr(2, 12, 0x3F58 + 4 * 34), 0xD2800003] + call(2)
                 + [cbnz(17, 29)]
                 + [adr(0, 18, 0x4A00), 0xD2800001, 0xD2800082, 0xD2800003] + call(3)
                 + [0xD2800540] + call(5) + [0xD2801FE0] + call(5) + [0xD4200020]
                 + [adr(0, 34, 0x4A00), 0x52800028, 0x889FFC08, 0xD2800081, 0xD2800002]
                 + call(4)[:2] + [0xD61F0200], b""),
}


def program(title):
    symbols, words, data = PROGRAMS[title]
    code = struct.pack(f"<{len(words)}I", *words) + data
    last = len(symbols) - 1
    slot = padded(b"".join(struct.pack("<Q", 1 << 63 | (at < last) << 52 | at) for at in range(last + 1)), PAGE)

    name, offsets = b"\0", []
    for symbol in symbols:
        offsets.append(len(name))
        name += symbol + b"\0"
    starts = struct.pack("<I4I", 4, 0, 0, 24, 0) + bytes(4) + struct.pack("<IHHQIHH", 24, PAGE, 6, DATA, 0, 1, 0)
    imports = b"".join(struct.pack("<I", 1 | offset << 9) for offset in offsets)
    at = 32 + len(starts)
    fixups = padded(struct.pack("<8I", 0, 32, at, at + len(imports), len(symbols), 1, 0, 0) + starts + imports + name, 16)

    signed = LINK + len(fixups)
    pieces = (signed + 4095) // 4096
    identifier = title.encode() + b"\0"
    directory_size = 88 + len(identifier) + 32 * pieces
    signature_size = (20 + directory_size + 15) // 16 * 16

    commands = [
        segment(b"__PAGEZERO", 0, BASE, 0, 0, 0),
        segment(b"__TEXT", BASE, PAGE, HEAD, PAGE, 5),
        segment(b"__DATA", BASE + DATA, PAGE, DATA, PAGE, 3),
        segment(b"__LINKEDIT", BASE + LINK, PAGE, LINK, len(fixups) + signature_size, 1),
        command(0x80000034, struct.pack("<II", LINK, len(fixups))),
        command(0x2, bytes(16)),
        command(0xB, bytes(72)),
        command(0xE, struct.pack("<I", 12) + b"/usr/lib/dyld\0"),
        command(0x1B, bytes(range(16))),
        command(0x32, struct.pack("<IIII", 1, 0x0E0400, 0x0E0400, 0)),
        command(0x80000028, struct.pack("<QQ", PAGE - len(code), 0)),
        command(0xC, struct.pack("<IIII", 24, 2, 0x05000000, 0x00010000) + b"/usr/lib/libSystem.B.dylib\0"),
        command(0x1D, struct.pack("<II", signed, signature_size)),
    ]
    body = b"".join(commands)
    header = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, len(commands), len(body), 0x200085, 0) + body
    file = header + bytes(PAGE - len(code) - len(header)) + code + slot + fixups
    assert len(file) == signed

    directory = struct.pack(
        ">9I4B4I4Q", 0xFADE0C02, directory_size, 0x20400, 0x10002, 88 + len(identifier), 88, 0, pieces, signed,
        32, 2, 0, 12, 0, 0, 0, 0, 0, HEAD, PAGE, 1)
    hashes = b"".join(hashlib.sha256(file[i : i + 4096]).digest() for i in range(0, signed, 4096))
    signature = struct.pack(">5I", 0xFADE0CC0, 20 + directory_size, 1, 0, 20) + directory + identifier + hashes
    return file + signature + bytes(signature_size - len(signature))


def runs(data):
    """Pairs of a list of bytes and the number of zeros after it. Fewer than 16 zeros aren't a run."""
    result, at = [], 0
    while at < len(data):
        end = at
        while end < len(data) and data[end : end + 16] != bytes(16):
            end += 1
        zeros = end
        while zeros < len(data) and data[zeros] == 0:
            zeros += 1
        result.append((data[at:end], zeros - end))
        at = zeros
    return result


if __name__ == "__main__":
    is_option = sys.argv[1:] and sys.argv[1].startswith("-") and sys.argv[1] != "--antt"
    if len(sys.argv) not in (2, 3) or is_option or sys.argv[2:] and sys.argv[2] not in PROGRAMS:
        sys.exit(__doc__)
    bytes_of_it = program((sys.argv[2:] or ["tiny"])[0])
    if sys.argv[1] == "--antt":
        for data, zeros in runs(bytes_of_it):
            print(f"  ([ {', '.join(map(str, data))} ], {zeros}),")
    else:
        with open(sys.argv[1], "wb") as out:
            out.write(bytes_of_it)
        os.chmod(sys.argv[1], 0o755)
