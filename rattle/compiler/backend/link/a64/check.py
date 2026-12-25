#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""check.py OUT [variants [WORD]]: proves the linker of a compiler that only writes A64 code for macOS: the crates
link/sha256, link/macho and link, in the tree OUT/tree that bootstrap/proof-a64/tree.sh and tree.py make. The proofs go
to OUT/proofs. RATTLE and ANTT are as prove.py wants them, which PROVE may name if it is another.

With `variants`, each wrong statement or wrong line of code below is put into the tree, one at a time, and the proof
must be refused. WORD picks those with this word in their names. A refusal shows that the proof as it is written
depends on that place, and not that no other proof exists."""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
RATTLE = os.path.realpath(os.path.join(HERE, "../../../.."))
CRATES = ["//compiler/backend/link/sha256", "//compiler/backend/link/macho", "//compiler/backend/link"]

MEMORY, PLACEMENT, MAPS = "specs/Memory.antt", "specs/Placement.antt", "specs/Internal/Maps.antt"
LOADING, SECTIONS, BOUND = "specs/Loading.antt", "specs/Internal/Sections.antt", "specs/Internal/Bound.antt"
LINK, MAC, SECTION = "specs/Link.antt", "src/mac.rt", "src/section.rt"

# What is wrong, the file, the text there, and what stands in its place.
VARIANTS = [
    ("the program starts a word later", MEMORY,
     "process.pc ≡ base + offset (Runtime Start)", "process.pc ≡ base + offset (Runtime Start) + 4"),
    ("the program may write its code", MEMORY, "rights_of (Code _) = executable", "rights_of (Code _) = writable"),
    ("the program may run its variables", MEMORY, "rights_of _ = writable", "rights_of _ = executable"),
    ("pages of 4 KiB for the thread locals", MEMORY, "/ 16384 + 1) * 16384", "/ 4096 + 1) * 4096"),
    ("the last item ends before the thread locals' last page", MEMORY,
     "fits : offset (Marker LocalsEnd) ≤ image_size objects",
     "fits : offset (Marker LocalsEnd) + 16384 ≤ image_size objects"),
    ("the program takes less than 2 GiB", MEMORY,
     "is_close : offset (Marker LocalsEnd) + 16384 ≤ 2 ^ 32", "is_close : offset (Marker LocalsEnd) + 16384 ≤ 2 ^ 31"),
    ("the file lies at a multiple of 32 KiB", PLACEMENT, "(base % 16384 ≡ 0)", "(base % 32768 ≡ 0)"),
    ("the file lies above 8 GiB", PLACEMENT, "2 ^ 32 ≤ base", "2 ^ 33 ≤ base"),
    ("the slots lie 8 bytes further", MAPS,
     "(bytes_at image.byte (base + 16384 + 8 * index) 8", "(bytes_at image.byte (base + 16392 + 8 * index) 8"),
    ("the slots may only be read", MAPS, "≡ some (page_with writable)", "≡ some (page_with read_only)"),
    ("all slots name one function", MAPS,
     "entries (function_at index) ≡ some function", "entries (function_at 0) ≡ some function"),
    ("constants may be written", LOADING,
     "read_only = record { may_write = false;", "read_only = record { may_write = true;"),
    ("the first item lies on the page of slots", SECTIONS, "let pointers : ℕ = 32768 in", "let pointers : ℕ = 16384 in"),
    ("a section has 4 KiB pages", SECTIONS, "(size / 16384 + 1) * 16384", "(size / 4096 + 1) * 4096"),
    ("one page less than the segments need", LINK, "objects) + 9 * 16384", "objects) + 8 * 16384"),
    ("names keep the zero at their end", BOUND, "(name ∷ names_from [] rest)", "((name ++ [ 0 ]) ∷ names_from [] rest)"),
    ("the list is another constant", BOUND, "list_name = [ 98,", "list_name = [ 99,"),
    ("the code starts where the constants do", MAC, "code: sizes.start(Section::Text)", "code: sizes.start(Section::Rodata)"),
    ("the zeros start with the variables", MAC, "zeros: sizes.start(Section::Bss)", "zeros: sizes.start(Section::Data)"),
    ("the file ends in the middle", MAC, "end: sizes.locals_end()", "end: sizes.locals_end() / 2"),
    ("the program starts with its settings", MAC,
     "entry: layout.address(Symbol::Runtime(Runtime::Start))", "entry: layout.address(Symbol::Runtime(Runtime::Settings))"),
    ("the file is said to need half its alignment", MAC, "align: sizes.align()", "align: sizes.align() / 2"),
    ("the code takes the names of the other runtime", MAC, "aarch64::BOUND_NAMES", "aarch64::IMPORTED_NAMES"),
    ("variables have 4 KiB pages in the code", SECTION,
     "let bss = variables + in_pages(self.variables);",
     "let bss = variables + (self.variables / PAGE_BYTES + 1) * PAGE_BYTES;"),
]


def prove(out):
    words = [sys.executable, os.environ.get("PROVE", os.path.join(out, "tree/rattle/bootstrap/darwin/prove.py"))]
    return subprocess.run([*words, "--tree", os.path.join(out, "tree/rattle"), "--work", os.path.join(out, "proofs"), *CRATES],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)


def main():
    if len(sys.argv) < 2 or sys.argv[2:3] not in ([], ["variants"]):
        sys.exit(__doc__)
    out, word = os.path.realpath(sys.argv[1]), (sys.argv[3:] + [""])[0]
    subprocess.run(["bash", os.path.join(RATTLE, "bootstrap/proof-a64/tree.sh"), os.path.join(out, "tree")],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, os.path.join(HERE, "tree.py"), os.path.join(out, "tree/rattle")], check=True)
    result = prove(out)
    print(result.stdout.rstrip().splitlines()[-1])
    if result.returncode:
        sys.exit(result.stdout)
    if len(sys.argv) == 2:
        return
    accepted = 0
    for what, path, old, new in VARIANTS:
        if word not in what:
            continue
        path = os.path.join(out, "tree/rattle/compiler/backend/link", path)
        with open(path) as f:
            text = f.read()
        if text.count(old) != 1:
            sys.exit("check.py: %d times in %s: %s" % (text.count(old), path, old))
        try:
            with open(path, "w") as f:
                f.write(text.replace(old, new))
            result = prove(out)
        finally:
            with open(path, "w") as f:
                f.write(text)
        errors = re.findall(r"^ *(error: .*)$", result.stdout, re.M)
        accepted += not errors
        print("%s: %s" % ("refused" if errors else "ACCEPTED", what), flush=True)
        if errors:
            print("    " + errors[0][:160], flush=True)
    print("%d wrong variants accepted" % accepted)
    sys.exit(accepted > 0)


if __name__ == "__main__":
    main()
