#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares a real start of a file that the compiler wrote, and the calls that follow, with the model.

    first.py run FOLDER FILE [ARG..]    prints the calls, and what isn't as the model says
    first.py launches FOLDER FILE       starts FILE in 35 ways. It has to end by itself, and not by a panic: that never
                                        ends if the parent ignores its signal

A copy of FILE gets first.c into the free part of its first segment. That says what the process is like when the file's
code would begin, puts a function that notes each call into each slot, and goes on at the file's own entry. All else
stays where it was, and the copy is still `encode` of a description (plain.py). The first state is compared with `Loaded`
of ../antt/MacOS/Start.antt, each call with `IsCallDefined` of Machine/Process, and each new thread with `Birth` of
Machine/Step.

Run it outside of a sandbox, which can hide things. With the variables in LOGS libmalloc opens a socket to the system's
log before the program begins, and with MallocStackLoggingNoCompact also a file of its own, /tmp/stack-logs.*.index. A
sandbox that forbids it shows a start with fewer descriptors."""

import argparse
import mmap
import os
import resource
import signal
import socket
import stat
import struct
import subprocess
import sys
from pathlib import Path

import plain

HERE = Path(__file__).resolve().parent
OWN = """dprintf mach_vm_region_recurse mach_task_self_ task_threads dladdr fcntl fstat sigaction pthread_sigmask getrlimit
    _dyld_image_count _dyld_get_image_name __error mmap pread mach_absolute_time pthread_get_stackaddr_np
    pthread_get_stacksize_np pthread_self _exit""".split()  # in the order of first.c
FIELDS = """kind which thread x0 x1 x2 x3 x4 x5 x6 x7 sp x30 stack words before stack_at stack_size stack_rights error
    time more""".split()  # of its `struct note`
NOTE, NOTES = 8 * len(FIELDS), 1 << 20
ADDRESS_END, ROOM, NEW_STACK, DMB_ISH = 0x7FFFFE000000, 1 << 16, 1 << 18, 0xD5033BBF
FILE_AT, TEXT_AT, NOTES_AT = 97, 98, 99
LOGS = """MallocStackLogging MallocStackLoggingNoCompact MallocScribble MallocGuardEdges MallocCheckHeapStart
    MallocHelp""".split()
WITH_FILE = "MallocStackLoggingNoCompact"


# ## The copy


def compiled(folder, defines):
    """first.c's instructions and constants, the address of the first, and where it is entered"""
    out = folder / "first"
    flags = ["-Oz", "-Wall", "-ffreestanding", "-fno-stack-protector", "-fno-jump-tables", "-fno-builtin", "-nostdlib"]
    subprocess.run(["clang", *flags, "-static", "-Wl,-e,_entry", *(f"-D{k}={v}" for k, v in defines.items()),
                    "-o", out, HERE / "first.c"], check=True)
    file = out.read_bytes()
    at, sections, entry = 32, [], None
    for _ in range(struct.unpack_from("<I", file, 16)[0]):
        number, size = struct.unpack_from("<II", file, at)
        if number == 0x19:  # LC_SEGMENT_64
            for i in range(struct.unpack_from("<I", file, at + 64)[0]):
                section = at + 72 + 80 * i
                sections.append((file[section:section + 16].rstrip(b"\0"), *struct.unpack_from("<QQI", file, section + 32)))
        if number == 0x5:  # LC_UNIXTHREAD
            entry = struct.unpack_from("<Q", file, at + 16 + 32 * 8)[0]
        at += size
    first = min(address for _, address, _, _ in sections)
    code = bytearray(max(address + size for _, address, size, _ in sections) - first)
    for name, address, size, offset in sections:
        assert name in (b"__text", b"__cstring", b"__const"), name
        code[address - first:address - first + size] = file[offset:offset + size]
    return bytes(code), first, entry


