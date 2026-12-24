#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# random-sources.py [OPTION..] KIND [FIRST [COUNT]]: writes random programs in the Rust dialect, and compares what they
# print, on both outputs, and how they end, at a level and at the baseline.
#
#   KIND         scalars, memory, loops or vectors: a file in sources/, which says what its programs do
#   FIRST        the first seed, by default 1
#   COUNT        how many programs, by default 100
#   --level L    dev (the default) or o3
#   --reduce     for one seed that differs, drops lines while it still does, and prints the rest. That takes minutes
#   --compiler F by default build/rattle
#   --work DIR   keeps the library's files for each level, by default build/random-sources. Remove it for a new compiler
#   --jobs N     by default 8
#
# random-mir.py runs upstream's random programs, which have the interpreter's answer, but few vectors and few loops
# with many floats.

import concurrent.futures, importlib, os, re, shutil, subprocess, sys, tempfile

sys.dont_write_bytecode = True
here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..', '..'))
options, reduces, named, words = {'level': 'dev', 'compiler': 'build/rattle', 'work': 'build/random-sources', 'jobs': '8'}, False, [], sys.argv[1:]
while words:
    word = words.pop(0)
    if word == '--reduce':
        reduces = True
    elif word[:2] == '--' and word[2:] in options and words:
        options[word[2:]] = words.pop(0)
    else:
        named.append(word)
if not 1 <= len(named) <= 3 or named[0] not in ('scalars', 'memory', 'loops', 'vectors') or options['level'] not in ('dev', 'o3'):
    sys.exit('usage: random-sources.py [--reduce] [--level dev|o3] [--compiler FILE] [--work DIR] [--jobs N] scalars|memory|loops|vectors [FIRST [COUNT]]')
os.chdir(tree)
sys.path.insert(0, os.path.join(here, 'sources'))
program = importlib.import_module(named[0]).program
first, count = int((named[1:] or ['1'])[0]), int((named[2:] or ['100'])[0])
compiler, levels = os.path.realpath(options['compiler']), (options['level'], 'baseline')

LIBRARY = ['core', 'os', 'access', 'heap', 'global', 'alloc', 'std']
declined = {}

