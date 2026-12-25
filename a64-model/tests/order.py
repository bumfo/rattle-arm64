#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares the dependencies of A64.Meaning.Uses with herd7, which has Arm's memory model, one instruction at a time.
Usage: order.py FOLDER HERD7 [N [SEED]], for N words of each form that herd7 can read.

In each litmus test, a processor makes two accesses, and another one looks whether they can be seen in the other order.
The instruction is one of the two or stands between them: an earlier load or store, then the instruction with one of its
registers computed from what was loaded, and then a load or store whose address or branch rests on one of its results.
herd7 must forbid the other order where the lists and the kinds of the requests give an order by Arm's rules
(axioms.py). If it allows it, `uses` lists a dependency that Arm doesn't have, and a memory order would allow too little:
that is an error. If it forbids more than the lists do, that is one too, but for the orders in MORE.

For each form, there are N words that name each register once, and up to N that name one twice or the zero register.

Loads and stores that acquire or release are also tested without that, as LDR, STR, CAS, SWP or LDADD, since otherwise
their own order hides the dependencies. Each test that must be forbidden is run again without the axiom that forbids it,
and then the outcome must be there. At the end, the script takes each entry out of the lists, puts in each other register
that the instruction names, and says where no test would have noticed."""

import collections
import random
import re
import sys

import axioms
import forms
import hardware
import litmus
import reading
import uses as lists
import words
from axioms import ACQUIRE, ACQUIRE_PC, FAILED, LOAD, RELAXED, RELAXED_FAILED, RELEASE, STORE, UPDATE

# CMP of 5 or 3 with 0 gives these flags.
FLAGS = 2
BRANCHES = {"flag_n": "MI", "flag_z": "EQ", "flag_c": "CS", "flag_v": "VS"}
WITHOUT_ORDER = {ACQUIRE: LOAD, ACQUIRE_PC: LOAD, RELEASE: STORE, UPDATE: RELAXED, FAILED: RELAXED_FAILED}
# What loads find that must come after another processor's store, a later one that must come before it, what is in memory
# where another processor loads before a store, and what the instruction stores.
NEW, OLD, FIRST, STORED = 5, 0, 1, 3
# What herd7 7.59 orders and `uses` doesn't list: a source, a result and the instructions. ANDS and BICS set C and V to 0,
# and no stored number is part of the written-back address. Without them, the model allows more.
MORE = {("general", "flag_c"): {"ANDS", "BICS"}, ("general", "flag_v"): {"ANDS", "BICS"},
        ("vector", "general"): {"STR"}}


def as_herd_writes(text, term):
    text = text.upper()
    if term[0] in ("branch", "branch_if", "compare_branch", "test_branch"):
        text = re.sub(r"#?-?(0X)?[0-9A-F]+$", "L0", text)
    text = re.sub(r"\bHS$", "CS", re.sub(r"\bLO$", "CC", text)).replace("B.HS", "B.CS").replace("B.LO", "B.CC")
    # herd7 reads numbers of 63 bits, with a sign.
    text = re.sub(r"#(\d{19,})", lambda m: f"#{(int(m[1]) + (1 << 62)) % (1 << 64) - (1 << 62)}", text)
    # The same loads and stores, for which herd7 has one name.
    text = re.sub(r"^(LD|ST)UR(S?[BHW]?) ", r"\1R\2 ", text)
    text = re.sub(r"^(UMOV|INS) ", "MOV ", text)
    same = re.fullmatch(r"ORR (V\d+)\.16B, (V\d+)\.16B, \2\.16B", text)
    return f"MOV {same[1]}.16B, {same[2]}.16B" if same else text


def without_order(text):
    text = re.sub(r"^(CAS|SWP|LD[A-Z]{2,4})AL([BH]?) ", r"\1\2 ", text)
    return re.sub(r"^ST?LR", "STR", re.sub(r"^LDAP?R", "LDR", text))


def is_plain(term):
    """Whether the instruction names no register twice, and not the zero register."""
    named = [x for x in term[1:] if isinstance(x, tuple) and x[0] in ("reg", "reg_sp", "vec", "zr")]
    if term[:2] == ("bitwise", ("orr",)):
        named.pop()  # herd7 has this only as MOV, with one source.
    return len({x[1:] for x in named}) == len(named) and ("zr",) not in named


def with_few_registers(r, word, bits):
    """The word with registers that may be the same, or the zero register, where it doesn't fix them."""
    some = [31, r.randrange(18), r.randrange(18)]
    for low in (0, 5, 10, 16):
        if not bits >> low & 31:
            word = word & ~(31 << low) | r.choice(some) << low
    return word


