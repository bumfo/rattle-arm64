#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""variants.py OUT WORK [NUMBER..]: checks that the contracts of this crate refuse wrong code, and that its proofs refuse
wrong statements. OUT is a folder that tree.sh made, WORK a folder of prove.py in which the crate is proved, and RATTLE
and ANTT are set as for prove.py, which PROVE may name if it is another. Each of VARIANTS changes src/lib.rt in one
place, and the step `theorem` must then fail at the function that it names. Each of STATEMENTS changes a statement, or
the state that shows that a premise can be met, and the step `contracts` must then fail with the given words in an
error."""

import os
import re
import subprocess
import sys

OUT, WORK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
CRATE = "bootstrap/proof-a64/functions"

# What is wrong, the function, its text there, and what stands in its place.
VARIANTS = [
    ("tables that the code needs", "compile_alone",
     "compiled.slots.has_steps() || compiled.slots.scope_count() > 0", "compiled.slots.scope_count() > 0"),
    ("growing tables that the code needs", "compile_alone",
     "compiled.slots.has_steps() || compiled.slots.scope_count() > 0", "compiled.slots.has_steps()"),
    ("a routine in another's place", "compile_alone", "copy: copy_routine(),", "copy: fill_routine(),"),
    ("a routine that is the function", "compile_alone", "remainder: remainder_routine(),", "remainder: compare_routine(),"),
    ("code that has no room", "compile_alone", "if is_small(&it.function)\n        && ", "if "),
    ("a room that is one byte larger", "is_small", "code.bytes().len() <= 0x10_0000", "code.bytes().len() <= 0x10_0001"),
    ("a generator without its proof", "compiled_with", "true, scratch)\n}\n\nfn is_small", "false, scratch)\n}\n\nfn is_small"),
    ("another function's number", "compile_alone", "compiled_with(id, function,", "compiled_with(ItemId::root(\"f\"), function,"),
]

# What is wrong, the file, its text there, what stands in its place, and what an error must say.
PLACED, ALONE, MET = "specs/Placed.antt", "specs/Alone.antt", "lemmas/Alone.antt"
STATEMENTS = [
    ("calls that go to an instance", PLACED, "    → DoesItsOwnMir around id\n", "    → DoesItsMir around id\n",
     "but this has type `DoesItsOwnMir around id`"),
    ("any slots in the tables", PLACED, "IsPlaced around id function layouts compiled.slots signatures compiled.code\n",
     "((slots : Slots) → IsPlaced around id function layouts slots signatures compiled.code)\n",
     "expected type `IsPlaced around id function layouts it.slots signatures it.code`"),
    ("the code at another symbol", PLACED, "is_loaded : IsLoaded linked (linked.address (Symbol.Function id)) code",
     "is_loaded : IsLoaded linked (linked.address (Symbol.Thunk id)) code", "and the other has `Thunk` (found)"),
    ("routines without the push at their start", PLACED, "× Meets code (AfterEntry Routine)", "× Meets code Routine",
     "but this has type `Meets parts.copy (AfterEntry CopyRoutine)`"),
    ("a routine at another's symbol", ALONE, "address_in (Symbol.Runtime Runtime.Copy) = 0x200000",
     "address_in (Symbol.Runtime Runtime.Copy) = 0x300000", "`IsLoaded image_of (`"),
    ("a stack pointer that isn't a multiple of 16", MET, "sp = 0x1080000;", "sp = 0x1080008;",
     "expected type `◌≡◌ {A = ℕ} 0 8`"),
    ("another limit of the stack in x23", MET, "(0x1000000 + stack_reserve) 0)", "(0x1000000 + 147455) 0)",
     "expected type `◌≡◌ {A = ℕ} 16924671 16924672`"),
]


def run(path, log, text, right):
    """Proves the crate with this text in the file, puts the right one back, and gives the log."""
    if os.path.exists(log):
        os.remove(log)
    try:
        open(path, "w").write(text)
        prove = [sys.executable, os.environ.get("PROVE", OUT + "/rattle/bootstrap/darwin/prove.py"), "--work", WORK]
        subprocess.run([*prove, "//%s:a64_functions" % CRATE], stdout=subprocess.DEVNULL, cwd=OUT + "/rattle")
    finally:
        open(path, "w").write(right)
    return open(log).read() if os.path.exists(log) else ""


def main():
    crate, logs = "%s/rattle/%s/" % (OUT, CRATE), "%s/%s/a64_functions." % (WORK, CRATE)
    right = open(crate + "src/lib.rt").read()
    good = True
    for number in map(int, sys.argv[3:] or range(len(VARIANTS) + len(STATEMENTS))):
        if number < len(VARIANTS):
            what, function, old, new = VARIANTS[number]
            assert right.count(old) == 1, old
            text = run(crate + "src/lib.rt", logs + "theorem.log", right.replace(old, new), right)
            lines = open(crate + "proofs/Lib.antt").read().split("\n")
            names = set(re.findall(r"error: `([\w-]+)` has goals", text))
            for place in re.findall(r"proofs/Lib\.antt:(\d+):", text):
                above = [it.group(1) for it in (re.match(r"pub (\w+)-", it) for it in lines[: int(place)]) if it]
                names.update(above[-1:])
            refused = function in names or any(it.startswith(function + "-") for it in names)
            refused, where = refused and "error" in text, "refused at " + ", ".join(sorted(names))
        else:
            what, file, old, new, words = STATEMENTS[number - len(VARIANTS)]
            stated = open(crate + file).read()
            assert stated.count(old) == 1, old
            text = run(crate + file, logs + "contracts.log", stated.replace(old, new), stated)
            refused, where = "error" in text and words in text, "refused: " + words
        good &= refused
        print("%d. %s: %s" % (number, what, where if refused else "NOT REFUSED " + text[:300]), flush=True)
    sys.exit(not good)


main()
