#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# tables.py [RAW.CSV]: prints the tables of ARM64-BENCHMARKS.md for what run.py measured, from raw.csv.
#
# Each version has one row of times and one of times over LLVM's. LLVM was timed with every version, in turns with it, so
# a ratio takes the LLVM row that comes last before the version's own. The rows for LLVM are those of the last date. A version
# whose name ends with `again` was only measured to see whether the machine had changed, and has no row.

import csv, os, sys

path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.realpath(__file__)), 'raw.csv')
with open(path, newline='') as file:
    rows = [it for it in csv.DictReader(line for line in file if not line.startswith('#')) if it['note'].startswith('run.py') and it['input'].endswith('full')
            and not it['version'].endswith(' again')]

TABLES = [
    ('zlib', [('zlib-%s' % variant, '%s full' % row, '`%s`, %s' % (variant, short)) for variant in ('faster', 'lean-zip')
              for row, short in (('compress, level 1', 'level 1'), ('compress, level 6', 'level 6'), ('compress, level 9', 'level 9'), ('decompress', 'decompress'))]),
    ('The ray tracer and `exprc`', [('tracer-fast', it + ' full', '`fast`, %s' % it) for it in ('small stairs', 'small town', 'stairs', 'town', 'desk')]
     + [('tracer-plain', 'stairs full', '`plain`, stairs'), ('exprc', 'full', '`exprc`')]),
    ('Other programs', [(it, 'full', '`%s`' % it) for it in ('format', 'constants', 'tree', 'matrix', 'life', 'primes', 'shapes', 'sorts', 'words')]),
    ('Held-out programs', [('kernel', 'medium full', '`bench_kernel`, medium'), ('kernel', 'large full', 'large'), ('gate', 'full', 'Policy gate')]),
]

def number(text):
    value = float(text)
    return '%.0f' % value if value >= 1000 else '%.1f' % value

times, ratios, versions, llvm = {}, {}, [], {}
for it in rows:
    test, version = (it['program'], it['input']), it['version']
    times[version, test] = it['median']
    if version == 'LLVM':
        llvm[test] = float(it['median'])
    else:
        ratios[version, test] = float(it['median']) / llvm[test]
    if version not in versions:
        versions.append(version)

for title, columns in TABLES:
    print('### %s\n' % title)
    print('| Version | ' + ' | '.join(name for _, _, name in columns) + ' |')
    print('|---' * (len(columns) + 1) + '|')
    for version in sorted(versions, key=lambda it: not it.startswith('LLVM')):
        cells = [times.get((version, column[:2])) for column in columns]
        if not any(cells):
            continue
        print('| %s | ' % version + ' | '.join(number(it) if it else '–' for it in cells) + ' |')
        if version != 'LLVM':
            cells = [ratios.get((version, column[:2])) for column in columns]
            print('| *over LLVM* | ' + ' | '.join('*%s*' % ('%.2f' % it if it < 10 else '%.0f' % it) if it else '–' for it in cells) + ' |')
    print()
