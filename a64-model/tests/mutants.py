#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Puts mistakes into a copy of the model, one at a time, and checks that `hardware.py compare` finds each.
Usage: mutants.py FOLDER CASES RESULTS, with files of hardware.py."""

import json
import os
import re
import shutil
import sys

import hardware
import terms

I, M, S = "Meaning/Integer.antt", "Meaning/Memory.antt", "Machine/State.antt"
MISTAKES = [
    (I, "holds hi f = f.c && not f.z", "holds hi f = f.c"),
    (I, "holds ge f = same f.n f.v", "holds ge f = not f.n"),
    (I, "holds gt f = same f.n f.v && not f.z", "holds gt f = same f.n f.v"),
    (I, "c = leb (2 ^ width) whole", "c = leb (2 ^ width) (a + b)"),
    (I, "v = same (is_negative width a) (is_negative width b)\n            &&", "v ="),
    (I, "add_or_sub sub width a b = sum width a (complement width b) 1",
     "add_or_sub sub width a b = sum width a (negate width b) 0"),
    (I, "quotient (negate width quotient)", "quotient (complement width quotient)"),
    (I, "shifted asr width word count = shift_right_signed width word count",
     "shifted asr width word count = shift_right word count"),
    (I, "extended sxth width word = sign_extend 16 width", "extended sxth width word = sign_extend 16 32"),
    (I, "logic ands width a b = bit_and a b", "logic ands width a b = bit_or a b"),
    (I, "logic_flags width value =\n    record { n = is_negative width value; z = eqb value 0; c = false",
     "logic_flags width value =\n    record { n = is_negative width value; z = eqb value 0; c = true"),
    (I, "move_result inverted width old bits piece = complement width", "move_result inverted width old bits piece = negate width"),
    (I, "sign_extend (width - immr + (imms + 1)) width", "sign_extend (imms + 1) width"),
    (I, "two_sources_result asrv width a b = shift_right_signed width a (b % width)",
     "two_sources_result asrv width a b = shift_right_signed width a (b % 64)"),
    (I, "reverse (width / 16) 16 (reverse (width / 8) 8 a)", "reverse (width / 32) 32 (reverse (width / 8) 8 a)"),
    (I, "leading_zeros (width - 1) (bit_xor", "leading_zeros width (bit_xor"),
    (I, "select_other csneg width word = negate width word", "select_other csneg width word = complement width word"),
    (I, "multiply_high_result signed n m = truncate 128 (sign_extend 64 128 n * sign_extend 64 128 m)",
     "multiply_high_result signed n m = truncate 128 (sign_extend 64 128 n * m)"),
    (I, "integer_step (multiply_long sign d n m a) s =\n    ret (next (set x64 d (get s x64 a +",
     "integer_step (multiply_long sign d n m a) s =\n    ret (next (set x64 d (get s w32 a +"),
    (I, "s.pc / 4096 * 4096 + offset * 4096", "s.pc + offset * 4096"),
    (I, "get s size n * 2 ^ bits_of size + get s size m", "get s size m * 2 ^ bits_of size + get s size n"),
    (I, "z = f.z || f.v; c = f.c && not f.v", "z = f.z; c = f.c && not f.v"),
    (I, "rotate_right 64 (get s x64 n) count) in\n    let take", "rotate_right 32 (get s w32 n) count) in\n    let take"),
    (I, "v = not (same (is_set width word) (is_set (width - 1) word))", "v = s.flags.v"),
    (I, "flags_of (field 28 4 (get s x64 t))", "flags_of (field 0 4 (get s x64 t))"),
    (I, "link s = set x64 (reg 30) (s.pc + 4) s", "link s = set x64 (reg 30) s.pc s"),
    (I, "ret (go_to (s.pc + cond (holds if s.flags) to 4) s)", "ret (go_to (s.pc + cond (holds if s.flags) to 8) s)"),
    (I, "same (eqb (get s size t) 0) if_nonzero", "same (eqb (get s x64 t) 0) if_nonzero"),
    (M, "access ldrsb_w = loads_signed w32 1", "access ldrsb_w = loads_signed x64 1"),
    (M, "\naccess ldrsw = loads_signed x64 4", "\naccess ldrsw = loads x64 4"),
    (M, "literal_access ldrsw = loads_signed x64 4", "literal_access ldrsw = loads x64 4"),
    (M, "pair_access ldpsw = loads_signed x64 4", "pair_access ldpsw = loads x64 4"),
    (M, "ret (k (truncate 64 high * 2 ^ 64 + truncate 64 low))", "ret (k (truncate 64 low * 2 ^ 64 + truncate 64 high))"),
    (M, "address_in after base bytes = base", "address_in after base bytes = truncate 64 (base + bytes)"),
    (M, "writes_back after = true", "writes_back after = false"),
    (M, "extended extend 64 word * cond is_scaled bytes 1", "extended extend 64 (word * cond is_scaled bytes 1)"),
    (M, "fetch_result clear width old operand = bit_and old (complement width operand)",
     "fetch_result clear width old operand = bit_and old operand"),
    (M, "fetch_result signed_max width old operand = cond (is_less_signed width old operand)",
     "fetch_result signed_max width old operand = cond (ltb old operand)"),
    (M, "cond (eqb old expected) (some new) none", "cond (eqb old expected) (some expected) none"),
    (M, "repeat (8 * bytes) 128", "repeat (8 * bytes) 64"),
    (M, "replace (8 * bytes * index) (8 * bytes) (truncate (8 * bytes) answer) (get_vector s t)",
     "replace (8 * bytes * index) (8 * bytes) (truncate (8 * bytes) answer) 0"),
    # Found by the requests only.
    (I, "ask (barrier kind) λ _. ret (next s)", "ret (next s)"),
    (M, "order_kind ldar = acquires", "order_kind ldar = plain"),
    (M, "order_kind ldapr = acquires_pc", "order_kind ldapr = acquires"),
    (M, "store releases address", "store plain address"),
    (M, "ask (update address bytes λ old. some (f old operand)) λ answer. ret (set",
     "ask (load acquires address bytes) λ answer. "
     "ask (store releases address bytes (f (truncate (8 * bytes) answer) operand)) λ _. ret (set"),
    (M, "move_one (loads size bytes) t address old s = ask (load plain",
     "move_one (loads size bytes) t address old s = ask (load acquires"),
    (M, "(ask (load plain address 8) λ low. ask (load plain (truncate 64 (address + 8)) 8) λ high.",
     "(ask (load plain (truncate 64 (address + 8)) 8) λ high. ask (load plain address 8) λ low."),
    (M, "prefetch hint base units) s = ret (next s)",
     "prefetch hint base units) s = with_base base s λ b. ask (load plain b 1) λ _. ret (next s)"),
    (S, "set size (reg n) value s = record s { x = change s.x n (truncate (bits_of size) value)",
     "set size (reg n) value s = record s { x = change s.x n (truncate 64 value)"),
    (S, "get_sp s size sp = truncate (bits_of size) s.sp", "get_sp s size sp = 0"),
]


def replaced(text, right, mistake):
    """The text with the mistake. Line breaks may stand elsewhere in it than in `right`."""
    pattern = r"\s+".join(map(re.escape, right.split()))
    text, count = re.subn("^" + pattern if right[0] == "\n" else pattern, lambda _: mistake.strip("\n"), text, flags=re.M)
    assert count == 1, right
    return text


def main():
    folder, cases, results = sys.argv[1:]
    pairs = list(zip(hardware.read(cases), hardware.read(results)))
    model = os.path.join(folder, "model")
    missed = 0
    for path, right, mistake in [(I, "", ""), *MISTAKES]:
        shutil.rmtree(model, ignore_errors=True)
        shutil.copytree(terms.MODEL, model)
        with open(os.path.join(model, "antt-project.json"), "w") as f:
            f.write(json.dumps({"name": "A64", "src": "A64", "native-extensions": ["nat"], "mounts": {
                "std": os.path.realpath(terms.LIBRARY), "native": os.path.realpath(terms.LIBRARY) + "/native"}}))
        with open(os.path.join(model, "A64", path)) as f:
            text = f.read()
        with open(os.path.join(model, "A64", path), "w") as f:
            f.write(replaced(text, right, mistake) if right else text)
        original, terms.MODEL = terms.MODEL, model
        found = hardware.judge(os.path.join(folder, "mutant"), pairs)
        terms.MODEL = original
        wrong = sum(1 for bits in found if bits and bits not in hardware.SILENCE)
        missed += (wrong == 0) == bool(right)
        print(f"{wrong:6} cases differ: {' '.join(mistake.split()) if right else 'the model as it is'}", flush=True)
    shutil.rmtree(model)
    print(f"{len(MISTAKES)} mistakes, {missed} not found")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