# Compiles one crate into `own`.*, over the crates `below` in the level's folder. Gives what the compiler says if it refuses.
def compile_crate(level, name, root, own, below):
    folder = os.path.join(options['work'], level)
    flags = ['--target', 'aarch64-darwin', '--library-crates', ','.join(LIBRARY), '--crate-name', name]
    uses = [word for it in below for word in ('--interface', '%s/%s.interface' % (folder, it), '--codegen-interface', '%s/%s.codegen-interface' % (folder, it))]
    steps = [['interface', *uses, root], ['codegen-interface', *uses, root]]
    if level == 'baseline':
        steps.append(['object', '--baseline', *uses, root])
    else:
        steps.append(['bodies', *uses, '--export-output', own + '.rtg', root])
        steps.append(['object', *(['-O3'] if level == 'o3' else []), '--notes', own + '.bodies',
                      *('%s/%s.%s' % (folder, it, 'bodies' if level == 'o3' else 'rtg') for it in below)])
    for kind, *more in steps:
        done = subprocess.run(['nice', '-n', '10', compiler, kind, *flags, '--output', '%s.%s' % (own, kind), *more], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if done.returncode:
            return re.sub(r'(?m)^.*no theorem covers it.*\n?', '', done.stdout)[:600]
        found = re.search(r'(\d+) of (\d+) functions are left to the baseline generator', done.stdout)
        if found:
            declined[own] = int(found[1]), int(found[2])
    return None

def build_library(level):
    folder = os.path.join(options['work'], level)
    if os.path.exists(folder + '/std.object'):
        return
    os.makedirs(folder, exist_ok=True)
    subprocess.run(['library/darwin/make-std.sh'], check=True)
    for index, crate in enumerate(LIBRARY):
        root = 'build/library/darwin/std/src/lib.rt' if crate == 'std' else 'library/%s/src/lib.rt' % crate
        refused = compile_crate(level, crate, root, '%s/%s' % (folder, crate), LIBRARY[:index])
        if refused:
            sys.exit('the library is refused: ' + refused)
        declined.clear()

# How a program ends at a level: its status and its two outputs, or a text if it isn't built or doesn't end.
def outcome(level, source, folder):
    own = os.path.join(folder, level)
    os.makedirs(own)
    root = os.path.join(folder, 'program.rt')
    with open(root, 'w') as file:
        file.write(source)
    refused = compile_crate(level, 'program', root, own + '/program', LIBRARY)
    if refused:
        return 'refused: ' + refused
    objects = ['%s/%s/%s.object' % (options['work'], level, it) for it in LIBRARY] + [own + '/program.object']
    for step in ([compiler, 'link', '--unproved', '--target', 'aarch64-darwin', '--library-crates', ','.join(LIBRARY), '--crate-name', 'program', '--output', own + '/image', *objects],
                 ['bootstrap/darwin/link-image.sh', own + '/image', own + '/program']):
        done = subprocess.run(step, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if done.returncode:
            return 'not linked: ' + done.stdout[:600]
    try:
        done = subprocess.run([own + '/program'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    except subprocess.TimeoutExpired:
        return 'no end after 60 s'
    return done.returncode, done.stdout.decode(errors='replace'), done.stderr.decode(errors='replace')

# The outcomes at both levels.
def compare(source):
    folder = tempfile.mkdtemp()
    try:
        return [outcome(level, source, folder) for level in levels]
    finally:
        shutil.rmtree(folder)

def tell(found):
    if isinstance(found, str):
        return found
    return 'status %d, %d lines, %r' % (found[0], found[1].count('\n'), found[2][:200])

def reduce(source, pool):
    def differs(lines):
        one, other = compare('\n'.join(lines))
        return one != other and not isinstance(other, str) and not (isinstance(one, str) and one.startswith('refused'))
    lines = source.split('\n')
    if not differs(lines):
        sys.exit('seed %d gives the same at both levels' % first)
    # Whole functions first, each with what `main` does with it. One that another calls is refused.
    for name in reversed(re.findall(r'^fn (f\d+)\(', source, flags=re.M)):
        start = next(at for at, line in enumerate(lines) if line.startswith('fn %s(' % name))
        end, main = lines.index('}', start), lines.index('fn main() -> u8 {')
        shorter = lines[:start - lines[start - 1].startswith('#')] + lines[end + 1:main] + [line for line in lines[main:] if '= %s(' % name not in line and '(%s(' % name not in line]
        if differs(shorter):
            lines = shorter
    print('%d lines after whole functions' % len(lines), file=sys.stderr, flush=True)
    size = 32
    while size:
        at = 0
        while at < len(lines):
            starts = range(at, len(lines), size)[:int(options['jobs'])]
            without = lambda gone: [line for index, line in enumerate(lines) if not any(start <= index < start + size for start in gone)]
            fitting = [start for start, fits in zip(starts, list(pool.map(differs, [without([start]) for start in starts]))) if fits]
            # Each can go alone, and most often all can.
            if len(fitting) > 1 and not differs(without(fitting)):
                fitting = fitting[:1]
                at = fitting[0]
            else:
                at = starts[-1] + size - size * len(fitting)
            lines = without(fitting)
        print('%d lines after steps of %d' % (len(lines), size), file=sys.stderr, flush=True)
        size //= 2
    print('\n'.join(lines))

for level in levels:
    build_library(level)
with concurrent.futures.ThreadPoolExecutor(int(options['jobs'])) as pool:
    if reduces:
        reduce(program(first), pool)
        sys.exit(1)
    failed, panics, seeds = 0, 0, range(first, first + count)
    for seed, (one, other) in zip(seeds, pool.map(lambda seed: compare(program(seed)), seeds)):
        if one == other and not isinstance(one, str):
            panics += one[0] != 0
            continue
        failed += 1
        print('seed %d: %s: %s\n  baseline: %s' % (seed, levels[0], tell(one), tell(other)))
        if not isinstance(one, str) and not isinstance(other, str):
            for pair in zip(one[1].split('\n'), other[1].split('\n')):
                if pair[0] != pair[1]:
                    print('  the first line that differs: %s, and %s' % pair)
                    break
        sys.stdout.flush()
print('%d programs, of which %d end by a panic, %d differ; %s declined %d of their %d functions'
      % (count, panics, failed, levels[0], sum(it[0] for it in declined.values()), sum(it[1] for it in declined.values())))
# A generator that declines everything would pass.
sys.exit(1 if failed or all(it[0] == it[1] for it in declined.values()) else 0)
