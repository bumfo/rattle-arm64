#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Lets macOS run files that AnTT made with `encode` of ../antt/MacOS/File/Plain.antt.

    files.py make FOLDER [COUNT [SEED]]
                           writes the files, for which it needs `clang` and AnTT (ANTT names the program),
                           and COUNT random ones besides
    files.py run FOLDER    runs them, on this Mac or on another to which FOLDER was copied

The program is start.c, which looks at what `Start.antt` says of its first state."""

import json
import os
import platform
import random
import re
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PAGE = 0x4000
CODE_AT = 0x1000


def listed():
    text = (HERE / "../antt/MacOS/Function.antt").read_text()
    return re.findall(r"\w+", text.split("\nlisted = [", 1)[1].split("]", 1)[0])


def code(folder, entry, functions, slots_at, end, zero_bytes, may_write=True):
    """The program's instructions, without the file in which the linker puts them."""
    slot = functions.index
    defines = {"ENTRY": entry, "SLOTS_AT": slots_at, "END": end, "ZERO_BYTES": zero_bytes, "IMPORTS": len(functions),
               "MAY_WRITE": int(may_write),
               "ERRNO": slot("errno_address"), "SYSCONF": slot("sysconf"), "PATH": slot("executable_path"),
               "OPENAT": slot("openat"), "PREAD": slot("pread"), "EXIT": slot("exit")}
    linked = folder / "linked"
    subprocess.run(["clang", "-O1", "-Wall", "-Wextra", "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-fno-jump-tables",
                    "-nostdlib", "-static", "-Wl,-e,_entry", *(f"-D{k}={v}" for k, v in defines.items()), "-o", linked, HERE / "start.c"],
                   check=True)
    file = linked.read_bytes()
    linked.unlink()
    at, found = 32, []
    for _ in range(struct.unpack_from("<I", file, 16)[0]):
        number, size = struct.unpack_from("<II", file, at)
        if number == 0x19:
            for i in range(struct.unpack_from("<I", file, at + 64)[0]):
                found.append((file[at + 72 + 80 * i:][:16].rstrip(b"\0"), *struct.unpack_from("<QQI", file, at + 72 + 80 * i + 32)))
        at += size
    (name, _, size, start), = found
    assert name == b"__text"
    return file[start:start + size]


def runs(data):
    """Pairs of a byte and how often it stands there."""
    result = []
    for byte in data:
        if result and result[-1][0] == byte:
            result[-1][1] += 1
        else:
            result.append([byte, 1])
    return result


def content(data):
    return "expand [ " + ", ".join(f"({byte}, {count})" for byte, count in runs(data)) + " ]"


def rights(which):
    return "record {{ readable = {}; writable = {}; executable = {} }}".format(*("true" if c in which else "false" for c in "rwx"))


def segment(name, which, data):
    return f'record {{ name = text "{name}"; rights = {rights(which)}; content = {content(data)} }}'


def description(constants_at, constants, segments, zero_pages, functions, slots_in, entry, stack, hash_bits):
    return f"""record {{
  constants_at = {constants_at}; constants = {content(constants)};
  segments = [ {', '.join(segment(*it) for it in segments)} ]; zero_pages = {zero_pages};
  imports = [ {', '.join(functions)} ]; slots_in = {slots_in}; entry = {entry}; stack_bytes = {stack};
  uuid = repeat 16 7; identifier = text "a.file"; hash_bits = {hash_bits};
}}"""


def filled(data, size):
    return data + bytes(size - len(data))


def descriptions(folder):
    functions = listed()
    others = [("__CONST", "r", bytes([5]) * PAGE), ("__DATA", "rw", bytes([7]) * 2 * PAGE), ("__MORE", "rw", bytes([3]) * PAGE)]
    # The code in the head, as the baseline has it.
    text = filled(code(folder, CODE_AT, functions, 2 * PAGE, 5 * PAGE, 2 * PAGE), PAGE - CODE_AT)
    whole = [CODE_AT, text, others, 2, functions, 1, CODE_AT, 0, 14]
    yield "whole", whole
    yield "small-pages", [*whole[:-1], 12]
    yield "small-stack", [*whole[:-2], 0x200000, 14]
    # The same with the functions in another order.
    turned = functions[::-1]
    text = filled(code(folder, CODE_AT, turned, 2 * PAGE, 5 * PAGE, 2 * PAGE), PAGE - CODE_AT)
    yield "turned", [*whole[:1], text, others, 2, turned, 1, CODE_AT, 0, 14]
    # The code in a segment of its own.
    entry = PAGE + 0x100
    text = filled(bytes(0x100) + code(folder, entry, functions, 3 * PAGE, 6 * PAGE, 2 * PAGE), PAGE)
    yield "apart", [PAGE - 8, bytes(8), [("__CODE", "rx", text), *others], 2, functions, 2, entry, 0, 14]


