#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Decodes random words of each form of the model, and compares what they are with Arm's Instructions.json and with the
words that clang assembles from their text.
Usage: arm_list.py FOLDER_FOR_FILES LEAVES [WORDS_A_FORM], where LEAVES is what leaves.py printed."""

import random
import sys

import forms
import words

# Arm's names for what assembly calls otherwise.
NAMES = {"MOV": ("MOVZ", "MOVN", "ORR", "DUP"), "LSL": ("LSLV",), "LSR": ("LSRV",), "ASR": ("ASRV",), "ROR": ("RORV",),
         "HINT": ("NOP",)}


def main():
    folder, path, each = sys.argv[1], sys.argv[2], int((sys.argv + ["20"])[3])
    leaves = []
    with open(path) as f:
        for line in f:
            name, bits, value, *_ = line.split()
            leaves.append((name, int(bits, 16), int(value, 16)))
    each_form = [(name, bits, value) for name, allowed, bits, value in forms.read(folder) if allowed]
    picked = random.Random(1)
    some = []
    for name, bits, value in each_form:
        some += {value | picked.getrandbits(32) & ~bits for _ in range(each)}
    some = sorted(set(some))
    texts, none = {}, 0
    for word, result in zip(some, words.decode(folder, [(w, 0) for w in some]), strict=True):
        if result is None:
            none += 1
        else:
            texts[word] = result[1]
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
    meant = {a: r and r[1] for a, r in zip(others, words.decode(folder, [(a, 0) for a in others]), strict=True)}
    masks = len(wrong)
    wrong = [(w, t, a) for w, t, a in wrong if meant[a] != t]
    print(f"{len(each_form)} forms, {len(used)} of the {len(leaves)} instructions in Arm's list; "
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
