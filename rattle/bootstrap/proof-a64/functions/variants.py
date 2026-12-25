#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""variants.py OUT WORK [NUMBER..]: checks that the contracts of this crate refuse wrong code. OUT is a folder that
tree.sh made, WORK a folder of prove.py in which the crate is proved, and RATTLE and ANTT are set as for prove.py.
Each variant changes src/lib.rt in one place, and the step `theorem` must then fail at the function that it names."""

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


def main():
    path = "%s/rattle/%s/src/lib.rt" % (OUT, CRATE)
    log = "%s/%s/a64_functions.theorem.log" % (WORK, CRATE)
    right = open(path).read()
    good = True
    for number in map(int, sys.argv[3:] or range(len(VARIANTS))):
        what, function, old, new = VARIANTS[number]
        assert right.count(old) == 1, old
        if os.path.exists(log):
            os.remove(log)
        try:
            open(path, "w").write(right.replace(old, new))
            prove = [sys.executable, OUT + "/rattle/bootstrap/darwin/prove.py", "--work", WORK]
            subprocess.run([*prove, "//%s:a64_functions" % CRATE], stdout=subprocess.DEVNULL, cwd=OUT + "/rattle")
        finally:
            open(path, "w").write(right)
        text = open(log).read() if os.path.exists(log) else ""
        lines = open("%s/rattle/%s/proofs/Lib.antt" % (OUT, CRATE)).read().split("\n")
        names = set(re.findall(r"error: `([\w-]+)` has goals", text))
        for place in re.findall(r"proofs/Lib\.antt:(\d+):", text):
            above = [it.group(1) for it in (re.match(r"pub (\w+)-", it) for it in lines[: int(place)]) if it]
            names.update(above[-1:])
        refused = function in names or any(it.startswith(function + "-") for it in names)
        good &= refused and "error" in text
        print("%d. %s: %s" % (number, what, "refused at " + ", ".join(sorted(names)) if refused else "NOT REFUSED " + text[:300]), flush=True)
    sys.exit(not good)


main()
