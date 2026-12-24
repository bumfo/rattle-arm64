#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# random-programs.py [OPTION..] KIND FROM TO: makes a random program for each seed from FROM to TO, builds it at the baseline and
# at another level, runs both, and compares what they print, with the panics, and how they end. KIND is one that random/values.py
# lists, or one of the other scripts in random/: pointers, loops, generic, tails, structs, choices.
#
#   --level LEVEL   o3 (the default) or dev
#   --library DIR   the library's files, by default build/stage2
#   --jobs N        how many programs at a time, by default 4. Each needs about two processors
#   --keep DIR      where to put the programs that differ, by default a new folder
#
# It takes RATTLE, the compiler (build/rattle by default), from the environment, and needs bash 4 for link-image.sh. A compiler
# that O3 compiled is several times faster here. The last lines have the numbers of programs, and of functions that the level's
# generator compiled and declined. A few programs don't compile at either level, since the scripts don't follow all rules of
# the language. This finds differences between the two levels only, so it says nothing about a mistake that both make, and it
# proves nothing.

import collections, os, shutil, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
import counts

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..', '..'))
rattle = os.path.realpath(os.environ.get('RATTLE') or os.path.join(tree, 'build/rattle'))
options, words = {'level': 'o3', 'library': os.path.join(tree, 'build/stage2'), 'jobs': '4', 'keep': None}, sys.argv[1:]
while len(words) > 1 and words[0].startswith('--') and words[0][2:] in options:
    options[words[0][2:]] = words[1]
    words = words[2:]
if len(words) != 3 or options['level'] not in ('dev', 'o3'):
    sys.exit('usage: random-programs.py [--level dev|o3] [--library DIR] [--jobs N] [--keep DIR] KIND FROM TO')
kind, first, last = words[0], int(words[1]), int(words[2])
library, keep = os.path.realpath(options['library']), os.path.realpath(options['keep'] or tempfile.mkdtemp())
os.makedirs(keep, exist_ok=True)

SCRIPTS = ('pointers', 'loops', 'generic', 'tails', 'structs', 'choices')
CRATES = {
    'core': '', 'os': 'core', 'access': 'core,os', 'heap': 'core,os,access', 'global': 'core', 'alloc': 'core,global',
    'std': 'core,os,access,heap,global,alloc',
}
SUFFIXES = {
    'rti': 'interface', 'rtc': 'codegen-interface', 'rto': 'object', 'rtg': 'export', 'rts': 'specialized', 'rtb': 'bodies',
}
LEVELS = {'baseline': ['--baseline'], 'dev': ['--notes'], 'o3': ['-O3', '--notes']}
functions, lock = collections.Counter(), threading.Lock()

# Builds program.rt in a folder. The result is why there is no program, or nothing: whether the compiler refused it.
def build(folder, level):
    links = os.path.join(folder, 'library-' + level)
    os.mkdir(links)
    for crate in CRATES:
        for short, long in SUFFIXES.items():
            os.symlink(os.path.join(library, crate + '.' + long), os.path.join(links, crate + '.' + short))
    image, names = os.path.join(folder, level + '.image'), ','.join(CRATES)
    crates = [','.join(filter(None, [f'{it}={links}/{it}.rti', below])) for it, below in CRATES.items()]
    done = subprocess.run(
        [rattle, 'build', '--unproved', '--target', 'aarch64-darwin', '--library-crates', names, '--crate-name', 'program',
         '--output', image, *LEVELS[level], *crates, f'program={folder}/program.rt,{names}'],
        capture_output=True, text=True, errors='replace', env=counts.environment())
    shutil.rmtree(links)
    if done.returncode:
        with open(os.path.join(folder, level + '.said'), 'w') as file:
            file.write(done.stdout + done.stderr)
        return 'refused' if done.returncode == 1 and 'error: ' in done.stderr else 'the compiler ends with %d' % done.returncode
    if level != 'baseline':
        with lock:
            functions.update(counts.of(done.stdout + done.stderr))
    done = subprocess.run([os.path.join(here, '..', 'link-image.sh'), image, os.path.join(folder, level)],
                          capture_output=True, text=True, errors='replace')
    return 'not linked: ' + (done.stdout + done.stderr)[-300:] if done.returncode else None

def run(folder, level):
    try:
        done = subprocess.run([os.path.join(folder, level)], cwd=folder, capture_output=True, timeout=120)
        return done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired:
        return b'', b'', 'too slow'

def check(seed):
    folder = tempfile.mkdtemp()
    script = [kind + '.py', str(seed)] if kind in SCRIPTS else ['values.py', str(seed), kind]
    with open(os.path.join(folder, 'program.rt'), 'w') as file:
        subprocess.run([sys.executable, os.path.join(here, 'random', script[0]), *script[1:]], stdout=file, check=True)
    problems = {level: build(folder, level) for level in ('baseline', options['level'])}
    if set(problems.values()) == {'refused'}:
        found = 'not a program'
    elif any(problems.values()):
        found = 'not built: ' + ', '.join('%s: %s' % it for it in problems.items() if it[1])
    else:
        ends = [run(folder, level) for level in problems]
        found = 'the same, with status %s' % ends[0][2] if ends[0] == ends[1] else 'DIFFERENT'
        if (b'', b'', 'too slow') in ends:
            found = 'too slow'
    if found.startswith(('the same', 'not a program')):
        shutil.rmtree(folder)
    else:
        place = os.path.join(keep, f'{kind}-{seed}')
        shutil.rmtree(place, ignore_errors=True)
        shutil.move(folder, place)
        print(f'!! {kind} {seed}: {found}, see {place}', flush=True)
    return found

with ThreadPoolExecutor(int(options['jobs'])) as pool:
    outcomes = collections.Counter(pool.map(check, range(first, last + 1)))
for found, count in outcomes.most_common():
    print(f'{kind}: {count} {found}')
compiles = counts.tell(options['level'], functions)
sys.exit(not compiles or any(not found.startswith(('the same', 'not a program')) for found in outcomes))
