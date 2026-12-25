#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares what the kinds of requests order with herd7, on small programs of two to four threads.
Usage: kinds.py FOLDER HERD7 [N [SEED [SECONDS]]], with N random programs, on each of which herd7 may take SECONDS.

Each program is given to herd7 as text. The script takes the requests and `uses` of the same instructions from the model
and finds all final states by Arm's rules (axioms.py). Both must have the same ones. First, there are two accesses in
one thread, of each two kinds and with everything between them that could order them, while another thread looks at both
in four ways. Then there are two accesses with a third one between them, to a place of its own, which orders them if it
acquires or releases. Then there are random programs, most of the shapes in which order shows. Others have accesses to one
place.

A mistake in a kind, such as an LDAPR that waits for earlier stores like LDAR, must give other states in some program."""

import random
import sys

import axioms
import litmus
from axioms import ACQUIRE, ACQUIRE_PC, ALL, FAILED, INSTRUCTIONS, LOAD, LOADS, RELEASE, STORE, STORES, UPDATE, Kind

# {t} is for what is loaded, {v} has the number to store, and {a} the address. Then: what is in {t} before, what is
# stored, with v for {v}, and whether the program shows what was loaded.
ACCESSES = {
    "ldr": ("ldr w{t}, [x{a}]", 0, None, True),
    "ldar": ("ldar w{t}, [x{a}]", 0, None, True),
    "ldapr": ("ldapr w{t}, [x{a}]", 0, None, True),
    "str": ("str w{v}, [x{a}]", 0, lambda v: v, False),
    "stlr": ("stlr w{v}, [x{a}]", 0, lambda v: v, False),
    "cas": ("casal w{t}, w{v}, [x{a}]", 0, lambda v: lambda old: v if old == 0 else None, True),
    "failing cas": ("casal w{t}, w{v}, [x{a}]", 999, lambda v: lambda old: None, True),
    "swp": ("swpal w{v}, w{t}, [x{a}]", 0, lambda v: lambda old: v, True),
    "ldadd": ("ldaddal w{v}, w{t}, [x{a}]", 0, lambda v: lambda old: old + v, True),
    # What it loads is overwritten.
    "unused ldadd": ("ldaddal w{v}, w{t}, [x{a}]", 0, lambda v: lambda old: old + v, False),
}
# Loads that only order.
INTO_ZERO = {f"{name} wzr": (f"{name} wzr, [x{{a}}]", 0, None, False) for name in ("ldr", "ldar", "ldapr")}
# With the zero register for what is loaded, they don't acquire. The model is silent on them, since no request says that.
WITHOUT_RESULT = {
    "swp wzr": ("swpal w{v}, wzr, [x{a}]", 0, lambda v: lambda old: v, False),
    "ldadd wzr": ("ldaddal w{v}, wzr, [x{a}]", 0, lambda v: lambda old: old + v, False),
}
BARRIERS = {"dmb ish": ALL, "dmb ishld": LOADS, "dmb ishst": STORES, "isb": INSTRUCTIONS}
CHOICE = ["cmp w{t}, #0"]
# Instructions between two accesses. {t} has what the first loaded, and {v} and {a} belong to the second. {z} is free.
LINKS = {
    "nothing": [],
    **{name: [name] for name in BARRIERS},
    "address": ["eor w{z}, w{t}, w{t}", "add x{a}, x{a}, w{z}, uxtw"],
    "data": ["eor w{z}, w{t}, w{t}", "add w{v}, w{v}, w{z}"],
    "control": ["cbz w{t}, #4"],
    "control, isb": ["cbz w{t}, #4", "isb"],
    "address, isb": ["eor w{z}, w{t}, w{t}", "ldr w{z}, [x{u}, w{z}, uxtw]", "isb"],
    "chosen address": [*CHOICE, "csel x{a}, x{a}, x{a}, eq"],
    "chosen data": [*CHOICE, "csel w{v}, w{v}, w{v}, eq"],
    "chosen control": [*CHOICE, "csel w{z}, w{v}, w{v}, eq", "cbz w{z}, #4"],
    "chosen control, isb": [*CHOICE, "csel w{z}, w{v}, w{v}, eq", "cbz w{z}, #4", "isb"],
}
# Whether the load of an update that stores waits for an earlier STLR, as with LDAR, or doesn't, as with LDAPR, makes no
# difference: its store waits, and no other store comes between the two.
MISTAKES = {
    "ldr acquires": {LOAD: axioms.KINDS[ACQUIRE_PC]},
    "ldar is ldr": {ACQUIRE: axioms.KINDS[LOAD]},
    "ldar is ldapr": {ACQUIRE: axioms.KINDS[ACQUIRE_PC]},
    "ldapr is ldr": {ACQUIRE_PC: axioms.KINDS[LOAD]},
    "ldapr is ldar": {ACQUIRE_PC: axioms.KINDS[ACQUIRE]},
    "str releases": {STORE: axioms.KINDS[RELEASE]},
    "stlr is str": {RELEASE: axioms.KINDS[STORE]},
    "update only acquires": {UPDATE: Kind(reads=True, writes=True, acquires=True, waits=True)},
    "update only releases": {UPDATE: Kind(reads=True, writes=True, releases=True)},
    "failing update is ldr": {FAILED: axioms.KINDS[LOAD]},
    "failing update is ldapr": {FAILED: axioms.KINDS[ACQUIRE_PC]},
    "failing update releases": {FAILED: Kind(reads=True, acquires=True, waits=True, releases=True)},
    "dmb ishld is dmb ish": {LOADS: ALL},
    "dmb ishld is isb": {LOADS: INSTRUCTIONS},
    "dmb ishst is dmb ish": {STORES: ALL},
    "dmb ishst is isb": {STORES: INSTRUCTIONS},
    "dmb ish is dmb ishld": {ALL: LOADS},
    "isb is dmb ishld": {INSTRUCTIONS: LOADS},
    "isb is dmb ishst": {INSTRUCTIONS: STORES},
}


class Program:
    """Accesses (name, place) and links, for each thread."""
    def __init__(self, name, threads):
        self.name, self.threads = name, threads
        self.texts, self.items, self.start, self.shown = [], [], [], []
        labels = 0
        for p, thread in enumerate(threads):
            texts, items, last = [], [], None
            for n, (link, access, place) in enumerate(thread):
                # Registers 1 to 4 for what is loaded, 5 to 8 for numbers, 9 to 12 for addresses, 13 to 16 are free.
                now = {"t": 1 + n, "v": 5 + n, "a": 9 + n, "z": 13 + n, "u": 17}
                text, before, value, shown = {**ACCESSES, **INTO_ZERO, **WITHOUT_RESULT}[access]
                number = 1 << sum(map(len, threads[:p])) + n
                self.start += [f"{p}:X{now['a']}={place}", f"{p}:X{now['v']}={number}", f"{p}:X{now['t']}={before}"]
                for part in LINKS[link]:
                    part = part.format(**now | {"t": last})
                    texts.append(part)
                    items.append(part)
                    if part.startswith("ldr"):
                        items[-1] = part, f"u{p}", None, False
                        self.start.append(f"{p}:X17=u{p}")
                text = text.format(**now)
                texts.append(text)
                items.append((text, place, value and value(number), shown))
                if "unused" in access:
                    texts.append(f"mov w{now['t']}, #0")
                if shown:
                    self.shown.append(f"{p}:X{now['t']}")
                last = now["t"]
            for i, text in enumerate(texts):
                if text.startswith("cbz"):
                    labels += 1
                    texts[i] = text.replace("#4", f"L{labels}")
                    texts[i + 1] = f"L{labels}: {texts[i + 1]}"
            self.texts.append([text.upper() for text in texts])
            self.items.append(items)
        self.places = sorted({place for thread in threads for _, _, place in thread})

    def instructions(self):
        return [item if isinstance(item, str) else item[0] for items in self.items for item in items]

    def test(self):
        return litmus.test(self.name, "; ".join(self.start) + ";", self.texts,
                           f"locations [{' '.join(f'{x};' for x in self.shown + self.places)}]\nexists ([{self.places[0]}]=0)")

    def expected(self, known, kinds=axioms.KINDS):
        threads = []
        for items in self.items:
            thread = []
            for item in items:
                if isinstance(item, str):
                    requests, uses = known[item]
                    thread.append(requests[0] if requests else uses)
                else:
                    text, place, value, shown = item
                    (kind,), uses = known[text]
                    thread.append(axioms.Access(UPDATE if kind is None else kind, place, uses, value, shown))
            threads.append(thread)
        states, places = axioms.final_states(threads, kinds)
        order = [places.index(p) for p in self.places]
        return {(*loaded, *(memory[i] for i in order)) for loaded, memory in states}

    def seen(self, printed):
        return {tuple(s[x] for x in self.shown + self.places) for s in litmus.states(printed)}

    def __str__(self):
        return " || ".join("; ".join(thread) for thread in self.texts)


def fits(accesses, one, link, two):
    """Whether the link has the number loaded by the first access and the number stored by the second, if it needs them."""
    text = "".join(LINKS[link])
    return ("{t}" not in text or accesses[one][3]) and ("data" not in link or "{v}" in accesses[two][0])


def pairs(accesses):
    """Each two accesses with each link between them, and another thread that looks at both."""
    for one in accesses:
        for two in accesses:
            for link in LINKS:
                if not fits(accesses, one, link, two):
                    continue
                for first in ("ldr", "str"):
                    for second in ("ldr", "str"):
                        yield [[("nothing", first, "x"), ("dmb ish", second, "y")],
                               [("nothing", one, "y"), (link, two, "x")]]


def between():
    """Each access between two others."""
    for one in ("ldr", "str", "stlr"):
        for middle in ACCESSES | INTO_ZERO:
            for two in ("ldr", "str"):
                for first in ("ldr", "str"):
                    for second in ("ldr", "str"):
                        yield [[("nothing", first, "x"), ("dmb ish", second, "y")],
                               [("nothing", one, "y"), ("nothing", middle, "z"), ("nothing", two, "x")]]


# The places that each thread accesses.
SHAPES = [["xy", "yx"], ["xy", "xy"], ["xyx", "yx"], ["xxy", "yyx"], ["xy", "yz", "zx"], ["x", "xy", "yx"],
          ["x", "xy", "yz", "zx"], ["x", "xy", "y", "yx"], ["xyz", "zx"], ["xy", "y", "yx"]]


def any_program(r):
    shape = r.choice(SHAPES)
    if r.randrange(4) == 0:
        shape = ["".join(r.choice("xyz"[:len(t)]) for _ in t) for t in shape[:3]]
    program = []
    for places in shape:
        thread = []
        for n, place in enumerate(places):
            access = r.choice(list(ACCESSES))
            links = [link for link in LINKS if fits(ACCESSES, thread[-1][1], link, access)] if n else ["nothing"]
            thread.append((r.choice(links), access, place))
        program.append(thread)
    return program


def main():
    folder, herd7, *rest = sys.argv[1:]
    count, seed, seconds = map(int, rest + ["500", "1", "1"][len(rest):])
    r = random.Random(seed)
    both = [Program(f"b{i}", t) for i, t in enumerate(pairs(ACCESSES))]
    three = [Program(f"m{i}", t) for i, t in enumerate(between())]
    some = [Program(f"r{i}", any_program(r)) for i in range(count)]
    names = ["ldr", "str"]
    silent = [Program(f"s{i}", t) for i, t in enumerate(pairs({k: ACCESSES[k] for k in names} | WITHOUT_RESULT))
              if any(access in WITHOUT_RESULT for _, access, _ in t[1])]
    instructions = litmus.Instructions(folder)
    instructions.ask(text for p in both + three + some + silent for text in p.instructions())
    known = instructions.known
    printed = litmus.run(herd7, folder, {p.name: p.test() for p in both + three + some + silent}, seconds=seconds)
    wrong = 0
    for title, programs in (("two accesses in one thread", both), ("with one between them", three),
                            ("random programs", some)):
        done = [p for p in programs if p.name in printed]
        differ = [p for p in done if p.seen(printed[p.name]) != p.expected(known)]
        wrong += len(differ)
        for p in differ[:20]:
            seen, expected = p.seen(printed[p.name]), p.expected(known)
            print(f"  {p}\n    {p.shown + p.places}: only herd7 has {sorted(seen - expected)}, only the model "
                  f"{sorted(expected - seen)}")
        threads = [sum(len(p.threads) == n for p in done) for n in (2, 3, 4)]
        print(f"{title}: {threads[0]} of two threads, {threads[1]} of three and {threads[2]} of four. {len(differ)} have "
              f"other final states. herd7 took too long for {len(programs) - len(done)}")
    missed, done = 0, [p for p in both + three if p.name in printed]
    for name, change in MISTAKES.items():
        found = sum(p.seen(printed[p.name]) != p.expected(known, axioms.KINDS | change) for p in done)
        missed += not found
        print(f"  mistake: {name}: found in {found}")
    for name in WITHOUT_RESULT:
        some = [p for p in silent if any(access == name for _, access, _ in p.threads[1])]
        less = sum(p.seen(printed[p.name]) > p.expected(known) for p in some)
        missed += not less
        print(f"  {name}: as `update`, too little would be allowed in {less} of {len(some)}")
    return 1 if wrong or missed else 0


if __name__ == "__main__":
    sys.exit(main())
