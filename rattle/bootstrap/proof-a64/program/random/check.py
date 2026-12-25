#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""check.py OUT LIBRARY [FIRST [COUNT]]: builds upstream's random programs of MIR on a Mac with `build` and
`build_as_is` of bootstrap/proof-a64/program, and runs them. Each program holds a hash of what the interpreter prints
for it, and prints `y` if it computes the same; some abort then. A file shows that the checks behind the theorem accept
the program, so that the theorem says something of it. OUT, LIBRARY, RATTLE and ANTT are as for ../run/check.py, which
has to run first."""

import collections
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

OUT, LIBRARY = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
FIRST, COUNT = int((sys.argv[3:] + ["1000"])[0]), int((sys.argv[4:] + ["100"])[0])
JOBS, WRITER = int(os.environ.get("JOBS", "4")), OUT + "/random-writer"

subprocess.run([sys.executable, "bootstrap/darwin/build-target.py", "--level", "baseline", "--library", LIBRARY,
                "//bootstrap/proof-a64/program/random:random", WRITER], check=True, cwd=OUT + "/rattle")


def write(first, count, folder, way):
    done = subprocess.run([WRITER, str(first), str(count), folder, way], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True)
    return done.stdout + ("the build ended with %d for a seed from %d on\n" % (done.returncode, first)
                          if done.returncode else "")


def run(path):
    """What is wrong with a program, or nothing."""
    os.chmod(path, 0o755)
    try:
        done = subprocess.run([path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    except subprocess.TimeoutExpired:
        return "no end after 60 s"
    right = done.returncode in ((-4, -5) if path.endswith("-aborts") else (0,)) and done.stdout == b"y\n"
    return None if right else "status %d, output %r" % (done.returncode, done.stdout[:80])


wrong = 0
for way in ("whole", "kept"):
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(JOBS) as pool:
        step = 5
        said = "".join(pool.map(lambda at: write(at, min(step, FIRST + COUNT - at), folder, way),
                                range(FIRST, FIRST + COUNT, step)))
        names = sorted(os.listdir(folder))
        found = [(name, it) for name, it in zip(names, pool.map(lambda it: run(folder + "/" + it), names)) if it]
    reasons = collections.Counter(re.sub(r"\d+", "N", it.split(": ", 1)[-1]) for it in said.splitlines())
    for name, it in found[:10]:
        print("%s: %s" % (name, it))
    for reason, times in reasons.most_common(10):
        print("%5d  %s" % (times, reason[:200]))
    print("%s: %d files, of which %d abort as they should, %d are wrong" % (
        way, len(names), sum(it.endswith("-aborts") for it in names), len(found)))
    wrong += len(found) + (not names)
sys.exit(wrong > 0)
