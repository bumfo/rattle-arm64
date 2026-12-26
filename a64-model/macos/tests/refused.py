#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Changes the model in one place and expects that a test then fails.

    refused.py FILE FOLDER [NAME]

FILE is one that `check.py run` wrote. A wrong contract must refuse a recorded call, or allow a changed
one, or make Proofs/Answers.antt fail. A wrong process, start or rule must make a proof fail. A wrong
file format must not give the bytes of the tiny file, or else macOS must refuse to run what files.py
makes with it, so this needs a Mac. ANTT names the `antt` program. FOLDER gets a changed copy of the model. With NAME only that change is tried."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# The file, what stands there once, and what to write instead.
CONTRACTS = {
    "pipe gives 4 bytes": ("Contracts/Table.antt", "row_of pipe = row Result.zero [ filled (fixed 8) ]", "row_of pipe = row Result.zero [ filled (fixed 4) ]"),
    "a stat has 136 bytes": ("Contracts/Table.antt", "row_of fstat = row Result.zero [ int, filled (fixed 144) ]", "row_of fstat = row Result.zero [ int, filled (fixed 136) ]"),
    "a time has 8 bytes": ("Contracts/Table.antt", "row_of clock_gettime = row Result.zero [ int, filled (fixed 16) ]", "row_of clock_gettime = row Result.zero [ int, filled (fixed 8) ]"),
    "read gives what is in argument 0": ("Contracts/Table.antt", "row_of read = row (used 1) [ int, output", "row_of read = row (used 0) [ int, output"),
    "read always gives 0": ("Contracts/Table.antt", "row_of read = row (used 1) [ int, output", "row_of read = row Result.zero [ int, output"),
    "read gives any word": ("Contracts/Table.antt", "row_of read = row (used 1) [ int, output", "row_of read = row any_long [ int, output"),
    "write takes its size first": ("Contracts/Table.antt", "row_of write = row (used 1) [ int, input (items 2 1), Param.long ]", "row_of write = row (used 1) [ int, Param.long, input (items 1 1) ]"),
    "lseek gives an int": ("Contracts/Table.antt", "row_of lseek = row Result.long", "row_of lseek = row small"),
    "openat takes its mode in x3": ("Contracts/Table.antt", "row_of openat = row small [ int, path, int, stacked ]", "row_of openat = row small [ int, path, int, int ]"),
    "fcntl takes its argument in x2": ("Contracts/Table.antt", "row_of fcntl = row small [ int, int, stacked ]", "row_of fcntl = row small [ int, int, int ]"),
    "close takes 64 bits": ("Contracts/Table.antt", "row_of close = row Result.zero [ int ]", "row_of close = row Result.zero [ Param.long ]"),
    "readlink adds a zero": ("Contracts/Table.antt", "row_of readlink = row (used 1) [ path, output (items 2 1)", "row_of readlink = row (used 1) [ path, named (items 2 1)"),
    "getdirentries writes no position": ("Contracts/Table.antt", "output (items 2 1), Param.long, filled (fixed 8) ]", "output (items 2 1), Param.long, Param.long ]"),
    "getcwd gives its second argument": ("Contracts/Table.antt", "(same_as 0)", "(same_as 1)"),
    "getcwd leaves no name": ("Contracts/Table.antt", "[ named (items 1 1), Param.long ]", "[ output (items 1 1), Param.long ]"),
    "_NSGetExecutablePath sets errno": ("Contracts/Table.antt", "row zero_or_told", "row Result.zero"),
    "isatty fails with -1": ("Contracts/Table.antt", "row flag", "row Result.zero"),
    "nanosleep needs a second buffer": ("Contracts/Table.antt", "[ input (fixed 16), optional (output (fixed 16)) ]", "[ input (fixed 16), filled (fixed 16) ]"),
    "sysconf gives an int": ("Contracts/Table.antt", "row_of sysconf = row any_long", "row_of sysconf = row small"),
    "getuid gives 0": ("Contracts/Table.antt", "row_of getuid = row any_int", "row_of getuid = row Result.zero"),
    "a failure needs no error": ("Contracts/Allowed.antt", "(is_error reply.error || not (sets_errno row.result))", "true"),
    "a failure is a null": ("Contracts/Allowed.antt", "is_failure kind result = eqb result (result_end kind - 1)", "is_failure kind result = eqb result 0"),
    "what came back may be too long": ("Contracts/Allowed.antt", "leb (length bytes) room && are_bytes bytes", "are_bytes bytes"),
    "it may be no bytes": ("Contracts/Allowed.antt", "leb (length bytes) room && are_bytes bytes", "leb (length bytes) room"),
    "only the first buffer of a list counts": ("Contracts/Allowed.antt", "leb (min count size) (length (get_or contents 0 []))\n    && has_used (count - size) sizes (drop 1 contents)", "leb count (length (get_or contents 0 []))"),
    "a list has its sizes first": ("Contracts/Contract.antt", "next (number_of place ∷ places) (number_of size ∷ sizes)", "next (number_of size ∷ places) (number_of place ∷ sizes)"),
    "a status has 32 bits": ("Contracts/Contract.antt", "Service.exit (int_in s 0 % 256)", "Service.exit (int_in s 0)"),
    "mmap fails with a null": ("Contracts/Contract.antt", "give false (2 ^ 64 - 1) (holds error)", "give false 0 (holds error)"),
    "munmap gives 1": ("Contracts/Contract.antt", "notify unmapped) λ _. give_int 0 anything", "notify unmapped) λ _. give_int 1 anything"),
    "pthread_create writes 4 bytes": ("Contracts/Contract.antt", "fill (s.x 0) (bytes_of 8 name)", "fill (s.x 0) (bytes_of 4 name)"),
    "a wake with no waiter succeeds": ("Contracts/Contract.antt", "cond was_any (give_int 0 anything) (ask any_error fail_int)", "give_int 0 anything"),
    "SIGPIPE is 14": ("Numbers.antt", "SIGPIPE = 13", "SIGPIPE = 14"),
    "O_CREAT is Linux's": ("Numbers.antt", "O_CREAT = 0x200", "O_CREAT = 0x40"),
}

