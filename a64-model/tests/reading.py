#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares A64.Meaning.Uses with the pseudocode of each instruction in Arm's "A64 Instruction Set Architecture" (XML).
Usage: python3 -I reading.py FOLDER XML_FOLDER [N [SEED]], for 8 N words of each form.

The script follows which registers each written register, address and stored number is computed from in the pseudocode,
with the fields of the word and the flags known. `uses` may list no other register: a memory order would allow too
little. The pseudocode isn't Arm's memory model, so for the forms that herd7 can't read, the lists rest on reading alone.
Where the pseudocode only tests a number in an `if`, and doesn't compute with it, the script says so: for CSEL and CAS,
the manual takes that for a choice, which orders less.

Nothing of Arm's files is copied here. FPSR is left out, since nothing in the model reads it for something else."""

import collections
import glob
import html
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import forms  # noqa: E402
import hardware  # noqa: E402
import uses as lists  # noqa: E402
import words  # noqa: E402

FLAGS = 2
FLAG_NAMES = {"N": ("flag_n",), "Z": ("flag_z",), "C": ("flag_c",), "V": ("flag_v",)}


# ## Arm's files

def plain(text):
    return html.unescape(re.sub(r"<[^>]*>", "", text)).strip()


def boxes(text):
    """The fields of a diagram: the lowest bit, the width, the name, and the bits as far as they are fixed."""
    for attributes, body in re.findall(r"<box ([^>]*?)(?:/>|>(.*?)</box>)", text, re.S):
        a = dict(re.findall(r'(\w+)="([^"]*)"', attributes))
        width = int(a.get("width", "1"))
        bits = [plain(c) for c in re.findall(r"<c[^>]*?>(.*?)</c>", body or "", re.S)]
        if len(bits) != width or not all(b.strip("()") in ("0", "1") for b in bits):
            bits = [b if b in ("0", "1") else "x" for b in bits] if len(bits) == width else ["x"] * width
        yield int(a["hibit"]) - width + 1, width, a.get("name"), "".join(b.strip("()") for b in bits)


class Encoding:
    def __init__(self, name, diagram, own, differences, code):
        self.name, self.code = name, code
        self.fields = {field: (low, width) for low, width, field, _ in diagram if field}
        self.bits = self.value = 0
        # Such as "size == 00 && opc == 11".
        more = [(*self.fields[field], field, fixed) for field, fixed in re.findall(r"(\w+) == ([01x]+)\b", differences)
                if field in self.fields and len(fixed) == self.fields[field][1]]
        for low, width, _, fixed in [*diagram, *own, *more]:
            for i, b in enumerate(fixed):
                if b != "x":
                    at = 1 << low + width - 1 - i
                    self.bits, self.value = self.bits | at, self.value & ~at | at * int(b)


def encodings(folder):
    for path in sorted(glob.glob(os.path.join(folder, "*.xml"))):
        with open(path) as f:
            head, _, tail = f.read().partition("</classes>")
        if 'type="alias"' in head[:3000]:
            continue

        def code(text):
            return [plain(x) for x in re.findall(r"<pstext[^>]*>(.*?)</pstext>", text, re.S)]

        for part in re.findall(r"<iclass .*?</iclass>", head, re.S):
            diagram = list(boxes(re.search(r"<regdiagram.*?</regdiagram>", part, re.S)[0]))
            for found in re.finditer(r'<encoding name="([^"]*)".*?</encoding>', part, re.S):
                differences = re.search(r'bitdiffs="([^"]*)"', found[0])
                yield Encoding(found[1], diagram, list(boxes(found[0])), plain(differences[1]) if differences else "",
                               code(part) + code(tail))


# ## The pseudocode: parsing

TOKEN = re.compile(r"\s+|//[^\n]*|/\*.*?\*/|('[01x ]*'|\"[^\"]*\"|0x[0-9A-Fa-f_]+|[0-9]+|[A-Za-z_]\w*|<<|>>|::|=>|==|!="
                   r"|<=|>=|&&|\|\||\*:|\+:|[-+*/^!=<>()\[\]{},;:.])", re.S)