def name_of(register):
    return "nothing" if register is None else register if isinstance(register, str) else " ".join(map(str, register))


def computed(to, *sources):
    return [], ([], [], [(to, list(sources), [], [])], [])


class Word:
    """An instruction, with what the model says of it."""
    def __init__(self, form, text, term, requests, uses, kinds=None, fails=False):
        self.form, self.text, self.term, self.uses, self.fails = form, text, term, uses, fails
        # If CAS stores, Arm lets its result come from the register that it compares, and the load only decides that. For
        # `uses`, it comes from the load. That makes no difference for CASAL, for which all later accesses wait.
        self.only_chooses = term[0] == "compare_swap" and kinds and not fails
        self.requests = [(kind, bytes_) for kind, bytes_ in requests]
        if fails:
            self.requests = [(FAILED if kind == UPDATE else kind, bytes_) for kind, bytes_ in self.requests]
        if kinds:
            self.requests = [(kinds.get(kind, kind), bytes_) for kind, bytes_ in self.requests]
        named = [x for x in term[1:] if isinstance(x, tuple)]
        self.sources = [("general", x[1]) for x in named if x[0] in ("reg", "reg_sp")]
        self.sources += [("vector", x[1]) for x in named if x[0] == "vec"] + [("sp",)] * (("sp",) in named)
        _, _, results, _ = uses
        self.results = [to for to, *_ in results if to != ("fpsr",)]
        read = [x for part in self.lists() for x in part]
        if any(x[0].startswith("flag_") for x in read) or not requests:
            self.sources.append("flags")
        self.sources = list(dict.fromkeys(self.sources))
        self.is_branch = term[0] in ("branch_if", "compare_branch", "test_branch", "jump")
        self.base = next((x for x in named if x[0] == "reg_sp"), ("sp",) if ("sp",) in named else None)
        # Whether the words' registers differ, and whether memory keeps the number that it has: then no other processor
        # can tell whether the store is done.
        self.is_plain = is_plain(term)
        self.stores_the_same = (term[0] == "fetch" and term[3] == ("zr",)
                                or term[0] == "compare_swap" and term[2] == term[3])

    def lists(self):
        address, stored, results, target = self.uses
        return [address, target, *(part for d in stored for part in d), *(part for w in results for part in w[1:3])]

    def shows(self, request):
        """Whether a register has what the instruction's request has loaded."""
        return any(request in loads for _, _, _, loads in self.uses[2])

    def offset(self):
        """The distance of the first access from the base."""
        name, *a = self.term
        size = next((hardware.BYTES[x[0]] for x in a if isinstance(x, tuple) and x[0] in hardware.BYTES), 1)
        if name.startswith("scaled"):
            return a[-1] * size
        if name.startswith("near"):
            return 0 if a[1][0] == "after" else hardware.signed(a[-1], 64)
        if name.startswith("pair"):
            return 0 if a[1][0] == "after" else hardware.signed(a[-1], 64) * size
        return 0

    def is_ordered(self, test, uses=None):
        """Whether the test's second access waits for the first by the instruction's lists, or by others."""
        if self.only_chooses and test.result and test.kind == "load":
            return False
        requests = [(kind, ("m", i)) for i, (kind, _) in enumerate(self.requests)]
        # None in `steps` stands for the instruction.
        steps = [step or (requests, uses or self.uses) for step in test.steps]
        events, before = axioms.local_order(steps)
        a = [i for i, e in enumerate(events) if (e.request, e.is_write) == test.first]
        return any(before[i] >> j & 1 for i, e in enumerate(events) if e.request == test.second for j in a)


