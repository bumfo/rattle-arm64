#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Puts mistakes into a copy of the model, one at a time, and checks that `hardware.py compare` finds each.
Usage: mutants.py FOLDER CASES RESULTS [CASES RESULTS...], with files of hardware.py. For each mistake it goes through the
cases, in an order by chance, until one differs."""

import json
import os
import random
import re
import shutil
import sys

import hardware
import terms

I, M, S = "Meaning/Integer.antt", "Meaning/Memory.antt", "Machine/State.antt"
L, E, V, F = "Meaning/Lanes.antt", "Meaning/Ieee.antt", "Meaning/Vector.antt", "Meaning/Float.antt"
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
    # An atomic operation into the zero register doesn't acquire.
    (M, "fetch_with f width r zr base s = exit (stuck no_meaning)",
     "fetch_with f width r zr base s = with_atomic width base s λ address bytes.\n"
     "    ask (update address bytes λ old. some (f old (truncate (8 * bytes) (get s x64 r)))) λ answer. ret (next s)"),
    (M, "memory_step (compare_swap width zr t base) s = exit (stuck no_meaning)",
     "memory_step (compare_swap width zr t base) s = with_atomic width base s λ address bytes.\n"
     "    ask (update address bytes λ old. cond (eqb old 0) (some (truncate (8 * bytes) (get s x64 t))) none)\n"
     "      λ answer. ret (next s)"),
    (M, "prefetch hint base units) s = ret (next s)",
     "prefetch hint base units) s = with_base base s λ b. ask (load plain b 1) λ _. ret (next s)"),
    (S, "set size (reg n) value s = record s { x = change s.x n (truncate (bits_of size) value)",
     "set size (reg n) value s = record s { x = change s.x n (truncate 64 value)"),
    (S, "get_sp s size sp = truncate (bits_of size) s.sp", "get_sp s size sp = 0"),
    # ## Lanes and FPSR
    (S, "raise bits s = record s { fpsr = bit_or s.fpsr bits }", "raise bits s = record s { fpsr = bits }"),
    (L, "join_raised (suc count) f = bit_or (f count).raised (join_raised count f)",
     "join_raised (suc count) f = (f count).raised"),
    (L, "raised = saturated })\n      (cond", "raised = 0 })\n      (cond"),
    (L, "highest signed width = ofNat (2 ^ (width - 1) - 1)", "highest signed width = ofNat (2 ^ width - 1)"),
    (L, "lowest unsigned width = ofNat 0", "lowest unsigned width = neg (ofNat 1)"),
    (L, "with_fpcr s p = cond (eqb s.fpcr 0) p (exit (stuck other_fpcr))", "with_fpcr s p = p"),
    # ## Which NaN comes out
    (E, "first (is_signalling p) operands (first (is_nan p) operands result silent)", "first (is_nan p) operands result"),
    (E, "value = bit_or word (quiet_bit p); raised = invalid", "value = word; raised = invalid"),
    (E, "default_nan p = Shared.infinityCode", "default_nan p = sign_bit p + Shared.infinityCode"),
    (E, "with_nans p [ a, n, m ]", "with_nans p [ n, m, a ]"),
    (E, "cond (is_quiet p a && not (is_nan p n)", "cond (false && is_quiet p a && not (is_nan p n)"),
    (E, "add p a b = with_nans p [ a, b ]", "add p a b = with_nans p [ b, a ]"),
    (E, "divide p a b = with_nans p [ a, b ]", "divide p a b = with_nans p [ b, a ]"),
    (E, "subtract p a b = with_nans p [ a, b ]", "subtract p a b = with_nans p [ a, flip_sign p b ]"),
    # ## Rounding and exceptions
    (E, "raised_if (is_inexact && ltb a (b * Shared.smallestNormal (format p))) underflowed",
     "raised_if (Lists.contains r.raised FloatException.underflow) underflowed"),
    (E, "raised_if (Lists.contains r.raised FloatException.overflow) overflowed + ", ""),
    (E, "value = infinity_word p negative; raised = divided_by_zero;", "value = infinity_word p negative; raised = invalid;"),
    (E, "rounded p (Shared.mulAdd (format p) RoundMode.nearest x y (value_of p a))",
     "rounded p (Shared.add RoundMode.nearest (value_of p a) (value_of p (multiply p n m).value))"),
    (E, "Shared.sqrt (format p) (value_of p a)", "Shared.sqrt (format p) (value_of p (clear_sign p a))"),
    # ## Maximum, minimum and order
    (E, "less ↦ b | equal ↦ bit_and a b", "less ↦ b | equal ↦ a"),
    (E, "greater ↦ b | equal ↦ bit_or a b", "greater ↦ b | equal ↦ b"),
    (E, "cond (is_quiet p a && not (is_quiet p b)) loser a", "cond (is_quiet p a) loser a"),
    (E, "cond (is_quiet p a && not (is_quiet p b)) loser a", "cond (is_nan p a && not (is_nan p b)) loser a"),
    (E, "minimum_number p a b = let loser = infinity_word p false", "minimum_number p a b = let loser = infinity_word p true"),
    (E, "order_flags unordered = record { n = false; z = false; c = true; v = true }",
     "order_flags unordered = record { n = false; z = true; c = true; v = true }"),
    (E, "any_signalling p a b = raised_if (is_signalling p a || is_signalling p b) invalid",
     "any_signalling p a b = raised_if (is_nan p a || is_nan p b) invalid"),
    # ## Whole numbers and conversions
    (E, "whole ties_away negative a b = (2 * a + b) / (2 * b)", "whole ties_away negative a b = (2 * a + b - 1) / (2 * b)"),
    (E, "ratio negative (whole rounding negative units (one p) * one p) 1",
     "ratio false (whole rounding negative units (one p) * one p) 1"),
    (E, "reach signed width negative = cond negative (2 ^ (width - 1)) (2 ^ (width - 1) - 1)",
     "reach signed width negative = 2 ^ (width - 1) - 1"),
    (E, "rounded p (ratio true (2 ^ (bits - 1) * one p) 1)", "rounded p (ratio false (2 ^ (bits - 1) * one p) 1)"),
    (E, "rounded p (ratio negative (units / one p * one p) 1)).value; raised = raised_if (not (eqb (units % one p) 0)) inexact",
     "rounded p (ratio negative (units / one p * one p) 1)).value; raised = 0"),
    (E, "fit (nan _) = record { value = 0; raised = invalid }",
     "fit (nan _) = record { value = 2 ^ (width - 1); raised = invalid }"),
    (E, "value = word negative (units / one p); raised = raised_if",
     "value = word negative (whole ties_away negative units (one p)); raised = raised_if"),
    (E, "ratio (is_negative width word) (magnitude width word * one p) (2 ^ power)",
     "ratio false (word * one p) (2 ^ power)"),
    (E, "rounded p (ratio false (word * one p) (2 ^ power))", "rounded p (ratio false (word * one p) 1)"),
    (E, "raised = raised_if (is_signalling from_ a) invalid", "raised = 0"),
    (E, "Bits.toNat (Shared.convert (format from_) (format to) rounds_to_nearest (Bits.ofNat _ a)).value", "default_nan to"),
    (E, "(1 - b) * 2 ^ (e + f - 1)", "b * 2 ^ (e + f - 1)"),
    # ## Integers in lanes
    (V, "difference width a b = truncate width (a + (2 ^ width - b))", "difference width a b = truncate width (a + 2 ^ 128 - b - 1)"),
    (V, "three_same_lane mla w old a b = silent (truncate w (old + a * b))", "three_same_lane mla w old a b = silent (truncate w (a * b))"),
    (V, "cond (eqb a (2 ^ (w - 1)) && eqb b (2 ^ (w - 1)))", "cond false"),
    (V, "three_same_lane uaba w old a b = silent (truncate w (old + distance a b))", "three_same_lane uaba w old a b = silent (distance a b)"),
    (V, "cond (leb a b) (b - a) (a - b)", "b - a"),
    (V, "three_same_lane cmge w old a b = silent (mask w (not (is_less_signed w a b)))",
     "three_same_lane cmge w old a b = silent (mask w (is_less_signed w b a))"),
    (V, "three_same_lane cmhi w old a b = silent (mask w (ltb b a))", "three_same_lane cmhi w old a b = silent (mask w (leb b a))"),
    (V, "mask w (not (eqb (bit_and a b) 0))", "mask w (eqb (bit_and a b) b)"),
    (V, "three_same_lane umin w old a b = silent (cond (ltb a b) a b)", "three_same_lane umin w old a b = silent (smaller w a b)"),
    (V, "larger width a b = cond (is_less_signed width a b) b a", "larger width a b = cond (ltb a b) b a"),
    (V, "three_same_lane uqadd w old a b = saturate unsigned w (ofNat (a + b))",
     "three_same_lane uqadd w old a b = silent (truncate w (a + b))"),
    (V, "saturate signed w (plus (number signed w a) (minus (number signed w b)))",
     "saturate signed w (plus (number signed w a) (number signed w (negate w b)))"),
    (V, "let count = magnitude 8 (truncate 8 b)", "let count = truncate 5 (magnitude 8 (truncate 8 b))"),
    (V, "cond (is_negative 8 (truncate 8 b))", "cond (is_negative width b)"),
    (V, "shift_right_signed width a (min count (width - 1))\n", "shifted_right a count\n"),
    (V, "both n m = m * 2 ^ 128 + n", "both n m = n * 2 ^ 128 + m"),
    (V, "is_pairwise umaxp = true", "is_pairwise umaxp = false"),
    (V, "bitwise_result bsl old n m = choose old n m", "bitwise_result bsl old n m = choose old m n"),
    (V, "bitwise_result bif old n m = choose m old n", "bitwise_result bif old n m = choose m n old"),
    (V, "bit_xor n (bit_and m (complement 128 a))", "bit_xor n (bit_and a (complement 128 m))"),
    (V, "one_same_result rev32 w old n = reverse_lanes 32 w n", "one_same_result rev32 w old n = reverse_lanes 64 w n"),
    (V, "one_same_result saddlp w old n = add_neighbours signed w 0 n", "one_same_result saddlp w old n = add_neighbours unsigned w 0 n"),
    (V, "one_same_result uadalp w old n = add_neighbours unsigned w old n", "one_same_result uadalp w old n = add_neighbours unsigned w 0 n"),
    (V, "one_same_result cnt w old n = each 128 w λ i. ones w", "one_same_result cnt w old n = each 128 w λ i. ones 7"),
    (V, "mask w (not (is_negative w (lane w i n)) && not (eqb (lane w i n) 0))", "mask w (not (is_negative w (lane w i n)))"),
    (V, "one_same_result abs w old n = each 128 w λ i. magnitude w", "one_same_result abs w old n = each 128 w λ i. truncate (w - 1)"),
    (V, "narrow_lane sqxtun w a = saturate unsigned w (number signed (2 * w) a)", "narrow_lane sqxtun w a = saturate unsigned w (ofNat a)"),
    (V, "cond is_high (half * 2 ^ 64 + truncate 64 old) half", "cond is_high (half * 2 ^ 64) half"),
    (V, "across_result uaddlv w last n = fold (λ a b. a + b) w last n", "across_result uaddlv w last n = fold (λ a b. truncate w (a + b)) w last n"),
    (V, "across_result sminv w last n = fold (smaller w) w last n", "across_result sminv w last n = fold (larger w) w last n"),
    (V, "sign_extend w (2 * w) (lane w i n)))\n", "lane w i n))\n"),
    (V, "first_lane is_high width = cond is_high (64 / width) 0", "first_lane is_high width = 0"),
    (V, "long_lane smull w old wide a b = product signed w a b", "long_lane smull w old wide a b = product unsigned w a b"),
    (V, "long_lane umlal w old wide a b = truncate (2 * w) (old + ", "long_lane umlal w old wide a b = truncate (2 * w) ("),
    (V, "long_lane saddw w old wide a b = truncate (2 * w) (wide + sign_extend w (2 * w) b)",
     "long_lane saddw w old wide a b = truncate (2 * w) (wide + b)"),
    (V, "long_lane uabal w old wide a b = truncate (2 * w) (old + distance a b)", "long_lane uabal w old wide a b = distance a b"),
    (V, "at sign (4 * i + 2) + at sign (4 * i + 3)", "at sign (4 * i + 2)"),
    # ## Shifts and moves of lanes
    (V, "silent (shifted_left w a count + truncate count old)", "silent (shifted_left w a count)"),
    (V, "shift_right_lane sshr w old a count = shift_right_signed w a (min count (w - 1))",
     "shift_right_lane sshr w old a count = shifted_right a count"),
    (V, "shift_right_lane usra w old a count = truncate w (old + shifted_right a count)", "shift_right_lane usra w old a count = shifted_right a count"),
    (V, "old / 2 ^ (w - count) * 2 ^ (w - count) + shifted_right a count", "shifted_right a count"),
    (V, "truncate w (shifted_right (lane (2 * w) i (get_vector s n)) count)", "shifted_right (lane w (2 * i) (get_vector s n)) count"),
    (V, "extend signed word = sign_extend w (2 * w) word", "extend signed word = word"),
    (V, "permuted uzp2 w count n m i = lane w (2 * i + 1) (both n m)", "permuted uzp2 w count n m i = lane w (2 * i) (both n m)"),
    (V, "permuted trn1 w count n m i = cond (eqb (i % 2) 0) (lane w i n) (lane w (i - 1) m)",
     "permuted trn1 w count n m i = cond (eqb (i % 2) 0) (lane w i n) (lane w i m)"),
    (V, "lane w (count / 2 + i / 2)", "lane w (i / 2)"),
    (V, "field (8 * skip) 128", "field skip 128"),
    (V, "looked_up 32 (both n after) 0 m", "looked_up 16 (both n after) 0 m"),
    (V, "vec ((n + 1) % 32)", "vec (n + 1)"),
    (V, "looked_up 16 n old m", "looked_up 16 n 0 m"),
    (V, "set_vector d (lane (lane_width l) index (get_vector s n)) s", "set_vector d (repeat (lane_width l) 64 (lane (lane_width l) index (get_vector s n))) s"),
    (V, "replace (w * index) w (lane w from_index (get_vector s n)) (get_vector s d)",
     "replace (w * from_index) w (lane w index (get_vector s n)) (get_vector s d)"),
    (V, "replace (w * index) w (truncate w (get s x64 n)) (get_vector s d)", "replace (w * index) w (truncate w (get s x64 n)) 0"),
    (V, "set size d (sign_extend w 64 (lane w index (get_vector s n))) s", "set x64 d (sign_extend w 64 (lane w index (get_vector s n))) s"),
    (V, "byte * below + (below - 1)", "byte * below"),
    (V, "repeat 64 (cond is_whole 128 64) (mask_bytes byte)", "repeat 64 128 (mask_bytes byte)"),
    (V, "inverted_if b word = cond b (complement 128 word) word", "inverted_if b word = cond b (complement 64 (truncate 64 word)) word"),
    # ## Instructions on floats
    (V, "float_three_lane fmls p old a b = Ieee.multiply_add p old (Ieee.flip_sign p a) b",
     "float_three_lane fmls p old a b = Ieee.multiply_add p (Ieee.flip_sign p old) a b"),
    (V, "raised = Ieee.any_signalling p a b;", "raised = Ieee.any_nan p a b;"),
    (V, "takes_neighbours faddp = true", "takes_neighbours faddp = false"),
    (V, "| equal ↦ true | less ↦ false | greater ↦ true", "| equal ↦ false | less ↦ false | greater ↦ true"),
    (V, "float_one_lane frint32z p a = Ieee.round_to_size 32 p a", "float_one_lane frint32z p a = Ieee.round_to_size 64 p a"),
    (V, "float_one_lane frintm p a = Ieee.round_to_whole (Ieee.by_mode RoundMode.down) p a",
     "float_one_lane frintm p a = Ieee.round_to_whole (Ieee.by_mode RoundMode.towardZero) p a"),
    (V, "Ieee.convert double (lane 32 (first_lane is_high 32 + i) (get_vector s n))", "Ieee.convert double (lane 32 (2 * i) (get_vector s n))"),
    (V, "lane (of_precision p) index (get_vector s m)", "lane (of_precision p) 0 (get_vector s m)"),
    (F, "let r = Ieee.multiply p a b in record r { value = Ieee.flip_sign p r.value }", "Ieee.multiply p (Ieee.flip_sign p a) b"),
    (F, "three_result fnmadd p n m a = Ieee.multiply_add p (Ieee.flip_sign p a) (Ieee.flip_sign p n) m",
     "three_result fnmadd p n m a = let r = Ieee.multiply_add p a n m in record r { value = Ieee.flip_sign p r.value }"),
    (F, "(set_flags (flags_of flags) s)", "(raise (Ieee.any_signalling p (get_float s p n) (get_float s p m)) (set_flags (flags_of flags) s))"),
    (F, "(cond (holds if s.flags) (get_float s p n) (get_float s p m))", "(cond (holds if s.flags) (get_vector s n) (get_vector s m))"),
    (F, "get s x64 n * 2 ^ 64 + truncate 64 (get_vector s d)", "get s x64 n * 2 ^ 64"),
    (F, "field 64 64 (get_vector s n)", "field 0 64 (get_vector s n)"),
    (F, "float_step (compare_zero p n) s = with_fpcr s (ret (next (compare_with p (get_float s p n) 0 s)))",
     "float_step (compare_zero p n) s = with_fpcr s (ret (next (compare_with p 0 (get_float s p n) s)))"),
]


def replaced(text, right, mistake):
    """The text with the mistake. Line breaks may stand elsewhere in it than in `right`."""
    pattern = r"\s+".join(map(re.escape, right.split()))
    text, count = re.subn("^" + pattern if right[0] == "\n" else pattern, lambda _: mistake.strip("\n"), text, flags=re.M)
    assert count == 1, right
    return text


def main():
    folder, *files = sys.argv[1:]
    pairs = [pair for cases, results in zip(files[::2], files[1::2]) for pair in zip(hardware.read(cases), hardware.read(results))]
    # Neighbours have most registers in common.
    groups = [pairs[i:i + hardware.GROUP] for i in range(0, len(pairs), hardware.GROUP)]
    random.Random(1).shuffle(groups)
    pairs = [pair for group in groups for pair in group]
    model = os.path.join(folder, "model")
    missed = 0
    for path, right, mistake in [(I, "", ""), *MISTAKES]:
        shutil.rmtree(model, ignore_errors=True)
        shutil.copytree(terms.MODEL, model)
        with open(os.path.join(model, "antt-project.json"), "w") as f:
            f.write(json.dumps({"name": "A64", "src": "A64", "native-extensions": ["nat"], "mounts": {
                "X86": os.path.realpath(terms.X86), "std": os.path.realpath(terms.LIBRARY),
                "native": os.path.realpath(terms.LIBRARY) + "/native"}}))
        with open(os.path.join(model, "A64", path)) as f:
            text = f.read()
        with open(os.path.join(model, "A64", path), "w") as f:
            f.write(replaced(text, right, mistake) if right else text)
        original, terms.MODEL = terms.MODEL, model
        wrong = tried = 0
        while not wrong and tried < len(pairs):
            some = pairs[tried:tried + 4000]
            wrong = sum(1 for bits in hardware.judge(os.path.join(folder, "mutant"), some) if bits and bits not in hardware.SILENCE)
            tried += len(some)
        terms.MODEL = original
        missed += (wrong == 0) == bool(right)
        print(f"{wrong:6} of {tried} cases differ: {' '.join(mistake.split()) if right else 'the model as it is'}", flush=True)
    shutil.rmtree(model)
    print(f"{len(MISTAKES)} mistakes, {missed} not found")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
