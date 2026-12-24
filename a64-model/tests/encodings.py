#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Decodes random words of each form of the model, and compares what they are with Arm's Instructions.json and with the
words that clang assembles from their text.
Usage: encodings.py FOLDER_FOR_FILES LEAVES [WORDS_A_FORM], where LEAVES is what leaves.py printed."""

import random
import sys

import assembly
import terms
import words

FORMS = """from A64.Encoding.Instruction use Form, instruction_part, is_allowed, layout
from A64.Encoding.Layout use Layout
from Prim.Native.Nat use ℕ
from std.Bool use Bool
from std.List use List, [], ◌∷◌

unfoldable all : List Form → List (Form × Bool × Layout)
all [] = []
all (f ∷ rest) = (f, is_allowed f, layout f) ∷ all rest

unfoldable forms : List (Form × Bool × Layout)
forms = all instruction_part.forms
"""

WIDTHS = {"flag": 1, "general": 5, "general_or_sp": 5, "vector": 5, "condition": 4, "any_shift": 2, "any_extend": 3,
          "sum_shift": 2, "index_extend": 3}


# Arm's names for what assembly calls otherwise.
NAMES = {"MOV": ("MOVZ", "MOVN", "DUP"), "LSL": ("LSLV",), "LSR": ("LSRV",), "ASR": ("ASRV",), "ROR": ("RORV",),
         "HINT": ("NOP",)}


def name_of(term):
    if isinstance(term, int):
        return str(term)
    return " ".join(name_of(t) if isinstance(t, tuple) and len(t) == 1 else f"({name_of(t)})" if isinstance(t, tuple)
                    else str(t) for t in term)


def read_forms(folder):
    """Yields each form's name, the bits that it fixes, what they are, ."""
    for _, form, (_, allowed, layout) in terms.normal_form(folder, "Forms", FORMS, "forms"):
        low, bits, value = 32, 0, 0
        for piece in layout:
            if piece[0] == "is":
                low -= piece[1]
                bits |= (1 << piece[1]) - 1 << low
                value |= piece[2] << low
            else:
                field = piece[1]
                low -= field[1] if len(field) > 1 else WIDTHS[field[0]]
        assert low == 0, form
        yield name_of(form), allowed[0] == "true", bits, value


def main():
    folder, path, each = sys.argv[1], sys.argv[2], int((sys.argv + ["20"])[3])
    leaves = []
    with open(path) as f:
        for line in f:
            name, bits, value, *_ = line.split()
            leaves.append((name, int(bits, 16), int(value, 16)))
    forms = [(name, bits, value) for name, allowed, bits, value in read_forms(folder) if allowed]
    picked = random.Random(1)
    some = []
    for name, bits, value in forms:
        some += {value | picked.getrandbits(32) & ~bits for _ in range(each)}
    some = sorted(set(some))
    texts, none = {}, 0
    for word, result in zip(some, words.decode(folder, some), strict=True):
        if result[0] == "none":
            none += 1
        else:
            texts[word] = assembly.text(result[1], 0)
    used, other = set(), []
    for word, text in texts.items():
        # The list leaves out some conditions, such as "unless the field is 0". Then another instruction has these words,
        # and it fixes more bits.
        met = sorted((x for x in leaves if word & x[1] == x[2]), key=lambda x: -x[1].bit_count())
        arm = met[0][0] if met else "nothing"
        used.add(arm)
        mnemonic = text.split()[0].split(".")[0].upper()
        if arm.split("_")[0] not in NAMES.get(mnemonic, (mnemonic, mnemonic.removesuffix("2"))) or len(met) > 1 and met[0][1] == met[1][1]:
            other.append((word, text, " ".join(x[0] for x in met)))
    again = words.assemble(folder, texts.values())
    wrong = [(w, t, a) for (w, t), a in zip(texts.items(), again, strict=True) if a not in (w, "unpredictable")]
    # A mask has more than one code, and clang takes one of them.
    others = [a for _, _, a in wrong]
    meant = {a: assembly.text(r[1], 0) for a, r in zip(others, words.decode(folder, others), strict=True)}
    masks = len(wrong)
    wrong = [(w, t, a) for w, t, a in wrong if meant[a] != t]
    print(f"{len(forms)} forms, {len(used)} of the {len(leaves)} instructions in Arm's list; "
          f"another instruction for {len(other)} words")
    for line in other[:40]:
        print("  %08x  model: %s  Arm: %s" % line)
    print(f"{len(some)} random words of these forms: {none} refused, {len(texts)} decoded; "
          f"clang finds {again.count('unpredictable')} unpredictable, writes {masks - len(wrong)} masks with another code and makes other words of {len(wrong)}")
    for line in wrong[:40]:
        print("  %08x  model: %s  clang: %08x" % line)
    return 1 if other or wrong else 0


if __name__ == "__main__":
    sys.exit(main())
