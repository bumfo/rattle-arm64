#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""check.py OUT LIBRARY: builds and runs on a Mac the example of bootstrap/proof-a64/program, whose `main` calls a
generic function. That `build_example` gives a file shows that the theorem's premises hold together for this program,
for its contract says that they do whenever there is a file. The file has to end with status 42, and `build` has to
give the same one if a crate is added that `main` doesn't use. Two more programs have to end with status 42 too: their
`main` calls a function through the table that a static holds, which the start code has to make. One has a single static,
and the other 5,000. OUT is a folder that tree.sh made, LIBRARY has the standard library's outputs for build-target.py,
RATTLE is the compiler, and ANTT is antt."""

import os
import subprocess
import sys

OUT, LIBRARY = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
WRITER, FILES = OUT + "/example-writer", [OUT + "/example-of-program", OUT + "/example-of-static", OUT + "/example-of-statics"]

# The table routines, as bootstrap/steps.sh prints them.
LISTINGS = "compiler/backend/abi/tables/listings"
text = subprocess.run([os.environ["ANTT"], "nf", "--whole", "--no-cache",
                       "compiler/backend/abi/tables/assembly/src/Print.antt", "text"],
                      check=True, cwd=OUT + "/rattle", capture_output=True, text=True).stdout
os.makedirs(OUT + "/rattle/build/" + LISTINGS + "/src", exist_ok=True)
with open(OUT + "/rattle/build/" + LISTINGS + "/src/lib.rt", "w") as f:
    f.write(open(OUT + "/rattle/" + LISTINGS + "/line.rt").read() + text.replace('"', ""))

subprocess.run([sys.executable, "bootstrap/darwin/build-target.py", "--level", "baseline", "--library", LIBRARY,
                "//bootstrap/proof-a64/program/run:run", WRITER], check=True, cwd=OUT + "/rattle")
said = subprocess.run([WRITER, *FILES], check=True, capture_output=True, text=True).stdout.strip()
print(said)
if said != "written: true\nwithout what isn't used: true, with it: false\ntables in 1 statics: true\ntables in 5000 statics: true":
    sys.exit(1)
for file in FILES:
    os.chmod(file, 0o755)
    status = subprocess.run([file]).returncode
    print("%d bytes, status %d" % (os.path.getsize(file), status))
    if status != 42:
        sys.exit(1)
