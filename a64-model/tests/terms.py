# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Runs AnTT on generated files and reads the normal forms that it prints."""

import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "..", "a64", "antt")
X86 = os.path.join(HERE, "..", "..", "x86-model", "x86", "antt")
LIBRARY = os.path.join(HERE, "..", "..", "antt", "lib")
ANTT = os.environ.get("ANTT", os.path.join(HERE, "..", "..", "antt", "target", "release", "antt"))


def normal_form(folder, module, text, name):
    """What `name` computes to, where `text` is the source of a new module in `folder`, a folder for such files."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "antt-project.json"), "w") as f:
        f.write(
            '{ "name": "Test", "src": ".", "mounts": { "A64": "%s", "std": "%s", "native": "%s/native" },\n'
            '  "native-extensions": ["nat"] }\n' % tuple(map(os.path.realpath, (MODEL, LIBRARY, LIBRARY))))
    with open(os.path.join(folder, "Lib.antt"), "w") as f:
        f.write(f"pub mod {module}\n")
    path = os.path.join(folder, module + ".antt")
    with open(path, "w") as f:
        f.write(text)
    run = subprocess.run([ANTT, "nf", "--whole", "-j", "1", path, name], capture_output=True, text=True)
    if run.returncode != 0:
        raise SystemExit(f"antt nf {path} {name}: {run.stderr[:3000]}")
    return parse(run.stdout)


TOKEN = re.compile(r"[()]|∷|,|\[\]|[^\s(),]+")


def parse(text):
    """A term: a number, or a tuple of a constructor's name, without its module, and its arguments. Lists are Python
    lists, and pairs are tuples that begin with ",". """
    tokens = TOKEN.findall(text)
    at = 0

    def atom():
        nonlocal at
        token = tokens[at]
        at += 1
        if token == "(":
            inner = expression()
            assert tokens[at] == ")", tokens[at - 5:at + 5]
            at += 1
            return inner
        if token.isdigit():
            return int(token)
        return (token.split(".")[-1],) if token != "[]" else []

    def expression():
        nonlocal at
        items = []
        while True:  # a loop, since lists are long
            head = atom()
            args = []
            while at < len(tokens) and tokens[at] not in (")", "∷", ","):
                args.append(atom())
            if args:
                head = head + tuple(args)
            if at < len(tokens) and tokens[at] == "∷":
                at += 1
                items.append(head)
                continue
            if at < len(tokens) and tokens[at] == ",":
                at += 1
                assert not items or head == []
                return (",", items or head, expression())
            break
        if items:
            assert head == []
            return items
        return head

    result = expression()
    assert at == len(tokens), tokens[at:at + 10]
    return result
