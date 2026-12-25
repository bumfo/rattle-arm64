#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""Compares the axioms in `bytes.cpp` with herd7, which Arm's architects use for theirs.

    python3 -I herd.py --bin DIR --work DIR [--tests FOLDER ...] [--programs N] [--seed N] [--jobs N]

DIR of --bin holds herd7 and diy7 of herdtools7, 7.59 or later. DIR of --work is a new folder. Three
sources of programs, those outside of the language of `bytes.cpp` left out:

- random ones by `bytes litmus`, without misaligned accesses, and then with them. herd7's variant
  `unaligned` doesn't let a load take its bytes from several misaligned stores that overlap, so there
  herd7 may show less, but not more;
- the tests that diy7 makes, a generator that belongs to herd7;
- the tests in each FOLDER, such as `gen/tests` and `herd/tests/instructions/AArch64` in herd7's sources.
"""

import argparse
import collections
import concurrent.futures
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
REGISTERS = 14
SIZES = {"B": 1, "H": 2, "": 4}
LOADS = {"LDR": 0, "LDAR": 1, "LDAPR": 2}
STORES = {"STR": 0, "STLR": 1}
UPDATES = {"CASAL": 0, "SWPAL": 1, "LDADDAL": 2}
# DMB SY and DMB ISH differ only for processors that share no memory in the way of the inner domain.
FENCES = {"SY": 0, "ISH": 0, "LD": 1, "ISHLD": 1, "ST": 2, "ISHST": 2}
LOAD, STORE, UPDATE, FENCE, COMPUTE, CBNZ, CHOOSE = range(7)
FIRST, SUM, DIFFER, ZERO = 0, 2, 3, 4

# Cycles of herd7's edges. diy7 makes a test from each cycle that it can find.
FAMILIES = {
    "order": ["-nprocs", "2", "-size", "4", "-safe",
              "Rfe Fre Coe Rfi Fri PodRR PodRW PodWR PodWW DpAddrdR DpDatadW DpCtrldW DMB.ISHd** "
              "DMB.ISHLDdR* DMB.ISHSTdWW A L Q"],
    "updates": ["-nprocs", "2", "-size", "5", "-safe",
                "Rfe Fre Coe Rfi Fri PodRR PodRW PodWR PodWW DpAddrdR DpDatadW [A,Amo.Swp,L] "
                "[A,Amo.Cas,L] [A,Amo.LdAdd,L]"],
    "sizes": ["-nprocs", "2", "-size", "5", "-safe",
              "Rfe Fre Coe Rfi PodRR PodWW PosRR DpAddrdR w0 h0 h2 [A.h0,Amo.Swp,L.h0]"],
    "bytes": ["-nprocs", "2", "-size", "5", "-safe",
              "Rfe Fre Coe Rfi PodRR PodWW PosRR PosWW DMB.ISHdWW w0 b0 b1 L.w0 A.w0 Q.b1"],
    "choices": ["-nprocs", "2", "-size", "5", "-safe",
                "Rfe Fre Coe Rfi Fri PodRR PodRW PodWW DpAddrCseldR DpAddrCseldW DpDataCseldW DpDataCselsW "
                "DpCtrlCseldW DMB.ISHd** A L"],
    "threads": ["-nprocs", "3", "-size", "5", "-safe",
                "Rfe Fre Coe PodRR PodRW PodWW DpAddrdR DpDatadW L A"],
}


class Outside(Exception):
    """What the language of bytes.cpp doesn't have."""