class Test:
    """One litmus test. The first access is given by whether the other processor sees it as a store, and by the number of
    the instruction's request, or None for an access of the test itself. The second is the instruction's own, with its
    number, or a load or store of the test. For "load from it", that is a load whose address comes from what the
    instruction has stored: it waits for what the number was computed from, but not for what only chose it."""
    def __init__(self, word, first, second, source, result):
        self.word, self.source, self.result, self.kind = word, source, result, second[0]
        self.code, self.steps, self.start = [], [], []
        self.condition, self.other = [], []
        used = {x[1] for x in word.sources + word.results if x[0] == "general"} | {18, 30}
        self.free = [i for i in range(31) if i not in used]
        self.zero = self.constant(0)
        self.memory = [OLD] * max(1, len(word.requests))
        self.loads = {}
        # Another processor stores to the second place, and then loads from the first or stores there.
        is_write, request = first
        (kind, at), second_request = second, second[1] if second[0] == "own" else None
        if request is not None:
            self.memory[request] = FIRST if is_write else OLD
            if not is_write:
                self.loads[request] = NEW
        if second_request is not None:
            self.memory[second_request] = OLD
        if request is None:
            self.access("STR" if is_write else "LDR", "y")
            place = 0, is_write
        self.prepare(source)
        self.code.append(word.text)
        # The line after a branch.
        self.branch = len(self.code) if "L0" in word.text or word.is_branch else None
        instruction = len(self.steps)
        self.steps.append(None)
        if request is None:
            self.look("y", 0, 8, is_write)
        else:
            place = (instruction, request), is_write
            self.look("m", request, word.requests[request][1], is_write)
            if not is_write:
                self.sees(request, NEW)
        if request is None:
            place = (0, 0), is_write
        if kind == "own":
            self.second = instruction, at
            self.stores_first("m", at, word.requests[at][1])
            if axioms.KINDS[word.requests[at][0]].reads:
                self.sees(at, OLD)
            else:
                self.condition.append(f"m[{at}]=2")
        else:
            self.stores_first("x", 0, 8)
            if kind == "load from it":
                result = self.load_again(at, word.requests[at][1])
            self.probe("store" if kind == "store" else "load", result)
            self.second = len(self.steps) - 1, 0
        self.first = place
        if self.branch:
            self.code[self.branch] = f"L0: {self.code[self.branch]}"

    def constant(self, value):
        n = self.free.pop()
        self.start.append(f"1:X{n}={value}")
        return n

    def step(self, text, to, *sources):
        self.code.append(text)
        self.steps.append(computed(to, *sources))

    def access(self, name, place):
        """The first access of a test, if it isn't the instruction's."""
        base = self.constant(place)
        if name == "LDR":
            self.loaded = self.free.pop()
            self.code.append(f"LDR X{self.loaded},[X{base}]")
            self.steps.append(([(LOAD, place)], ([], [], [(("general", self.loaded), [], [], [0])], [])))
            self.condition.append(f"1:X{self.loaded}={NEW}")
        else:
            self.code.append(f"STR X{self.constant(STORED)},[X{base}]")
            self.steps.append(([(STORE, place)], ([], [([], [])], [], [])))

    def look(self, place, at, size, is_write):
        """The other processor's second access, to the place of the first one here."""
        letter = {1: "B", 2: "H"}.get(size, "")
        register = "X" if size == 8 else "W"
        self.start += [f"0:X3={place}", f"0:X4={NEW}"]
        if is_write:
            self.other.append(f"LDR{letter} {register}5,[X3,#{at * size}]")
            self.condition.append(f"0:X5={FIRST if place == 'm' else 0}")
        else:
            self.other.append(f"STR{letter} {register}4,[X3,#{at * size}]")

    def stores_first(self, place, at, size):
        letter = {1: "B", 2: "H"}.get(size, "")
        self.start += [f"0:X1={place}", "0:X2=2"]
        self.other[:0] = [f"STR{letter} {'X' if size == 8 else 'W'}2,[X1,#{at * size}]", "DMB ISH"]

    def value_of(self, register):
        """What the instruction finds in a register: an address or a number."""
        term, name = self.word.term, self.word.term[0]
        if register == self.word_base():
            return "m"
        if name.startswith("indexed"):
            return 0 if register[0] == "general" and ("reg", register[1]) == term[4] else STORED
        if name == "compare_swap" and ("reg", register[1]) == term[2]:
            return 7 if self.word.fails else self.loads.get(0, self.memory[0])
        if name == "fetch" and "min" in term[1][0] or name == "load_lane":
            return 0
        return "L0" if name == "jump" else STORED

    def word_base(self):
        base = self.word.base
        if base is None or not self.word.requests:
            return None
        return ("general", base[1]) if base[0] == "reg_sp" else ("sp",)

    def prepare(self, source):
        """Gives each register of the instruction its number, and computes `source` from what was loaded."""
        zero = self.zero
        if source is not None:
            zero = self.free.pop()
            self.step(f"EOR X{zero},X{self.loaded},X{self.loaded}", ("general", zero), ("general", self.loaded))
        for register in self.word.sources:
            if register == "flags":
                continue
            value = self.value_of(register)
            z = zero if register == source else self.zero
            to = register[1] if register[0] == "general" else self.free.pop()
            if value == "L0":
                held = self.free.pop()
                self.step(f"ADR X{held},L0", ("general", held))
            else:
                held = self.constant(value)
            self.step(f"ADD X{to},X{held},X{z}", ("general", to), ("general", z))
            offset = self.word.offset() if value == "m" else 0
            for shift in (12, 0):
                part = abs(offset) >> shift & 0xFFF
                if part:
                    self.step(f"{'SUB' if offset > 0 else 'ADD'} X{to},X{to},#{part}" + (",LSL #12" if shift else ""),
                              ("general", to), ("general", to))
            if register[0] == "sp":
                self.step(f"MOV SP,X{to}", ("sp",), ("general", to))
            elif register[0] == "vector":
                self.step(f"DUP V{register[1]}.2D,X{to}", register, ("general", to))
        if "flags" in self.word.sources:
            compared = self.loaded if source == "flags" else self.constant(STORED)
            self.code.append(f"CMP X{compared},#0")
            self.steps.append(([], ([], [], [((flag,), [("general", compared)], [], []) for flag in BRANCHES], [])))

    def sees(self, request, value):
        """That the instruction's request loads this."""
        to, loads = next((to, loads) for to, _, _, loads in self.word.uses[2] if request in loads)
        size, half = self.word.requests[request][1], loads.index(request)
        if to[0] == "vector":
            shown = self.free.pop()
            name, letter = self.word.term[0], {1: "B", 2: "H", 4: "S", 8: "D"}[size]
            at = self.word.term[2] if name == "load_lane" else half
            self.step(f"MOV {'X' if size == 8 else 'W'}{shown},V{to[1]}.{letter}[{at}]", ("general", shown), to)
            to = "general", shown
        self.condition.append(f"1:X{to[1]}={value}")

    def load_again(self, at, size):
        """Loads what the instruction has stored, for a second access that rests on this."""
        register, base = self.free.pop(), self.constant("m")
        letter = {1: "B", 2: "H"}.get(size, "")
        self.code.append(f"LDR{letter} {'X' if size == 8 else 'W'}{register},[X{base},#{at * size}]")
        self.steps.append(([(LOAD, ("m", at))], ([], [], [(("general", register), [], [], [0])], [])))
        return "general", register

    def probe(self, name, result):
        """The second access of a test, if it isn't the instruction's. Its address rests on the result, or a branch."""
        base, zero = self.constant("x"), self.zero
        if result and result[0] in BRANCHES:
            self.code.append(f"B.{BRANCHES[result[0]]} L0")
            self.branch = len(self.code)
            self.steps.append(([], ([], [], [], [result])))
        elif result:
            register = result
            if result[0] != "general":
                register = "general", self.free.pop()
                self.step(f"MOV X{register[1]}," + ("SP" if result[0] == "sp" else f"V{result[1]}.D[0]"), register, result)
            zero = self.free.pop()
            self.step(f"EOR X{zero},X{register[1]},X{register[1]}", ("general", zero), register)
        number = self.free.pop() if name == "load" else self.constant(STORED)
        self.code.append(f"{'LDR' if name == 'load' else 'STR'} X{number},[X{base},X{zero}]")
        address = [("general", zero)]
        if name == "load":
            self.steps.append(([(LOAD, "x")], (address, [], [], [])))
            self.condition.append(f"1:X{number}={OLD}")
        else:
            self.steps.append(([(STORE, "x")], (address, [([], [])], [], [])))
            self.condition.append("x=2")

    def __str__(self):
        return f"an order from {name_of(self.source)} to {name_of(self.result)}"

    def text(self, name):
        size = self.word.requests[0][1] if self.word.requests else 8
        memory = f"uint{8 * size}_t m[{len(self.memory)}]={{{','.join(map(str, self.memory))}}}"
        start = "; ".join(self.start + ["uint64_t x", "uint64_t y", memory]) + ";"
        return litmus.test(name, start, [self.other, self.code], f"exists ({' /\\ '.join(self.condition)})")


