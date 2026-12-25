#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""Tests of the model of Arm's memory order with bytes and sizes, on random small programs.

    python3 -I bytes.py --antt ANTT --work DIR [--cases N] [--programs N] [--seed N]
                        [--only copy|theorem|model]

DIR is a new folder for what this writes. In turn:

1. `bytes.cpp` compares its copy of `Promising.antt` with Arm's axioms, and Arm's axioms with the
   theorem's claim. Then it makes changes to the copy, and leaves out premises of the claim. Each must
   be noticed.
2. AnTT evaluates `execute` of `Promising.antt` itself, on random threads and memories, with `ends` of
   `Examples/Listing.antt`. The ends must be those of the copy, also in cases that are picked because
   a change to the copy gives them other ends.

This is a test, not a proof: that `Promising.antt` allows what Arm allows is not proved.
"""

import argparse
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from run import chain, numbers, read_normal_form, run  # noqa: E402

LIBRARY = os.path.join(HERE, "..", "bytes")
STD = os.path.join(HERE, "..", "..", "..", "antt", "lib")
BATCH = 200
REGISTERS = 14

THREE = "threads=3 accesses=6 most=3"
SHAPED = "shaped=1"
PARTS = "shaped=1 misaligned=60 paired=40 fenced=40"
CHOICES = "shaped=1 chosen=70 fenced=40"
CHAINS = "shaped=2"
EIGHT = "shaped=1 eight=1"
PLAIN = ("words=2 loaded=70 guarded=0 ldr=2 ldar=0 ldapr=0 str=3 stlr=0 casal=0 swpal=0 ldaddal=0 "
         "accesses=5 most=3 fenced=0 paired=0 misaligned=0 one=1 two=0 four=0")
# Where a change to the copy shows, if not in `PARTS`.
NOTICED = {14: PLAIN, 15: "shaped=1 waits=0 casal=6",
           20: "shaped=1 ldapr=6", 23: "ldapr=6 ldar=4 stlr=4 swpal=3 fenced=60",
           25: CHAINS, 26: CHAINS, 27: CHAINS, 28: CHOICES, 29: CHOICES}
CHANGES = range(1, 30)

HEAD = """from ByteOrder.Examples.Listing use ends
from ByteOrder.Language use
    Instruction, Operand, Program, Write, acquires, acquires_pc, choose, compute, fence, full, jump, load,
    loads, plain, releases, store, stores, update
from ByteOrder.Promising use Memory, Message, Views, first_views
from Prim.Native.Nat use suc, zero, ℕ, ◌%◌, ◌+◌
from native.Bool use eqb
from std.Bool use cond, false
from std.List use List, [], ◌∷◌
from std.Option use none, some

abbrev no_message : Message
no_message = record { by = 99; write = record { at = 0; bytes = 0; value = 0; is_call = false } }

abbrev sent : (by at bytes value : ℕ) → Message
sent by at bytes value =
    record { by = by; write = record { at = at; bytes = bytes; value = value; is_call = false } }

abbrev nth_message : List Message → ℕ → Message
nth_message [] _ = no_message
nth_message (first ∷ _) zero = first
nth_message (_ ∷ rest) (suc time) = nth_message rest time

abbrev size : List Message → ℕ
size [] = 0
size (_ ∷ rest) = suc (size rest)

abbrev shown : List Views → List (List ℕ)
shown [] = []
shown (s ∷ rest) = [ SHOWN, s.own.pc ] ∷ shown rest

abbrev one : (first : ℕ) → (ℕ → ℕ) → Operand
one first gives = record {
  uses = [ first ];
  gives = λ values. elim values [ a ∷ [] ↦ gives a | _ ↦ 0 ];
}

abbrev two : (first second : ℕ) → (ℕ → ℕ → ℕ) → Operand
two first second gives = record {
  uses = [ first, second ];
  gives = λ values. elim values [ a ∷ b ∷ [] ↦ gives a b | _ ↦ 0 ];
}

abbrev try : ℕ → (registers : ℕ → ℕ) → List Message → List Instruction → List (List ℕ)
try id registers those code =
    let memory : Memory = record {
      length = size those;
      message = nth_message (no_message ∷ those);
      start = λ _. 0;
    } in
    let program : Program = record {
      count = 9;
      code = λ _ _. none;
      memory = λ _. 0;
      starts_at = λ _. 0;
      registers = λ _. registers;
    } in
    shown (ends memory id code 30 (first_views program id))
