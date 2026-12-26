#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# uncovered.py WORK: programs that the theorem about files for macOS doesn't cover. `rattle verdict` has to refuse each with
# a message that says why and what the user can do, and to leave no file. `rattle build --unproved` has to make a program
# that runs, and to say that no theorem covers it. It must never say of such a program that its file is proved.
#
# - text: its file has the name of `getpwuid_r`.
# - foreign: it calls C. build-program.sh makes such a program, and foreign-calls.py tests that.
# - tests/programs/assembly/instructions: it has functions in machine code for x86-64. Without proofs their other bodies run.
#
# These have no program here. The generator refuses totals of lanes that are comparisons, and vectors whose type of lanes
# isn't known. std has functions for neither, and its intrinsics are private. The command line refuses each `--stack-size`
# that is larger than the theorem allows.
#
# WORK is a folder of prove.py --target aarch64-darwin --verdicts. RATTLE and ANTT are as for prove.py, LIBRARY is a folder
# with the library's files for build-target.py, by default build/stage2.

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

# prove.py leaves out programs with foreign code, so this is the verdict's step of another program with other names.
def refused_foreign():
    name, package = 'foreign', 'tests/darwin/uncovered/foreign'
    status, said = prove('--theorems', '//%s:%s' % (package, name))
    check('foreign is proved, but for its axiom', status == 0, said)
    words = [word.replace('uncovered/text/text', 'uncovered/foreign/foreign') for word in open(work + '/tests/darwin/uncovered/text/text.verdict.words').read().splitlines()]
    words[words.index('--crate-name') + 1] = name
    for options, expected in ([], 'which is foreign'), (['--axiom', 'foreign::htons'], 'calls foreign code has no verdict'):
        with tempfile.TemporaryDirectory() as folder:
            words[words.index('--output') + 1] = folder + '/made'
            status, said = run(words[:2] + options + words[2:])
            check(' '.join(['foreign has no verdict', *options]), status != 0 and expected in said and PROVED not in said and not os.listdir(folder), said)

def prove(*words):
    return run([sys.executable, 'bootstrap/darwin/prove.py', '--target', 'aarch64-darwin', '--work', work, '--threads', '2', '--cpus', '2', *words])

def refused(package, expected, status, advice=ADVICE):
    name = os.path.basename(package)
    prove('--verdicts', '//%s:%s' % (package, name))
    at = '%s/%s/%s.verdict' % (work, package, name)
    said = open(at + '.log').read() if os.path.exists(at + '.log') else 'it has no verdict step'
    check(name + ' has no verdict', expected in said and advice in said and PROVED not in said and not os.path.exists(at), said)
    with tempfile.TemporaryDirectory() as folder:
        library = ['--library', os.environ['LIBRARY']] if os.environ.get('LIBRARY') else []
        done, said = run([sys.executable, 'bootstrap/darwin/build-target.py', '--level', 'baseline', *library, '//%s:%s' % (package, name), folder + '/made'])
        found = subprocess.run([folder + '/made']).returncode if done == 0 else None
        check(name + ' built without proofs', found == status and UNPROVED in said and PROVED not in said, '%s %s' % (found, said))

refused('tests/darwin/uncovered/text', 'its file names `getpwuid_r` of libSystem', 12)
refused('tests/programs/assembly/instructions', "can't have an `asm fn`", 7, '')
refused_foreign()
print('%d are wrong' % len(wrong))
sys.exit(1 if wrong else 0)