def random_description(folder, source):
    """Segments in any order, with any rights and names that `is_valid` allows, and any imports."""
    needed = ["errno_address", "sysconf", "executable_path", "openat", "pread", "exit"]
    functions = needed + source.choices(listed(), k=source.choice([0, 9, 300, 1500]))
    source.shuffle(functions)
    zero_pages = source.choice([0, 1, 5])
    names = ["__DATA", "__CONST", "x", "a.b", "0123456789abcdef", "__OBJC", "__AUTH", "__DATA_CONST", "__RESTRICT", "~"]
    others = [(source.choice(names), source.choice(["r", "rw", "rx"]), bytes([source.randrange(256)]) * PAGE * source.choice([1, 2, 3]))
              for _ in range(source.randrange(5))]
    # The code has a page of its own, or is in the head.
    segments = [*others, ("__SLOTS", "rw", bytes([7]) * 2 * PAGE), *source.choice([[], [("__CODE", "rx", bytes(PAGE))]])]
    source.shuffle(segments)
    if "x" in segments[-1][1]:
        zero_pages = 0
    starts = [PAGE + sum(len(it[2]) for it in segments[:i]) for i in range(len(segments) + 1)]
    at = {it[0]: i for i, it in enumerate(segments)}
    head_at, skipped = source.choice([0x1000, 0x2000, 0x3000]), 4 * source.randrange(64)
    entry = (starts[at["__CODE"]] if "__CODE" in at else head_at) + skipped
    made = bytes(skipped) + code(folder, entry, functions, starts[at["__SLOTS"]], starts[-1], zero_pages * PAGE, "w" in segments[-1][1])
    constants = bytes([1]) * (PAGE - head_at)
    if "__CODE" in at:
        segments[at["__CODE"]] = ("__CODE", "rx", filled(made, PAGE))
    else:
        constants = filled(made, PAGE - head_at)
    stack = source.choice([0, 0x200000, 0x204000, 0x10000000])
    return [head_at, constants, segments, zero_pages, functions, at["__SLOTS"], entry, stack, source.choice([12, 14])]


HEAD = """from MacOS.Bytes use repeat, text
from MacOS.File.Plain use Plain, encode, hashes, is_valid
use MacOS.File.Sha256
from MacOS.Function use %s
from Prim.Native.Nat use ℕ, suc, zero
from native.Bool use eqb
from std.Bool use Bool, cond, false, true
from std.List use List, [], ◌++◌, ◌∷◌
from std.Sum use ◌×◌

abbrev expand : List (ℕ × ℕ) → List ℕ
expand [] = []
expand ((byte, count) ∷ rest) = repeat count byte ++ expand rest

-- Pairs of a byte and how often it stands there.
abbrev runs_from : (byte count : ℕ) → List ℕ → List (ℕ × ℕ)
runs_from byte count [] = [ (byte, count) ]
runs_from byte count (next ∷ rest) =
    cond (eqb byte next) (runs_from byte (suc count) rest) ((byte, count) ∷ runs_from next 1 rest)

"""


def make(folder, count=0, seed=1):
    folder.mkdir(parents=True, exist_ok=True)
    project = folder / "made"
    (project / "src").mkdir(parents=True, exist_ok=True)
    lib = ROOT / "antt/lib"
    mounts = {"MacOS": HERE.parent / "antt", "A64": HERE.parents[1] / "a64/antt", "std": lib, "native": lib / "native"}
    (project / "antt-project.json").write_text(json.dumps({
        "name": "Made", "src": "src", "mounts": {k: str(v) for k, v in mounts.items()},
        "native-extensions": ["nat", "char", "string"]}))
    (project / "src/Lib.antt").write_text("mod Files\n")
    env = dict(os.environ)
    env.setdefault("ANTT_CACHE_DIR", str(folder / "cache"))
    source = random.Random(seed)
    described = [*descriptions(folder), *((f"random-{seed}-{i}", random_description(folder, source)) for i in range(count))]
    text = HEAD % ", ".join(sorted(listed()))
    for i, (_, it) in enumerate(described):
        text += f"""abbrev plain{i} : Plain
unfolding text
plain{i} = {description(*it)}

abbrev made{i} : Bool × List (ℕ × ℕ)
unfolding text hashes Sha256.hash_from Sha256.rounds Sha256.add_words
made{i} = (is_valid plain{i}, runs_from 0 0 (encode plain{i}))

"""
    (project / "src/Files.antt").write_text(text)
    for i, (name, _) in enumerate(described):
        out = subprocess.run([env.get("ANTT", "antt"), "nf", "src/Files.antt", f"made{i}"], cwd=project, env=env, capture_output=True, text=True)
        value = out.stdout.split("=", 1)[-1]
        if out.returncode or "true" not in value:
            sys.exit(f"{name}: {(out.stdout + out.stderr)[:3000]}")
        numbers = list(map(int, re.findall(r"\d+", value)))
        data = b"".join(bytes([byte]) * count for byte, count in zip(numbers[::2], numbers[1::2]))
        (folder / name).write_bytes(data)
        print(name, len(data), "bytes")
    # These are no plain files. The first two have a page that doesn't agree with its hash.
    data = (folder / "whole").read_bytes()
    for name, at in (("changed-code", CODE_AT + 4), ("changed-constant", PAGE + 100), ("changed-hash", data.index(b"a.file") + 7)):
        (folder / name).write_bytes(data[:at] + bytes([data[at] ^ 1]) + data[at + 1:])


def run(folder):
    system = subprocess.run(["sw_vers", "-buildVersion"], capture_output=True, text=True).stdout.strip()
    print("macOS", platform.mac_ver()[0], system)
    wrong = 0
    for file in sorted(folder.iterdir()):
        if not file.is_file():
            continue
        file.chmod(0o755)
        result = subprocess.run([file, "o", ""], env={"A": ""}, capture_output=True, text=True, timeout=60)
        expected = -9 if file.name.startswith("changed") else 42
        wrong += result.returncode != expected
        print("as expected" if result.returncode == expected else "WRONG", file.name, result.returncode, result.stderr[:300])
    return bool(wrong)


if __name__ == "__main__":
    if len(sys.argv) not in {"make": (3, 4, 5), "run": (3,)}.get(sys.argv[1] if len(sys.argv) > 1 else "", ()):
        sys.exit(__doc__)
    sys.exit((make if sys.argv[1] == "make" else run)(Path(sys.argv[2]).resolve(), *map(int, sys.argv[3:])))