class Thread:
    """One column of a test as numbers for `bytes read`."""

    def __init__(self, places):
        self.places = places
        self.number = {}
        self.start = [0] * REGISTERS
        self.next = 1  # Register 0 stays 0.
        self.code = []
        self.differ = None  # what holds whether the last CMP found a difference

    def fresh(self, value=0):
        if self.next == REGISTERS:
            raise Outside("registers")
        self.start[self.next] = value
        self.next += 1
        return self.next - 1

    def register(self, name):
        if name in ("WZR", "XZR"):
            return 0
        if not re.fullmatch(r"[WX]\d+", name):
            raise Outside(name)
        if name[1:] not in self.number:
            self.number[name[1:]] = self.fresh()
        return self.number[name[1:]]

    def add(self, kind, how=0, into=0, size=0, base=0, offset=0, first=0, second=0, f=0, target=0,
            joined=0):
        self.code.append([kind, how, into, size, base, offset, first, second, f, target, joined])

    def address(self, text):
        found = re.fullmatch(r"\[(X\d+)(?:,(?:#(\d+)|([WX]\d+)(?:,(?:SXTW|UXTW))?))?\]", text)
        if not found:
            raise Outside(text)
        base = self.register(found[1])
        if not found[3]:
            return base, int(found[2] or 0)
        whole = self.fresh()
        self.add(COMPUTE, into=whole, first=base, second=self.register(found[3]), f=SUM)
        return whole, 0

    def instruction(self, text, labels):
        name, _, rest = text.partition(" ")
        given = re.findall(r"\[[^\]]*\]|[^,\s]+", rest)
        of_size = re.fullmatch(r"(CASAL|SWPAL|LDADDAL|LDAR|LDAPR|STLR|LDR|STR)([BH]?)", name)
        if name == "DMB" and given[0] in FENCES:
            self.add(FENCE, FENCES[given[0]])
        elif of_size:
            if given[0][0] == "X":
                raise Outside("8 bytes")
            size = SIZES[of_size[2]]
            base, offset = self.address(given[-1])
            if of_size[1] in LOADS and len(given) == 2:
                self.add(LOAD, LOADS[of_size[1]], self.register(given[0]), size, base, offset)
            elif of_size[1] in STORES and len(given) == 2:
                self.add(STORE, STORES[of_size[1]], 0, size, base, offset, self.register(given[0]))
            elif of_size[1] == "CASAL":
                compared = self.register(given[0])
                self.add(UPDATE, 0, compared, size, base, offset, compared, self.register(given[1]))
            elif len(given) == 3:
                self.add(UPDATE, UPDATES[of_size[1]], self.register(given[1]), size, base, offset,
                         self.register(given[0]))
            else:
                raise Outside(text)
        elif name == "MOV" and given[1][0] == "#":
            self.add(COMPUTE, into=self.register(given[0]), first=self.fresh(int(given[1][1:], 0)))
        elif name == "MOV":
            self.add(COMPUTE, into=self.register(given[0]), first=self.register(given[1]))
        elif name == "EOR" and given[1] == given[2]:
            self.add(COMPUTE, into=self.register(given[0]), first=self.register(given[1]), f=ZERO)
        elif name == "ADD" and (len(given) == 3 or given[3:] in (["SXTW"], ["UXTW"])):
            second = (self.fresh(int(given[2][1:], 0)) if given[2][0] == "#"
                      else self.register(given[2]))
            self.add(COMPUTE, into=self.register(given[0]), first=self.register(given[1]),
                     second=second, f=SUM)
        elif name == "CMP" and len(given) == 2 and given[0][0] == "W":
            second = (self.fresh(int(given[1][1:], 0)) if given[1][0] == "#"
                      else self.register(given[1]))
            self.differ = self.fresh()
            self.add(COMPUTE, into=self.differ, first=self.register(given[0]), second=second, f=DIFFER)
        elif name in ("CSEL", "CSET") and self.differ and given[-1] in ("EQ", "NE"):
            both = [self.register(it) for it in given[1:3]] if name == "CSEL" else [self.fresh(1), 0]
            if given[-1] == "EQ":
                both.reverse()
            self.add(CHOOSE, into=self.register(given[0]), first=self.differ, second=both[0], base=both[1])
        elif name == "CBNZ" and len(given) == 2:
            self.add(CBNZ, first=self.register(given[0]), target=labels[given[1]])
        else:
            raise Outside(name)

    def text(self):
        return (" ".join(map(str, self.start)) + " | "
                + " ".join(" ".join(map(str, it)) for it in self.code))


