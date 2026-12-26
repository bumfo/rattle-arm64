#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""definitions.py PROGRAM.. compares waits.py with the definitions that the proof uses. From each kind of word in the
programs, which are for the Mac, it makes some with x18, x30, sp or the zero register in each place, and has antt compute
for all of them whether they need a word before them, load x30 or read x18. The test fails if waits.py says less than
the definitions. It needs what bootstrap/proof-a64/check.sh writes to build. ANTT is antt, and JOBS how many run at a
time, 4 unless it is set. For a compiler it takes two minutes."""

import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile

import waits

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, "../../../../../../.."))
ANTT = os.environ.get("ANTT", os.path.join(RATTLE, "../antt/target/release/antt"))
MANY = 3000

COMPUTED = """from A64.Encoding.Instruction use decode
from A64.Syntax.Instruction use Instruction
from Prim.Native.Nat use ℕ, ◌+◌, ◌*◌
from Rattle.assembler.specs.Aarch64.Waiting use leads, loads_link
from Rattle.assembler.specs.Aarch64.X18 use reads_x18
from std.Bool use Bool, cond
from std.List use List, [], ◌∷◌
from std.Option use Option, none, some

abbrev bit : Bool → ℕ
bit b = cond b 1 0

abbrev of_one : Option Instruction → ℕ
of_one (some i) = bit (leads none i) + 2 * bit (loads_link i) + 4 * bit (reads_x18 i)
of_one none = 8

unfoldable pub each : List ℕ → List ℕ
each [] = []
each (word ∷ rest) = of_one (decode word) ∷ each rest
"""


def words_of(programs):
    kinds = {}
    for path in programs:
        for word in sorted(set(waits.code_of(path)[1])):
            kinds.setdefault((word >> 21, word >> 10 & 63), word)
    out = set(kinds.values())
    for word in kinds.values():
        for shift in (0, 5, 10, 16):
            out |= {word & ~(31 << shift) | register << shift for register in (18, 30, 31)}
        out |= {word & ~1023 | base << 5 | 30 for base in (30, 31)}
    return sorted(out)


def computed(words, folder):
    with open(os.path.join(HERE, "antt-project.json")) as f:
        project = json.load(f)
    project["name"] = "Definitions"
    project["mounts"] = {name: os.path.normpath(os.path.join(HERE, path)) for name, path in project["mounts"].items()}
    parts = [words[i : i + MANY] for i in range(0, len(words), MANY)]
    os.mkdir(folder + "/src")
    texts = {"antt-project.json": json.dumps(project), "src/Computed.antt": COMPUTED,
             "src/Lib.antt": "pub mod Computed\n" + "".join("pub mod Part%d\n" % n for n in range(len(parts)))}
    for n, part in enumerate(parts):
        texts["src/Part%d.antt" % n] = (
            "from Definitions.Computed use each\nfrom Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌\n\n"
            "abbrev pub answer : List ℕ\nanswer = each [ %s ]\n" % ", ".join(map(str, part)))
    for name, text in texts.items():
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)

    def run(n):
        done = subprocess.run([ANTT, "nf", "--whole", "-j", "1", "src/Part%d.antt" % n, "answer"],
                              cwd=folder, capture_output=True, text=True)
        if done.returncode:
            sys.exit(done.stderr[-3000:])
        return [int(number) for number in re.findall(r"\d+", done.stdout)]

    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        answers = [answer for part in pool.map(run, range(len(parts))) for answer in part]
    assert len(answers) == len(words)
    return answers


def main(programs):
    words = words_of(programs)
    with tempfile.TemporaryDirectory() as folder:
        answers = computed(words, folder)
    less, more, unknown = [], 0, 0
    for word, answer in zip(words, answers):
        if answer == 8:
            unknown += 1
            continue
        # In each pair, whether there is something to look at: by waits.py, and by the definition.
        pairs = [("needs a word before it", waits.awaits(word)[0] != waits.ANYTHING, not answer & 1),
                 ("loads x30", waits.loads_link(word), bool(answer & 2)),
                 ("reads x18", 18 in waits.reads(word), bool(answer & 4))]
        less += [(word, what) for what, ours, theirs in pairs if theirs and not ours]
        more += sum(ours and not theirs for _, ours, theirs in pairs)
    for word, what in less[:20]:
        print(f"{word:08x} {what}, and waits.py doesn't say so")
    print(f"{len(words)} words, {unknown} of them without an instruction in the model: "
          f"waits.py says less for {len(less)}, and more for {more}")
    return not less


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(0 if main(sys.argv[1:]) else 1)
