# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Writes litmus tests and runs herd7 on them. herd7 finds its library by the variable HERDLIB."""

import concurrent.futures
import os
import re
import subprocess

import hardware
import uses
import words


def test(name, start, threads, condition):
    """`threads` are lists of instructions."""
    rows = max(map(len, threads))
    columns = [thread + [""] * (rows - len(thread)) for thread in threads]
    head = " | ".join(f"P{i}" for i in range(len(threads)))
    return (f"AArch64 {name}\n{{ {start} }}\n {head} ;\n"
            + "".join(f" {' | '.join(row)} ;\n" for row in zip(*columns)) + condition + "\n")


def run(herd7, folder, tests, *options, seconds=10, part=50, jobs=4):
    """What herd7 prints for each test, by name. Tests that it refuses are left out, and those that take longer."""
    folder = os.path.join(folder, "litmus")
    os.makedirs(folder, exist_ok=True)

    def some(names):
        paths = [os.path.join(folder, f"{name}.litmus") for name in names]
        for name, path in zip(names, paths):
            with open(path, "w") as f:
                f.write(tests[name])
        command = [herd7, "-variant", "neon", "-timeout", str(seconds), *options]
        out = subprocess.run([*command, *paths], capture_output=True, text=True)
        found = re.findall(r"^Test (\S+) (.*?)^Hash=", out.stdout, re.M | re.S)
        for path in paths:
            os.remove(path)
        if "Fatal error" not in out.stderr or len(names) == 1:
            return found
        # A fault in herd7 ended it at one of the tests.
        return found + [x for name in names if name not in dict(found) for x in some([name])]

    names = list(tests)
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        parts = pool.map(some, (names[i:i + part] for i in range(0, len(names), part)))
        found = dict(found for part in parts for found in part)
    if tests and not found:
        raise SystemExit("herd7 has read no test. Is HERDLIB the folder with aarch64.cat?")
    return found


def observation(printed):
    """Always, Sometimes or Never."""
    return re.search(r"^Observation \S+ (\S+)", printed, re.M)[1]


def states(printed):
    """The final states, each a mapping from the names of registers and places to numbers."""
    count, lines = re.search(r"^States (\d+)\n(.*)", printed, re.M | re.S).groups()
    return [{name.strip("[]"): int(value) for name, value in re.findall(r"(\S+?)=(-?\d+);", line)} for line in lines.split("\n")[:int(count)]]


class Instructions:
    """The requests and uses of instructions, given as text for clang. `ask` for all of them first."""
    def __init__(self, folder):
        self.folder, self.known = folder, {}

    def ask(self, texts, flags=0):
        texts = sorted(set(texts) - set(self.known))
        found = words.assemble(self.folder, texts)
        for text, word, one in zip(texts, found, uses.uses_of(self.folder, [(w, flags) for w in found])):
            assert one is not None, text
            self.known[text] = [kind for kind, _ in hardware.requests(word)], uses.plain(one)