def tests_of(word):
    """Pairs of accesses with what is between them. For each: the first access, the second, the source, the result."""
    requests, kinds = range(len(word.requests)), [axioms.KINDS[kind] for kind, _ in word.requests]
    sources, results = word.sources, [None, *word.results]
    if word.term[0] in ("near_vector", "pair_vector"):
        # herd7 7.59 loses an SP that these write back: it stops, or no execution is left.
        results = [x for x in results if x != ("sp",)]
    for j in requests:
        for source in (None, *sources):
            if word.shows(j) or not kinds[j].reads:
                yield (False, None), ("own", j), source, None
            if source and kinds[j].writes:
                yield (False, None), ("load from it", j), source, None
        if word.shows(j) or not kinds[j].reads:
            yield (True, None), ("own", j), None, None
        for sees_store in (False, True):
            if not (kinds[j].writes and not word.stores_the_same if sees_store else kinds[j].reads and word.shows(j)):
                continue
            for i in requests:
                if i != j and (word.shows(i) or not kinds[i].reads):
                    yield (sees_store, j), ("own", i), None, None
            for result in results:
                yield (sees_store, j), ("store", None), None, result
                if result is None or result[0] not in BRANCHES:
                    yield (sees_store, j), ("load", None), None, result
    for source in sources:
        for result in results if requests or word.is_branch else results[1:]:
            yield (False, None), ("store", None), source, result
            if result is None or result[0] not in BRANCHES:
                yield (False, None), ("load", None), source, result


