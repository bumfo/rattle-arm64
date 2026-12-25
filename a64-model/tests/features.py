#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares `Feature` of MacOS.Host with what clang needs beyond Armv8.0 to assemble the forms of instructions.
Usage: python3 features.py FOLDER [N [SEED]], for up to N words of each form."""

import collections
import os
import random
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import forms  # noqa: E402
import hardware  # noqa: E402
import reading  # noqa: E402
import terms  # noqa: E402
import words  # noqa: E402

HOST = os.path.join(terms.MODEL, "../../macos/antt/MacOS/Host.antt")
# Clang's names.
ARM = {"altnzcv": "FEAT_FlagM2", "dotprod": "FEAT_DotProd", "flagm": "FEAT_FlagM", "frint3264": "FEAT_FRINTTS",
       "lse": "FEAT_LSE", "rcpc": "FEAT_LRCPC", "sha3": "FEAT_SHA3"}


def refused(folder, texts, *features):
    """What clang says to each text that it refuses for a processor with Armv8.0 and these features."""
    source = os.path.join(folder, "features.s")
    with open(source, "w") as f:
        f.write("\n".join([*texts, ""]))
    run = subprocess.run(["clang", "-target", "aarch64-linux-gnu", "-march=" + "+".join(["armv8-a", *features]),
                          "-ferror-limit=0", "-c", source, "-o", os.devnull], capture_output=True, text=True)
    return {int(line): message for line, message in re.findall(r"features\.s:(\d+):\d+: error: (.*)", run.stderr)}


def main():
    folder, *rest = sys.argv[1:]
    each, seed = map(int, rest + ["3", "1"][len(rest):])
    r = random.Random(seed)
    drawn = [(form, hardware.any_code(r, value, bits)) for form, allowed, bits, value in forms.read(folder) if allowed
             for _ in range(20 * each)]
    count, kept = collections.Counter(), []
    for (form, _), d in zip(drawn, words.decode(folder, [(word, 0) for _, word in drawn])):
        if d and count[form] < each and not reading.is_unpredictable(d[3]):
            count[form] += 1
            kept.append((form, d[2]))
    texts = [text for _, text in kept]
    needs, others = collections.defaultdict(set), []
    for line, message in refused(folder, texts).items():
        found = re.fullmatch(r"instruction requires: (.*)", message)
        for name in found[1].split() if found else []:
            needs[ARM.get(name, name)].add(kept[line - 1][0])
        if not found:
            others.append((texts[line - 1], message))
    names = {name: clang for clang, name in ARM.items()}
    others += [(texts[line - 1], message) for line, message in refused(folder, texts, *map(names.get, needs.keys() & names)).items()]
    with open(HOST) as f:
        listed = set(re.findall(r"^  (FEAT_\w+) : Feature$", f.read(), re.M))
    print(f"{len(texts)} instructions of {len(count)} forms. Host.antt has {len(listed)} features, and clang needs {len(needs)}")
    for name, of in sorted(needs.items()):
        print(f"  {name}: {len(of)} forms, such as {min(of)}")
    for name in sorted(listed ^ needs.keys()):
        print(f"  {name} is only {'in Host.antt' if name in listed else 'what clang needs'}")
    for text, message in others:
        print(f"  {text}: {message}")
    return 1 if others or listed != needs.keys() else 0


if __name__ == "__main__":
    sys.exit(main())