def copy(folder, name):
    """The copy's path, its description, and how many of the imports are the program's"""
    it = plain.read(Path(name).read_bytes())
    count, starts = len(it.imports), it.starts()
    create = b"_pthread_create"
    defines = {
        "SLOTS_AT": f"{starts[it.slots_in]}ull", "OWN": count, "END": f"{starts[-1]}ull", "GO_ON": f"{it.entry}ull",
        "ZERO_BYTES": f"{it.zero_pages * plain.PAGE}ull", "NOTES_SIZE": f"{NOTE * NOTES}ull",
        "CREATE": it.imports.index(create) if create in it.imports else count,
    }
    it.imports = it.imports + [b"_" + it.encode() for it in OWN]
    code, first, entry = compiled(folder, defines)
    plain.encode(it)  # for `header_bytes`
    at = plain.PAGE // 4 + first % 4096
    while at < it.header_bytes:
        at += 4096
    assert at + len(code) <= starts[0] and not any(it.constants), "the first segment has no room"
    constants = bytearray(starts[0] - it.constants_at)
    constants[at - it.constants_at:at - it.constants_at + len(code)] = code
    it.constants, it.entry = bytes(constants), at + entry - first
    path = folder / "copy"
    path.unlink(missing_ok=True)
    path.write_bytes(plain.encode(it))
    path.chmod(0o755)
    assert plain.read(path.read_bytes()).imports == it.imports
    return path, it, count


