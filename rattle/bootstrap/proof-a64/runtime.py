#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""runtime.py TREE: gives the crate runtime in TREE, which tree.sh made, the contracts that it has where the code to write
is A64's. In a compiler for x86-64 no one calls the Mac's functions, so there each has `requires { ⊥ }`. Here no one
calls those of NOT_FOR_MAC. These contracts say that the functions don't panic, how long the code is, and that it binds
its labels. They don't say what the code does."""

import os
import re
import sys

CRATE = os.path.join(sys.argv[1], 'compiler/backend/runtime')
BOTTOM = '\n    requires { ⊥ }'

# How many instructions each function adds, counting each as `most_bytes`, 72. Those that call others count theirs too.
INSTRUCTIONS = {
    ('darwin.rt', 'call_host'): 3,
}
# The same for functions that x86-64's runtime shares, in the place of the count of x86-64's bytes.
SHARED = {
    ('thread.rt', 'load_settings'): 1,
    ('thread.rt', 'load_marker'): 1,
    ('thread.rt', 'load_stack_size'): 2,
    ('thread.rt', 'load_locals_size'): 3,
    ('thread.rt', 'find_stack_end'): 5,
    ('thread.rt', 'find_region_size'): 14,
    ('thread.rt', 'enter_stack'): 3,
    ('thread.rt', 'find_thread_pointer'): 11,
    ('thread.rt', 'enter_region'): 14,
    ('thread.rt', 'fill_in_pointer'): 5,
    ('thread.rt', 'fill_in_pointers'): 12,
    ('thread.rt', 'record_settings'): 6,
    ('inputs.rt', 'record_bounds'): 7,
    ('fills.rt', 'start'): 3,
    ('fills.rt', 'fill'): 4,
}
# What else a function requires and ensures.
CONTRACTS = {
    ('darwin.rt', 'object'): '\n    requires few { AreFew fills.now.ids fills.now.holes }',
    ('darwin.rt', 'start'): '\n    requires few { AreFew fills.now.ids fills.now.holes }',
    ('darwin.rt', 'tables_offset'): '''
    requires { imports ≤ 2 ^ 20 }
    ensures { (n : ℕ) × (result ≡ pos n) × (n < 2 ^ 24) }''',
    ('foreign.rt', 'foreign_functions'): '\n    requires { length names.now ≤ 2 ^ 20 }',
    ('foreign.rt', 'go_on'): '\n    requires { slot ≤ 2 ^ 20 }',
}
# What a function ensures here besides, before the clause that starts like this.
MORE = {
    ('macos.rt', 'object'): ('    ensures routines {', '''    ensures {
        (below : ℕ) → reserve ≡ pos below → below < 2 ^ 31 → CountsReserve defaults below
        → IsRuntimeWith fills.now.ids fills.now.holes
            (wanted_by calls.now)
            main.symbol defaults below result
    }
'''),
}
NOT_FOR_MAC = {('thread.rt', 'start'), ('thread.rt', 'start_hosted'), ('thread.rt', 'run_program'),
               ('thread.rt', 'run_main'), ('lib.rt', 'with_start')}
IMPORTS = {
    'Rattle.assembler.specs.Labels': ('IsMade', 'SettlesWithin'),
    'Rattle.runtime.specs.Library': ('is_listed',),
    'Rattle.runtime.specs.Object': ('CountsReserve', 'IsRuntimeWith', 'wanted_by'),
    'Rattle.runtime.specs.Routines': ('AreFew',),
    'RattleIntegers.Integer': ('pos', '◌≤ℤ◌'),
    'RattleLemmas.Quantifiers': ('All',),
    'native.List': ('length',),
    'std.Bool': ('true',),
}


def edit(path, *pairs):
    text = open(os.path.join(CRATE, path)).read()
    for old, new in pairs:
        assert old in text, (path, old)
        text = text.replace(old, new)
    open(os.path.join(CRATE, path), 'w').write(text)


def settles(count):
    return '\n    ensures settles { SettlesWithin asm.old asm.new =%d }' % (72 * count)