LEVELS = [("&&", "||"), ("==", "!=", "<", ">", "<=", ">=", "IN"), ("::",), ("+", "-", "OR", "XOR", "AND"),
          ("*", "/", "DIV", "MOD", "DIVRM", "<<", ">>"), ("^",)]


class Parser:
    """Makes tuples of the code: the name of what it is, and its parts."""
    def __init__(self, code):
        self.tokens, self.at = [t for t in TOKEN.findall(code) if t] + ["the end"], 0

    def peek(self):
        return self.tokens[self.at]

    def take(self, *wanted):
        token = self.tokens[self.at]
        if wanted and token not in wanted:
            raise ValueError(f"{wanted}, but: {' '.join(self.tokens[max(0, self.at - 12):self.at + 4])}")
        self.at += 1
        return token

    def has(self, token):
        if self.peek() == token:
            self.at += 1
            return True
        return False

    def block(self, *ends):
        out = []
        while self.peek() not in ends:
            out.append(self.statement())
        return out

    def statement(self):
        if self.has("if"):
            tests = []
            while True:
                test = self.expression()
                self.take("then")
                tests.append((test, self.block("elsif", "else", "end")))
                if not self.has("elsif"):
                    break
            other = self.block("end") if self.has("else") else []
            out = "if", tests, other
        elif self.has("for"):
            name = self.take()
            self.take("=")
            first, way, last = self.expression(), self.take("to", "downto"), self.expression()
            self.take("do")
            out = "for", name, first, way, last, self.block("end")
        elif self.has("case"):
            what, cases, other = self.expression(), [], []
            self.take("of")
            while self.has("when"):
                values = [self.expression()]
                while self.has(","):
                    values.append(self.expression())
                self.take("=>")
                cases.append((values, self.block("when", "otherwise", "end")))
            if self.has("otherwise"):
                self.take("=>")
                other = self.block("end")
            out = "case", what, cases, other
        else:
            return self.simple()
        self.take("end")
        self.take(";")
        return out

    def simple(self):
        if self.peek() in ("let", "var", "constant"):
            self.take()
            left = self.expression()
            if self.peek() == ",":
                left = "tuple", [left]
                while self.has(","):
                    left[1].append(self.expression())
            if self.has(":"):
                self.type_()
            out = "let", left, self.expression() if self.has("=") else None
        elif self.peek() in ("assert", "return"):
            self.take()
            out = "do", ("tuple", []) if self.peek() == ";" else self.expression()
        else:
            left = self.expression()
            out = ("set", left, self.expression()) if self.has("=") else ("do", left)
        self.take(";")
        return out

    def type_(self):
        depth = 0
        while depth or self.peek() not in ("=", ";", ")", ","):
            token = self.take()
            depth += (token in ("(", "[", "{")) - (token in (")", "]", "}"))

    def expression(self, level=0):
        if level == 0 and self.has("if"):
            test = self.expression()
            self.take("then")
            yes = self.expression()
            self.take("else")
            return "choose", test, yes, self.expression()
        if level == len(LEVELS):
            return self.unary()
        left = self.expression(level + 1)
        while self.peek() in LEVELS[level]:
            left = "two", self.take(), left, self.expression(level + 1)
        return left

    def unary(self):
        if self.peek() in ("!", "-", "NOT"):
            operator = self.take()
            if self.peek() in (",", ")", "="):
                return "name", "-"
            return "one", operator, self.unary()
        token = self.take()
        if token == "(":
            items = self.items(")")
            out = items[0] if len(items) == 1 else ("tuple", items)
        elif token == "{":
            out = "tuple", self.items("}")
        elif token[0] == "'":
            out = "value", token[1:-1].replace(" ", "")
        elif token[0].isdigit():
            out = "value", int(token.replace("_", ""), 0)
        else:
            out = "name", token
        if token == "ARBITRARY":
            self.type_()
        while True:
            if self.has("{"):
                sizes = self.items("}")
                out = "call", out[1], self.items(")") if self.has("(") else [], sizes
            elif self.has("("):
                out = "call", out[1], self.items(")"), []
            elif self.has("["):
                out = "part", out, self.slices()
            elif self.has("."):
                out = "field", out, [self.take()] if self.peek() != "[" else [x[1] for x in self.items_of("[", "]")]
            elif self.has("as"):
                self.type_()
            else:
                return out

    def items_of(self, start, end):
        self.take(start)
        return self.items(end)

    def items(self, end):
        out = []
        while not self.has(end):
            out.append(self.expression())
            if self.peek() != end:
                self.take(",")
        return out

    def slices(self):
        out = []
        while not self.has("]"):
            first = self.expression()
            kind = self.take() if self.peek() in (":", "+:", "*:") else None
            out.append((kind, first, self.expression() if kind else None))
            if self.peek() != "]":
                self.take(",")
        return out