FILES = {
    "a page has 4 KiB": ("Numbers.antt", "page_bytes = 16384", "page_bytes = 4096"),
    "the first word is a universal file's": ("File/Plain.antt", "words [ 0xfeedfacf,", "words [ 0xcafebabe,"),
    "the program is no PIE": ("File/Plain.antt", "0x200085", "0x000085"),
    "a command is filled up to 16 bytes": ("File/Plain.antt", "filled_up 8 body", "filled_up 16 body"),
    "the entry is an address": ("File/Plain.antt", "longs [ it.entry, it.stack_bytes ]", "longs [ base_address + it.entry, it.stack_bytes ]"),
    "a slot isn't bound": ("File/Plain.antt", "bytes_of 8 (2 ^ 63 + index)", "bytes_of 8 index"),
    "slots are 4 bytes apart": ("File/Plain.antt", "2 * 2 ^ 51", "2 ^ 51"),
    "slots are 16 bytes apart": ("File/Plain.antt", "2 * 2 ^ 51", "4 * 2 ^ 51"),
    "names start at 0": ("File/Plain.antt", "import_entries 1 (symbols it.imports)", "import_entries 0 (symbols it.imports)"),
    "names follow without a zero": ("File/Plain.antt", "import_entries (name_at + length name) names", "import_entries (name_at + length name - 1) names"),
    "the slots are in the segment before": ("File/Plain.antt", "repeat (4 * slots_number) 0 ++ bytes_of 4 (info_at it)", "repeat (4 * (slots_number - 1)) 0 ++ bytes_of 4 (info_at it) ++ repeat 4 0"),
    "the last segment has no more pages in memory": ("File/Plain.antt", "(size + zero_pages * page_bytes)", "size"),
    "each hash is of all that is left": ("File/Plain.antt", "sha256 (take (2 ^ it.hash_bits) bytes) ++", "sha256 bytes ++"),
    "the signature covers itself": ("File/Plain.antt", "directory_bytes, 0x20400, signature_flags, name_end, 88, 0, hash_count,\n        signature_at ]", "directory_bytes, 0x20400, signature_flags, name_end, 88, 0, hash_count,\n        signature_at + 16 ]"),
    "a round's constant is wrong": ("File/Sha256.antt", "0x428a2f98", "0x428a2f99"),
    "sums keep their carry": ("File/Sha256.antt", "(a % 2 ^ 32 + b % 2 ^ 32) % 2 ^ 32", "(a % 2 ^ 32 + b % 2 ^ 32)"),
}