def start(folder, path, arguments, environment, before=None):
    ours = [os.open(path, os.O_RDONLY)]
    for name in ("text", "notes"):
        ours.append(os.open(folder / name, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600))
    os.ftruncate(ours[2], NOTE * NOTES)

    def prepare():
        for own, at in zip(ours, (FILE_AT, TEXT_AT, NOTES_AT)):
            os.dup2(own, at)
        if before:
            before()

    try:
        return subprocess.run(arguments, executable=path, env=environment, close_fds=False, preexec_fn=prepare,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    finally:
        for it in ours:
            os.close(it)


# ## What it wrote


class First:
    def __init__(self, folder):
        self.registers, self.regions, self.slots, self.open, self.lists, self.number = {}, [], [], [], {}, {}
        for line in (folder / "text").read_text(errors="replace").splitlines():
            kind, *rest = line.split(" ")
            if kind == "region":
                self.regions.append((int(rest[0], 16), int(rest[1], 16), int(rest[2]) & 7))
            elif kind == "slot":
                self.slots.append((int(rest[1], 16), rest[3]))
            elif kind == "open":
                if int(rest[0]) < FILE_AT:
                    self.open.append((int(rest[0]), int(rest[1], 8)))  # its number and st_mode
            elif kind == "list":
                self.lists[rest[0]] = (int(rest[1], 16), [])
            elif kind == "item" and int(rest[1], 16):
                self.lists[rest[0]][1].append((int(rest[1], 16), bytes.fromhex(rest[2])))
            elif kind in ("base", "sp", "fpcr", "errno_at", "threads", "differ", "zeros", *(f"x{i}" for i in range(31))):
                self.number[kind] = int(rest[0], 16)
        if "zeros" not in self.number:
            raise ValueError("first.c didn't come to its end")

    def has(self, start, end, rights):
        """Whether each page has just these: 1 to read, 2 to write, 4 to run"""
        while start < end:
            of = [stop for at, stop, its in self.regions if at <= start < stop and its == rights]
            if not of:
                return False
            start = of[0]
        return True


def others_open(there, is_open):
    return [(number, mode) for number, mode in there if number not in is_open]


def are_open(there, is_open, environment):
    """Whether all of `is_open` are there, and no other but the socket and the file that libmalloc may open"""
    others = others_open(there, is_open)
    names = {os.fsdecode(it).split("=")[0] for it in environment}
    kinds = [stat.S_IFMT(mode) for _, mode in others]
    return len(there) - len(others) == len(is_open) and (
        not others or bool(names & set(LOGS)) and kinds == [stat.S_IFSOCK]
        or WITH_FILE in names and kinds == [stat.S_IFSOCK, stat.S_IFREG])


def start_faults(first, it, arguments, environment, is_open):
    """The fields of `Loaded` that aren't so"""
    number, starts = first.number, it.starts()
    base, sp, errno = number["base"], number["sp"], number["errno_at"]
    zero = it.zero_pages * plain.PAGE
    end = base + starts[-1] + zero
    stack = next((at for at, stop, rights in first.regions if at < sp <= stop and rights == 3), sp)
    holds = {
        "is_aligned": base % plain.PAGE == 0,
        "are_low, are_high": 1 << 32 <= base and end <= ADDRESS_END,
        "has_bytes": number["differ"] == 0,
        "has_zeros": number["zeros"] == 0,
        "rights of the first segment": first.has(base, base + starts[0], 5),
        "argc": number["x0"] % 2 ** 32 == len(arguments),
        "arguments": first.lists["arguments"][0] == number["x1"] and [s for _, s in first.lists["arguments"][1]] == arguments,
        "environment": [s for _, s in first.lists["environment"][1]] == environment,
        "fpcr": number["fpcr"] == 0,
        "returns_outside": number["x30"] != 0 and not base <= number["x30"] < end,
        "sp": sp % 16 == 0,
        "has_stack": sp - stack >= NEW_STACK,
        "errno": errno % 4 == 0 and first.has(errno, errno + 4, 3) and not stack <= errno < sp,
        "is_only": number["threads"] == 1,
        "is_open": are_open(first.open, is_open, environment),
        "one function for each address": len({at for at, _ in first.slots}) == len(first.slots) > 0,
    }
    for i, (name, rights, _) in enumerate(it.segments):
        last = zero if i == len(it.segments) - 1 else 0
        holds["rights of " + name.decode()] = first.has(base + starts[i], base + starts[i + 1] + last, rights)
    for (at, library), name in zip(first.slots, it.imports):
        holds["slot of " + name.decode()] = first.has(at, at + 4, 5) and not base <= at < end and library.startswith("/usr/lib/")
    for name, (at, items) in first.lists.items():
        if name == "apple":
            continue
        for start_, size in [(at, 8 * len(items) + 8)] + [(at, len(text) + 1) for at, text in items]:
            apart = start_ + size <= errno or errno + 4 <= start_
            holds.setdefault("memory of " + name, True)
            outside = start_ + size <= stack or sp <= start_
            holds["memory of " + name] &= outside and first.has(start_, start_ + size, 3) and apart
    return [name for name, so in holds.items() if not so]


def notes(folder):
    """All but the last, which those share that came too late"""
    with open(folder / "notes", "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for at in range(0, len(data) - NOTE, NOTE):
            it = dict(zip(FIELDS, struct.unpack_from(f"<{len(FIELDS)}Q", data, at)))
            if not it["time"]:
                return
            if it["kind"]:
                yield it
    raise ValueError(f"more than {NOTES} notes")


def call_faults(it):
    room = it["stack_rights"] & 3 == 3 and it["stack_at"] + ROOM <= it["sp"] <= it["stack_at"] + it["stack_size"]
    fenced = it["words"] >> 32 == DMB_ISH and it["before"] % 2 ** 32 == DMB_ISH
    return [name for name, so in (("sp", it["sp"] % 16 == 0), ("room", room), ("barriers", fenced)) if not so]


def birth_faults(it):
    errno, sp = it["error"], it["sp"]
    holds = {"sp": sp % 16 == 0, "fpcr": it["x1"] == 0, "errno": errno % 4 == 0 and sp <= errno and it["x4"] <= errno < it["x5"],
             "has_stack": it["stack_rights"] & 3 == 3 and sp - it["stack_at"] >= NEW_STACK}
    return [name for name, so in holds.items() if not so]


def calls(folder, imports, prints):
    threads, faults, count = {}, [], 0
    for it in notes(folder):
        thread = threads.setdefault(it["thread"], len(threads))
        name = imports[it["which"]].decode()
        if it["kind"] == 1:
            count += 1
            line, wrong = f"{name}({', '.join('%x' % it[f'x{i}'] for i in range(6))})", call_faults(it)
        elif it["kind"] == 2:
            line, wrong = f"  {name} = {it['x0']:x}, errno {it['error']}", ["a thread of libSystem's"] * (it["x1"] > it["x2"])
        else:
            line, wrong = f"begins with sp {it['sp']:x}", birth_faults(it)
        if prints:
            print(f"thread {thread}: {line}")
        if wrong:
            faults.append(f"{line} in thread {thread}: {', '.join(wrong)}")
    return count, len(threads), faults


# ## Changed records, each of which has to be refused


def unnoticed(folder, it, arguments, environment, is_open):
    """What the comparisons don't see, and how many changes were tried"""
    missed, tried = [], 0

    def expect(name, faults):
        nonlocal tried
        tried += 1
        if not faults:
            missed.append(name)

    def changed(name, change, *others):
        first = First(folder)
        change(first)
        expect(name, start_faults(first, it, *(others or (arguments, environment, is_open))))

    def adds(kind, more):
        return lambda first: first.number.update({kind: first.number[kind] + more})

    def region(rights):
        def change(first):
            at = first.number["sp"]
            first.regions = [(a, b, rights if a < at <= b else its) for a, b, its in first.regions]
        return change

    for kind, more in (("base", 4096), ("x0", 1), ("x1", 8), ("sp", 8), ("sp", -(8 << 20) + (1 << 17)), ("fpcr", 1 << 24), ("errno_at", 2),
                       ("threads", 1), ("differ", 1), ("zeros", 1)):
        changed(f"{kind} + {more:#x}", adds(kind, more))
    changed("x30 in the file", lambda first: first.number.update(x30=first.number["base"] + 0x8000))
    changed("errno below sp", lambda first: first.number.update(errno_at=first.number["sp"] - 64))
    changed("a stack that can't be written", region(1))
    changed("a stack that can be run", region(7))
    changed("a slot in the file", lambda first: first.slots.__setitem__(0, (first.number["base"] + 0x8000, first.slots[0][1])))
    changed("two slots with one address", lambda first: first.slots.__setitem__(0, first.slots[1]))
    changed("an argument more", lambda first: None, [*arguments, b""], environment, is_open)
    changed("a variable less", lambda first: None, arguments, environment[1:], is_open)
    changed("a descriptor more", lambda first: None, arguments, environment, [*is_open, 9])
    there, log, file = [(it, stat.S_IFCHR) for it in is_open], (3, stat.S_IFSOCK), (3, stat.S_IFREG)
    with_log = [f"{LOGS[0]}=1".encode()]
    expect("libmalloc's socket", ["as it has to be"] if are_open([*there, log], is_open, with_log) else [])
    expect("libmalloc's file", ["as it has to be"] if are_open([*there, log, (4, stat.S_IFREG)], is_open, [f"{WITH_FILE}=1".encode()]) else [])
    for name, more, its in (("a socket without the variable", [log], []), ("a file in the socket's place", [file], with_log),
                            ("two sockets", [log, (4, stat.S_IFSOCK)], with_log), ("the file without its variable", [log, (4, stat.S_IFREG)], with_log),
                            ("two files", [log, (4, stat.S_IFREG), (5, stat.S_IFREG)], [f"{WITH_FILE}=1".encode()])):
        expect(name, [] if are_open([*there, *more], is_open, its) else [name])
    expect("a descriptor less, with the socket", [] if are_open([*there[1:], log], is_open, with_log) else ["one less"])
    call = next(note for note in notes(folder) if note["kind"] == 1)
    for field, value in (("sp", call["sp"] + 8), ("sp", call["stack_at"] + 100 * 16), ("words", 0), ("before", 0), ("stack_rights", 1)):
        expect(f"a call's {field}", call_faults({**call, field: value}))
    born = {"sp": 1 << 20, "x1": 0, "error": (1 << 20) + 64, "x4": 1 << 19, "x5": 1 << 21, "stack_at": 1 << 19, "stack_rights": 3}
    expect("no change", [] if birth_faults(born) else ["as it has to be"])
    for field, value in (("sp", (1 << 20) + 8), ("x1", 1), ("error", (1 << 20) - 64), ("x5", 1 << 20), ("stack_at", (1 << 20) - 4096), ("stack_rights", 1)):
        expect(f"a new thread's {field}", birth_faults({**born, field: value}))
    return missed, tried


# ## Launches


def limited(which, most):
    return lambda: resource.setrlimit(which, (most, resource.getrlimit(which)[1]))


def closed(*descriptors):
    return lambda: [os.close(it) for it in descriptors]


def launches():
    """Of each: its name, the arguments, the variables, what to do before it starts, the open descriptors, the variables
    that the program gets if these are others"""
    one, long = ["a"], "y" * 100000
    plain_one = {"A": "1"}
    yield "ordinary", one, plain_one, None, [0, 1, 2], None
    yield "no arguments", [], plain_one, None, [0, 1, 2], None
    yield "no variables", one, {}, None, [0, 1, 2], None
    yield "empty and other strings", ["", "", b"\xff\xfe\x01"], {"A": "", "B": "=C=", "é": "ü"}, None, [0, 1, 2], None
    yield "10,000 arguments", [f"x{i}" for i in range(10000)], plain_one, None, [0, 1, 2], None
    yield "900 KB of arguments", [long] * 9, plain_one, None, [0, 1, 2], None
    yield "900 KB of variables", [], {f"V{i}": long for i in range(9)}, None, [0, 1, 2], None
    for size in (512, 1024, 2048, 4096):
        yield f"RLIMIT_STACK of {size} KiB", one, plain_one, limited(resource.RLIMIT_STACK, size << 10), [0, 1, 2], None
    yield "RLIMIT_STACK of 2 MiB, 900 KB", [long] * 9, plain_one, limited(resource.RLIMIT_STACK, 2 << 20), [0, 1, 2], None
    yield "descriptors 0 to 2 closed", one, plain_one, closed(0, 1, 2), [], None
    yield "descriptor 1 closed", one, plain_one, closed(1), [0, 2], None
    yield "descriptor 50 open", one, plain_one, lambda: os.dup2(0, 50), [0, 1, 2, 50], None
    yield "a socket at 50", one, plain_one, lambda: os.dup2(socket.socket(socket.AF_UNIX).detach(), 50), [0, 1, 2, 50], None
    yield "RLIMIT_NOFILE of 100", one, plain_one, limited(resource.RLIMIT_NOFILE, 100), [0, 1, 2], None
    yield "RLIMIT_CPU of 1 s", one, plain_one, limited(resource.RLIMIT_CPU, 1), [0, 1, 2], None
    each = [it for it in range(1, 32) if it not in (signal.SIGKILL, signal.SIGSTOP)]
    yield "signals ignored", one, plain_one, lambda: [signal.signal(it, signal.SIG_IGN) for it in each], [0, 1, 2], None
    yield "signals blocked", one, plain_one, lambda: signal.pthread_sigmask(signal.SIG_BLOCK, each), [0, 1, 2], None
    inserted = {"DYLD_INSERT_LIBRARIES": "/usr/lib/libz.1.dylib", "DYLD_PRINT_LIBRARIES": "1", "DYLD_LIBRARY_PATH": "/", "DYLD_X": ""}
    yield "variables of dyld", one, {**plain_one, **inserted}, None, [0, 1, 2], plain_one
    yield "XPC_FLAGS=0x1", one, {**plain_one, "XPC_FLAGS": "0x1"}, None, [0, 1, 2], {**plain_one, "XPC_FLAGS": "0x0"}
    for name, value in (("MallocStackLogging", "1"), ("MallocScribble", "1"), ("MallocGuardEdges", "1"), ("MallocCheckHeapStart", "1"),
                        ("MallocNanoZone", "0"), ("MallocStackLoggingNoCompact", "1"), ("MallocHelp", "1"),
                        ("MallocLogFile", "/dev/stderr"), ("OS_ACTIVITY_DT_MODE", "1"), ("LIBDISPATCH_LOG", "stderr"),
                        ("OBJC_HELP", "1"), ("OBJC_PRINT_IMAGES", "1"), ("PTHREAD_JIT_WRITE_PROTECT", "1")):
        yield f"{name}={value}", one, {**plain_one, name: value}, None, [0, 1, 2], None


def variables(it):
    return [f"{name}={value}".encode() for name, value in it.items()]


def main():
    arguments = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arguments.add_argument("command", choices=["run", "launches"])
    arguments.add_argument("folder", type=Path)
    arguments.add_argument("file")
    arguments.add_argument("arguments", nargs=argparse.REMAINDER)
    given = arguments.parse_args()
    given.folder.mkdir(parents=True, exist_ok=True)
    path, it, count = copy(given.folder, given.file)
    all_ = list(launches()) if given.command == "launches" else [("run", given.arguments, dict(os.environ), None, None, None)]
    failed = 0
    for name, its, environment, before, is_open, gets in all_:
        result = start(given.folder, path, [str(path), *its], environment, before)
        first = First(given.folder)
        wants = [os.fsencode(it) for it in [str(path), *its]]
        wrong = start_faults(first, it, wants, variables(environment if gets is None else gets),
                             [number for number, _ in first.open] if is_open is None else is_open)
        made, threads, faults = calls(given.folder, it.imports[:count], given.command == "run")
        failed += bool(wrong or faults)
        print(f"{name}: ended with {result.returncode}, {made} calls in {threads} threads. "
              f"{'As the model says' if not wrong + faults else 'NOT AS THE MODEL SAYS: ' + '; '.join(wrong + faults)}")
        if is_open is not None and (others := others_open(first.open, is_open)):
            print(f"  also open: {', '.join(f'{number} ({stat.filemode(mode)})' for number, mode in others)}")
        if name == "ordinary":
            missed, tried = unnoticed(given.folder, it, wants, variables(environment), is_open)
            failed += bool(missed)
            print(f"{tried} changed records, not refused: {', '.join(missed) or 'none'}")
        if given.command == "run":
            sys.stdout.buffer.write(result.stdout)
            sys.stderr.buffer.write(result.stderr)
    for name in ("copy", "first", "text", "notes"):
        (given.folder / name).unlink()
    print(f"{failed} of {len(all_)} aren't as the model says")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
