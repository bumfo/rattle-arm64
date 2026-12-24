#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""Tests of the model of Arm's memory order on random small programs.

    python3 -I run.py --antt ANTT --work DIR [--cases N] [--seed N]

DIR is a new folder for what this writes. In turn:

1. `orders.cpp` compares its copy of `Promising.antt` with Arm's axioms, and Arm's axioms with the
   theorem's claim. Then it makes changes to the copy, and variants of the claim. Each must be noticed.
2. AnTT evaluates `ends` of `Examples/Listing.antt`, which has exactly the steps of `Executes`, on
   random threads and memories. The ends must be those of the copy. With changes to the copy they must
   differ.

This is a test, not a proof: that `Promising.antt` allows what Arm allows is not proved.
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIBRARY = os.path.join(HERE, "..", "antt")
STD = os.path.join(HERE, "..", "..", "..", "antt", "lib")
BATCH = 300

PLAIN = "loaded=65 guarded=0 ldr=1 ldar=0 str=1 stlr=0 casal=0 accesses=5 most=3"
EXCHANGES = ("waits=0 threads=3 accesses=6 most=3 loaded=0 guarded=0 ldr=3 ldar=0 str=1 stlr=0 "
             "casal=3")
THREE = "threads=3 accesses=6 most=3"
FOUR = "threads=4 accesses=6 most=2"

HEAD = """from A64Order.Examples.Listing use ends
from A64Order.Language use Instruction, Program, casal, cbnz, compute, ldar, ldr, stlr, str
from A64Order.Promising use Memory, Message, Views, first_views
from Prim.Native.Nat use suc, zero, ℕ, ◌%◌, ◌+◌
from native.Bool use eqb
from std.Bool use cond
from std.List use List, [], ◌∷◌

abbrev nth_message : List Message → ℕ → Message
nth_message [] _ = record { by = 99; at = 99; value = 99 }
nth_message (first ∷ _) zero = first
nth_message (_ ∷ rest) (suc time) = nth_message rest time

abbrev size : List Message → ℕ
size [] = 0
size (_ ∷ rest) = suc (size rest)

abbrev shown : List Views → List (List ℕ)
shown [] = []
shown (s ∷ rest) = [ REGISTERS, s.own.pc ] ∷ shown rest

abbrev try : ℕ → (start registers : ℕ → ℕ) → List Message → List Instruction → List (List ℕ)
try id start registers those code =
    let none : Message = record { by = 99; at = 99; value = 99 } in
    let memory : Memory = record { length = size those; message = nth_message (none ∷ those); start = start } in
    let program : Program = record { code = []; memory = start; registers = λ _. registers } in
    shown (ends memory id code 20 (first_views program id))
""".replace("REGISTERS", ", ".join(f"s.own.registers {r}" for r in range(12)))

FUNCTIONS = ["(λ x _. x)", "(λ x y. cond (eqb x y) 1 0)", "(λ x y. (x + y) % 3)",
             "(λ x y. cond (eqb x y) 0 1)", "(λ _ _. 0)", "(λ _ y. y)"]


def numbers(text):
    return [int(it) for it in text.replace(",", " ").split()]


def instruction(text):
    kind, a, b, c, d = numbers(text)
    if kind == 5:
        return f"compute {a} {FUNCTIONS[b]} {c} {d}"
    return [f"ldr {a} {b}", f"ldar {a} {b}", f"str {a} {b}", f"stlr {a} {b}", f"casal {a} {b} {c}",
            "", f"cbnz {a} {b}"][kind]


def table(values):
    text = "0"
    for index, value in reversed(list(enumerate(values))):
        if value:
            text = f"(cond (eqb n {index}) {value} {text})"
    return f"(λ n. {text})"


def chain(items):
    return "(" + " ∷ ".join(items + ["[]"]) + ")"


def read_normal_form(text):
    """The nested lists of numbers in `(1 ∷ 2 ∷ []) ∷ []`."""
    tokens = re.findall(r"[()\[\]∷,]|\d+", text)
    place = 0

    def item():
        nonlocal place
        token = tokens[place]
        place += 1
        if token == "(":
            it = whole()
            place += 1
            return it
        if token == "[":
            items = []
            while tokens[place] != "]":
                items.append(whole())
                place += tokens[place] == ","
            place += 1
            return items
        return int(token)

    def whole():
        nonlocal place
        items = [item()]
        while place < len(tokens) and tokens[place] == "∷":
            place += 1
            items.append(item())
        return items[0] if len(items) == 1 else items[:-1] + items[-1]

    return whole()


def run(command, **more):
    return subprocess.run(command, capture_output=True, text=True, **more)


