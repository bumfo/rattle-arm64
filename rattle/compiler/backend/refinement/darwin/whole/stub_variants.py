#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""stub_variants.py [--same] [WORD]: checks that antt refuses wrong routines and wrong statements about them.

Each variant changes one place of the copy that check.py makes in rattle/build/whole. The proof that goes by it has to
be refused then: the named declaration, or one that the named file needs. --same keeps the copy that is there and brings
only this folder's sources into it. WORD picks the variants with this word in their descriptions. ANTT is as for
check.py."""

import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
import check  # noqa: E402

SPECS = "rattle/compiler/backend/runtime/specs/"
MAC, LAUNCH, OBJECT = SPECS + "Mac.antt", SPECS + "MacLaunch.antt", SPECS + "MacObject.antt"
SOURCES = check.WHOLE + "/src/"
HOST, LIBSYSTEM, PLACED = SOURCES + "Host.antt", SOURCES + "Libsystem.antt", SOURCES + "Runtime/Placed.antt"
STUBS = check.REFINEMENT + "/threads/src/Stubs.antt"
HERE = "Runtime/Stubs/"

# What is wrong, the file, its text there, what stands in its place, the file of src that is checked, and the
# declaration that has to be refused. A list of such changes can stand for one.
VARIANTS = [
    # The routines.
    ("a wait without a limit is one with a limit", MAC,
     "    ▹ Binds forever\n    ▹ CallsFunction Function.Wait\n",
     "    ▹ Binds forever\n    ▹ CallsFunction Function.WaitWithTimeout\n", "Waiting", "sleeps_forever"),
    ("a wait looks at eight bytes", MAC,
     "    ▹ Is (Mov Rdx (Imm (pos 4)))\n    ▹ RefersToLabel (JumpIf Equal) forever",
     "    ▹ Is (Mov Rdx (Imm (pos 8)))\n    ▹ RefersToLabel (JumpIf Equal) forever", "Waiting", "sleeps_forever"),
    ("a wake of all wakes one", MAC,
     "CallsFunction Function.WakeAll", "CallsFunction Function.WakeOne", "Waiting", "wakes_there"),
    ("a wake tests only whether its address is even", MAC,
     "Is (Alu And Rdx (Imm (pos 3)))", "Is (Alu And Rdx (Imm (pos 1)))", "Waiting", "wakes_there"),
    ("mmap gives pages that other processes have too", MAC,
     "Is (Mov Rcx (Imm (pos 0x1002)))", "Is (Mov Rcx (Imm (pos 0x1001)))", "Pages", "does_map"),
    ("an unmap of nothing asks macOS", MAC,
     "    ▹ Is (Alu Cmp Rsi (Imm (pos 0)))\n    ▹ RefersToLabel (JumpIf Equal) done\n    ▹ Unmaps",
     "    ▹ Is (Alu Cmp Rsi (Imm (pos 0)))\n    ▹ RefersToLabel (JumpIf NotEqual) done\n    ▹ Unmaps", "Pages",
     "does_unmap"),
    ("a program gets errno with the wrong sign", MAC,
     "    ▹ Is (Alu Sub Rax (Reg Rcx))\n    ▹ Binds succeeded", "    ▹ Is (Mov Rax (Reg Rcx))\n    ▹ Binds succeeded",
     "Answers", "takes_error"),
    ("the report goes to another descriptor", MAC,
     "Is (MovAbs Rdi (2 ^ 32 + 2))", "Is (MovAbs Rdi (2 ^ 32 + 1))", "Report", "asks_write"),
    ("a function of libSystem is called without a barrier before it", MAC,
     "    ▹ Orders\n    ▹ Is (CallIndirect register)\n", "    ▹ Is (CallIndirect register)\n", "Routine",
     "calls_slot"),
    ("a function of libSystem comes back without a barrier behind it", MAC,
     "    ▹ Is (CallIndirect register)\n    ▹ Orders\n", "    ▹ Is (CallIndirect register)\n", "Routine", "calls_slot"),
    # In these the statements beside are changed in the same way, so the proof itself has to fail.
    ("getpid's answer has 32 bits without a sign", [
        (OBJECT, 'of (codes "getpid") Answer.Int', 'of (codes "getpid") Answer.Number'),
        (SOURCES + HERE + "Plainly.antt", '"getpid" getpid Answer.Int', '"getpid" getpid Answer.Number')],
     "Plainly", "is_getpid"),
    ("the mode of openat goes into a register", [
        (OBJECT, 'answer = Answer.Int; fixed = some 3', 'answer = Answer.Int; fixed = none'),
        (SOURCES + HERE + "Commands.antt", "  fixed = some 3;", "  fixed = none;")], "Commands", "does_openat"),
    ("a command of fcntl has one fixed argument", [
        (OBJECT, "  fixed = some 2;", "  fixed = some 1;"),
        (SOURCES + HERE + "Commands.antt", "  fixed = some 2;", "  fixed = some 1;")], "Commands", "does_command"),
    ("getcwd's answer is taken for a number of bytes", [
        (OBJECT, 'of (codes "getcwd") Answer.Address', 'of (codes "getcwd") Answer.Word'),
        (SOURCES + HERE + "Special.antt", 'plainly "getcwd" Answer.Address', 'plainly "getcwd" Answer.Word')],
     "Special", "getcwd_is_usual"),
    # Spawn and the new thread.
    ("the entry of a new thread is left by a plain store", MAC,
     "Ordered (Store Bits64 (offset_from Rsi (negsuc 31)) Rax)", "Is (Store Bits64 (offset_from Rsi (negsuc 31)) Rax)",
     "Started", "leaves_record"),
    ("the entry and its argument change places", MAC,
     "    ▹ Is (Mov Rax (Mem (offset_from Rsp (pos 0))))\n    ▹ Ordered (Store Bits64 (offset_from Rsi (negsuc 31)) Rax)",
     "    ▹ Is (Mov Rax (Mem (offset_from Rsp (pos 8))))\n    ▹ Ordered (Store Bits64 (offset_from Rsi (negsuc 31)) Rax)",
     "Started", "leaves_record"),
    ("a refused thread's region isn't given back", LAUNCH,
     "    ▹ Is (Mov Rsi (Mem (offset_from Rsp (pos 16))))\n    ▹ Unmaps\n",
     "    ▹ Is (Mov Rsi (Mem (offset_from Rsp (pos 16))))\n", "Spawning", "does_spawn"),
    ("a refused thread counts as one that started", MAC,
     "    ▹ Is (Alu Cmp Rax (Imm (pos 0)))\n    ▹ RefersToLabel (JumpIf NotEqual) failed\n\nabbrev pub LoadsAttributes",
     "    ▹ Is (Alu Cmp Rax (Imm (pos 0)))\n    ▹ RefersToLabel (JumpIf Equal) failed\n\nabbrev pub LoadsAttributes",
     "Started", "answers"),
    ("the new region has no room for a page in part", LAUNCH,
     "    ▹ FindsRegionSize reserve\n    ▹ RoundsUpToPages\n", "    ▹ FindsRegionSize reserve\n", "Spawning",
     "finds_size"),
    ("a new thread takes its region's start for its argument", LAUNCH,
     "Is (Mov Rdi (Mem (offset_from Rax (pos 8))))", "Is (Mov Rdi (Mem (offset_from Rax (pos 16))))", "Child",
     "child_runs"),
    ("a new thread unmaps the stack that it runs on", LAUNCH,
     "    ▹ IsWord (0xB400_0020 + 24)\n    ▹ IsWord (with_number 0x9100_0000 31 24 0 false)\n    ▹ Is (Mov Rdi",
     "    ▹ IsWord (0xB400_0020 + 24)\n    ▹ IsWord (with_number 0x9100_0000 24 24 0 false)\n    ▹ Is (Mov Rdi", "Child",
     "ends_child"),
    ("a new thread keeps C's stack in another register", LAUNCH,
     "▹ IsWord (with_number 0x9100_0000 24 31 0 false)", "▹ IsWord (with_number 0x9100_0000 25 31 0 false)", "InImage",
     "begins_there"),
    # What the thread library asks for.
    ("a spawn isn't told that the new region is apart from its stack", STUBS,
     "            → AreApart [ new ]\n", "", "Spawning", "does_spawn"),
    ("an unmap isn't told that the pages are apart from its stack", STUBS,
     "      → AreApart [ whole_pages (range pointer.address size) ]\n", "", "Pages", "does_unmap"),
    ("a wait isn't told that the word is apart from its stack", STUBS,
     "          → AreApart [ range word.address 4 ]\n", "", "Waiting", "does_wait"),
    ("a new thread finds other words than those that are left for it", STUBS,
     "              → child.bytes address ≡ value)\n          → Begins",
     "              → child.bytes address ≡ suc value)\n          → Begins", "Started", "as_words"),
    ("a refused spawn unmaps another region", STUBS,
     "→ OnResult build scratch_of (negsuc error) (GivesBack new) cpu)",
     "→ OnResult build scratch_of (negsuc error) (GivesBack (range 0 new.size)) cpu)", "Started", "as_words"),
    # What is accepted about macOS.
    ("a new thread's stack may have no room for a call", HOST,
     "× room ≤ new.state.sp", "× 0 ≤ new.state.sp", "Child", "child_runs"),
    ("a new thread begins at another instruction", HOST,
     "new.state.pc ≡ parent.x 2 + begin_bytes", "new.state.pc ≡ parent.x 2", "Child", "child_runs"),
    ("a new thread gets another argument", HOST,
     "new.state.x 0 ≡ parent.x 3", "new.state.x 0 ≡ parent.x 2", "Child", "child_runs"),
    ("a wake says a word of eight bytes", HOST, "&& eqb (s.x 1) 4 && eqb (int_in s 2) OS_SYNC_NONE",
     "&& eqb (s.x 1) 8 && eqb (int_in s 2) OS_SYNC_NONE", "Waiting", "wakes_there"),
    ("mmap takes only the flags with MAP_NORESERVE", HOST,
     "is_among [ MAP_PRIVATE + MAP_ANON, MAP_PRIVATE + MAP_ANON + MAP_NORESERVE ]",
     "is_among [ MAP_PRIVATE + MAP_ANON + MAP_NORESERVE ]", "Pages", "does_map"),
    ("the process ends by a panic at `brk`", HOST,
     "| some (integer (breakpoint _)) ↦ some (ends_process overflowed)",
     "| some (integer (breakpoint _)) ↦ some (ends_process panicked)", "Joined", "ends_by_overflow"),
    ("dyld's slots begin a page later", PLACED, "(16384 + 8 * slot)", "(32768 + 8 * slot)", "Routine", "calls_slot"),
    ("the attribute isn't that of the runtime's settings", PLACED,
     "attribute_in = settings_at + 32", "attribute_in = settings_at + 40", "Started", "creates"),
    ("a region's size has no room for the words behind the reserve", PLACED,
     "overhead_of linked parts = locals_size linked + parts.reserve + 16",
     "overhead_of linked parts = locals_size linked + parts.reserve", "Spawning", "finds_size"),
    ("a region is a whole number of pages of 4096 bytes", PLACED,
     "+ overhead + 16383) / 16384 * 16384", "+ overhead + 4095) / 4096 * 4096", "Spawning", "size_is_whole"),
    ("pthread_create stores nothing for its caller", LIBSYSTEM,
     "    in_range (room_of s) address || in_range (range (s.x 0) 8) address",
     "    in_range (range (s.x 1) 8) address || in_range (range (s.x 0) 8) address", "Creating", "asks_thread"),
]


def refused(text):
    """The declarations that antt refuses, from the errors in its output."""
    return {name for line in text.splitlines() if line.startswith("src/") and " note: " not in line
            and " warning: " not in line for name in re.findall(r"in `([^`]+)`", line)}


def main():
    arguments, same = sys.argv[1:], False
    if arguments[:1] == ["--same"]:
        arguments, same = arguments[1:], True
    word, good, count = (arguments + [""])[0], 0, 0
    antt = os.environ.get("ANTT", os.path.join(check.ROOT, "antt/target/release/antt"))
    tree = os.path.join(check.ROOT, "rattle/build/whole")
    (check.bring if same else check.make)(tree)
    for what, *changes, checked, name in VARIANTS:
        if word not in what:
            continue
        changes = changes[0] if len(changes) == 1 else [changes]
        texts = {}
        for file, old, _ in changes:
            texts[file] = open(os.path.join(tree, file)).read()
            assert old in texts[file], (what, file)
        # The unchanged file has to be accepted, else a refusal says nothing about the change.
        run = [antt, "check", "-j", "3", "src/" + HERE + checked + ".antt"]
        folder = os.path.join(tree, check.WHOLE)
        before = subprocess.run(run, cwd=folder, capture_output=True, text=True)
        try:
            for file, old, new in changes:
                open(os.path.join(tree, file), "w").write(texts[file].replace(old, new))
            after = subprocess.run(run, cwd=folder, capture_output=True, text=True)
        finally:
            for file, text in texts.items():
                open(os.path.join(tree, file), "w").write(text)
        names = refused(after.stdout + after.stderr)
        is_refused = before.returncode == 0 and after.returncode != 0 and name in names
        good, count = good + is_refused, count + 1
        print("%s: %s" % (what, "refused" if is_refused else "NOT REFUSED"), flush=True)
        if not is_refused:
            lines = [line for line in (after.stdout + after.stderr).splitlines() if line.startswith("src/")]
            print("  before %d, after %d, refused %s" % (before.returncode, after.returncode, sorted(names)))
            print("  " + "\n  ".join(line[:260] for line in lines[:4]), flush=True)
    print("%d of %d variants are refused" % (good, count))
    sys.exit(good != count)


if __name__ == "__main__":
    main()
