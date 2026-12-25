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
    ('system_library.rt', 'enter'): 2,
    ('system_library.rt', 'leave'): 2,
    ('system_library.rt', 'pass_arguments'): 6,
    ('system_library.rt', 'call_at'): 2,
    ('system_library.rt', 'call_slot'): 3,
    ('system_library.rt', 'take_error'): 8,
    ('macos/library.rt', 'call'): 9,
    ('macos/pages.rt', 'wish_for_segment'): 5,
    ('macos/pages.rt', 'call_mmap_at'): 13,
    ('macos/pages.rt', 'call_mmap'): 14,
    ('macos/pages.rt', 'round_up_to_pages'): 3,
    ('macos/threads.rt', 'load_attributes'): 2,
    ('macos/threads.rt', 'jump_if_error'): 3,
    ('macos/threads.rt', 'prepare'): 29,
    ('macos/threads.rt', 'protect_first_page'): 15,
    ('macos/threads.rt', 'leave_record'): 24,
    ('macos/threads.rt', 'save_c'): 12,
    ('macos/threads.rt', 'restore_c'): 13,
    ('macos/threads.rt', 'run_child'): 80,
    ('macos/start.rt', 'enter_region'): 81,
    ('macos/start.rt', 'copy_strings'): 48,
    ('macos/start.rt', 'ignore_broken_pipes'): 12,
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
    ('inputs.rt', 'pass_list'): 13,
    ('inputs.rt', 'record_bounds'): 7,
    ('fills.rt', 'start'): 3,
    ('fills.rt', 'fill'): 4,
}
# What else a function requires and ensures.
CONTRACTS = {
    ('macos.rt', 'object'): '''
    requires few { AreFew fills.now.ids fills.now.holes }
    requires reserve { pos 0 ≤ℤ reserve }
    ensures {
        (below : ℕ) → reserve ≡ pos below → below < 2 ^ 31 → CountsReserve defaults below
        → IsRuntimeWith fills.now.ids fills.now.holes
            (wanted_by calls.now)
            main.symbol defaults below result
    }''',
    ('macos/start.rt', 'start'): '\n    requires few { AreFew fills.now.ids fills.now.holes }\n    requires reserve { pos 0 ≤ℤ reserve }',
    ('system_library.rt', 'enter'): '\n    requires { pos 0 ≤ℤ room × room ≤ℤ pos 4096 }',
    ('system_library.rt', 'leave'): '\n    requires { pos 0 ≤ℤ room × room ≤ℤ pos 4096 }',
    ('macos/threads.rt', 'prepare'): '\n    requires { IsMade asm.old to_failed }',
    ('macos/threads.rt', 'jump_if_error'): '\n    requires { IsMade asm.old to_failed }',
    ('macos/threads.rt', 'protect_first_page'): '\n    requires { IsMade asm.old to_refused }',
    ('macos/start.rt', 'enter_region'): '\n    requires made { IsMade asm.old to_failed }\n    requires reserve { pos 0 ≤ℤ reserve }',
    ('macos/library.rt', 'names'): '''
    ensures few { length result ≡ 16 }
    ensures listed { All (λ name. is_listed name.now ≡ true) result }''',
    ('system_library.rt', 'call'): '\n    requires { slot ≤ 2 ^ 20 }',
    ('system_library.rt', 'take_error'): '\n    requires { slot ≤ 2 ^ 20 }',
    ('system_library.rt', 'call_slot'): '\n    requires { slot ≤ 2 ^ 20 }',
    ('system_library.rt', 'call_at'): '\n    requires { offset < 2 ^ 31 }',
    ('darwin.rt', 'object'): '\n    requires few { AreFew fills.now.ids fills.now.holes }',
    ('darwin.rt', 'start'): '\n    requires few { AreFew fills.now.ids fills.now.holes }',
    ('darwin.rt', 'words'): '\n    requires { length list.now ≤ 1000 }',
    ('darwin.rt', 'tables_offset'): '''
    requires { imports ≤ 2 ^ 20 }
    ensures { (n : ℕ) × (result ≡ pos n) × (n < 2 ^ 24) }''',
    ('foreign.rt', 'foreign_functions'): '\n    requires { length names.now ≤ 2 ^ 20 }',
    ('foreign.rt', 'go_on'): '\n    requires { slot ≤ 2 ^ 20 }',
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
    # At most 1,000 tables in statics, whose code has 504,000 bytes. A label is at most 2^19 bytes away.
    edit('src/fills.rt', ('(64 * length ids.now)', '(216 * length ids.now)'),
         ('(64 * length holes.now)', '(288 * length holes.now)'), ('(2 ^ 30)', '504000'))
    edit('proofs/Invariants/Fills.antt', ('(64 * hole-index)', '(288 * hole-index)'), ('(64 * id-index)', '(216 * id-index)'))
    edit('specs/Routines.antt', ('AreFew ids holes = (length ids ≤ 2 ^ 23) × (length holes ≤ 2 ^ 23)',
                                 'AreFew ids holes = (length ids ≤ 1000) × (length holes ≤ 1000)'))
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
    darwin-object, darwin-words, foreign-foreign_functions, macos-object, macos-threads-restore_c, macos-threads-save_c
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