# ## The pseudocode: following it

class Value:
    """A number, truth or string of bits, or None if it isn't known; what it was computed from; what was tested for it."""
    def __init__(self, value=None, data=frozenset(), tested=frozenset()):
        self.value, self.data, self.tested = value, data, tested

    def joined(self, *others, value=None):
        return Value(value, self.data.union(*(o.data for o in others)), self.tested.union(*(o.tested for o in others)))

    def number(self):
        return int(self.value, 2) if isinstance(self.value, str) and self.value else self.value


NOTHING = Value()


def assigned(statements):
    """The names of the numbers that a part of the code sets, but not in an inner `if`."""
    for s in statements:
        for left in (s[1][1] if s[1][0] == "tuple" else [s[1]]) if s[0] == "set" else []:
            while left[0] == "part":
                left = left[1]
            if left[0] == "name":
                yield left[1]


def two(operator, a, b):
    """The value of an operation on known values, or None."""
    if operator in ("&&", "||"):
        decides = operator == "||"
        return decides if decides in (a.value, b.value) else None if None in (a.value, b.value) else not decides
    if a.value is None or b.value is None:
        return None
    if operator in ("==", "!=") and isinstance(a.value, str) and isinstance(b.value, str):
        same = len(a.value) == len(b.value) and all(x == y or "x" in (x, y) for x, y in zip(a.value, b.value))
        return same == (operator == "==")
    if operator == "::":
        return a.value + b.value if isinstance(a.value, str) and isinstance(b.value, str) else None
    if operator in ("AND", "OR", "XOR"):
        if not isinstance(a.value, str):
            return None
        table = {"AND": "0001", "OR": "0111", "XOR": "0110"}[operator]
        return "".join(table[2 * int(x) + int(y)] for x, y in zip(a.value, b.value))
    if operator == "IN":
        return None
    x, y = a.number(), b.number()
    return {"==": lambda: x == y, "!=": lambda: x != y, "<": lambda: x < y, ">": lambda: x > y, "<=": lambda: x <= y,
            ">=": lambda: x >= y, "+": lambda: x + y, "-": lambda: x - y, "*": lambda: x * y, "/": lambda: x // y,
            "DIV": lambda: x // y, "DIVRM": lambda: x // y, "MOD": lambda: x % y, "<<": lambda: x << y,
            ">>": lambda: x >> y, "^": lambda: x ** y}[operator]()


