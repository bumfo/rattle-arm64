# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Prints one line for each A64 instruction in Arm's Instructions.json: its name, the bits that its encoding fixes, what
they are there, and its fields as NAME:LOW:WIDTH. Usage: python3 -I leaves.py Instructions.json

The file is in Arm's AArch64 Machine Readable Architecture. Version 2026-12_rel was used, from the copy in
https://kernel.googlesource.com/pub/scm/linux/kernel/git/maz/AARCHMRS/ at commit 44c80854e2b9."""

import json
import sys


def pieces(encoding):
    """Yields name, low bit and pattern of 0, 1 and x."""
    for piece in (encoding or {}).get("values", []):
        pattern = piece["value"]["value"].strip("'")
        if piece["_type"] == "Instruction.Encodeset.Bits":
            name = None
        else:
            name = piece["name"]
        yield name, piece["range"]["start"], piece["range"]["width"], pattern


def walk(node, inherited, out):
    here = inherited + list(pieces(node.get("encoding")))
    if node["_type"] == "Instruction.Instruction":
        bits = value = 0
        fields = {}
        for name, low, width, pattern in here:
            assert len(pattern) == width
            for i, c in enumerate(reversed(pattern)):
                if c in "01":
                    bits |= 1 << low + i
                    value = value & ~(1 << low + i) | int(c) << low + i
            if name and "x" in pattern:
                fields[name] = (low, width)
        out.append((node["name"], bits, value, fields))
    for child in node.get("children") or []:
        if child["_type"] != "Instruction.InstructionAlias":
            walk(child, here, out)


def main():
    with open(sys.argv[1]) as f:
        data = json.load(f)
    out = []
    for each in data["instructions"]:
        if each["name"] == "A64":
            walk(each, [], out)
    for name, bits, value, fields in sorted(out):
        print(name, "%08x" % bits, "%08x" % value, *[f"{n}:{low}:{w}" for n, (low, w) in fields.items()])


main()