class Tests:
    def __init__(self, options):
        self.antt = os.path.abspath(options.antt)
        self.work = os.path.abspath(options.work)
        self.cases = options.cases
        self.seed = options.seed
        self.failures = 0
        os.makedirs(os.path.join(self.work, "src"))
        self.orders = os.path.join(self.work, "orders")
        subprocess.run(["c++", "-O2", "-std=c++17", "-o", self.orders,
                        os.path.join(HERE, "orders.cpp")], check=True)
        mounts = {"std": STD, "native": os.path.join(STD, "native"), "A64Order": LIBRARY}
        with open(os.path.join(self.work, "antt-project.json"), "w") as out:
            json.dump({"name": "OrderCases", "native-extensions": ["nat"],
                       "mounts": {name: os.path.realpath(path) for name, path in mounts.items()}}, out)
        with open(os.path.join(self.work, "src", "Lib.antt"), "w") as out:
            out.write("pub mod Cases\n")
        self.environment = dict(os.environ, ANTT_CACHE_DIR=os.path.join(self.work, "cache"))

    def judge(self, what, differ, should_differ):
        good = (differ > 0) == should_differ
        self.failures += not good
        print(f"{'ok  ' if good else 'FAIL'} {what}: {differ} differ"
              f"{', and some must' if should_differ else ''}", flush=True)

    def compare(self, mode, settings, should_differ=False, programs=100000):
        done = run([self.orders, mode, f"programs={programs}", f"seed={self.seed}"] + settings.split())
        found = re.search(r"compared (\d+), with several ends (\d+), wrong (\d+)", done.stdout)
        if not found:
            sys.exit(done.stdout + done.stderr)
        self.judge(f"{mode} {settings} ({found[1]} programs, {found[2]} with several ends)",
                   int(found[3]), should_differ)

    def ends_by_antt(self, cases):
        text = [HEAD]
        for number, line in enumerate(cases):
            thread, start, registers, messages, code, _ = (it.strip() for it in line.split("|"))
            those = ["record { by = %d; at = %d; value = %d }" % tuple(numbers(it))
                     for it in messages.split()]
            text.append(f"case_{number} : List (List ℕ)\nunfolding ends\n"
                        f"case_{number} = try {thread} {table(numbers(start))} "
                        f"{table(numbers(registers))} {chain(those)} "
                        f"{chain([instruction(it) for it in code.split()])}\n")
        names = [f"case_{number}" for number in range(len(cases))]
        text.append(f"all_cases : List (List (List ℕ))\nunfolding {' '.join(names)}\n"
                    f"all_cases = [ {', '.join(names)} ]\n")
        path = os.path.join(self.work, "src", "Cases.antt")
        with open(path, "w") as out:
            out.write("\n".join(text))
        for command in [["check", "-j", "6", path], ["nf", "--whole", path, "all_cases"]]:
            done = run([self.antt] + command, env=self.environment)
            if done.returncode:
                sys.exit(done.stdout[:3000] + done.stderr[:3000])
        found = read_normal_form(done.stdout)
        if len(found) != len(cases):
            sys.exit(f"{len(found)} results for {len(cases)} cases")
        return [{tuple(end) for end in ends} for ends in found]

    def evaluate(self, settings, should_differ=False):
        done = run([self.orders, "cases", f"programs={self.cases}", f"seed={self.seed}"]
                   + settings.split(), check=True)
        cases = done.stdout.splitlines()[:self.cases]
        expected = [{tuple(numbers(it)) for it in line.split("|")[-1].split()} for line in cases]
        found = []
        for first in range(0, len(cases), BATCH):
            found += self.ends_by_antt(cases[first:first + BATCH])
        differ = sum(ends != those for ends, those in zip(found, expected))
        with_ends = sum(len(those) > 0 for those in expected)
        several = sum(len(those) > 1 for those in expected)
        self.judge(f"evaluated {settings} ({len(cases)} cases, {with_ends} with an end, {several} with "
                   "several)", differ, should_differ)

    def all(self):
        for settings in ["", THREE, FOUR, PLAIN, EXCHANGES]:
            self.compare("axioms", settings)
        for change in range(1, 16):
            fitting = {14: " " + PLAIN, 15: " " + EXCHANGES}.get(change, "")
            # Change 14 shows in one program of 100,000.
            self.compare("axioms", f"change={change}{fitting}", True, 400000 if change == 14 else 100000)
        for settings in ["", THREE, FOUR, "guarded=80 loaded=60"]:
            self.compare("theorem", settings, programs=400000)
        for variant in ["only_plain_loads_race=1 guarded=60", "failing_exchange_drains=1 casal=8",
                        "stores_stay_in_order=1"]:
            self.compare("theorem", variant, True, 400000)
        for settings in ["", THREE, PLAIN, EXCHANGES]:
            self.evaluate(settings)
        for change in [1, 4, 6, 7, 8, 9, 12, 13]:
            self.evaluate(f"change={change}", True)
        self.evaluate(f"change=15 {EXCHANGES}", True)
        return self.failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--antt", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--cases", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=1)
    failures = Tests(parser.parse_args()).all()
    print("all as expected" if not failures else f"{failures} not as expected")
    sys.exit(1 if failures else 0)