class Run:
    """Follows the code of one word. `results` has what is written: registers, "address", "target" and "stored"."""
    def __init__(self, encoding, word):
        self.names = {name: Value(format(word >> low & (1 << width) - 1, f"0{width}b"))
                      for name, (low, width) in encoding.fields.items()}
        self.names |= {"TRUE": Value(True), "FALSE": Value(False)}
        self.results, self.loads, self.stored = {}, 0, []
        # What the conditions around a statement have tested.
        self.tests = frozenset()
        for code in encoding.code:
            self.block(Parser(code).block("the end"))

    def block(self, statements):
        for s in statements:
            getattr(self, s[0] + "_")(*s[1:])

    def under(self, tests, statements):
        before, self.tests = self.tests, self.tests | tests
        self.block(statements)
        self.tests = before

    def if_(self, tests, other):
        seen, is_open = frozenset(), True
        for test, statements in tests:
            if is_open:
                value = self.find(test)
                seen |= value.data | value.tested
                if value.value is not False:
                    self.under(seen, statements)
                is_open = value.value is not True
        if is_open:
            self.under(seen, other)
        # A test also decides about the numbers that a part sets which isn't run.
        for name in assigned([*(x for _, part in tests for x in part), *other]) if seen else []:
            old = self.names.get(name, NOTHING)
            self.names[name] = Value(old.value, old.data, old.tested | seen)

    def case_(self, what, cases, other):
        self.if_([(("in", what, values), statements) for values, statements in cases], other)

    def for_(self, name, first, way, last, statements):
        first, last = self.find(first).number(), self.find(last).number()
        if first is None or last is None:
            raise ValueError(f"the bounds of {name}")
        for i in range(first, last + 1) if way == "to" else range(first, last - 1, -1):
            self.names[name] = Value(i)
            self.block(statements)

    def do_(self, expression):
        self.find(expression)

    def let_(self, left, right):
        value = self.find(right) if right else NOTHING
        for name in [left] if left[0] == "name" else left[1]:
            self.names[name[1]] = Value(value.value if left[0] == "name" else None, value.data, value.tested | self.tests)

    def set_(self, left, right):
        self.store(left, self.find(right))

    def store(self, left, value, is_part=False):
        kind = left[0]
        if kind == "tuple":
            for item in left[1]:
                self.store(item, value.joined())
        elif kind == "part":
            self.store(left[1], value.joined(*(self.find(x) for s in left[2] for x in s[1:] if x)), True)
        elif kind == "field" and left[1] == ("name", "PSTATE"):
            for name in left[2]:
                self.write(FLAG_NAMES[name], value)
        elif kind == "field":
            if left[1][1] != "FPSR":
                self.store(left[1], value, True)
        elif kind == "name":
            if left[1] != "-":
                old = self.names.get(left[1], NOTHING) if is_part or self.tests else NOTHING
                self.names[left[1]] = Value(None if old.data or is_part or self.tests else value.value,
                                            value.data | old.data, value.tested | old.tested | self.tests)
        elif left[1] in ("X", "V", "SP", "Vpart"):
            number = self.find(left[2][0]).number() if left[2] else None
            if left[1] == "Vpart" and self.find(left[2][1]).number() == 1:
                # The lower half stays.
                value = value.joined(Value(None, frozenset({("vector", number)})))
            if left[1] != "X" or number != 31:
                self.write(("sp",) if left[1] == "SP" else ("general" if left[1] == "X" else "vector", number), value)
        elif left[1] == "Mem":
            self.address(left[2][0])
            self.stored.append(Value(None, value.data, value.tested | self.tests))
        elif left[1] != "FPSR":
            raise ValueError(f"a store to {left[1]}")

    def write(self, register, value):
        value = Value(None, value.data, value.tested | self.tests)
        # A register that a choice leaves alone keeps what it had.
        old = Value(None, frozenset({register}))
        self.results[register] = value.joined(self.results.get(register, old)) if self.tests else value

    def address(self, expression):
        self.results["address"] = self.find(expression).joined(self.results.get("address", NOTHING))

    def find(self, e):
        kind = e[0]
        if kind == "value":
            return Value(e[1])
        if kind == "name":
            # A name with a "_" that nothing set is one of an enumeration.
            return self.names.get(e[1], Value((e[1],)) if "_" in e[1] and e[1][0].isupper() else NOTHING)
        if kind == "tuple":
            return NOTHING.joined(*map(self.find, e[1]))
        if kind == "choose":
            test = self.find(e[1])
            parts = [self.find(x) for x, other in ((e[2], False), (e[3], True)) if test.value is not other]
            out = NOTHING.joined(*parts, value=parts[0].value if len(parts) == 1 else None)
            return Value(out.value, out.data, out.tested | test.data | test.tested)
        if kind == "one":
            a = self.find(e[2])
            value = a.value
            if value is not None:
                value = not value if e[1] == "!" else -a.number() if e[1] == "-" else "".join("10"[int(x)] for x in value)
            return a.joined(value=value)
        if kind == "two":
            a = self.find(e[2])
            if e[1] in ("&&", "||") and a.value is (e[1] == "||"):
                return a
            b = self.find(e[3])
            return a.joined(b, value=two(e[1], a, b))
        if kind == "in":
            what, values = self.find(e[1]), [self.find(x) for x in e[2]]
            met = [two("==", what, x) for x in values]
            return what.joined(*values, value=True if True in met else None if None in met else False)
        if kind == "field":
            if e[1] == ("name", "PSTATE"):
                return Value(None, frozenset(FLAG_NAMES.get(x, ()) for x in e[2]) - {()})
            return self.find(e[1])
        if kind == "part":
            return self.part(*e[1:])
        return self.call(*e[1:])

    def part(self, what, slices):
        what, value = self.find(what), None
        found = [(k, self.find(a), self.find(b) if b else None) for k, a, b in slices]
        if isinstance(what.value, str) and len(found) == 1:
            k, a, b = found[0]
            high, low = a.number(), b.number() if b else a.number()
            if high is not None and low is not None:
                if k:
                    high, low = {":": (high, low), "+:": (high + low - 1, high), "*:": ((high + 1) * low - 1, high * low)}[k]
                value = what.value[len(what.value) - 1 - high:len(what.value) - low]
        return what.joined(*(x for _, a, b in found for x in (a, b) if x), value=value)

    def call(self, name, arguments, sizes):
        if name == "Mem":
            self.address(arguments[0])
            self.loads += 1
            return Value(None, frozenset({("load", self.loads - 1)}))
        found = [self.find(a) for a in arguments]
        if name == "MemAtomic":
            self.address(arguments[0])
            self.loads += 1
            # The second argument is the number that CAS compares: it only decides about the store.
            self.stored.append(Value(None, found[2].data, found[1].data))
            return Value(None, frozenset({("load", self.loads - 1)}))
        if name in ("ShiftReg", "ExtendReg"):
            return self.call("X", arguments[:1], sizes).joined(*found[1:])
        if name in ("X", "V", "Vpart", "SP"):
            number = found[0].number() if found else None
            if name == "X" and number == 31:
                return NOTHING
            return Value(None, frozenset({("sp",) if name == "SP" else ("general" if name == "X" else "vector", number)}))
        if name == "ConditionHolds":
            code, flags = found[0].number(), {x: FLAGS & bit != 0 for x, bit in lists.FLAGS.items()}
            n, z, c, v = (flags[x] for x in ("flag_n", "flag_z", "flag_c", "flag_v"))
            holds = [z, c, n, v, c and not z, n == v, n == v and not z, True][code >> 1]
            return Value(holds != (code & 1 == 1 and code != 15), frozenset(FLAG_NAMES.values()))
        if name in ("BranchTo", "BranchNotTaken"):
            self.results["target"] = Value(None, found[0].data if name == "BranchTo" else frozenset(),
                                           found[0].tested | self.tests).joined(self.results.get("target", NOTHING))
            return NOTHING
        if name == "IsFeatureImplemented":
            return Value(True)
        # FPCR is 0.
        if name in ("FPCR", "IsMerging", "PC64", "FPSR"):
            return Value(False if name == "IsMerging" else None)
        if name in ("Zeros", "Ones") and not arguments:
            size = self.find(sizes[0]).number() if sizes else None
            return Value(None if size is None else ("0" if name == "Zeros" else "1") * size)
        value = None
        if name.startswith(("LowestSetBit", "HighestSetBit")) and found[0].value:
            ones = [i for i, b in enumerate(reversed(found[0].value)) if b == "1"]
            value = (ones[0] if name[0] == "L" else ones[-1]) if ones else -1
        if name in ("UInt", "SInt") and isinstance(found[0].value, str) and found[0].value:
            value = found[0].number() - (name == "SInt" and found[0].value[0] == "1") * (1 << len(found[0].value))
        return NOTHING.joined(*found, value=value)


