#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Decodes the words in the code of the given Mach-O files with the model, and prints the instructions as assembly.
Compares that with what llvm-objdump prints, and with the words that clang assembles from it.
Usage: words.py FOLDER_FOR_FILES MACH_O...

The code of a program that Rattle's linker laid out is the segment __RATTLE1; the rest is C or Rust and is left out.
Constants, tables and padding stand between its functions. So there, the words that count are those which are reached
from the start of a function by going on to the next word or along direct branches."""

import array
import collections
import concurrent.futures
import os
import re
import subprocess
import sys

import assembly
import terms

OBJDUMP = subprocess.run(["xcrun", "-f", "llvm-objdump"], capture_output=True, text=True).stdout.strip()
LINE = re.compile(r"^ *([0-9a-f]+): ([0-9a-f]{8}) *\t(.*)$")


PADDING = 0xCCCCCCCC


def is_image(path):
    headers = subprocess.run([OBJDUMP, "-h", path], capture_output=True, text=True, check=True).stdout
    return "__zeros" in headers


def disassemble(path):
    """Yields address, word and text for each word of the code."""
    ours = is_image(path)
    command = [OBJDUMP, "-z", "-M", "no-aliases", "--triple=aarch64-linux-gnu", *(["-D", "-j", "__text"] if ours else ["-d"])]
    run = subprocess.Popen([*command, path], stdout=subprocess.PIPE, text=True)
    here = not ours
    for line in run.stdout:
        found = LINE.match(line)
        if found:
            if here:
                yield int(found[1], 16), int(found[2], 16), found[3]
        elif ours and line.startswith("Disassembly of section"):
            here = "__RATTLE1" in line


def plain(text):
    """The same text without comments and symbols, with numbers in decimal, without a shift of an index, for which
    objdump prints the same whether the instruction has one or not, and with SBFM, BFM and UBFM by these names."""
    text = text.split(";")[0].split("//")[0]
    text = re.sub(r"<[^>]*>", "", text).replace("\t", " ").strip()
    text = re.sub(r"(?<![\w.#-])0x([0-9a-f]+)", lambda m: "#%d" % int(m[1], 16), text)
    text = re.sub(r"#(-?)0x([0-9a-f]+)", lambda m: "#%d" % (int(m[1] + "1") * int(m[2], 16)), text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(, lsl #\d+|, #0)\]$", "]", text)
    return bitfield(re.sub(r"#0+(?=\d)", "#", text))


ALIAS = re.compile(r"(\w+) ([wx])(\w+), [wx](\w+)(?:, #(\d+))?(?:, #(\d+))?$")
EXTENDS = {"sxtb": 7, "sxth": 15, "sxtw": 31, "uxtb": 7, "uxth": 15}


def bitfield(text):
    """An alias of SBFM, BFM or UBFM without the alias."""
    found = ALIAS.match(text)
    if not found or found[5] is None and found[1] not in EXTENDS:
        return text
    word, letter, d, n, p, q = found.groups()
    p, q, bits = int(p or 0), int(q or 0), 32 if letter == "w" else 64
    name = {"s": "sbfm", "a": "sbfm", "u": "ubfm", "l": "ubfm", "b": "bfm"}[word[0]] if word in (
        "asr", "lsr", "lsl", "sbfx", "ubfx", "bfxil", "sbfiz", "ubfiz", "bfi", *EXTENDS) else None
    if name is None:
        return text
    if word in EXTENDS:
        r, s = 0, EXTENDS[word]
    elif word in ("asr", "lsr"):
        r, s = p, bits - 1
    elif word == "lsl":
        r, s = -p % bits, bits - 1 - p
    elif word in ("sbfx", "ubfx", "bfxil"):
        r, s = p, p + q - 1
    else:
        r, s = -p % bits, q - 1
    return f"{name} {letter}{d}, {letter}{n}, #{r}, #{s}"


def assemble(folder, texts):
    """The words that clang makes of these instructions, each of them at address 0. Arm leaves open what some do, such as
    a load into its own base register that is written back, and clang refuses them. There, the list has \"unpredictable\"."""
    source, target = os.path.join(folder, "words.s"), os.path.join(folder, "words.o")
    lines = [".arch armv8.6-a+sha3+dotprod+flagm", ".arch_extension lse", ".arch_extension rcpc", *texts]
    refused = set()
    for _ in range(2):
        with open(source, "w") as f:
            f.writelines("\n" if i in refused else line + "\n" for i, line in enumerate(lines))
        run = subprocess.run(["clang", "-target", "aarch64-linux-gnu", "-ferror-limit=0", "-c", source, "-o", target],
                             capture_output=True, text=True)
        errors = re.findall(r"^\S*:(\d+):\d+: error: (.*)$", run.stderr, re.M)
        if not all(message.startswith("unpredictable") for _, message in errors):
            raise SystemExit(run.stderr[:3000])
        refused |= {int(line) - 1 for line, _ in errors}
    again = (word for _, word, _ in disassemble(target))
    return ["unpredictable" if i in refused else next(again) for i in range(3, len(lines))]


