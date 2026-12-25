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

# The first makes only the call `write`, whose row is alike in both tables. A verdict for the other platform is true of it.
# The second reads a file by its path, for which std makes calls of other names on each.
WRITES, OPENS = 'tests/programs/hello/hello', 'tests/programs/allowing/library/library'

def words_of(folder, program):
    with open(os.path.join(folder, program + '.verdict.words')) as f:
        return f.read().splitlines()

if len(sys.argv) != 3:
    sys.exit('usage: platforms.py WORK LINUX')
writes, opens = (words_of(sys.argv[1], it) for it in (WRITES, OPENS))
linux_writes, linux_opens = (words_of(sys.argv[2], it) for it in (WRITES, OPENS))
scratch = tempfile.TemporaryDirectory()

def without(words, option):
    return [it for it in words if it != option]

def changed(words, option, value):
    at = words.index(option)
    return words[:at + 1] + [value] + words[at + 2:]

def is_theorem(word):
    return word.endswith('.theorem')

# The theorems of `other`, with everything else as `words` have it.
def with_theorems(words, other):
    return [it for it in words if not is_theorem(it)] + [it for it in other if is_theorem(it)]

# The verdict's proof that the platform meets what std asks of it.
def asks(host):
    return r'AreExportedBy \(%s\.Host\..*std-crate\.imports' % host

# What is tried, the command, and what the error has to say, or None if it has to pass.
cases = [
    ('hello, on macOS', writes, None),
    ("the library's test, on macOS", opens, None),
    ('hello, on Linux', linux_writes, None),
    ("the library's test, on Linux", linux_opens, None),
    ("macOS's theorems of hello, on Linux", changed(writes, '--target', 'x86_64-linux'), None),
    ("macOS's theorems of the library's test, on Linux", changed(opens, '--target', 'x86_64-linux'), asks('RattleLinuxHost')),
    ("Linux's theorems of the library's test, on macOS", with_theorems(opens, linux_opens), asks('RattleDarwinHost')),
    ("its own theorem from Linux, and macOS's library", opens[:-1] + linux_opens[-1:], r'do not show one build'),
    ('a dev build', without(writes, '--baseline'), r'takes only `--baseline`'),
    ('an O3 build', without(writes, '--baseline') + ['-O3'], r'takes only `--baseline`'),
    ('an image for a program with foreign code', writes + ['--image', os.devnull], r'takes only the target x86_64-linux'),
]

wrong = 0
for what, words, error in cases:
    done = subprocess.run(changed(words, '--output', scratch.name + '/program'), cwd=tree, capture_output=True, text=True)
    said = done.stdout + done.stderr
    is_right = done.returncode == 0 if error is None else done.returncode == 1 and re.search(error, said, re.S) is not None
    wrong += not is_right
    print('%-6s %s: %s' % ('ok' if is_right else 'WRONG', what, 'passed' if done.returncode == 0 else 'refused, ' + ' '.join(said.split())[:300]))
print('%d of %d cases are wrong' % (wrong, len(cases)))
sys.exit(bool(wrong))