# After each of these a proof must fail.
MACHINE = {
    "room may hold buffers": ("Machine/Process.antt", "      (size ≡ 0) ⊎ (address + size ≤ caller.sp - room) ⊎ (caller.sp ≤ address)", "      (size ≡ 0) ⊎ (address + size ≤ caller.sp) ⊎ (caller.sp ≤ address)"),
    "thread ends under a buffer": ("Machine/Process.antt", "      → IsUndisturbed true (page * page_bytes) page_bytes\n\n", "      → Unit\n\n"),
    "munmap of others' pages": ("Machine/Process.antt", "      AreOwn first count × IsOutsideRoom caller (first * page_bytes) (count * page_bytes)\n  IsAskDefined caller (forbid", "      IsOutsideRoom caller (first * page_bytes) (count * page_bytes)\n  IsAskDefined caller (forbid"),
    "a call needs no room": ("Machine/Process.antt", "      × (room ≤ s.sp)\n      × MayLend (s.sp - room) room\n", "      × (room ≤ s.sp)\n"),
    "an unaligned sp": ("Machine/Process.antt", "      (s.sp % 16 ≡ 0)\n      × (room ≤ s.sp)\n", "      (room ≤ s.sp)\n"),
    "a call needs no barrier before it": ("Machine/Process.antt", "      × (now.fenced id ≡ true)\n", "      × (true ≡ true)\n"),
    "a call may come back to any code": ("Machine/Process.antt", "may_come_back_to next = is_fence next", "may_come_back_to _ = true"),
    "a thread may not end behind a call": ("Machine/Process.antt", "may_come_back_to finish = true", "may_come_back_to finish = false"),
    "a new thread needs no barrier": ("Machine/Process.antt", "is_fence (next_at now.environment id start) ≡ true", "true ≡ true"),
    "a load keeps a thread fenced": ("Machine/Process.antt", "stays_fenced _ _ = false", "stays_fenced _ was_fenced = was_fenced"),
    "dmb ishst is enough": ("Machine/Process.antt", "stays_fenced (integer (barrier_instruction all)) _ = true", "stays_fenced (integer (barrier_instruction _)) _ = true"),
    "dmb ish makes no fence": ("Machine/Process.antt", "stays_fenced (integer (barrier_instruction all)) _ = true\n", ""),
    "cbz ends the fence": ("Machine/Process.antt", "stays_fenced (integer _) was_fenced = was_fenced", "stays_fenced (integer _) _ = false"),
    "a call leaves its thread fenced": ("Machine/Step.antt", "                (M.enters (now.views id)))\n              id false)", "                (M.enters (now.views id)))\n              id true)"),
    "the first thread starts fenced": ("Start.antt", "now.fenced ≡ λ _. false", "now.fenced ≡ λ _. true"),
    "everything is defined": ("Machine/Process.antt", "  IsNextDefined _ unknown = ⊥", "  IsNextDefined _ unknown = Unit"),
    "undefined calls are defined": ("Machine/Process.antt", "  IsServiceDefined _ undefined = ⊥", "  IsServiceDefined _ undefined = Unit"),
    "the first thread may return": ("Machine/Process.antt", "¬ (id ≡ 0) × IsKept (now.environment.first_registers id) s × IsStackFree", "IsKept (now.environment.first_registers id) s × IsStackFree"),
    "nothing keeps x19": ("Machine/Process.antt", "(n : ℕ) → 19 ≤ n → n ≤ 29", "(n : ℕ) → 20 ≤ n → n ≤ 29"),
    "x18 is kept": ("Machine/Process.antt", "(n : ℕ) → 19 ≤ n → n ≤ 29", "(n : ℕ) → 18 ≤ n → n ≤ 29"),
    "all of v8 is kept": ("Machine/Process.antt", "after.v n % 2 ^ 64 ≡ before.v n % 2 ^ 64", "after.v n ≡ before.v n"),
    "sp isn't kept": ("Machine/Process.antt", "  pub stack : after.sp ≡ before.sp\n", ""),
    "a lent buffer may be read": ("Machine/Process.antt", "overlaps address size pin.address pin.size && (writes || pin.is_lent)", "overlaps address size pin.address pin.size && writes"),
    "faults are undefined": ("Machine/Process.antt", "(cond is_allowed allowed (cond is_refused faults unclear)) unclear", "(cond is_allowed allowed unclear) unclear"),
    "code may be any page": ("Machine/Process.antt", "cond (allows_first now (λ it. it.executable) address 4 &&", "cond (allows_first now (λ it. it.readable) address 4 &&"),
    "finish goes elsewhere": ("Machine/Process.antt", "((now.first_registers id).x 30)) finish", "((now.first_registers id).x 29)) finish"),
    "steps go on after the end": ("Machine/Step.antt", "      → now.status ≡ none\n      → RawStep now label after\n", "      → RawStep now label after\n"),
    "a return goes to x29": ("Machine/Step.antt", "after.pc ≡ before.x 30", "after.pc ≡ before.x 29"),
    "a store needs no right": ("Machine/Step.antt", "        → verdict now.environment id asked ≡ allowed\n", ""),
    "a new thread starts without a step": ("Machine/Step.antt", "        → M.Calls false now.thread_count between M.first_view begun called\n", "        → M.Calls false now.thread_count between called begun M.first_view\n"),
    "spawn isn't drained": ("Machine/Step.antt", "        → M.Calls true id now.memory here between view\n        → M.Calls false now.thread_count", "        → M.Calls false id now.memory here between view\n        → M.Calls false now.thread_count"),
    "fpcr of a new thread": ("Machine/Step.antt", "  pub fpcr : registers.fpcr ≡ 0\n", ""),
    "a new thread's stack isn't free": ("Machine/Step.antt", "  pub is_free : IsFree now first_page page_count\n", ""),
    "mmap takes used pages": ("Machine/Step.antt", "        → IsFree now.environment first count\n", ""),
    "mmap gives any bytes": ("Machine/Step.antt", "(repeat (count * page_bytes) 0) memory view\n", "(repeat (count * page_bytes) 1) memory view\n"),
    "the room isn't spoiled": ("Machine/Step.antt", "        → length left ≡ room\n", "        → length left ≡ 0\n"),
    "no signal kills": ("Machine/Step.antt", "        → now.environment.is_deadly signal ≡ true\n", "        → false ≡ true\n"),
    "any signal kills": ("Machine/Step.antt", "        → now.environment.is_deadly signal ≡ true\n", ""),
    "wake finds nobody": ("Machine/Step.antt", "        → any_sleeper (is_asleep_at address) now.environment.sleepers ≡ false\n", ""),
    "udf is a trap": ("Machine/Step.antt", "(crashed SIGILL)", "(crashed SIGTRAP)"),
    "an answer that the row forbids": ("Machine/Step.antt", "  pub is_allowed : allows row asked.arguments reply ≡ true\n", ""),
    "an old descriptor": ("Machine/Step.antt", "are_all_new now.is_open (new_descriptors asked.function asked.arguments reply) ≡ true", "are_all_new now.is_open (new_descriptors asked.function asked.arguments reply) ≡ are_all_new now.is_open (new_descriptors asked.function asked.arguments reply)"),
    "a number is freed with the reply": ("Machine/Step.antt", "            (shared memory view (after_answer asked reply now.environment))\n", "            (shared memory view now.environment)\n"),
    "any file is loaded": ("Start.antt", "        → byte (at + offset) ≡ get_or bytes offset 0\n", "        → byte (at + offset) ≡ byte (at + offset)\n"),
    "argc is wrong": ("Start.antt", "registers.x 0 % 2 ^ 32 ≡ length launch.arguments", "registers.x 0 ≡ length launch.arguments"),
    "argc is in x1": ("Start.antt", "registers.x 0 % 2 ^ 32 ≡ length launch.arguments", "registers.x 1 % 2 ^ 32 ≡ length launch.arguments"),
    "envp is in x3": ("Start.antt", "HasStrings byte (registers.x 2) launch.environment", "HasStrings byte (registers.x 3) launch.environment"),
    "the entry is the file's start": ("Start.antt", "registers.pc ≡ at + layout.entry", "registers.pc ≡ at"),
    "other threads at the start": ("Start.antt", "    pub is_only : now.thread_count ≡ 1\n", "    pub is_only : now.thread_count ≡ 2\n"),
    "the first stack is small": ("Start.antt", "now.environment.stack_from 0 + main_stack ≤ registers.sp", "now.environment.stack_from 0 ≤ registers.sp"),
    "pages lie anywhere": ("Start.antt", "        → page * page_bytes < address_end\n", "        → page * page_bytes < 2 ^ 64\n"),
    "the file may lie at 0": ("Start.antt", "        → pagezero_end ≤ page * page_bytes\n", "        → page * page_bytes ≤ page * page_bytes\n"),
    "other pages at the start": ("Start.antt", "        → it ≡ first_thread_page\n", "        → it ≡ it\n"),
    "fair threads may stop": ("Machine/Run.antt", "    | ended ↦ true\n    | calling _ _ _ rest ↦ waits_in now id may_hang rest\n    | _ ↦ false\n", "    | ended ↦ true\n    | calling _ _ _ rest ↦ waits_in now id may_hang rest\n    | _ ↦ true\n"),
    "every call may hang": ("Machine/Run.antt", "  waits_in _ _ _ _ = false\n", "  waits_in _ _ _ _ = true\n"),
    "any status is fair": ("Machine/Run.antt", "          ⊎ (is_some (run.state time).status ≡ true)", "          ⊎ (is_some (run.state time).status ≡ is_some (run.state time).status)"),
    "the main stack is small": ("Numbers.antt", "main_stack = 262144", "main_stack = 32768"),
    "zeros after code": ("File/Plain.antt", "eqb it.zero_pages 0 || not last.rights.executable", "true"),
    "any name": ("File/Plain.antt", "      && not (is_taken name)\n", "\n"),
    "small stacks": ("File/Plain.antt", "leb (2 ^ 21) it.stack_bytes && ", ""),
    "writable code": ("File/Plain.antt", "are_rights segment.rights", "true"),
    "slots in read-only data": ("File/Plain.antt", "segment.rights.writable && leb (8", "leb (8"),
    "a function uses 1 MiB of the stack": ("Numbers.antt", "room = 65536", "room = 0x100000"),
}


