#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# platforms.py WORK LINUX: checks what the verdict step refuses for aarch64-darwin, and that no verdict takes a call that
# its platform doesn't have.
#
# WORK is prove.py's work folder, in which it has passed with `--target aarch64-darwin --verdicts` for the two programs
# below. LINUX is one in which it has passed with `--verdicts`, for x86-64. Each case runs the verdict's command again
# with a change, and has to fail with the words that it names. It takes some seconds.

import os, re, subprocess, sys, tempfile

tree = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))

# The first calls `write` alone, which means the same on both. The second syncs a file, which differs.
WRITES, SYNCS = 'tests/darwin/writes/writes', 'tests/programs/replace/durable/durable'

def words_of(folder, program):
    with open(os.path.join(folder, program + '.verdict.words')) as f:
        return f.read().splitlines()

if len(sys.argv) != 3:
    sys.exit('usage: platforms.py WORK LINUX')
writes, syncs = (words_of(sys.argv[1], it) for it in (WRITES, SYNCS))
linux_writes, linux_syncs = (words_of(sys.argv[2], it) for it in (WRITES, SYNCS))
scratch = tempfile.TemporaryDirectory()

def without(words, option):
    return [it for it in words if it != option]

def changed(words, option, value):
    at = words.index(option)
    return words[:at + 1] + [value] + words[at + 2:]

# The last word is the program's own theorem.
def with_own(words, other):
    return words[:-1] + other[-1:]

# What is tried, the command, and what the error has to say, or None if it has to pass.
TO_THE_MAC = ['--target', 'aarch64-darwin']
cases = [
    ('a write, on macOS', writes, None),
    ('a sync, on macOS', syncs, None),
    ('a write, on Linux', linux_writes, None),
    ('a sync, on Linux', linux_syncs, None),
    ("macOS's theorems of a write, on Linux, where it means the same", changed(writes, '--target', 'x86_64-linux'), None),
    ("macOS's theorems of a sync, on Linux", changed(syncs, '--target', 'x86_64-linux'), r'.'),
    ("Linux's theorems of a sync, on macOS", linux_syncs + TO_THE_MAC, r'.'),
    ("a sync's own theorem from Linux, and macOS's library", with_own(syncs, linux_syncs), r'.'),
    ('a dev build', without(writes, '--baseline'), r'takes only `--baseline`'),
    ('an O3 build', without(writes, '--baseline') + ['-O3'], r'takes only `--baseline`'),
    ('an image for a program with foreign code', writes + ['--image', os.devnull], r'takes only the target x86_64-linux'),
]

wrong = 0
for what, words, error in cases:
    done = subprocess.run(changed(words, '--output', scratch.name + '/program'), cwd=tree, capture_output=True, text=True)
    said = done.stdout + done.stderr
    is_right = done.returncode == 0 if error is None else done.returncode == 1 and re.search(error, said) is not None
    wrong += not is_right
    print('%-6s %s: %s' % ('ok' if is_right else 'WRONG', what, 'passed' if done.returncode == 0 else 'refused, ' + ' '.join(said.split())[:300]))
print('%d of %d cases are wrong' % (wrong, len(cases)))
sys.exit(bool(wrong))
