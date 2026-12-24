#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Decodes every word in the text of the given Mach-O files with the model, and prints the instructions as assembly.
Compares that with what llvm-objdump prints, and with the words that clang assembles from it.
Usage: words.py FOLDER_FOR_FILES MACH_O..."""

import collections
import os
import re
import subprocess
import sys

import assembly
import terms

OBJDUMP = subprocess.run(["xcrun", "-f", "llvm-objdump"], capture_output=True, text=True).stdout.strip()
LINE = re.compile(r"^ *([0-9a-f]+): ([0-9a-f]{8}) *\t(.*)$")


def disassemble(path):
    """Yields address, word and text for each instruction."""
    run = subprocess.Popen([OBJDUMP, "-d", "-M", "no-aliases", "--triple=aarch64-linux-gnu", path], stdout=subprocess.PIPE, text=True)
    for line in run.stdout:
        found = LINE.match(line)
        if found:
            yield int(found[1], 16), int(found[2], 16), found[3]


def plain(text):
    """The same text without comments and symbols, with numbers in decimal, without a shift of an index, for which
    objdump prints the same whether the instruction has one or not, and with SBFM, BFM and UBFM by these names."""
    text = text.split(";")[0].split("//")[0]
    text = re.sub(r"<[^>]*>", "", text).replace("\t", " ").strip()
    text = re.sub(r"(?<![\w.#-])0x([0-9a-f]+)", lambda m: "#%d" % int(m[1], 16), text)
    text = re.sub(r"#(-?)0x([0-9a-f]+)", lambda m: "#%d" % (int(m[1] + "1") * int(m[2], 16)), text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(, lsl #\d+|, #0)\]$", "]", text)
    return bitfield(text)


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


def decode(folder, words, part=5000):
    out = []
    for start in range(0, len(words), part):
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
""" % ",\n  ".join(map(str, words[start:start + part]))
        out += terms.normal_form(folder, "Words", source, "decoded")
    return out


def main():
    folder, *files = sys.argv[1:]
    seen, count = {}, 0
    for path in files:
        for address, word, text in disassemble(path):
            count += 1
            seen.setdefault(word, (address, plain(text)))
    words = sorted(seen)
    unknown, different, texts, classes = [], [], {}, collections.Counter()
    for word, result in zip(words, decode(folder, words), strict=True):
        address, expected = seen[word]
        if result[0] == "none":
            unknown.append((word, expected))
            continue
        classes[result[1][0], result[1][1][0]] += 1
        texts[word] = assembly.text(result[1], 0)
        found = plain(assembly.text(result[1], address))
        if found != expected:
            different.append((word, expected, found))
    again = assemble(folder, texts.values())
    changed = [(w, texts[w], a) for w, a in zip(texts, again, strict=True) if w != a]
    print(f"{count} words, {len(words)} different ones, {len(classes)} constructors")
    print(f"not in the model: {len(unknown)}; with another text than objdump's: {len(different)}; "
          f"with another word from clang: {len(changed)}")
    for line in unknown[:40]:
        print("  not in the model: %08x  %s" % line)
    for line in different[:40]:
        print("  %08x  objdump: %s  model: %s" % line)
    for line in changed[:40]:
        print("  %08x  model: %s  clang: %08x" % line)
    return 1 if unknown or different or changed else 0


if __name__ == "__main__":
    sys.exit(main())
