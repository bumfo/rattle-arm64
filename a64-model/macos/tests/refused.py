#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Changes the model in one place and expects that a test then fails.

    refused.py FILE FOLDER [NAME]

FILE is one that `check.py run` wrote. A wrong contract must refuse a recorded call, or allow a changed
one, or make Proofs/Answers.antt fail. A wrong file format must not give the bytes of the tiny file, or else macOS must refuse to run what
files.py makes with it, so this needs a Mac. ANTT names the `antt` program. FOLDER gets a changed copy of
the model. With NAME only that change is tried."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = HERE / "../antt/MacOS"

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
    "a wait never ends early": ("Contracts/Contract.antt", "cond was_woken done (ask any_error fail_int)", "done"),
    "SIGPIPE is 14": ("Numbers.antt", "SIGPIPE = 13", "SIGPIPE = 14"),
    "a page has 4 KiB": ("Numbers.antt", "page_bytes = 16384", "page_bytes = 4096"),
    "O_CREAT is Linux's": ("Numbers.antt", "O_CREAT = 0x200", "O_CREAT = 0x40"),
}

FILES = {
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


def runs(file):
    """How macOS refuses to run the file, or nothing."""
    file.chmod(0o755)
    result = subprocess.run([file, "o", ""], env={"A": ""}, capture_output=True, text=True, timeout=60)
    return "" if result.returncode == 42 else f"macOS: status {result.returncode} {' '.join(result.stderr.split())[:120]}"


def main(file, folder, only):
    wrong = 0
    for name, (path, old, new) in [*CONTRACTS.items(), *FILES.items()]:
        if only not in (None, name) or old is None:
            continue
        copy = folder / "changed/a64-model"
        shutil.rmtree(folder / "changed", ignore_errors=True)
        for part in ("macos/antt", "macos/tests", "a64/antt"):
            shutil.copytree(HERE / "../.." / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
        (folder / "changed/antt").symlink_to((HERE / "../../../antt").resolve())
        target = copy / "macos/antt/MacOS" / path
        text = target.read_text()
        if text.count(old) != 1:
            sys.exit(f"{name}: {path} has {text.count(old)} times {old}")
        target.write_text(text.replace(old, new))
        if name in FILES:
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