# ## Comparing

# Their code is a call that isn't defined in these files. The manual's page on NZCV has the four flags in bits 31 to 28.
NOT_FOLLOWED = {"integer read_flags", "integer write_flags"}


def is_unpredictable(term):
    """Whether Arm leaves open what the word does: two loads into one register, or a new base that is also data."""
    if term[0] in ("pair", "pair_vector"):
        _, _, mode, t, u, base, _ = term
        return t == u or term[0] == "pair" and mode != ("offset",) and base[1:] in (t[1:], u[1:])
    return term[0] == "near" and term[2] != ("offset",) and term[3][1:] == term[4][1:]


def comparisons(run, listed):
    """For each part of a word: its name, Arm's sources, those of a choice or test, and those in `uses`, both kinds."""
    address, stored, results, target = listed

    def parts(name, value, data, picked):
        # A pair is one access in Arm's code, and Q registers are two in the model. So loads aren't told apart here.
        data_there, tested = ({x if x[0] != "load" else ("load",) for x in s} for s in (value.data, value.tested))
        return name, data_there, tested, set(data), set(picked)

    yield parts("the address", run.results.pop("address", NOTHING), address, ())
    yield parts("the next PC", run.results.pop("target", NOTHING), target, ())
    yield parts("a stored number", NOTHING.joined(*run.stored), [x for s in stored for x in s[0]],
                [x for s in stored for x in s[1]])
    listed_results = {to: (sources, picked, loaded) for to, sources, picked, loaded in results if to != ("fpsr",)}
    for to in listed_results.keys() | run.results.keys():
        if to not in run.results or to not in listed_results:
            # RMIF lists the flags that it leaves alone as coming from themselves.
            if to in run.results or listed_results[to] != ([to], [], []):
                yield f"{to[0]}, written only by {'Arm' if to in run.results else 'the model'}", set(), set(), {to}, set()
            continue
        sources, picked, loaded = listed_results[to]
        yield parts(to[0], run.results[to], list(sources) + [("load",)] * bool(loaded), picked)


