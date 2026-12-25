#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""variants.py: checks that the proof refuses wrong code. Each variant changes a sequence or a statement in one place,
and the proof that rests on it must be refused then. Run check.sh first: this uses its build/mounts-a64.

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
SYMBOLS, PROCESSOR, CHIP = "Aarch64/Symbols.antt", "Processor.antt", "Aarch64/Chip.antt"
DISTANCES, FIELDS = "../../../object/src/specs/Distances.antt", "../../../object/src/specs/Fields.antt"
# The files with the proofs.
PERFORMS, LABELS, LINKED = "Lemmas/Aarch64/Performs.antt", "Lemmas/Jumps.antt", "Lemmas/Symbols.antt"
KEPT, WAITS, REFUSED = (os.path.join(HERE, "src", name + ".antt") for name in ("Kept", "Waits", "Refused"))

# What is wrong, the file, the text there, what stands in its place, and the proof that must be refused, if it is
# another than that of `a64_performs`.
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
    ("a difference of floats has its operands exchanged", CODE, "(two fsub p d d m)", "(two fsub p d m d)"),
    ("rounding towards zero rounds to nearest", CODE, "(one frintz p d m)", "(one frintn p d m)"),
    ("a double is taken as a single", CODE, "precision Double = double", "precision Double = single"),
    ("FMADD adds a factor and multiplies by the sum", CODE,
     "(v sum) (v n) (v m) (v sum)", "(v sum) (v n) (v sum) (v m)"),
    ("floats are compared the other way round", CODE, "(fcmp (precision p) (v n) (v m))", "(fcmp (precision p) (v m) (v n))"),
    ("an integer becomes a float without its sign", CODE,
     "(from_integer signed (precision p) x64", "(from_integer unsigned (precision p) x64"),
    ("a float becomes an integer by FCVTZS alone, which gives 0 for a NaN", CODE,
     "    [ float (one frint64z p (vec 16) n), float (to_integer signed p x64 d (vec 16)) ]",
     "    [ float (to_integer signed p x64 d n) ]"),
    ("the whole part of a float is kept in v8, which the caller owns", CODE,
     "    [ float (one frint64z p (vec 16) n), float (to_integer signed p x64 d (vec 16)) ]",
     "    [ float (one frint64z p (vec 8) n), float (to_integer signed p x64 d (vec 8)) ]"),
    ("a single is taken from a register with the bits above it", CODE, "bits_size Single = w32", "bits_size Single = x64"),
    ("the counts of the bytes aren't added", CODE,
     "vector (add_across_low (vec 16) (vec 16))", "vector (count_low (vec 16) (vec 16))"),
    ("bit 1 is that of lane 0", CODE, "from_lane 17 28 1", "from_lane 17 28 0"),
    ("the high half of a vector keeps its number", CODE,
     "vector (bitwise orr_bits (vec 31) (vec 30) (vec 30))", "vector (bitwise orr_bits (vec 31) (vec 31) (vec 31))"),
    ("the high halves of vectors are compared with the low one", CODE,
     "lanes_equal 31 31 29", "lanes_equal 31 31 28"),
    ("a vector is loaded into v6", CODE, "offset (vec 28) (vec 29)", "offset (vec 6) (vec 7)"),
    ("a far call leaves no return address", SYMBOLS, "(cond links blr br)", "(cond links br br)"),
    ("a call to a symbol is measured from its first word", SYMBOLS,
     "branch_to links (place + 8) target", "branch_to links place target"),
    ("an address lacks its bit 11", SYMBOLS, "(target % 4096)", "(target % 2048)"),
    ("an address is as far from its page as from the next one", SYMBOLS,
     "2 ^ 64 - place / 4096) %", "2 ^ 64 - (place + 4) / 4096) %"),
    ("a jump with a condition to a symbol goes to the last of its words", SYMBOLS,
     "= jump_if (opposite c) 16 ∷ go_words", "= jump_if (opposite c) 12 ∷ go_words"),
    ("a jump with a condition to a symbol keeps it", SYMBOLS,
     "= jump_if (opposite c) 16 ∷ go_words",
     "= jump_if (Rattle.assembler.specs.Aarch64.Sequences.condition c) 16 ∷ go_words"),
    ("a symbol may be 8 GiB away", SYMBOLS, "(target ≤ place + 2 ^ 31)", "(target ≤ place + 2 ^ 33)"),
    ("a reference may stand elsewhere", OWN, "= (place ≡ from) × CanRefer", "= Unit × CanRefer"),
    ("a direct branch gets 256 MiB far", DISTANCES, "reaches (2 ^ 27) place target", "reaches (2 ^ 28) place target"),
    ("a direct branch goes between two words", DISTANCES,
     "eqb (distance place target % 4) 0 && reaches (2 ^ 27)", "reaches (2 ^ 27)"),
    ("the linker writes the page's low bits in the wrong order", FIELDS,
     "distance % 4 * 2 ^ 29 + distance / 4 % 2 ^ 19 * 2 ^ 5", "distance / 2 ^ 19 % 4 * 2 ^ 29 + distance % 2 ^ 19 * 2 ^ 5",
     LINKED),
    ("the linker writes the far jump into x17", FIELDS, "address_word 0x9000_0000 16", "address_word 0x9000_0000 17", LINKED),
    ("an image may have 8 GiB", PROCESSOR, "end ≤ start + 2 ^ 31", "end ≤ start + 2 ^ 33", LINKED),
    ("the linker finds the field of a jump with a condition at its start", SYMBOLS,
     "lead_of (JumpIf _) = 4", "lead_of (JumpIf _) = 0", LINKED),
    ("an ADR gets 2 MiB far", PROCESSOR, "reach (Adr _) = 2 ^ 20", "reach (Adr _) = 2 ^ 21", LABELS),
    ("the second word of a jump with a condition isn't thought of", PROCESSOR,
     "lead (Branch19 _) = 4", "lead (Branch19 _) = 0", LABELS),
    ("a label may be between two words", PROCESSOR,
     "eqb (distance place target % 4) 0 && reaches", "reaches", LABELS),
    ("x24 counts as 0, so that a function may change it", CHIP, "unnamed_of s X24 = s.x 24 % 2 ^ 64", "unnamed_of s X24 = 0", KEPT),
    ("v9 stands for v8", CHIP, "unnamed_of s V8 = s.v 8 ", "unnamed_of s V8 = s.v 9 ", KEPT),
    ("a value may be kept in x18, which macOS changes", "Aarch64/Registers.antt", "leb n 17)", "leb n 18)"),
    ("CASAL's address doesn't depend on what it compares with", CODE,
     "eor (reg 9) (reg 0) (reg 0) lsl 0)", "eor (reg 9) (reg 17) (reg 17) lsl 0)", WAITS),
    ("CASAL's address depends on the new value instead", CODE,
     "eor (reg 9) (reg 0) (reg 0) lsl 0)", "eor (reg 9) r r lsl 0)", WAITS),
    ("an atomic access may take two requests", CHIP,
     "Grants (atomic only) q × HasEnded (rest (answer q memory))", "Grants (atomic only) q × Unit", REFUSED),
    ("a plain store may be atomic", CHIP,
     "Grants (atomic only) (store_request releases address bytes _)", "Grants (atomic only) (store_request _ address bytes _)",
     REFUSED),
]


def is_refused(proof=PERFORMS):
    checked = subprocess.run(
        [ANTT, "check", "-j", os.environ.get("JOBS", "6"), proof],
        cwd=MOUNT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return checked.returncode == 1, checked.stdout


def main():
    for proof in (PERFORMS, LABELS, LINKED, KEPT, WAITS, REFUSED):
        if is_refused(proof)[0]:
            sys.exit(f"variants.py: {proof} is refused as it is")
    wrong = 0
    for what, file, old, new, *proof in VARIANTS:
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
            refused, output = is_refused(*proof)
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