def decode_part(job):
    """For each word and address, `none`, or the instruction's constructors, its text at the address and at 0, and the
    whole term."""
    folder, places = job
    source = """from A64.Encoding.Instruction use decode
from A64.Syntax.Instruction use Instruction
from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Option use Option

unfoldable run : List ℕ → List (Option Instruction)
run [] = []
run (word ∷ rest) = decode word ∷ run rest

unfoldable decoded : List (Option Instruction)
decoded = run [ %s ]
""" % ",\n  ".join(str(word) for word, _ in places)
    out = []
    for (_, address), result in zip(places, terms.normal_form(folder, "Words", source, "decoded")):
        if result[0] == "none":
            out.append(None)
        else:
            kind, inner = result[1]
            out.append(((kind, inner[0]), assembly.text(result[1], address), assembly.text(result[1], 0), inner))
    return out


def decode(folder, places, part=5000, jobs=5):
    """The same for a list of any length. Up to `jobs` runs of AnTT work at once."""
    parts = [(os.path.join(folder, f"part{i // part}"), places[i:i + part]) for i in range(0, len(places), part)]
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        return [x for result in pool.map(decode_part, parts) for x in result]


def reached(start, code, decoded):
    """The words of an image that are reached, how many places have them, and the addresses of constants that looked like
    a function. `code` has the image's words, the first of them at the address `start`."""
    seen, out, todo, constants = bytearray(len(code)), set(), [], []

    def name(i):
        return decoded[code[i]] and decoded[code[i]][0][1]

    def ends(i):
        """Whether the word at `i` never goes on to the next."""
        text = decoded[code[i]] and decoded[code[i]][2]
        return name(i) == "breakpoint" or name(i) == "jump" and not text.startswith("blr") or (
            name(i) == "branch" and text.startswith("b "))

    def walk(todo):
        while todo:
            first = i = todo.pop()
            while 0 <= i < len(code) and not seen[i]:
                seen[i] = 1
                out.add(code[i])
                if decoded[code[i]] is None:
                    print(f"  no instruction at {start + 4 * i:x}, reached from {start + 4 * first:x}")
                if name(i) in ("branch", "branch_if", "compare_branch", "test_branch"):
                    todo.append(i + assembly.signed(int(decoded[code[i]][2].split("#")[-1])) // 4)
                if name(i) in (None, "undefined") or ends(i):
                    break
                i += 1

    # A function starts at a multiple of 16, after padding or after the four words of its object, which begin with 1 and
    # end with 0. Or after the end of another, but there may be constants, too, which soon have a word of no instruction.
    places = [i for i in range(-start // 4 % 4, len(code), 4) if i and name(i) not in (None, "undefined")]
    walk([i for i in places if code[i - 1] == PADDING or i >= 4 and code[i - 4] == 1 and code[i - 1] == 0])
    for i in places:
        if not seen[i] and ends(i - 1):
            end = i
            while end + 1 < len(code) and name(end) not in (None, "undefined") and not ends(end):
                end += 1
            if name(end) is None:
                constants.append(start + 4 * i)
            else:
                walk([i])
    return out, sum(seen), constants


def main():
    folder, *files = sys.argv[1:]
    seen, programs = {}, []
    for path in files:
        code, start = array.array("I"), None
        for address, word, text in disassemble(path):
            start = address if start is None else start
            assert address == start + 4 * len(code)
            code.append(word)
            if word not in seen:
                seen[word] = address, plain(text)
        programs.append((path, start, code))
    places = [(word, address) for word, (address, _) in sorted(seen.items())]
    decoded = dict(zip((word for word, _ in places), decode(folder, places), strict=True))
    words = set()
    for path, start, code in programs:
        if not is_image(path):
            words |= set(code)
            print(f"{path}: {len(code)} words")
            continue
        some, count, constants = reached(start, code, decoded)
        # Behind some returns stands a branch into the padding, which nothing reaches. The lines above show it.
        words |= some - {PADDING}
        print(f"{path}: {len(code)} words, {code.count(PADDING)} of them padding, {count} reached; not taken for code: "
              f"{len(constants)} places, at", *map(hex, constants[:8]))
    unknown, different, texts, classes = [], [], {}, collections.Counter()
    for word in sorted(words):
        expected = seen[word][1]
        if decoded[word] is None:
            unknown.append((word, expected))
            continue
        constructor, found, texts[word] = decoded[word]
        classes[constructor] += 1
        found = plain(found)
        if found != expected:
            different.append((word, expected, found))
    again = assemble(folder, texts.values())
    changed = [(w, texts[w], a) for w, a in zip(texts, again, strict=True) if w != a]
    print(f"{len(words)} different words, {len(classes)} constructors:")
    print(" ", ", ".join(f"{name} {n}" for (_, name), n in sorted(classes.items())))
    print(f"not in the model: {len(unknown)}; with another text than objdump's: {len(different)}; "
          f"with another word from clang: {len(changed)}")
    for line in unknown[:40]:
        print("  not in the model: %08x  %s" % line)
    for line in different[:40]:
        print("  %08x  objdump: %s  model: %s" % line)
    for word, text, a in changed[:40]:
        print(f"  {word:08x}  model: {text}  clang: {a if isinstance(a, str) else format(a, '08x')}")
    return 1 if unknown or different or changed else 0


if __name__ == "__main__":
    sys.exit(main())
