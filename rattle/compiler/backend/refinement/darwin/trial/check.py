#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Checks the trial statements with plain antt.

usage: check.py [--next COMMIT] [arguments of `antt check`]

The repository has several libraries twice under one name, for the two processors and page sizes. The trial needs
the libraries of the Mac and those of the thread library together. So this copies what antt reads to
rattle/build/trial and gives each name one folder there. bootstrap/mounts/generate.sh, refinement/darwin/check.py,
refinement/races/a64/check.sh and bootstrap/proof-a64/check.sh have to have made rattle/build before.

--next takes the folders a64-model and refinement of another commit of proof-calls and applies
the patches in `next`, which fit 71ad9fe42. ANTT names another antt than ../antt/target/release/antt.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "../../../../../.."))
REFINEMENT = "rattle/compiler/backend/refinement"
TRIAL = REFINEMENT + "/darwin/trial"

# Which folder a name means, where the projects differ.
CHOSEN = {
    "RattleBehavior": REFINEMENT + "/behavior",
    "RattleInstances": REFINEMENT + "/instances",
    "RattleFunction": REFINEMENT + "/function",
    "RattleThreads": REFINEMENT + "/threads",
    "RattleTraces": "rattle/build/traces-darwin",
    "RattleBehaviorTests": "rattle/build/behavior-tests-darwin",
    "A64": "rattle/bootstrap/proof-a64/model",
    "A64Order": REFINEMENT + "/races/a64/order/model",
    "ByteOrder": "a64-model/order/bytes",
    "MacOS": "a64-model/macos/antt",
    "MacOSOrder": "a64-model/order/macos",
    "RattleDarwin": REFINEMENT + "/darwin",
    "RattleDarwinLemmas": REFINEMENT + "/darwin/lemmas",
    "RattleDarwinTests": REFINEMENT + "/darwin/tests",
    "RattleTrial": TRIAL,
}


def copy(tree, name, skip=()):
    """What antt reads. A link into the repository leads into the copy afterwards."""
    source, target = os.path.join(ROOT, name), os.path.join(tree, name)
    for folder, folders, files in os.walk(source):
        folders[:] = [f for f in folders if os.path.join(folder, f) not in skip]
        links = [f for f in folders if os.path.islink(os.path.join(folder, f))]
        for name in files + links:
            path = os.path.join(folder, name)
            if not (name.endswith(".antt") or name == "antt-project.json" or os.path.islink(path)):
                continue
            place = os.path.join(target, os.path.relpath(path, source))
            os.makedirs(os.path.dirname(place), exist_ok=True)
            if os.path.islink(path):
                to = os.readlink(path).replace(ROOT + "/", tree + "/", 1)
                os.symlink(to, place)
            else:
                shutil.copyfile(path, place)


def join(tree):
    """Each name gets one folder, in all projects that the trial reaches."""
    named = {name: os.path.join(tree, folder) for name, folder in CHOSEN.items()}
    waiting, seen = [os.path.join(tree, TRIAL)], set()
    while waiting:
        folder = os.path.realpath(waiting.pop())
        path = os.path.join(folder, "antt-project.json")
        if folder in seen or not os.path.exists(path):
            continue
        seen.add(folder)
        project = json.load(open(path))
        mounts = {}
        for name, place in project.get("mounts", {}).items():
            own = os.path.normpath(os.path.join(folder, place))
            if os.path.realpath(own) == folder:
                mounts[name] = place
                continue
            place = named.setdefault(name, own)
            mounts[name] = os.path.relpath(place, folder)
            if "/antt/" not in place:
                waiting.append(place)
        if mounts != project.get("mounts", {}):
            project["mounts"] = mounts
            json.dump(project, open(path, "w"), indent=2)


def main():
    arguments = sys.argv[1:]
    commit = None
    if arguments[:1] == ["--next"]:
        commit, arguments = arguments[1], arguments[2:]
    antt = os.environ.get("ANTT", os.path.join(ROOT, "antt/target/release/antt"))
    if not os.path.exists(antt):
        sys.exit("no antt at " + antt + ": set ANTT")
    tree = os.path.join(ROOT, "rattle/build", "trial-next" if commit else "trial")
    if os.path.isdir(tree):
        shutil.rmtree(tree)
    build = os.path.join(ROOT, "rattle/build")
    skip = [os.path.join(build, name) for name in ("trial", "trial-next")]
    for folder in ("rattle/compiler", "rattle/logic", "rattle/bootstrap", "rattle/build", "a64-model"):
        copy(tree, folder, skip)
    # Some files are links into these.
    others = ["rattle/" + name for name in ("library", "third_party", "tests", "tools", "examples")]
    for folder in ["antt", "x86-model", *others]:
        if os.path.isdir(os.path.join(ROOT, folder)):
            os.symlink(os.path.join(ROOT, folder), os.path.join(tree, folder))
    copy(tree, "rattle/antt")
    if commit:
        folders = ["a64-model", REFINEMENT]
        files = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", commit, *folders],
            cwd=ROOT, check=True, capture_output=True, text=True).stdout.split("\n")
        files = [f for f in files if f.endswith(".antt") and not f.startswith(TRIAL)]
        archive = subprocess.run(["git", "archive", commit, *files], cwd=ROOT, check=True, capture_output=True)
        subprocess.run(["tar", "-x", "-C", tree], input=archive.stdout, check=True)
        # As races/a64/order/check.sh does.
        shutil.rmtree(os.path.join(tree, "rattle/build/a64-order"))
        shutil.copytree(
            os.path.join(tree, "a64-model/order/instructions/A64Order"),
            os.path.join(tree, "rattle/build/a64-order"))
        for name in sorted(os.listdir(os.path.join(HERE, "next"))):
            subprocess.run(["patch", "-p1", "-s", "-i", os.path.join(HERE, "next", name)], cwd=tree, check=True)
    # The Mac's target, and the examples that the trial uses.
    shutil.copyfile(
        os.path.join(ROOT, REFINEMENT, "darwin/behavior/TheTarget.antt"),
        os.path.join(tree, REFINEMENT, "behavior/src/TheTarget.antt"))
    examples = os.path.join(tree, REFINEMENT, "darwin/tests/src/Lib.antt")
    text = "".join(
        "pub " + line if line.startswith("mod ") else line for line in open(examples))
    open(examples, "w").write(text)
    join(tree)
    done = subprocess.run([antt, "check", *arguments, "."], cwd=os.path.join(tree, TRIAL))
    sys.exit(done.returncode)


if __name__ == "__main__":
    main()
