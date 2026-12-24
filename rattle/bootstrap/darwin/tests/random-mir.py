#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# random-mir.py [OPTION..] WAY [FIRST [COUNT]]: compiles upstream's random programs of MIR as AArch64 code, and runs them.
# Each program holds a hash of what the interpreter prints for it, and prints `y` if it computes the same. Some abort then.
#
#   WAY          baseline, or dev: mir from MIR, code from the specializer's instructions
#   FIRST        the first seed. From 1000000000 on, the programs have functions as dev likes them
#   COUNT        how many seeds, by default 100
#   --find       for one seed that fails, finds the first function that is wrong if dev compiles it
#   --program F  the program of tests/random-mir, if it is built already:
#                rebuild.py --program bootstrap/darwin/tests/random-mir:random F
#   --compiler F what builds it, by default build/rattle
#   --jobs N     by default 8
#
# Dev declines generic functions and some others, which the baseline then compiles. The last line has the counts.

import concurrent.futures, os, re, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..', '..'))
options, find, named, words = {'program': None, 'compiler': 'build/rattle', 'jobs': '8'}, False, [], sys.argv[1:]
while words:
    word = words.pop(0)
    if word == '--find':
        find = True
    elif word[:2] == '--' and word[2:] in options and words:
        options[word[2:]] = words.pop(0)
    else:
        named.append(word)
if not 1 <= len(named) <= 3 or named[0] not in ('baseline', 'mir', 'code'):
    sys.exit('usage: random-mir.py [--find] [--program FILE] [--compiler FILE] [--jobs N] baseline|mir|code [FIRST [COUNT]]')
way, first, count = named[0], int((named[1:] or ['1000000000'])[0]), int((named[2:] or ['100'])[0])
jobs = int(options['jobs'])
program = options['program'] and os.path.abspath(options['program'])
if not program:
    program = os.path.join(tree, 'build/random-mir')
    subprocess.run([os.path.join(tree, 'bootstrap/darwin/rebuild.py'), '--compiler', os.path.join(tree, options['compiler']), '--work', os.path.join(tree, 'build/rebuild-random-mir'),
                    '--program', 'bootstrap/darwin/tests/random-mir:random', program], check=True)
folder = tempfile.mkdtemp()

def write(first, count, *part):
    done = subprocess.run([program, str(first), str(count), folder, way, *part], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if done.returncode:
        return done.stdout + 'the compiler ended with %d for a seed from %d on\n' % (done.returncode, first)
    return done.stdout

# What is wrong with a program, or nothing.
def run(name):
    image = os.path.join(folder, name)
    linked = subprocess.run([os.path.join(here, '..', 'link-image.sh'), image, image + '.program'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if linked.returncode:
        return 'not linked: ' + linked.stdout
    try:
        done = subprocess.run([image + '.program'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        is_right = done.returncode in ((-4, -5) if name.endswith('-aborts') else (0,)) and done.stdout == b'y\n'
        found = None if is_right else 'status %d, output %r' % (done.returncode, done.stdout[:80])
    except subprocess.TimeoutExpired:
        found = 'no end after 60 s'
    if not find:
        os.remove(image)
        os.remove(image + '.program')
    return found

try:
    if find:
        said = write(first, 1, '0', '1000000000')
        name = os.listdir(folder)[0]
        names = dict(re.findall(r'function (\d+) is (\d+)', said))
        if run(name) is None:
            sys.exit('seed %d is right' % first)
        # Dev compiles the functions up to `high` in every trial that fails.
        low, high = 0, len(names)
        while high - low > 1:
            middle = (low + high) // 2
            write(first, 1, '0', str(middle))
            low, high = (middle, high) if run(name) is None else (low, middle)
        write(first, 1, str(high - 1), str(high))
        print('function %d of %d, whose id is %s, is wrong; alone: %s' % (high - 1, len(names), names[str(high - 1)], run(name) or 'right'))
        sys.exit(1)
    failed, tried, functions, compiled = [], 0, 0, 0
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for said in pool.map(lambda start: write(start, min(4, first + count - start)), range(first, first + count, 4)):
            asked, taken = re.search(r'(\d+) functions, of which dev compiled (\d+)', said).groups() if 'functions, of' in said else (0, 0)
            functions, compiled = functions + int(asked), compiled + int(taken)
            more = [line for line in said.splitlines() if 'functions, of' not in line]
            if more:
                print('\n'.join(more[:20]))
            failed += [line for line in more if 'the compiler ended' in line or 'not specialized' not in line and re.match(r'\d+: ', line)]
        names = sorted(os.listdir(folder))
        for name, wrong in zip(names, pool.map(run, names)):
            tried += 1
            if wrong:
                failed.append('seed %s: %s' % (name, wrong))
                print(failed[-1], flush=True)
    print('%d programs, of which %d abort, %d failed; dev was asked for %d functions and compiled %d' % (tried, sum(it.endswith('-aborts') for it in names), len(failed), functions, compiled))
    # A generator that declines everything would pass.
    sys.exit(1 if failed or not tried or way != 'baseline' and not compiled else 0)
finally:
    shutil.rmtree(folder)