def changed_lists(word):
    """The lists with one entry less, or one more among the registers that the instruction names, where that changes what
    is ordered. All flags count as one, since herd7 has no instruction that sets a single one from a register."""
    address, stored, results, target = word.uses
    flags = [(flag,) for flag in BRANCHES]
    named = [x for x in word.sources if x != "flags"]

    def variants(entries, known=()):
        for x in [x for x in entries if x not in flags]:
            yield "one less", [y for y in entries if y != x]
        if set(entries) & set(flags):
            yield "one less", [y for y in entries if y not in flags]
        elif "flags" in word.sources and not set(known) & set(flags):
            yield "one more", [*entries, *flags]
        for x in named:
            if x not in entries and x not in known:
                yield "one more", [*entries, x]

    for what, new in variants(address) if word.requests else []:
        yield "address", what, (new, stored, results, target)
    for what, new in variants(target) if target else []:
        yield "target", what, (address, stored, results, new)
    for k, d in enumerate(stored):
        for part, title in enumerate(("from", "picked_by")):
            # A store waits anyway for what its address comes from, and what it stores.
            for what, new in variants(d[part], address + part * d[0]):
                changed = [*d]
                changed[part] = new
                yield f"stored {title}", what, (address, [*stored[:k], changed, *stored[k + 1:]], results, target)
    loads = range(sum(axioms.KINDS[kind].reads for kind, _ in word.requests))
    for k, (to, *parts) in enumerate(results):
        for part, title in enumerate(("from", "picked_by", "loaded")):
            if title == "loaded":
                changes = [("one less", [y for y in parts[2] if y != x]) for x in parts[2]]
                changes += [("one more", [*parts[2], x]) for x in loads if x not in parts[2]]
            else:
                changes = variants(parts[part], (address if parts[2] else []) + (parts[0] + target if part else []))
            for what, new in changes:
                changed = [to, *parts]
                changed[part + 1] = new
                yield f"{to[0]} {title}", what, (address, stored, [*results[:k], changed, *results[k + 1:]], target)


def any_words(folder, r, each):
    """For each form, words that herd7 may read."""
    drawn = []
    for form, allowed, bits, value in forms.read(folder):
        for i in range(28 * each if allowed else 0):
            word = hardware.any_code(r, value, bits)
            if i % 4 == 3:
                word = with_few_registers(r, word, bits)
            if form == "vector (bitwise orr)":
                word = word & ~(31 << 16) | (word >> 5 & 31) << 16
            drawn.append((form, word))
    have, count = collections.Counter(), {form: None for form, _ in drawn}
    found = zip(drawn, words.decode(folder, [(w, 0) for _, w in drawn]), lists.uses_of(folder, [(w, FLAGS) for _, w in drawn]))
    for (form, word), decoded, uses in found:
        if decoded is None or have[form, is_plain(decoded[3])] == each:
            continue
        _, _, text, term = decoded
        requests, uses = hardware.requests(word), lists.plain(uses)
        named = [x[1] for x in term[1:] if isinstance(x, tuple) and x[0] in ("reg", "reg_sp")]
        # kinds.py tests barriers, and the model is silent where the kind is None.
        if 18 in named or 30 in named or reading.is_unpredictable(term):
            continue
        if any(kind not in axioms.KINDS for kind, _ in requests):
            continue
        one = Word(form, as_herd_writes(text, term), term, requests, uses)
        # An address can't be the index too, nor a number to compute or to compare with.
        number = {"indexed": 4, "indexed_vector": 4, "fetch": 3, "compare_swap": 2}.get(term[0])
        if number and one.base == ("reg_sp", *term[number][1:]):
            continue
        if re.search(r"\bWSP|#\d{19,}", one.text):
            continue
        have[form, one.is_plain] += 1
        yield one
        if term[0] == "compare_swap":
            yield Word(form, one.text, term, requests, uses, fails=True)
        relaxed = without_order(one.text)
        if relaxed != one.text:
            for fails in (False, True)[:1 + (term[0] == "compare_swap")]:
                yield Word(form, relaxed, term, requests, uses, WITHOUT_ORDER, fails)
    for form in count:
        if have[form, True] < each and "barrier" not in form:
            print(f"  only {have[form, True]} words of {form}")


