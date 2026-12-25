#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# answers.py: compares how each of the Mac's routines gives its function's result, in src/system_library.rt, with the kind
# of result in the table of macOS's calls, and fails if one disagrees.

import os, re, sys

rattle = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../../..'))

def text(path):
    with open(os.path.join(rattle, path)) as f:
        return f.read()

table, library = '../a64-model/macos/table/src/', text('compiler/backend/runtime/src/system_library.rt')
kinds = dict(re.findall(r'^row_of (\w+) =\s+row (?:Result\.)?(\w+|\(\w+ \d\))', text(table + 'Contracts/Table.antt'), re.M))
symbols = {name: it[1:] for name, it in re.findall(r'^symbol (\w+) = "(\w+)"', text(table + 'Function.antt'), re.M)}
answers = dict(re.findall(r'(?:of\(|name: )"(\w+)",(?: symbol: "\w+",)?(?: answer:)? Answer::(\w+)', library))
answers['fcntl'] = 'Int' if re.search(r'symbol: "fcntl", answer: Answer::Int', library) else None
right = {'zero': ['Int'], 'small': ['Int', 'Number'], 'long': ['Word'], 'used': ['Word'], 'flag': ['Number'], 'any_int': ['Number'],
         'zero_or_told': ['Told'], 'any_long': ['Plain'], 'same_as': ['Address']}
wrong = 0
for name, kind in kinds.items():
    given = answers.get(symbols.get(name))
    if given not in right.get(re.match(r'\(?(\w+)', kind)[1], []):
        wrong += 1
        print('%s: %s, but the routine is %s' % (symbols.get(name), kind, given or 'missing'))
print('%d of %d functions disagree' % (wrong, len(kinds)))
sys.exit(wrong > 0 or not kinds)
