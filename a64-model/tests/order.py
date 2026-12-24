#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares the dependencies of A64.Meaning.Uses with herd7, which has Arm's memory model.
Usage: order.py make FOLDER TESTS [N [SEED]] writes litmus tests for N words of each form on general registers.
       order.py compare TESTS LOG reads what `herd7` printed for them, one after the other.

In each test, a processor loads a number, computes a register or flag from it with the instruction, and stores to an
address, or after a branch, that depends on the result. If `uses` lists a dependency, herd7 must forbid that the store
goes before the load: with one too many, a memory order would allow too little. Where herd7 has one that `uses` doesn't
list, the order allows more than it could, and `compare` only names the instruction. It also names those that herd7
doesn't know."""

import collections
import json
import os
import random
import re
import sys

import forms
import hardware
import uses as lists
import words

# CMP of 1 with 0 gives these flags.
FLAGS_BEFORE = 2
BRANCHES = {"flag_n": "MI", "flag_z": "EQ", "flag_c": "CS", "flag_v": "VS"}


def litmus(name, text, source, to, free):
    """`source` gets the loaded number and `to` is what the store depends on. `free` are registers for the test."""
    loaded, one, x, y, zero, other = free[:6]
    before = [f"LDR W{loaded},[X{y}]"]
    # Every flag comes from a loaded or from another number.
    before.append(f"CMP W{loaded if source == 'flags' else one},#0")
    if source != "flags":
        before.append(f"MOV W{source[1]},W{loaded}")
    if to == "pc":
        after = [f"L0: STR W{one},[X{x}]"]
    elif to[0] == "general":
        after = [f"EOR W{zero},W{to[1]},W{to[1]}", f"STR W{one},[X{x},W{zero},SXTW]"]
    else:
        after = [f"B.{BRANCHES[to[0]]} L0", f"L0: STR W{one},[X{x}]"]
    first = ["MOV W0,#2", "STR W0,[X1]", "DMB ISH", "MOV W0,#1", "STR W0,[X3]"]
    second = before + [text] + after
    rows = max(len(first), len(second))
    first, second = (part + [""] * (rows - len(part)) for part in (first, second))
    return (f"AArch64 {name}\n{{ 0:X1=x; 0:X3=y; 1:X{x}=x; 1:X{y}=y; 1:X{one}=1; }}\n P0 | P1 ;\n"
            + "".join(f" {a} | {b} ;\n" for a, b in zip(first, second)) + f"exists (1:X{loaded}=1 /\\ [x]=2)\n")


def as_herd_writes(text, term):
    text = text.upper()
    if term[0] in ("branch_if", "compare_branch", "test_branch"):
        text = re.sub(r"#?-?(0X)?[0-9A-F]+$", "L0", text)
    return text


def make(folder, out, each, seed):
    r = random.Random(seed)
    some = [(name, bits, value) for name, allowed, bits, value in forms.read(folder)
            if allowed and name.strip("(").startswith("integer")]
    drawn = [(name, hardware.any_code(r, value, bits)) for name, bits, value in some for _ in range(8 * each)]
    decoded = words.decode(folder, [(w, 0) for _, w in drawn])
    have, expected = collections.Counter(), {}
    os.makedirs(out, exist_ok=True)
    for (form, _), result, uses in zip(drawn, decoded, lists.uses_of(folder, [(w, FLAGS_BEFORE) for _, w in drawn])):
        if result is None or have[form] == each or ("sp",) in result[3]:
            continue
        term = result[3]
        named = sorted({x[1] for x in term if isinstance(x, tuple) and x[0] in ("reg", "reg_sp")})
        if 18 in named or term[0] in ("branch", "jump", "break"):
            continue
        have[form] += 1
        _, _, results, target = uses
        written = {}
        for w in results:
            to, source, picked, _ = lists.flat(w, 4)
            written[to] = [*source, *picked]
        if target:
            written["pc"] = target
        free = [i for i in range(19, 30) if i not in named]
        for to, sources in written.items():
            for source in [("general", i) for i in named] + ["flags"]:
                # herd7 sets no single flag, so they are tested together.
                listed = any(s[0].startswith("flag_") for s in sources) if source == "flags" else source in sources
                name = f"t{len(expected)}"
                expected[name] = ["Never" if listed else "Sometimes", form, result[2], str(source), str(to)]
                with open(os.path.join(out, name + ".litmus"), "w") as f:
                    f.write(litmus(name, as_herd_writes(result[2], term), source, to, free))
    with open(os.path.join(out, "expected.json"), "w") as f:
        json.dump(expected, f)
    print(f"{len(expected)} tests of {len(have)} forms")


def compare(tests, log):
    with open(os.path.join(tests, "expected.json")) as f:
        expected = json.load(f)
    with open(log) as f:
        seen = dict(re.findall(r"^Observation (\S+) (\S+)", f.read(), flags=re.M))
    bad, counts, left_out = 0, collections.Counter(), set()
    for name, (want, form, text, source, to) in expected.items():
        counts[want if name in seen else "unknown"] += 1
        if name in seen and seen[name] != want == "Never":
            bad += 1
            print(f"  {name}: {text}: herd7 has no dependency from {source} to {to}, and uses lists one")
        elif name in seen and seen[name] != want:
            left_out.add(f"{text.split()[0]} to {to}")
    known = {form for name, (_, form, *_) in expected.items() if name in seen}
    without = sorted({form for _, form, *_ in expected.values()} - known)
    print(f"{len(seen)} tests of {len(known)} forms: {counts['Never']} with a dependency and {counts['Sometimes']} "
          f"without. {bad} are listed and herd7 doesn't have them")
    print(f"Only herd7 has these: {', '.join(sorted(left_out))}")
    print(f"herd7 doesn't know {len(without)} forms: {', '.join(without)}")
    return 1 if bad or not seen else 0


def main():
    command, first, second, *rest = sys.argv[1:]
    if command == "make":
        return make(first, second, int((rest + ["2"])[0]), int((rest + ["2", "1"])[1]))
    return compare(first, second)


if __name__ == "__main__":
    sys.exit(main())