def main():
    # The assembler's functions end for A64 code too, but nothing says so. The tables' crate has the same two lines.
    edit('src/lib.rt', ('#![total]\n', '#![total(derives)]\n#![never_panics]\n'))
    # At most 2^22 tables in statics, whose code has at most this many bytes, less than 2^31.
    edit('src/fills.rt', ('(64 * length ids.now)', '(216 * length ids.now)'),
         ('(64 * length holes.now)', '(288 * length holes.now)'), ('(2 ^ 30)', '%d' % (504 << 22)))
    edit('proofs/Invariants/Fills.antt', ('(64 * hole-index)', '(288 * hole-index)'), ('(64 * id-index)', '(216 * id-index)'))
    edit('specs/Routines.antt', ('AreFew ids holes = (length ids ≤ 2 ^ 23) × (length holes ≤ 2 ^ 23)',
                                 'AreFew ids holes = (length ids ≤ 2 ^ 22) × (length holes ≤ 2 ^ 22)'))
    # `object` calls the Mac's function alone, whose goal Mac.antt answers.
    os.remove(CRATE + '/proofs/Answers/Root/WithStart.antt')
    path = CRATE + '/proofs/Answers/Root.antt'
    text = open(path).read()
    start, end = text.index('pub object-returns :'), text.index('pub routine-returns :')
    text = text[:start] + text[end:]
    open(path, 'w').write(text)
    edit('proofs/Answers/Root.antt', ('pub mod WithStart\n', ''), ('from RattleIntegers.Integer use pos\n', ''),
         ('use bounds as rules, elements', 'use elements'), ('from RattleLemmas.Widths use to_ℤ, w32\n', ''))
    edit('specs/Lib.antt', ('pub mod Launch\n', 'pub mod Launch\npub mod Library\n'))
    edit('proofs/Answers.antt', ('pub mod Launch\n', 'pub mod Launch\npub mod Mac\n'))
    edit('proofs/Invariants.antt', ('pub mod Fills\n', 'pub mod Fills\npub mod Mac\n'),
         ('pub from Rattle.runtime.crate.invariants.Root', """pub from Rattle.runtime.crate.invariants.Mac {𝓁} use
    darwin-object, foreign-foreign_functions
pub from Rattle.runtime.crate.invariants.Root"""))
    found = set()
    for folder, _, files in os.walk(CRATE + '/src'):
        for file in files:
            path = os.path.join(folder, file)
            name = os.path.relpath(path, CRATE + '/src')
            text = right = open(path).read()

            def for_mac(it):
                key = (name, it[1])
                found.add(key)
                return it[0][:-len(BOTTOM)] + CONTRACTS.get(key, '') + (settles(INSTRUCTIONS[key]) if key in INSTRUCTIONS else '')

            text = re.sub(r'^ *(?:pub(?:\(\w+\))? )?fn (\w+)[^{;]*' + re.escape(BOTTOM), for_mac, text, flags=re.M)
            assert '{ ⊥ }' not in text, path
            # x86-64's functions that are left have 15 bytes for an instruction, and here it is 72.
            for (where, function), count in SHARED.items():
                if where == name:
                    found.add((where, function))
                    text, n = re.subn(r'(fn %s\([^;]*?SettlesWithin asm\.old asm\.new )[^{}]*? \}' % function,
                                      lambda it: '%s=%d }' % (it[1], 72 * count), text, count=1, flags=re.S)
                    assert n == 1, (where, function)
            text = re.sub(r'(SettlesWithin asm\.old asm\.new )(\d+) \}', lambda it: '%s%d }' % (it[1], int(it[2]) if name == 'fills.rt' else 5 * int(it[2])), text)
            text = text.replace('SettlesWithin asm.old asm.new =', 'SettlesWithin asm.old asm.new ')
            for (where, function), (clause, more) in MORE.items():
                if where == name:
                    assert text.count(clause) == 1, (where, function)
                    text = text.replace(clause, more + clause)
            for where, function in NOT_FOR_MAC:
                if where == name:
                    found.add((where, function))
                    text, n = re.subn(r'(\nfn %s|\npub fn %s)(\([^;]*?\)(?: -> \w+)?)\n' % (function, function),
                                      lambda it: it[1] + it[2] + BOTTOM + '\n', text, count=1, flags=re.S)
                    assert n == 1, (where, function)
            if text != right:
                ghosts = ''
                for module, names in IMPORTS.items():
                    has = re.search(r'from %s use ([^}]*)' % re.escape(module), right)
                    has = has[1] if has else ''
                    new = [it for it in names if it not in has and re.search(r'\b%s\b' % it if it.isidentifier() else it.strip('◌'), text)]
                    if new:
                        ghosts += 'ghost { from %s use %s };\n' % (module, ', '.join(new))
                at = min(text.index(it) for it in ('\nuse ', '\nghost ') if it in text) + 1
                text = text[:at] + ghosts + ('\n' if ghosts and not text[at:].startswith('ghost') else '') + text[at:]
                open(path, 'w').write(text)
    wanted = set(CONTRACTS) | set(INSTRUCTIONS) | set(SHARED) | NOT_FOR_MAC
    assert wanted <= found, wanted - found


main()
