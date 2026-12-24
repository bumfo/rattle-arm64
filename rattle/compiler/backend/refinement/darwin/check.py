#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Checks the statement about programs for macOS with plain antt.

usage: check.py [arguments of `antt check`]

It writes two folders below rattle/build for antt to load: call-table, as bootstrap/steps.sh does, and
behavior-darwin, which is refinement/behavior with the target of behavior/TheTarget.antt. ANTT names
another antt than ../antt/target/release/antt.
"""
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, "../../../.."))
MODEL = os.path.join(RATTLE, "../x86-model")
BUILD = os.path.join(RATTLE, "build")


def write(path, text):
    """An unchanged file stays as it is, since antt's cache goes by its content and another may read it."""
    if os.path.exists(path) and open(path).read() == text:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as out:
        out.write(text)


def body(text):
    """All but the license header, which the lock's sums leave out."""
    lines = text.splitlines(keepends=True)
    if lines and lines[0].startswith("-- Copyright "):
        end = 0
        for number, line in enumerate(lines):
            if not re.match(r"--( .*)?$", line):
                break
            if re.match(r"-- (SPDX-License-Identifier: |Modified by )", line):
                end = number + 1
                break
        return "".join(lines[end:])
    return text


def write_call_table():
    out = os.path.join(BUILD, "call-table/src")
    parents = {}
    for line in open(os.path.join(RATTLE, "logic/linux/table/model.lock")):
        wanted, path = line.split()
        text = body(open(os.path.join(MODEL, path)).read())
        if hashlib.sha256(text.encode()).hexdigest() != wanted:
            sys.exit(f"{path} in the model of x86 differs from logic/linux/table/model.lock")
        module = path.split("/", 3)[3]
        write(os.path.join(out, module), re.sub(r"\bX86(User)?\.([A-Z])", r"RattleCallTable.\2", text))
        parent = ""
        for part in module.removesuffix(".antt").split("/"):
            parents.setdefault(parent, {})[f"pub mod {part}\n"] = None
            parent += "/" + part
    for parent, children in parents.items():
        if not os.path.exists(out + parent + ".antt"):
            write(out + parent + "/Lib.antt", "".join(children))


def write_behavior():
    source, out = os.path.join(HERE, "../behavior"), os.path.join(BUILD, "behavior-darwin")
    wanted = {}
    for folder, _, names in os.walk(os.path.join(source, "src")):
        for name in names:
            path = os.path.join(folder, name)
            wanted[os.path.relpath(path, source)] = open(path).read()
    wanted["src/TheTarget.antt"] = open(os.path.join(HERE, "behavior/TheTarget.antt")).read()
    project = open(os.path.join(source, "antt-project.json")).read()
    # That folder is three levels nearer to the top than this one's.
    wanted["antt-project.json"] = project.replace("../../../../", "../../")
    for path, text in wanted.items():
        write(os.path.join(out, path), text)
    for folder, _, names in os.walk(out):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.relpath(path, out) not in wanted:
                os.remove(path)


write_call_table()
write_behavior()
if sys.argv[1:] == ["--only-write"]:
    sys.exit()
antt = os.environ.get("ANTT", os.path.join(RATTLE, "../antt/target/release/antt"))
sys.exit(subprocess.run([antt, "check", "-j", os.environ.get("JOBS", "4"), *sys.argv[1:], "."], cwd=HERE).returncode)
