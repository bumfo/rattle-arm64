#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# runtime.py TREE: gives the crate runtime in TREE, which tree.sh made, the contracts that it has where the code to write
# is A64's. In a compiler for x86-64 no one calls the Mac's functions, so there each has `requires { ⊥ }`.

import os, re, sys

crate = os.path.join(sys.argv[1], 'compiler/backend/runtime')

# What a function requires and ensures. Those that aren't here have nothing to say but that they end and don't panic.
CONTRACTS = {
    ('macos.rt', 'object'): '''
    requires few { AreFew fills.now.ids fills.now.holes }
    ensures {
        (below : ℕ) → reserve ≡ pos below → below < 2 ^ 31 → CountsReserve defaults below
        → IsRuntimeWith fills.now.ids fills.now.holes
            (wanted_by calls.now)
            main.symbol defaults below result
    }''',
}
GHOSTS = {
    'macos.rt': '''ghost { from Rattle.runtime.specs.Object use CountsReserve, IsRuntimeWith, wanted_by };
ghost { from Rattle.runtime.specs.Routines use AreFew };
ghost { from RattleIntegers.Integer use pos };

''',
}

found = set()
for folder, _, files in os.walk(os.path.join(crate, 'src')):
    for file in files:
        path = os.path.join(folder, file)
        name = os.path.relpath(path, os.path.join(crate, 'src'))
        text = open(path).read()
        def contract(it):
            found.add((name, it[1]))
            return it[0][:-len('\n    requires { ⊥ }')] + CONTRACTS.get((name, it[1]), '')
        text = re.sub(r'^ *(?:pub(?:\(\w+\))? )?fn (\w+)[^{;]*\n    requires \{ ⊥ \}', contract, text, flags=re.M)
        assert '{ ⊥ }' not in text, path
        if name in GHOSTS:
            at = text.index('\nuse ') + 1 if '\nuse ' in text else 0
            text = text[:at] + GHOSTS[name] + text[at:]
        open(path, 'w').write(text)
assert set(CONTRACTS) <= found, set(CONTRACTS) - found