def main():
    folder, herd7, *rest = sys.argv[1:]
    each, seed = map(int, rest + ["1", "1"][len(rest):])
    some = list(any_words(folder, random.Random(seed), each))
    tests = [[Test(word, *plan) for plan in tests_of(word)] for word in some]
    # herd7 can read either all tests of a word or none.
    first = {f"t{i}": of_word[0].text(f"t{i}") for i, of_word in enumerate(tests) if of_word}
    known = litmus.run(herd7, folder, first)
    named = {f"t{i}_{j}": test for i, of_word in enumerate(tests) if f"t{i}" in known for j, test in enumerate(of_word)}
    texts = {name: test.text(name) for name, test in named.items()}
    seen = {name: litmus.observation(x) == "Never" for name, x in litmus.run(herd7, folder, texts).items()}
    counts, wrong, more = collections.Counter(), 0, collections.defaultdict(set)
    for name, is_forbidden in seen.items():
        test, word = named[name], named[name].word
        is_ordered = word.is_ordered(test)
        counts[is_ordered] += 1
        if is_ordered and not is_forbidden:
            wrong += 1
            print(f"  {word.text}: herd7 allows what {test} forbids\n{texts[name]}")
        elif is_forbidden and not is_ordered:
            names = (x if isinstance(x, str) else x[0] if x else "nothing" for x in (test.source, test.result))
            more[tuple(names)].add(word.text.split()[0])
    free = litmus.run(herd7, folder, {n: texts[n] for n, is_forbidden in seen.items() if is_forbidden}, "-skipcheck",
                      "external")
    never = [n for n, x in free.items() if litmus.observation(x) == "Never"]
    wrong += len(never)
    for name in never:
        print(f"  the outcome can't be seen at all:\n{texts[name]}")
    forms_known = {tests[int(name[1:])][0].word.form for name in known}
    print(f"{len(seen)} tests of {len(known)} instructions of {len(forms_known)} forms: {counts[True]} with an order by the "
          f"model, of which herd7 allows {wrong}, and {counts[False]} without. herd7 failed in {len(texts) - len(seen)}")
    for (source, to), names in sorted(more.items()):
        new = names - MORE.get((source, to), set())
        wrong += len(new)
        print(f"  herd7 also has an order from {source} to {to} in {', '.join(sorted(names))}"
              + (f". Not known: {', '.join(sorted(new))}" if new else ""))
    # The same word with and without order.
    answered = collections.defaultdict(list)
    for name in seen:
        word = named[name].word
        if word.is_plain:
            answered[word.form, str(word.term)].append(named[name])
    noticed, missed = 0, collections.defaultdict(set)
    for some_tests in answered.values():
        for part, what, uses in changed_lists(some_tests[0].word):
            if any(test.word.is_ordered(test, uses) != test.word.is_ordered(test) for test in some_tests):
                noticed += 1
            else:
                missed[f"{part}, {what}"].add(some_tests[0].word.text)
    print(f"{noticed} changes of one entry in the lists would be noticed, and {sum(map(len, missed.values()))} not:")
    for what, names in sorted(missed.items()):
        print(f"  {what}: {'; '.join(sorted(names))}")
    with_tests = {word.form for word, of_word in zip(some, tests) if of_word}
    left = collections.Counter(form if form.startswith(("integer", "memory")) else " ".join(form.split()[:2]).strip("(")
                               for form in with_tests - forms_known)
    print(f"herd7 can't read {sum(left.values())} forms: "
          + ", ".join(f"{form.replace('(', '').replace(')', '')}: {n}" for form, n in sorted(left.items())))
    print("Nothing to test for " + ", ".join(sorted({word.form for word in some} - with_tests)))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
