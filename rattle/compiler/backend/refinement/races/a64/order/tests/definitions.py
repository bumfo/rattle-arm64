#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""definitions.py PROGRAM.. compares waits.py with the definitions that the proof uses. From each kind of word in the
programs, which are for the Mac, it makes some with x18, x30, sp or the zero register in each place, and has antt compute
for all of them whether they need a word before them, load x30 or read x18. The test fails if waits.py says less than
the definitions, or if it takes v18 for x18 in one of MOVES. It needs what bootstrap/proof-a64/check.sh writes to
build. ANTT is antt, and JOBS how many run at a time, 4 unless it is set. For a compiler it takes two minutes."""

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

# Words with register 18 that go between general and vector registers, or have vector registers alone. Of these waits.py
# has to say exactly which read x18.
MOVES = {
    0x9E66024C: "fmov x12, d18", 0x1E26024C: "fmov w12, s18", 0x9EAE024C: "fmov x12, v18.d[1]",
    0x9E67024C: "fmov d12, x18", 0x1E27024C: "fmov s12, w18", 0x9EAF024C: "fmov v12.d[1], x18",
    0x9E670192: "fmov d18, x12", 0x1E60424C: "fmov d12, d18",
    0x0E033E4C: "umov w12, v18.b[1]", 0x4E183E4C: "umov x12, v18.d[1]",
    0x4E0C2E4C: "smov x12, v18.s[1]", 0x0E062E4C: "smov w12, v18.h[1]",
    0x9E78024C: "fcvtzs x12, d18", 0x1E39024C: "fcvtzu w12, s18", 0x1E58F64C: "fcvtzs w12, d18, #3",
    0x9E64024C: "fcvtas x12, d18", 0x9E71024C: "fcvtmu x12, d18", 0x9E28024C: "fcvtps x12, s18",
    0x9E62024C: "scvtf d12, x18", 0x1E23024C: "ucvtf s12, w18", 0x9E42F64C: "scvtf d12, x18, #3",
    0x9E620192: "scvtf d18, x12",
    0x4E080E4C: "dup v12.2d, x18", 0x4E18064C: "dup v12.2d, v18.d[1]", 0x4E010D92: "dup v18.16b, w12",
    0x4E181E4C: "mov v12.d[1], x18", 0x6E18064C: "mov v12.d[1], v18.d[0]", 0x4E181D92: "mov v18.d[1], x12",
    0x1E6C2240: "fcmp d18, d12", 0x1E722A4C: "fadd d12, d18, d18",
    0xFD400192: "ldr d18, [x12]", 0xFD000192: "str d18, [x12]", 0x3D80024C: "str q12, [x18]",
    0x6D404592: "ldp d18, d17, [x12]", 0x4C407192: "ld1 {v18.16b}, [x12]", 0x4C40724C: "ld1 {v12.16b}, [x18]",
}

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
    return sorted(out | set(MOVES))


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
        if word in MOVES and pairs[2][1] and not pairs[2][2]:
            less.append((word, f"is {MOVES[word]}, which doesn't read x18"))
    for word, what in less[:20]:
        print(f"{word:08x} {what}, and waits.py doesn't say so")
    known = sum(answer != 8 for word, answer in zip(words, answers) if word in MOVES)
    print(f"{known} of {len(MOVES)} moves are in the model")
    print(f"{len(words)} words, {unknown} of them without an instruction in the model: "
          f"waits.py says less for {len(less)}, and more for {more}")
    return not less


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(0 if main(sys.argv[1:]) else 1)
