#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""variants.py: checks that the proof refuses wrong code. Each variant changes a sequence or a statement in one place,
and `a64_performs` must be refused then. Run check.sh first: this uses its build/mounts-a64.

A refusal shows that the proof as it is written depends on that place, and not that no other proof exists.
src/Refused.antt proves of some wrong code that it doesn't do what the statement asks."""

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MOUNT = os.path.join(HERE, "../../build/mounts-a64/assembler/src/specs")
ANTT = os.environ.get("ANTT", os.path.join(HERE, "../../build/cargo/release/antt"))
CODE, OWN = "Aarch64/Sequences.antt", "Own.antt"

# What is wrong, the file, the text there, and what stands in its place.
VARIANTS = [
    ("a division keeps the divisor in x24, which the caller owns", CODE,
     "copy (reg 9) r\n", "copy (reg 24) r\n"),
    ("a comparison leaves its difference in x25", CODE,
     "alu_words Cmp d m = [ sum sub true zr ", "alu_words Cmp d m = [ sum sub true (reg 25) "),
    ("Below has the condition of AboveOrEqual", CODE, "condition Below = lo", "condition Below = hs"),
    ("Greater has the condition of GreaterOrEqual", CODE, "condition Greater = gt", "condition Greater = ge"),
    ("a long jump keeps its condition", CODE, "opposite Less = ge", "opposite Less = lt"),
    ("the division takes 63 turns", CODE, "(reg 10) 64 0)", "(reg 10) 63 0)"),
    ("the division jumps back to its second word", CODE, "2 ^ 64 - 36", "2 ^ 64 - 32"),
    ("a byte is extended from 16 bits", CODE, "last_bit Bits8 = 7", "last_bit Bits8 = 15"),
    ("a jump is measured from its end", CODE,
     "relative Jump distance = [ integer (branch false (from_start 4 distance)) ]",
     "relative Jump distance = [ integer (branch false (from_start 0 distance)) ]"),
    ("a return leaves its address on the stack", CODE,
     "move_by false (named Rsp) (named Rsp) 8 false, integer (jump ret (reg 17))",
     "move_by false (named Rsp) (named Rsp) 0 false, integer (jump ret (reg 17))"),
    ("the function's entry takes 16 bytes", OWN,
     "move_by true (named Rsp) (named Rsp) 8 false", "move_by true (named Rsp) (named Rsp) 16 false"),
    ("the function's entry stores x29", OWN, "scaled str_x (reg 30) ", "scaled str_x (reg 29) "),
    ("an atomic addition is an exchange", CODE, "memory (fetch fetch_add (lane w) r r ", "memory (swap (lane w) r r "),
    ("a failed CASAL doesn't give the old value", CODE, "[ compare_old w, copy (reg 0) (reg 16) ]", "[ compare_old w ]"),
    ("CASAL compares with 32 bits of the word", CODE,
     "compare_old Bits64 = sum sub true zr (reg 0) (reg 16)",
     "compare_old Bits64 = integer (add_shifted w32 sub true zr (reg 0) (reg 16) lsl 0)"),
    ("a plain load may be atomic", OWN,
     "\nSuits _ (Locked _ _ _ _) = Unit\n", "\nSuits _ (Locked _ _ _ _) = Unit\nSuits _ (Load _ _ _) = Unit\n"),
    ("LDR where LDAR has to be", OWN,
     "memory (load_ordered ldar (lane w) (x r) (at_spot_or_sp it.base))",
     "memory (scaled (Rattle.assembler.specs.Aarch64.Sequences.loads w) (x r) (at_spot_or_sp it.base) 0)"),
    ("STR where STLR has to be", OWN,
     "memory (release (lane w) (x r) (at_spot_or_sp it.base))",
     "memory (scaled (Rattle.assembler.specs.Aarch64.Sequences.stores w) (x r) (at_spot_or_sp it.base) 0)"),
    ("the instructions with vectors have no words, but are in range", CODE, "InRange _ = ⊥", "InRange _ = Unit"),
]


def is_refused():
    checked = subprocess.run(
        [ANTT, "check", "-j", os.environ.get("JOBS", "6"), "Lemmas/Aarch64/Performs.antt"],
        cwd=MOUNT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return checked.returncode == 1, checked.stdout


def main():
    if is_refused()[0]:
        sys.exit("variants.py: the proof is refused as it is")
    wrong = 0
    for what, file, old, new in VARIANTS:
        path = os.path.join(MOUNT, file)
        source = os.path.realpath(path)
        with open(source) as f:
            text = f.read()
        if text.count(old) != 1:
            print(f"NOT APPLIED  {what}: its text stands {text.count(old)} times in {file}")
            wrong += 1
            continue
        os.remove(path)
        try:
            with open(path, "w") as f:
                f.write(text.replace(old, new))
            refused, output = is_refused()
        finally:
            os.remove(path)
            os.symlink(source, path)
        if refused:
            print(f"refused      {what}")
        else:
            print(f"ACCEPTED     {what}")
            wrong += 1
        if "-v" in sys.argv:
            print("\n".join("    " + line[:200] for line in output.split("\n") if ": " in line and "note" not in line)[:1500])
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
