#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# uncovered.py WORK: programs that the theorem about files for macOS doesn't cover. `rattle verdict` has to refuse each with
# a message that says why and what the user can do, and to leave no file. `rattle build --unproved` has to make a program
# that runs, and to say that no theorem covers it. It also checks that other builds never say that something is proved.
#
# WORK is a folder of prove.py --target aarch64-darwin --verdicts in which //tests/darwin/exits has its verdict. RATTLE and
# ANTT are as for prove.py, LIBRARY is a folder with the library's files for build-target.py, by default build/stage2.

import os, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
rattle = os.path.realpath(os.path.join(here, '..', '..', '..'))
if len(sys.argv) != 2: sys.exit('usage: uncovered.py WORK')
work = os.path.abspath(sys.argv[1])
os.chdir(rattle)

PROVED, UNPROVED = 'this verdict proves the contract', 'this build checks no proof, so no theorem covers it'
ADVICE = 'rattle build --unproved'
wrong = []

def run(words):
    done = subprocess.run(words, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return done.returncode, done.stdout.decode(errors='replace')

def check(name, holds, said=''):
    print('%s: %s' % (name, 'right' if holds else 'WRONG'))
    if not holds:
        wrong.append(name)
        print(said[-1500:])

def verdict_words(package, name):
    return open('%s/%s/%s.verdict.words' % (work, package, name)).read().splitlines()

# Runs a verdict's step again with other options, and with its file elsewhere.
def with_options(package, name, options, expected):
    with tempfile.TemporaryDirectory() as folder:
        words = verdict_words(package, name)
        words[0] = os.path.realpath(os.environ.get('RATTLE') or words[0])
        words[words.index('--output') + 1] = folder + '/made'
        status, said = run(words[:2] + options + words[2:])
        left = os.listdir(folder)
        check('%s %s' % (name, ' '.join(options)), status != 0 and expected in said and ADVICE in said and PROVED not in said and not left, said + str(left))

def refused(name, expected, status, builds=True):
    package = 'tests/darwin/uncovered/' + name
    run([sys.executable, 'bootstrap/darwin/prove.py', '--target', 'aarch64-darwin', '--work', work, '--threads', '2', '--cpus', '2', '--verdicts', '//%s:%s' % (package, name)])
    at = '%s/%s/%s.verdict' % (work, package, name)
    said = open(at + '.log').read() if os.path.exists(at + '.log') else 'it has no verdict step'
    check(name + ' has no verdict', expected in said and ADVICE in said and PROVED not in said and not os.path.exists(at), said)
    if not builds: return
    with tempfile.TemporaryDirectory() as folder:
        library = ['--library', os.environ['LIBRARY']] if os.environ.get('LIBRARY') else []
        done, said = run([sys.executable, 'bootstrap/darwin/build-target.py', '--level', 'baseline', *library, '//%s:%s' % (package, name), folder + '/made'])
        found = subprocess.run([folder + '/made']).returncode if done == 0 else None
        check(name + ' built without proofs', found == status and UNPROVED in said and PROVED not in said, '%s %s' % (found, said))

refused('text', 'its file names `getpwuid_r` of libSystem', 12)
refused('foreign', 'foreign code', 65, builds=False)
with_options('tests/darwin/exits', 'exits', ['--stack-size', str(1 << 47)], '`--stack-size` is more than 2^46')
print('%d are wrong' % len(wrong))
sys.exit(1 if wrong else 0)
