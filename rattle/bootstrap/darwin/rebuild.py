#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# rebuild.py [OPTION..] OUTPUT: builds the macOS compiler, or another program of this repository's compiler, again
# after a change, and compiles only the crates that the change reaches: all of them the first time. It is for work on the
# compiler: only bootstrap-darwin.sh shows that a compiler builds itself.
#
#   --compiler FILE  what compiles the crates, by default build/rattle
#   --level LEVEL    baseline (the default), dev or o3
#   --profile FILE   guides O3, as compiler/cli/rattle/profile.txt does in bootstrap-darwin.sh. By default there is none
#   --work DIR       keeps the files of each crate, by default build/rebuild-LEVEL
#   --overlay DIR    lays this folder over the sources after overlay/, for a change that stays out of the tree
#   --jobs N         how many steps run at the same time, by default 8
#   --program CRATE  by default compiler/cli/rattle
#   --image FILE     the Rust part, by default what bootstrap-darwin.sh built. It fits as long as the crate
#                    compiler/antt and antt itself stay the same
#   --sources        writes the generated crates again first. It is needed the first time, and when std or
#                    antt's listings change
#   --notes          prints each function that the level's generator leaves to the baseline
#
# A crate is compiled again if its own files changed, or an interface that it reads, or at dev and O3 the bodies of a crate
# below it. Without --sources the compiler keeps the old hash of its sources, so it takes the library's files that the old one
# wrote. Build them again to test a change of a generator, as tests/programs.py does. Put the GNU tools first on PATH.

import filecmp, hashlib, os, re, shutil, subprocess, sys, tempfile, threading, time

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..'))
given = os.getcwd()
options = {'compiler': None, 'level': 'baseline', 'profile': None, 'work': None, 'overlay': None, 'jobs': '8', 'program': 'compiler/cli/rattle',
           'image': 'build/cargo/aarch64-apple-darwin/release/examples/libimage.a'}
flags, words, named = {'sources': False, 'notes': False}, sys.argv[1:], []
while words:
    word = words.pop(0)
    if word[:2] == '--' and word[2:] in flags:
        flags[word[2:]] = True
    elif word[:2] == '--' and word[2:] in options and words:
        options[word[2:]] = words.pop(0)
    else:
        named.append(word)
if len(named) != 1 or named[0].startswith('-') or options['level'] not in ('baseline', 'dev', 'o3'):
    sys.exit('usage: rebuild.py [--compiler FILE] [--level baseline|dev|o3] [--profile FILE] [--work DIR] [--overlay DIR] [--jobs N] [--program CRATE] [--image FILE] [--sources] [--notes] OUTPUT')
output = os.path.join(given, named[0])
if options['compiler']:
    options['compiler'] = os.path.join(given, options['compiler'])
for option in ('work', 'overlay', 'profile'):
    if options[option]:
        options[option] = os.path.join(given, options[option])
os.chdir(tree)
level, program = options['level'], options['program']
compiler = os.path.realpath(options['compiler'] or 'build/rattle')
work = options['work'] or 'build/rebuild-' + level
os.makedirs(work, exist_ok=True)

LIBRARY = 'core,os,access,heap,global,alloc,std'
TARGET = ['--target', 'aarch64-darwin']
if flags['sources']:
    subprocess.run(['bash', '-c', 'set -euo pipefail; source bootstrap/steps.sh; generate_sources'], check=True)

# The copies of crates that lay_overlay in host.sh makes. It makes them in another folder, and only what differs is written
# to build/, where another run of this script may be reading.
def files_in(top):
    return {os.path.relpath(os.path.join(folder, file), top) for folder, _, files in os.walk(top) for file in files}

with tempfile.TemporaryDirectory() as laid:
    subprocess.run(['bash', '-c', 'set -euo pipefail; source bootstrap/steps.sh; lay_overlay "$@"', 'rebuild.py', laid]
                   + ([options['overlay']] if options['overlay'] else []), check=True)
    overlaid = {os.path.relpath(folder, laid) for folder, folders, _ in os.walk(laid) if 'src' in folders}
    for crate in overlaid:
        new, own = '%s/%s/src' % (laid, crate), 'build/%s/src' % crate
        wanted = files_in(new)
        for file in files_in(own) - wanted:
            os.remove(os.path.join(own, file))
        for file in wanted:
            path = os.path.join(own, file)
            if not os.path.exists(path) or not filecmp.cmp(os.path.join(new, file), path, shallow=False):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                shutil.copyfile(os.path.join(new, file), path)

def name(crate):
    return re.split('[/:]', crate)[-1]

# As `root` and `dependencies` in ../steps.sh do it.
def root(crate):
    folder = crate.partition(':')[0]
    if crate == 'library/std':
        return 'build/library/darwin/std/src/lib.rt'
    if folder in overlaid:
        return 'build/%s/src/lib.rt' % folder
    return next(it for it in (folder + '/src/lib.rt', folder + '/src/main.rt', 'build/%s/src/lib.rt' % folder) if os.path.exists(it))

def dependencies(crate):
    found = [] if crate == 'library/core' else ['library/core']
    for line in open(crate.partition(':')[0] + '/BUILD.bazel'):
        match = re.match(r' *(deps = \[)?"//([^"]*)', line)
        if match and match[2] not in found:
            found.append(match[2])
    return found