def main():
    folder, arm, *rest = sys.argv[1:]
    each, seed = map(int, rest + ["2", "1"][len(rest):])
    r = random.Random(seed)
    known = list(encodings(arm))
    drawn = [(form, hardware.any_code(r, value, bits)) for form, allowed, bits, value in forms.read(folder)
             if allowed and form not in NOT_FOLLOWED for _ in range(8 * each)]
    decoded = words.decode(folder, [(word, 0) for _, word in drawn])
    some = [(form, word, d) for (form, word), d in zip(drawn, decoded) if d and not is_unpredictable(d[3])]
    wrong, noticed, count = 0, 0, collections.Counter(form for form, *_ in some)
    tested, more = collections.defaultdict(set), collections.defaultdict(set)
    for (form, word, d), listed in zip(some, lists.uses_of(folder, [(word, FLAGS) for _, word, _ in some])):
        encoding = max((e for e in known if word & e.bits == e.value), key=lambda e: e.bits.bit_count())
        parts = list(comparisons(Run(encoding, word), lists.plain(listed)))
        named = set().union(*(x for part in parts for x in part[1:]))
        for name, data, choices, sources, picked in parts:
            if not sources <= data | choices or not picked <= data | choices:
                wrong += 1
                print(f"  {d[2]}: {name} has {(sources | picked) - data - choices} only in uses, by {encoding.name}")
            if not sources <= data:
                tested[name].add(form)
            for source in (data | choices) - sources - picked:
                # All four flags count for each condition in Arm's code, and those that it reads in `uses`.
                more[name.split("_")[0], source[0].split("_")[0]].add(d[2].split()[0].split(".")[0])
            noticed += len(named - data - choices)
    forms_there = sum(1 for _, allowed, *_ in forms.read(folder) if allowed)
    print(f"{len(some)} words of {len(count)} of the {forms_there} forms: {wrong} parts with a register that isn't in Arm's "
          f"code. {noticed} additions of another register of the same word to one list would be noticed")
    for name, names in sorted(tested.items()):
        print(f"  Arm's code only tests a source of {name} in {len(names)} forms: {', '.join(sorted(names))}")
    for (name, source), names in sorted(more.items()):
        print(f"  Arm's code also has for {name} a source {source} in: {', '.join(sorted(names))}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
