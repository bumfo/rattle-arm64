#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""start_variants.py [--same] [WORD]: checks that antt refuses wrong start code and wrong statements about it.

Each variant changes one place of the copy that check.py makes in rattle/build/whole. The proofs that go by it have to
be refused then, with the given words in an error. --same keeps the copy that is there and brings only this folder's
sources into it. WORD picks the variants with this word in their descriptions. ANTT is as for check.py."""

import os
import subprocess
import sys

sys.dont_write_bytecode = True
import check  # noqa: E402

MAC = "rattle/compiler/backend/runtime/specs/Mac.antt"
SOURCES = check.WHOLE + "/src/"
START = SOURCES + "Runtime/Start/"
# The words of a real file are compared with the start code there.
WORDS = "rattle/compiler/backend/runtime/mac/tests"
IN_FILE = WORDS + "/src/Start.antt"

# What is wrong, the file, its text there, what stands in its place, the file of src that has to be refused, and words
# of the error. `File` is the real file's words in WORDS, and all others are files of this folder.
VARIANTS = [
    # The start code.
    ("the first thread's limit is a page too low", MAC,
     "    ▹ Is (Alu Add R15 (Imm reserve))\n    ▹ Is (Alu Add R15 (Imm (pos 16384)))",
     "    ▹ Is (Alu Add R15 (Imm reserve))", "Runtime/Start/Launches",
     "one has `Is (Alu instruction-AluOp.Add R15 (Imm (pos reserve)))`"),
    ("no null follows the copied arguments", MAC,
     "    ▹ EndsList\n    ▹ Is (Mov Rcx (Reg Rsi))", "    ▹ Is (Mov Rcx (Reg Rsi))", "Runtime/Start/Copying",
     "one has `Mov Rcx (Reg Rsi)` (expected)"),
    ("the lists of the inputs begin right behind the stack", MAC,
     "    Is (Lea R9 (offset_from Rsp (pos 16)))\n", "    Is (Lea R9 (offset_from Rsp (pos 0)))\n",
     "Runtime/Start/Copying",
     "TacticRefused: in `copies_strings`"),
    ("the start code maps no byte for the gap behind the stack", MAC,
     "first_end reserve + 16", "first_end reserve", "Runtime/Start/Launches",
     "TacticRefused: in `launches`"),
    ("a function of libSystem is called without a barrier before it", MAC,
     "    ▹ Orders\n    ▹ Is (CallIndirect register)\n", "    ▹ Is (CallIndirect register)\n",
     "Runtime/Start/Functions",
     "one has `IsWord` (expected)"),
    ("a function of libSystem comes back to no barrier", MAC,
     "    ▹ Is (CallIndirect register)\n    ▹ Orders\n", "    ▹ Is (CallIndirect register)\n",
     "Runtime/Start/Functions", "in `gets_ready`"),
    ("a call needs no note that nothing was stored since the barrier", START + "Fenced.antt",
     "    → ghost.is_clean ≡ true\n    → is_between_fences other",
     "    → ghost.is_clean ≡ ghost.is_clean\n    → is_between_fences other",
     "Runtime/Start/Fenced", "expected type `ghost.is_clean ≡ true`"),
    ("the page below the stack isn't protected", MAC,
     "    ▹ ProtectsFirstPage failed\n", "", "Runtime/Start/Launches",
     "one has `Is (MovAbs Rax (first_end (pos reserve)))`"),
    # Statements.
    ("the main stack has the page that is protected", START + "Begins.antt",
     "range (place.start + page_bytes) (stack_end - page_bytes)", "range place.start stack_end",
     "Runtime/Start/Started",
     "NoProofFound: in `stack_in_pages`"),
    ("the settings have another size of the tables", START + "Begins.antt",
     "given.parts.tables, given.parts.stack ]", "given.parts.tables + 8, given.parts.stack ]",
     "Runtime/Start/Started",
     "one has `given.parts.tables + 8`"),
    ("the bounds of the inputs name another end", START + "Begins.antt",
     "end = inputs.strings + size_of_strings launch.arguments launch.environment;",
     "end = inputs.strings + size_of_strings launch.arguments launch.environment + 1;", "Runtime/Start/Started",
     "TypeMismatch: in `gets_to_main`"),
    ("the file is entered behind its first instruction", START + "Begins.antt",
     "loaded.at + layout.entry ≡ given.linked", "loaded.at + layout.entry + 4 ≡ given.linked",
     "Runtime/Start/Started",
     "TypeMismatch: in `begins`"),
    ("a slot may have another function than the start code calls", START + "Begins.antt",
     "≡ some (function_of listed))", "≡ start.environment.entries 0)", "Runtime/Start/Started",
     "one has `setting.loading.fixed.entries`"),
    ("the start may take more than MIR's budget has for it", START + "Begins.antt",
     "reserve + 16 ≤ source.config.thread_overhead", "reserve ≤ source.config.thread_overhead",
     "Runtime/Start/Started",
     "TacticRefused: in `size_fits`"),
    ("the tables' memory isn't empty at first", START + "Begins.antt",
     ".bytes (cache_of (linking inputs)).empty address\n", ".bytes (cache_of (linking inputs)).empty address + 1\n",
     "Runtime/Start/Started",
     "TypeMismatch: in `has_first`"),
    ("the pointers may be written into the list of the pointers", START + "Begins.antt",
     "          × (fills address ≡ false)\n", "          × (fills address ≡ fills address)\n",
     "Runtime/Start/Started",
     "expected type `can.fills address ≡ false`"),
    ("what the start code wrote into the image isn't said to be right", START + "Begins.antt",
     "(filled_file entries) address ≡ n)", "(filled_file entries) address ≡ given.linked.start)",
     "Runtime/Start/Started",
     "expected type `t.bytes address ≡ n`"),
    # The words of a file.
    ("a file's start code stores no null after the arguments", MAC,
     "    ▹ EndsList\n    ▹ Is (Mov Rcx (Reg Rsi))", "    ▹ Is (Mov Rcx (Reg Rsi))", "File", "in `launches`"),
    ("a file's start code has the first thread's limit a page lower", MAC,
     "    ▹ Is (Alu Add R15 (Imm reserve))\n    ▹ Is (Alu Add R15 (Imm (pos 16384)))",
     "    ▹ Is (Alu Add R15 (Imm reserve))", "File", "in `launches`"),
    ("a file has nop where the page is added to the limit", IN_FILE, "0xb14012f7", "0xd503201f", "File",
     "in `launches`"),
    ("a file has nop in place of a barrier", IN_FILE, "0xf9603908, 0xd5033bbf", "0xf9603908, 0xd503201f", "File",
     "in `launches`"),
    ("a file calls main at another address", IN_FILE, "main_at = 0x100010010", "main_at = 0x100010014", "File",
     "in `starts`"),
    ("a file is linked for a stack of another size", IN_FILE, "pub launches : Launches (2 ^ 23)",
     "pub launches : Launches (2 ^ 24)", "File", "in `launches`"),
]


def main():
    arguments, same = sys.argv[1:], False
    if arguments[:1] == ["--same"]:
        arguments, same = arguments[1:], True
    word, good = (arguments + [""])[0], True
    antt = os.environ.get("ANTT", os.path.join(check.ROOT, "antt/target/release/antt"))
    tree = os.path.join(check.ROOT, "rattle/build/whole")
    (check.bring if same else check.make)(tree)
    for what, file, old, new, checked, words in VARIANTS:
        if word not in what:
            continue
        path = os.path.join(tree, file)
        right = open(path).read()
        assert right.count(old) == 1, (what, right.count(old))
        # The unchanged file has to be accepted, else a refusal says nothing about the change.
        folder = os.path.join(tree, WORDS if checked == "File" else check.WHOLE)
        run = [antt, "check", "-j", "3", "src/" + ("Start" if checked == "File" else checked) + ".antt"]
        before = subprocess.run(run, cwd=folder, capture_output=True, text=True)
        try:
            open(path, "w").write(right.replace(old, new))
            after = subprocess.run(run, cwd=folder, capture_output=True, text=True)
        finally:
            open(path, "w").write(right)
        text = after.stdout + after.stderr
        errors = [line for line in text.splitlines() if line.startswith("src/")
                  and not any(word in line for word in (" warning: ", " note: ", "DependsOnUnadmitted"))]
        refused = before.returncode == 0 and after.returncode != 0 and bool(errors) and words in text
        good &= refused
        print("%s: %s" % (what, "refused" if refused else "NOT REFUSED"), flush=True)
        if not refused or not words:
            print("  before %d, after %d" % (before.returncode, after.returncode))
            print("  " + "\n  ".join(line[:260] for line in errors[:4]), flush=True)
    sys.exit(not good)


if __name__ == "__main__":
    main()
