#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Checks that a verdict for macOS is the premise of `IsBuiltForMac`, and that it isn't if a verdict names another
table, target or loader.

It runs ../check.py --only-write first. Then it writes rattle/build/verdict-calls-darwin, which is logic/darwin/calls
with all of the model of macOS: a library's name can stand for one folder only, and the logic has only the files that
it needs. ANTT names another antt than ../antt/target/release/antt."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, "../../../../.."))
SOURCE = os.path.join(RATTLE, "logic/darwin/calls")
OUT = os.path.join(RATTLE, "build/verdict-calls-darwin")
ANTT = os.environ.get("ANTT", os.path.join(RATTLE, "../antt/target/release/antt"))

# What is wrong, a file of logic/darwin/calls/src, what stands there once, and what to write instead.
CHANGES = [
    ("_exit takes a whole int", "Calls.antt", "exit_operands [ int u8 (pos code) ]", "exit_operands [ int i32 (pos code) ]"),
    ("openat may ask for signals", "Calls.antt", " && not (has_bit flags O_ASYNC)", ""),
    ("fcntl may have another command", "Calls.antt", "eqb command own\n", "true\n"),
    ("a failure of close has any number", "Calls.antt", "allows_failure _ error = ltb error 4095", "allows_failure _ _ = true"),
    ("a list may fill where it sends", "Calls.antt", "meaning (_, writev) = some (with_list false at_cursor)", "meaning (_, writev) = some (with_list true at_cursor)"),
    ("one function is missing", "Calls.antt", '  ("fsync", fsync),\n', ""),
    ("pages of 4 KiB", "Target.antt", "aarch64_darwin = lp64 16384", "aarch64_darwin = lp64 4096"),
    ("a loader that gives any input", "Loading.antt", "\n\nabbrev pub darwin_loader : Loader Inputs\ndarwin_loader = linux_loader",
     "\nfrom std.Bool use true\n\nabbrev pub darwin_loader : Loader Inputs\ndarwin_loader = record linux_loader { may_give = λ _. true }"),
]


def write(out, change=None):
    """The copy. What is the same stays as it is, since antt's cache goes by it."""
    project = json.load(open(os.path.join(SOURCE, "antt-project.json")))
    for name, path in project["mounts"].items():
        project["mounts"][name] = os.path.normpath(os.path.join(SOURCE, path))
    project["mounts"]["MacOS"] = os.path.normpath(os.path.join(RATTLE, "../a64-model/macos/antt"))
    texts = {"antt-project.json": json.dumps(project, indent=2)}
    for file in os.listdir(os.path.join(SOURCE, "src")):
        texts["src/" + file] = open(os.path.join(SOURCE, "src", file)).read()
    if change:
        file, old, new = change
        if texts["src/" + file].count(old) != 1:
            sys.exit(f"the old text is {texts['src/' + file].count(old)} times in {file}: {old}")
        texts["src/" + file] = texts["src/" + file].replace(old, new)
    os.makedirs(os.path.join(out, "src"), exist_ok=True)
    for file, text in texts.items():
        path = os.path.join(out, file)
        if not os.path.exists(path) or open(path).read() != text:
            open(path, "w").write(text)
    for file in os.listdir(os.path.join(out, "src")):
        if "src/" + file not in texts:
            os.remove(os.path.join(out, "src", file))


def check(folder):
    return subprocess.run([ANTT, "check", "-j", os.environ.get("JOBS", "4"), *sys.argv[1:], "."], cwd=folder, capture_output=True, text=True)


def is_refused(change):
    """Whether these lemmas fail with a copy that has the change, and nothing else does."""
    with tempfile.TemporaryDirectory() as folder:
        folder = os.path.realpath(folder)
        write(os.path.join(folder, "calls"), change)
        project = json.load(open(os.path.join(HERE, "antt-project.json")))
        project["mounts"] = {name: os.path.normpath(os.path.join(HERE, path)) for name, path in project["mounts"].items()}
        project["mounts"]["RattleDarwinCalls"] = os.path.join(folder, "calls")
        os.makedirs(os.path.join(folder, "own/src"))
        json.dump(project, open(os.path.join(folder, "own/antt-project.json"), "w"))
        shutil.copy(os.path.join(HERE, "src/Lib.antt"), os.path.join(folder, "own/src"))
        done = check(os.path.join(folder, "own"))
        text = done.stdout + done.stderr
        # The changed copy itself has to pass, and one of the three lemmas has to be what fails.
        failed = re.findall(r"^(.*?): (\d+) declaration\(s\) admitted, (\d+) rejected", text, re.M)
        if done.returncode and [file for file, _, rejected in failed if int(rejected)] != ["./src/Lib.antt"]:
            sys.exit("it fails for another reason:\n" + text[-3000:])
        if os.environ.get("SHOW"):
            print("\n".join(line for line in text.splitlines() if re.match(r"\./src/Lib\.antt:\d+:\d+: \w+: ", line)))
        return done.returncode != 0


subprocess.run([sys.executable, os.path.join(HERE, "../check.py"), "--only-write"], check=True)
write(OUT)
done = check(HERE)
text = done.stdout + done.stderr
print(re.search(r"\d+ libraries checked together.*", text)[0] if not done.returncode else text, flush=True)
wrong = done.returncode != 0
for name, *change in CHANGES:
    refused = is_refused(change)
    wrong |= not refused
    print("refused " if refused else "ACCEPTED", name, flush=True)
sys.exit(1 if wrong else 0)