class Test:
    """A litmus test, as `line` for `bytes read` and with the places that herd7 shows."""

    def __init__(self, text, memory):
        text = re.sub(r"\(\*.*?\*\)", "", text, flags=re.S)
        start, code = re.search(r"\{(.*?)\}(.*)", text, re.S).groups()
        code, _, condition = re.search(r"(.*?)\n\s*(locations|exists|forall|~|filter)(.*)", code,
                                       re.S).groups()
        lines = [line.strip().rstrip(";").split("|") for line in code.strip().splitlines()]
        shown = set(re.findall(r"\d+:X\d+|\[\w+\]|\b[xyz]\b", condition))
        self.sizes = {}
        columns = [[line[t].strip() if t < len(line) else "" for line in lines[1:]]
                   for t in range(len(lines[0]))]
        places = {}
        starts = []
        for it in start.replace("\n", " ").split(";"):
            it = it.strip()
            if not it:
                continue
            found = re.fullmatch(r"(?:(\w+)\s+)?(?:(\d+):X(\d+)|\[?(\w+)\]?)(?:\s*=\s*(\S+))?", it)
            if not found or found[4] and found[5] not in (None, "0", "0x0"):
                raise Outside("start")
            if found[1] and "64" in found[1]:
                raise Outside("8 bytes")
            if found[2]:
                starts.append((int(found[2]), found[3], found[5]))
        for _, _, value in starts:
            if value and re.fullmatch(r"[a-z]\w*", value) and value not in places:
                places[value] = 4 * len(places)
        if 4 * len(places) > memory or len(columns) > 4:
            raise Outside("places")
        self.places = places
        self.threads = [Thread(places) for _ in columns]
        for t, name, value in starts:
            it = self.threads[t]
            it.start[it.register("X" + name)] = (places[value] if value in places
                                                 else int(value or "0", 0) % 2 ** 32)
        for thread, column in zip(self.threads, columns):
            self.read_code(thread, [it for it in column if it])
        self.shown = sorted(it.strip("[]") for it in shown)
        if any(":" not in it and it not in places for it in self.shown):
            raise Outside("shown")
        self.line = " | ".join(it.text() for it in self.threads)

    @staticmethod
    def read_code(thread, column):
        # The targets are known only when all is read: an instruction can become two.
        labels = collections.defaultdict(lambda: None)
        code = []
        for it in column:
            while (found := re.match(r"(\w+):\s*", it)):
                code.append((found[1], None))
                it = it[found.end():]
            if it:
                code.append((None, it))
        jumps = []
        for label, it in code:
            if label:
                labels[label] = len(thread.code)
                continue
            is_jump = it.startswith("CBNZ")
            thread.instruction(it, collections.defaultdict(int))
            if is_jump:
                jumps.append((len(thread.code) - 1, it.split(",")[1].strip()))
        for at, label in jumps:
            if labels[label] is None or labels[label] <= at:
                raise Outside("loop")
            thread.code[at][9] = labels[label]

    def states(self, ends, memory):
        """The ends by `bytes read`, as herd7 shows them."""
        found = set()
        for end in ends:
            state = []
            for it in self.shown:
                if ":" in it:
                    t, name = it.split(":X")
                    number = self.threads[int(t)].number.get(name)
                    value = 0 if number is None else end[memory + int(t) * (REGISTERS + 1) + number]
                else:
                    at = self.places[it]
                    value = sum(end[at + k] << 8 * k for k in range(4))
                state.append((it, value))
            found.add(tuple(state))
        return found


