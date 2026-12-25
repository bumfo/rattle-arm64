#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Changes one signature of a function of macOS, or the model's table, and expects that logic/darwin/host then
fails, which compares them.

    refused.py [NAME]

ANTT names the `antt` program. With NAME only that change is tried. It takes some seconds."""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
LOGIC = os.path.normpath(os.path.join(HERE, "../.."))
ANTT = os.environ.get("ANTT", os.path.join(LOGIC, "../../antt/target/release/antt"))

SHAPES, SIGNATURES, CALLS = "signatures/src/Shapes.antt", "signatures/src/Signatures.antt", "calls/src/Calls.antt"

# What is wrong, the file below logic/darwin, what stands there once, and what to write instead.
CHANGES = [
    ("control", SHAPES, "-- Each function's operands and answer.", "-- Each function's answer and operands."),
    ("a buffer that is sent and not filled", SHAPES, '("read", λ test. returns_number [ takes_u32, fills_bytes ]', '("read", λ test. returns_number [ takes_u32, sends_bytes ]'),
    ("a struct stat of Linux's size", SHAPES, "takes_u32, fills_struct 144 ] test (some 1)),\n  (\"fstatat\"", "takes_u32, fills_struct 136 ] test (some 1)),\n  (\"fstatat\""),
    ("close gives no error", SHAPES, '("close", λ test. returns_number [ takes_u32 ] test (some 1))', '("close", λ test. returns_word [ takes_u32 ] test)'),
    ("isatty gives only 0", SHAPES, '("isatty", λ test. returns_number [ takes_u32 ] test (some 2))', '("isatty", λ test. returns_number [ takes_u32 ] test (some 1))'),
    ("fcntl gives only 0", SHAPES, '("fcntl_fullfsync",\n      λ test. returns_number [ takes_u32, takes_u32, takes_u32 ] test (some 2147483648))', '("fcntl_fullfsync",\n      λ test. returns_number [ takes_u32, takes_u32, takes_u32 ] test (some 1))'),
    ("_exit returns", SHAPES, '("_exit", λ _. stops_program)', '("_exit", λ test. returns_number [ takes_u32 ] test (some 1))'),
    ("a function that is missing", SHAPES, '  ("getuid", λ test. returns_number [] test (some 4294967296)),\n', ""),
    ("openat with O_ASYNC", SIGNATURES, " && not (has_flag flags 0x40)", ""),
    ("fcntl with another command", SIGNATURES, '("fcntl_setfd", is_command 2)', '("fcntl_setfd", is_command 4)'),
    ("the size of a page as a call", SIGNATURES, '  ("sysconf", λ argument. not (eqb (argument 0) 29)),\n', ""),
]


def is_accepted(file, old, new):
    folder = tempfile.mkdtemp()
    try:
        # The mounts are relative, so the copy is as deep as the original, with links beside it.
        logic = os.path.join(folder, "rattle/logic")
        os.makedirs(logic)
        os.symlink(os.path.realpath(os.path.join(LOGIC, "../antt")), os.path.join(folder, "rattle/antt"))
        for name in os.listdir(LOGIC):
            if name != "darwin":
                os.symlink(os.path.join(LOGIC, name), os.path.join(logic, name))
        shutil.copytree(os.path.join(LOGIC, "darwin"), os.path.join(logic, "darwin"))
        path = os.path.join(logic, "darwin", file)
        text = open(path).read()
        if text.count(old) != 1:
            sys.exit(f"the old text is {text.count(old)} times in {file}: {old}")
        with open(path, "w") as out:
            out.write(text.replace(old, new))
        done = subprocess.run([ANTT, "check", "-j", "4", os.path.join(logic, "darwin/host")], capture_output=True, text=True)
        if done.returncode and "signatures_agree" not in done.stdout + done.stderr and "Proofs.antt" not in done.stdout + done.stderr:
            sys.exit("it fails for another reason: " + (done.stdout + done.stderr)[-1500:])
        return done.returncode == 0
    finally:
        shutil.rmtree(folder)


wrong = 0
for name, *change in CHANGES:
    if len(sys.argv) > 1 and sys.argv[1] != name:
        continue
    is_right = is_accepted(*change) == (name == "control")
    wrong += not is_right
    print("ok      " if is_right else "WRONG   ", name, flush=True)
sys.exit(1 if wrong else 0)
