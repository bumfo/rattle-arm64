#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""check.py OUT LIBRARY: builds and runs the program in this folder on a Mac. It checks that the generator gives for
`answer`, `sum`, `twice` and the four routines the words that bootstrap/proof-a64/src runs in the model, but for those
that the linker fills in, and that it refuses a function that needs a table. OUT is a folder that tree.sh made, LIBRARY
has the standard library's outputs for build-target.py, and RATTLE is the compiler."""

import os
import re
import subprocess
import sys

OUT, LIBRARY = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
PROGRAM = OUT + "/example"
TARGET = "//bootstrap/proof-a64/functions/example:example"
NOP, UNFILLED = "d503201f", 3

subprocess.run([sys.executable, "bootstrap/darwin/build-target.py", "--level", "baseline", "--library", LIBRARY,
                TARGET, PROGRAM], check=True, cwd=OUT + "/rattle", stdout=subprocess.DEVNULL)
found, places = {}, {}
for line in subprocess.run([PROGRAM], check=True, capture_output=True, text=True).stdout.splitlines():
    if line.startswith("  at "):
        places[name].append(int(line.split()[1].rstrip(":")) // 4)
    else:
        name, words = line.split(": ")
        found[name], places[name] = words.split(), []

good = found.pop("generic") == ["None"]
print("generic:", "refused" if good else "NOT REFUSED")
PLACES = {"answer": ("Constant", "answer_code"), "sum": ("Sum", "sum_code"), "twice": ("Twice", "join twice_pieces")}
for name in "answer", "sum", "twice", "copy", "fill", "compare", "remainder":
    file, code = PLACES.get(name, ("Routines", None))
    text = open("%s/rattle/bootstrap/proof-a64/src/%s.antt" % (OUT, file)).read()
    start = re.escape(code) + r"\s*\u2261 flat_map \(little_endian 4\)" if code else name + "_words ="
    words = re.search(start + r" \[([^]]*)\]", text).group(1)
    words = [it.strip()[2:] for it in words.split(",")]
    filled = {place + number for place in places[name] for number in range(UNFILLED)}
    same = len(words) == len(found[name]) and all(
        mine == (NOP if at in filled else its) for at, (mine, its) in enumerate(zip(found[name], words)))
    good &= same
    print("%s: %d words, %s" % (name, len(words), "the same" if same else "OTHERS: " + " ".join(found[name])))
sys.exit(not good)