def by_herd(herd, path, options, shown=None):
    """The states that herd7 finds, or None if it refuses the test."""
    try:
        done = subprocess.run([herd] + options + [path], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return None
    if "\nObservation" not in done.stdout or "Warning" in done.stdout:
        return None
    states = set()
    for line in done.stdout.splitlines():
        if re.match(r"(\d+:X\d+|\[\w+\]|\w+\[\d+\])=", line):
            state = [it.strip().split("=") for it in line.split(";") if it.strip()]
            state = [(re.sub(r"^\[(\w+)\]$", r"\1", name), value) for name, value in state]
            # Tests by `bytes litmus` have registers and an `x` of 8 bytes.
            states.add(tuple(sorted((name, int(value, 0) % 2 ** (32 if shown else 64))
                                    for name, value in state)))
    return states


class Comparison:
    def __init__(self, options):
        self.herd = os.path.join(os.path.abspath(options.bin), "herd7")
        self.diy = os.path.join(os.path.abspath(options.bin), "diy7")
        self.work = os.path.abspath(options.work)
        self.options = options
        self.failures = 0
        os.makedirs(self.work)
        for memory in [8, 12]:
            subprocess.run(["c++", "-O2", "-std=c++17", f"-DMEMORY_SIZE={memory}", "-o",
                            os.path.join(self.work, f"bytes{memory}"), os.path.join(HERE, "bytes.cpp")],
                           check=True)

    def judge(self, what, paths, answer, may_show_less=False):
        counts = collections.Counter()
        with concurrent.futures.ThreadPoolExecutor(self.options.jobs) as pool:
            for path, result in zip(paths, pool.map(answer, paths)):
                if isinstance(result, str):
                    counts[result] += 1
                    continue
                ours, herds = result
                verdict = ("the same" if ours == herds
                           else "fewer by herd7" if herds < ours else "different")
                counts[verdict] += 1
                counts["the same, with several ends"] += verdict == "the same" and len(ours) > 1
                if verdict != "the same" and not (may_show_less and herds < ours):
                    self.failures += 1
                    print(f"FAIL {path}: {verdict}", flush=True)
        print(f"{what}: {len(paths)} tests; "
              + ", ".join(f"{count} {name}" for name, count in sorted(counts.items())), flush=True)

    def random(self, name, settings, may_show_less=False):
        folder = os.path.join(self.work, name)
        os.makedirs(folder)
        subprocess.run([os.path.join(self.work, "bytes8"), "litmus", f"programs={self.options.programs}",
                        f"seed={self.options.seed}"] + settings.split() + [folder], check=True,
                       stdout=subprocess.DEVNULL)

        def answer(path):
            herds = by_herd(self.herd, path, ["-machsize", "byte", "-variant", "mixed,unaligned"])
            if herds is None:
                return "refused by herd7"
            with open(path.replace(".litmus", ".ends")) as lines:
                ours = {tuple(sorted((it.strip().split("=")[0].strip("[]"), int(it.split("=")[1]))
                                     for it in line.split(";") if it.strip())) for line in lines}
            return ours, herds

        self.judge(f"random, {settings}", litmus_tests(folder), answer, may_show_less)

    def given(self, what, paths):
        """Tests in herd7's own form."""

        def answer(path):
            with open(path, encoding="utf-8", errors="replace") as text:
                text = text.read()
            for memory in [8, 12]:
                try:
                    test = Test(text, memory)
                    break
                except Outside as why:
                    if str(why) != "places" or memory == 12:
                        return "outside of the language"
                except (AttributeError, IndexError, KeyError, ValueError):
                    return "not read"
            try:
                done = subprocess.run([os.path.join(self.work, f"bytes{memory}"), "read",
                                       "most_paths=100000", "most_candidates=100000000"],
                                      input=f"it | {test.line}\n", capture_output=True, text=True,
                                      timeout=300)
            except subprocess.TimeoutExpired:
                return "too large"
            if "too large" in done.stdout:
                return "too large"
            ends = [tuple(map(int, it.split(","))) for it in done.stdout.split("|")[1].split()]
            herds = by_herd(self.herd, path, ["-variant", "mixed"], test.shown)
            if herds is None:
                return "refused by herd7"
            return test.states(ends, memory), herds

        self.judge(what, paths, answer)

    def made(self, name, settings):
        folder = os.path.join(self.work, "made_" + name)
        os.makedirs(folder)
        subprocess.run([self.diy, "-arch", "AArch64", "-variant", "fullmixed", "-metadata", "false",
                        "-oneloc", "-mode", "free"] + settings, cwd=folder, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.given(f"by diy7, {name}", litmus_tests(folder))

    def all(self):
        self.random("aligned", "misaligned=0")
        self.random("shaped", "shaped=1 misaligned=0 fenced=40 paired=40")
        # Here no address depends on the register that a CASAL compares with.
        self.random("compares", "waits=0 casal=8 loaded=70 misaligned=0")
        self.random("choices", "chosen=60 waits=0 misaligned=0")
        self.random("shaped_choices", "shaped=1 chosen=70 fenced=40 misaligned=0")
        self.random("chains", "shaped=2")
        self.random("eight", "shaped=1 eight=1 misaligned=0 fenced=40")
        self.random("misaligned", "shaped=1 misaligned=60 paired=40", True)
        for name, settings in FAMILIES.items():
            self.made(name, settings)
        for folder in self.options.tests:
            self.given(f"in {os.path.basename(os.path.abspath(folder))}", litmus_tests(folder))
        return self.failures


def litmus_tests(folder):
    return sorted(os.path.join(at, name) for at, _, names in os.walk(folder) for name in names
                  if name.endswith(".litmus"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bin", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--tests", nargs="*", default=[])
    parser.add_argument("--programs", type=int, default=500)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    failures = Comparison(parser.parse_args()).all()
    print("all as expected" if not failures else f"{failures} not as expected")
    sys.exit(1 if failures else 0)