below, order = {}, []
def visit(crate):
    below[crate] = dependencies(crate)
    for it in below[crate]:
        if it not in below:
            visit(it)
    order.append(crate)
sys.setrecursionlimit(10000)
visit(program)
all_below = {}
for crate in order:
    all_below[crate] = [it for it in order if it in {crate for own in below[crate] for crate in all_below[own] + [own]}]

slots, failed, spent, notes = threading.Semaphore(int(options['jobs'])), [], [], []
known = {}
def content(path):
    with open(path, 'rb') as file:
        return hashlib.sha256(file.read()).digest()

def step(crate, kind, *more):
    if failed:
        raise RuntimeError
    command = [compiler, kind, '--library-crates', LIBRARY, '--crate-name', name(crate), '--output', '%s/%s.%s' % (work, name(crate), kind), *more]
    with slots:
        begun = time.time()
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        spent.append((time.time() - begun, kind, name(crate)))
    text = b'\n'.join(line for line in done.stdout.split(b'\n') if line and b'no theorem covers it' not in line)
    if text:
        notes.append(text.decode(errors='replace'))
    if done.returncode:
        failed.append('%s of %s ended with %d\n%s' % (kind, crate, done.returncode, text.decode(errors='replace')))
        raise RuntimeError

def is_known(path, key):
    try:
        return open(path, 'rb').read() == key
    except OSError:
        return False

def keep(path, key):
    with open(path, 'wb') as file:
        file.write(key)

stamp = '%s %d %d' % (compiler, os.stat(compiler).st_size, os.stat(compiler).st_mtime_ns)
optimizing = []
if level == 'o3':
    optimizing = ['-O3'] + (['--profile', options['profile']] if options['profile'] else [])
    stamp += options['profile'] and content(options['profile']).hex() or ''
interfaces, bodies, compiled = ({crate: threading.Event() for crate in order} for _ in range(3))
rebuilt = []

def build(crate):
    try:
        own = '%s/%s' % (work, name(crate))
        for it in below[crate]:
            interfaces[it].wait()
        if failed:
            raise RuntimeError
        key = hashlib.sha256(stamp.encode())
        folder = os.path.dirname(root(crate))
        for top, folders, files in os.walk(folder, followlinks=True):
            folders.sort()
            for file in sorted(files):
                key.update(file.encode() + content(os.path.join(top, file)))
        for it in below[crate]:
            key.update(known[it])
        key = key.digest()
        options = [word for it in below[crate] for word in ('--interface', '%s/%s.interface' % (work, name(it)), '--codegen-interface', '%s/%s.codegen-interface' % (work, name(it)))]
        options += TARGET + [root(crate)]
        fresh = is_known(own + '.key', key)
        if not fresh:
            if os.path.exists(own + '.key'):
                os.remove(own + '.key')
            step(crate, 'interface', *options)
            step(crate, 'codegen-interface', *options)
        known[crate] = content(own + '.interface') + content(own + '.codegen-interface')
        interfaces[crate].set()
        if level == 'baseline':
            if not fresh:
                step(crate, 'object', '--baseline', *options)
                rebuilt.append(name(crate))
        else:
            if not fresh:
                step(crate, 'bodies', *options)
            known[crate + ' bodies'] = content(own + '.bodies')
            bodies[crate].set()
            for it in all_below[crate]:
                bodies[it].wait()
            if failed:
                raise RuntimeError
            whole = hashlib.sha256(known[crate + ' bodies'] + b''.join(known[it + ' bodies'] for it in all_below[crate])).digest()
            if not fresh or not is_known(own + '.whole', whole):
                step(crate, 'object', *optimizing, *(['--notes'] if flags['notes'] else []), own + '.bodies',
                     *('%s/%s.bodies' % (work, name(it)) for it in all_below[crate]), *TARGET)
                rebuilt.append(name(crate))
                keep(own + '.whole', whole)
        keep(own + '.key', key)
    except Exception as error:
        if not isinstance(error, RuntimeError):
            failed.append('%s: %r' % (crate, error))
    finally:
        interfaces[crate].set()
        bodies[crate].set()

begun = time.time()
threads = [threading.Thread(target=build, args=(crate,)) for crate in order]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
if notes and (flags['notes'] or failed):
    print('\n'.join(notes))
if failed:
    sys.exit('error: ' + '\n'.join(failed))
print('%d of %d crates compiled in %.1f s: %s' % (len(rebuilt), len(order), time.time() - begun, ' '.join(rebuilt[:12]) + (' ..' if len(rebuilt) > 12 else '')))
for seconds, kind, own in sorted(spent, reverse=True)[:6]:
    print('  %5.1f s %s %s' % (seconds, kind, own))

begun = time.time()
short = name(program)
objects = sorted('%s/%s.object' % (work, name(crate)) for crate in order)
step(program, 'link', '--unproved', *TARGET, *objects)
if failed:
    sys.exit('error: ' + failed[0])
image = [options['image']] if program == 'compiler/cli/rattle' else []
subprocess.run(['bootstrap/darwin/link-image.sh', '%s/%s.link' % (work, short), output, *image], check=True)
print('linked in %.1f s: %s, %d bytes' % (time.time() - begun, output, os.path.getsize(output)))