""".replace("SHOWN", ", ".join(f"s.own.registers {r}" for r in range(REGISTERS)))

FUNCTIONS = ["a", "cond (eqb a b) 1 0", "(a + b) % 4294967296", "cond (eqb a b) 0 1", "0", "b", "a"]
LOADS = ["plain", "acquires", "acquires_pc"]
FENCES = ["full", "loads", "stores"]


def table(values):
    text = "0"
    for index, value in reversed(list(enumerate(values))):
        if value:
            text = f"(cond (eqb n {index}) {value} {text})"
    return f"(λ n. {text})"


def instruction(pc, text):
    kind, how, into, size, base, offset, first, second, f, target = numbers(text)
    at = f"(one {base} λ a. a + {offset})"
    low = 256 ** size if size else 1
    if kind == 0:
        return f"load {LOADS[how]} {into} {size} {at}"
    if kind == 1:
        return f"store {['plain', 'releases'][how]} {size} {at} (one {first} λ a. a % {low})"
    if kind == 2 and how == 0:
        return (f"update {into} {size} {at} [ {first}, {second} ] λ found values. elim values "
                f"[ a ∷ b ∷ [] ↦ cond (eqb found (a % {low})) (some (b % {low})) none | _ ↦ none ]")
    if kind == 2:
        new = f"a % {low}" if how == 1 else f"(found + a) % {low}"
        return (f"update {into} {size} {at} [ {first} ] λ found values. elim values "
                f"[ a ∷ [] ↦ some ({new}) | _ ↦ none ]")
    if kind == 3:
        return f"fence {FENCES[how]}"
    if kind == 4:
        return f"compute {into} (two {first} {second} λ a b. {FUNCTIONS[f]})"
    if kind == 6:
        return (f"choose {into} (one {first} λ a. a) "
                f"λ by. one (cond (eqb by 0) {base} {second}) λ a. a")
    return f"jump (one {first} λ a. cond (eqb a 0) {pc + 1} {target})"


class Tests:
    def __init__(self, options):
        self.antt = os.path.abspath(options.antt)
        self.work = os.path.abspath(options.work)
        self.cases = options.cases
        self.programs = options.programs
        self.seed = options.seed
        self.failures = 0
        os.makedirs(os.path.join(self.work, "src"))
        self.bytes = os.path.join(self.work, "bytes")
        subprocess.run(["c++", "-O2", "-std=c++17", "-o", self.bytes, os.path.join(HERE, "bytes.cpp")],
                       check=True)
        mounts = {"std": STD, "native": os.path.join(STD, "native"), "ByteOrder": LIBRARY}
        with open(os.path.join(self.work, "antt-project.json"), "w") as out:
            json.dump({"name": "ByteCases", "native-extensions": ["nat"],
                       "mounts": {name: os.path.realpath(path) for name, path in mounts.items()}}, out)
        with open(os.path.join(self.work, "src", "Lib.antt"), "w") as out:
            out.write("pub mod Cases\n")
        self.environment = dict(os.environ, ANTT_CACHE_DIR=os.path.join(self.work, "cache"))

    def judge(self, what, differ, should_differ):
        good = (differ > 0) == should_differ
        self.failures += not good
        print(f"{'ok  ' if good else 'FAIL'} {what}: {differ} differ"
              f"{', and some must' if should_differ else ''}", flush=True)

    def compare(self, mode, settings, should_differ=False, programs=None):
        # A change may need another seed to show.
        for seed in range(self.seed, self.seed + (4 if should_differ else 1)):
            done = run([self.bytes, mode, f"programs={programs or self.programs}", f"seed={seed}"]
                       + settings.split())
            found = re.search(r"compared (\d+), with several ends (\d+), wrong (\d+)", done.stdout)
            if not found:
                sys.exit(done.stdout + done.stderr)
            if int(found[3]):
                break
        self.judge(f"{mode} {settings} ({found[1]} programs, {found[2]} with several ends)",
                   int(found[3]), should_differ)

    def ends_by_antt(self, cases):
        text = [HEAD]
        for number, line in enumerate(cases):
            thread, registers, messages, code, _ = (it.strip() for it in line.split("|"))
            those = ["sent " + " ".join(it.split(",")) for it in messages.split()]
            those_done = [instruction(pc, it) for pc, it in enumerate(code.split())]
            text.append(f"case_{number} : List (List ℕ)\nunfolding ends\n"
                        f"case_{number} = try {thread} {table(numbers(registers))} {chain(those)} "
                        f"{chain(['(' + it + ')' for it in those_done])}\n")
        names = [f"case_{number}" for number in range(len(cases))]
        text.append(f"all_cases : List (List (List ℕ))\nunfolding {' '.join(names)}\n"
                    f"all_cases = [ {', '.join(names)} ]\n")
        path = os.path.join(self.work, "src", "Cases.antt")
        with open(path, "w") as out:
            out.write("\n".join(text))
        for command in [["check", "-j", "4", path], ["nf", "--whole", path, "all_cases"]]:
            done = run([self.antt] + command, env=self.environment)
            if done.returncode:
                sys.exit(done.stdout[:3000] + done.stderr[:3000])
        found = read_normal_form(done.stdout)
        if len(found) != len(cases):
            sys.exit(f"{len(found)} results for {len(cases)} cases")
        return [{tuple(end) for end in ends} for ends in found]

    def evaluate(self, settings, cases, programs):
        # The model leaves out the rules that `hazard` and `picks` add to the copy.
        done = run([self.bytes, "cases", "hazard=0", "picks=0", f"programs={programs}", f"most_cases={cases}",
                    f"seed={self.seed}"] + settings.split(), check=True)
        lines = done.stdout.splitlines()[:cases]
        expected = [{tuple(numbers(it)) for it in line.split("|")[-1].split()} for line in lines]
        found = []
        for first in range(0, len(lines), BATCH):
            found += self.ends_by_antt(lines[first:first + BATCH])
        differ = sum(ends != those for ends, those in zip(found, expected))
        several = sum(len(those) > 1 for those in expected)
        self.judge(f"evaluated {settings} ({len(lines)} cases, {sum(map(bool, expected))} with an end, "
                   f"{several} with several)", differ if lines else 1, False)

    def test_copy(self):
        for settings in ["", THREE, SHAPED, PARTS, "words=2 " + THREE, "chosen=60", CHOICES, CHAINS,
                         EIGHT]:
            self.compare("axioms", settings)
        # Without a rule that the model leaves out, and for a processor that does more at once than the
        # model asks for, the model has to allow no less.
        for settings in ["hazard=0 " + SHAPED, "lse2=1 " + PARTS, "picks=0 " + CHOICES,
                         "picks=0 " + CHAINS]:
            self.compare("axioms", settings)
        for change in CHANGES:
            settings = NOTICED.get(change, PARTS)
            self.compare("axioms", f"change={change} {settings}", True, 200000 if change == 14 else None)

    def test_theorem(self):
        for settings in ["", THREE, SHAPED, PARTS, "chosen=60", CHOICES, EIGHT]:
            self.compare("theorem", settings, programs=self.programs * 10)
        # No program is known that needs the third premise on races. `Examples/Comparing.antt` has one for
        # each other premise, also for the one on exchanges, which random programs hardly find.
        for variant in ["no_unseen=1 " + SHAPED, "no_loads_alone=1"]:
            self.compare("theorem", variant, True, self.programs * 20)

    def test_model(self):
        for settings in ["", THREE, SHAPED, PARTS, "chosen=60", CHOICES, CHAINS, EIGHT]:
            self.evaluate(settings, self.cases, self.cases * 4)
        # Cases in which the copy with the change has other ends than without it.
        for change in CHANGES:
            self.evaluate(f"change={change} {NOTICED.get(change, PARTS)}", self.cases // 50,
                          200000 if change == 14 else 20000)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--antt", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--cases", type=int, default=1000)
    parser.add_argument("--programs", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--only", choices=["copy", "theorem", "model"])
    options = parser.parse_args()
    tests = Tests(options)
    for name in ["copy", "theorem", "model"]:
        if options.only in (None, name):
            getattr(tests, "test_" + name)()
    print("all as expected" if not tests.failures else f"{tests.failures} not as expected")
    sys.exit(1 if tests.failures else 0)