def runs(file):
    """How macOS refuses to run the file, or nothing."""
    file.chmod(0o755)
    result = subprocess.run([file, "o", ""], env={"A": ""}, capture_output=True, text=True, timeout=60)
    return "" if result.returncode == 42 else f"macOS: status {result.returncode} {' '.join(result.stderr.split())[:120]}"


def main(file, folder, only):
    wrong = 0
    for name, (path, old, new) in [*CONTRACTS.items(), *MACHINE.items(), *FILES.items()]:
        if only not in (None, name) or old is None:
            continue
        copy = folder / "changed/a64-model"
        shutil.rmtree(folder / "changed", ignore_errors=True)
        for part in ("macos/antt", "macos/table", "macos/tests", "a64/antt"):
            shutil.copytree(HERE / "../.." / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
        for other in ("antt", "x86-model"):
            (folder / "changed" / other).symlink_to((HERE / "../../.." / other).resolve())
        target = copy / "macos/antt/MacOS" / path
        if not target.exists():
            target = copy / "macos/table/src" / path
        text = target.read_text()
        if text.count(old) != 1:
            sys.exit(f"{name}: {path} has {text.count(old)} times {old}")
        target.write_text(text.replace(old, new))
        if name in MACHINE:
            env = dict(os.environ, ANTT_CACHE_DIR=str(folder / "cache"))
            result = subprocess.run([env.get("ANTT", "antt"), "check", "-j", "4", "."], cwd=copy / "macos/antt", env=env,
                                    capture_output=True, text=True)
            shown = result.stdout + result.stderr
            failed = [m for m in re.findall(r"MacOS/(\S+)\.antt:\d+:\d+: (\w+)[^\n]*?in `([^`]+)`", shown) if m[1] not in ("note", "warning")]
            # A change that is no AnTT any more shows nothing.
            broken = re.search(r"\.antt:\d+:\d+: (Scope|Parse)", shown)
            how = f"{failed[0][2]} of {failed[0][0]} fails" if result.returncode and failed and not broken else ""
            if not how:
                print(shown[-600:])
        elif name in FILES:
            env = dict(os.environ, ANTT_CACHE_DIR=str(folder / "cache"), PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run([env.get("ANTT", "antt"), "check", "-j", "4", "MacOS/Proofs/Tiny.antt"], cwd=copy / "macos/antt",
                                    env=env, capture_output=True, text=True)
            shown = result.stdout + result.stderr
            if result.returncode:
                how = "the tiny file has other bytes" if "in `tiny_has_bytes`" in shown else ""
            else:
                made = (folder / "files").resolve()
                shutil.rmtree(made, ignore_errors=True)
                result = subprocess.run([sys.executable, copy / "macos/tests/files.py", "make", made], env=env, capture_output=True, text=True)
                shown = result.stdout + result.stderr
                how = "" if result.returncode else runs(made / "whole")
            if not how:
                print(shown[-600:])
        else:
            env = dict(os.environ, ANTT_CACHE_DIR=str(folder / "cache"), PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run([sys.executable, HERE / "check.py", "compare", file.resolve(), (folder / "compared").resolve(), copy / "macos/antt"],
                                    env=env, capture_output=True, text=True)
            lines = [line for line in result.stdout.splitlines() if "calls refused" in line]
            how = lines[0] if lines and result.returncode else ""
            if lines and not how:
                # Follow.antt refuses some wrong answers by itself, so no record shows what a contract says of them.
                examples = subprocess.run([env.get("ANTT", "antt"), "check", "MacOS/Proofs/Answers.antt"], cwd=copy / "macos/antt", env=env,
                                          capture_output=True, text=True)
                how = "Proofs/Answers.antt fails" if "_answers`" in examples.stdout + examples.stderr else ""
            if not how:
                print((result.stdout + result.stderr)[-600:])
        wrong += not how
        print(f"{'refused' if how else 'ACCEPTED'}: {name}: {how}", flush=True)
    print(wrong, "changes accepted")
    return bool(wrong)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] if len(sys.argv) == 4 else None))
