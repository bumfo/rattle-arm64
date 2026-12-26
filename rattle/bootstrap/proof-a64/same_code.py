#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# same_code.py [OPTION..] TREE: compares the code that `rattle verdict` runs on a Mac to write a program's file with the code
# that is proved, in the TREE that tree.sh made (its folder `rattle`).
#
# The compiler on a Mac is built of this tree with darwin/overlay over it, and the proofs are about TREE, which has other
# contracts. So this compiles each crate below compiler/cli/mac in both to MIR, with the libraries. Contracts and proofs
# leave nothing there. same_code/src/main.rt compares each item that `mac_file::write` reaches. The items that may differ
# are in same_code.txt, each with the sums of the two versions that somebody has read and the reason why the difference is
# right. It fails if any other item differs, if one of these has changed, or if one no longer differs.
#
# What only the compiler on a Mac reaches needs no line there, unless one of the reasons rests on it: an item that is the
# same in both names the same others, so the way to it goes through an item that differs.
#
# - The checked modules of darwin/host.sh get the line `#![dialect(Rust)]` in TREE's copies too. It only adds panics,
#   and the proofs say that the code without them never gets there.
# - Each is compiled as it is used: this tree for macOS with macOS's std, and TREE for x86-64 Linux with Linux's, which its
#   proofs are about. So the items of the libraries are compared too.
#
# What it doesn't compare:
#
# - The rest of `rattle`: the prover, the command line, and what finds, checks and names files (compiler/cli/rattle).
# - The runtime, which isn't in MIR. Where MIR says `spawn`, or asks for memory, the compiler on a Mac calls macOS's functions.
# - Whether the MIR is right. The compiler of --compiler makes it for both sides, so an error of its front end is in both.
#   Nor does this check that it is the MIR that the step `theorem` proved. recheck.sh does that, with a front end that AnTT
#   built, for TREE.
# - The machine code that is made of the MIR.
#
#   --compiler FILE  by default build/rattle
#   --work DIR       by default build/same-code
#   --image FILE     the Rust part, as rebuild.py takes it, to build same_code/src/main.rt
#   --tool FILE      that program, if it is built already
#   --changed        tests this script: it changes seven lines in copies of this tree's crates, and each has to be found
#   --show           prints the lines for same_code.txt of all that differs, without a reason

import collections, os, re, shutil, subprocess, sys, tempfile, threading

here = os.path.dirname(os.path.realpath(__file__))
own = os.path.realpath(os.path.join(here, '..', '..'))
options, named, show = {'compiler': 'build/rattle', 'work': 'build/same-code', 'jobs': '8', 'image': None, 'tool': None}, [], False
CHANGES = [
    ('compiler/cli/mac', 'lib.rt', '!verdict.assembly().is_empty()', 'false', 'mac_file::write'),
    ('compiler/cli/mac/whole', 'text.rt', 'return false;', 'return start > 0;', 'mac_program::text::lacks'),
    ('compiler/backend/link', 'section.rt', '9 * aarch64::PAGE_BYTES', '8 * aarch64::PAGE_BYTES', 'link::section::overhead'),
    ('compiler/backend/codegen/baseline', 'generic.rt', 'asm.emit_ordered(Mov(Rsi, Mem(ready)));', 'asm.emit(Mov(Rsi, Mem(ready)));', 'x64_backend::generic::'),
    ('compiler/backend/link', 'image.rt', '0x3436_414C_5454_4152', '0x0100_000C_FEED_FACF', 'link::image::write'),
    ('library/heap', 'size.rt', 'const FIRST_SPACED: usize = 65;', 'const FIRST_SPACED: usize = 66;', 'heap::size::spaced_bin_of'),
    ('compiler/backend/runtime', 'system_library.rt', 'of("fsync", Answer::Int)', 'of("fork", Answer::Int)', 'runtime::system_library::'),
]
changed = '--changed' in sys.argv
words = sys.argv[1:]
while words:
    word = words.pop(0)
    if word[:2] == '--' and word[2:] in options and words:
        options[word[2:]] = words.pop(0)
        if word != '--jobs': options[word[2:]] = os.path.abspath(options[word[2:]])
    elif word == '--changed':
        pass
    elif word == '--show':
        show = True
    else:
        named.append(os.path.abspath(word))
if len(named) != 1 or not os.path.isdir(named[0] + '/bootstrap/proof-a64'):
    sys.exit('usage: same_code.py [--compiler FILE] [--work DIR] [--jobs N] [--image FILE] [--tool FILE] [--changed | --show] TREE')
proved = os.path.realpath(named[0])
if proved == own:
    sys.exit('same_code.py: TREE has to be one of tree.sh')
os.chdir(own)
compiler, work = os.path.realpath(options['compiler']), os.path.abspath(options['work'])
TOP, FUNCTION = 'compiler/cli/mac:mac_file', 'write'
LIBRARY = 'core,os,access,heap,global,alloc,std'

def shell(script, *arguments):
    subprocess.run(['bash', '-c', 'set -euo pipefail; source bootstrap/steps.sh; ' + script, 'same_code.py', *arguments], check=True)

if not os.path.exists('build/compiler/cli/source-hash/src/lib.rt'):
    shell('generate_sources')
# An old copy would hide a change.
shell('library/darwin/make-std.sh')
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work + '/built')
shell('lay_overlay "$1"', work + '/laid')
overlaid = {os.path.relpath(at, work + '/laid') for at, folders, _ in os.walk(work + '/laid') if 'src' in folders}

def name(crate):
    return re.split('[/:]', crate)[-1]

# As `dependencies` in ../steps.sh does it.
def dependencies(tree, crate):
    found = [] if crate == 'library/core' else ['library/core']
    with open(os.path.join(tree, crate.partition(':')[0], 'BUILD.bazel')) as file:
        for line in file:
            match = re.match(r' *(deps = \[)?"//([^"]*)', line)
            if match and match[2] not in found:
                found.append(match[2])
    return found

# The crate of a program defines the allocator that `alloc` calls. This one has nothing else.
PROGRAM = 'same_code_program'

def order(tree):
    done, below = [], {}
    def visit(crate):
        below[crate] = dependencies(tree, crate)
        for it in below[crate]:
            if it not in below:
                visit(it)
        done.append(crate)
    visit(TOP)
    below[PROGRAM] = [*(it for it in done if it.startswith('library/'))]
    return done + [PROGRAM], below

LISTINGS = 'compiler/backend/abi/tables/listings'
def folder_of(tree, crate):
    folder = crate.partition(':')[0]
    if folder == 'library/std' and tree == own:
        return own + '/build/library/darwin/std/src'
    if crate == PROGRAM:
        return work + '/program'
    if tree == own and folder in overlaid:
        return '%s/laid/%s/src' % (work, folder)
    if tree == proved and folder == LISTINGS:
        return work + '/listings'
    top = '%s/%s/src' % (tree, folder)
    return top if os.path.isdir(top) else '%s/build/%s/src' % (own, folder)

# The generated crate of the A64 tree, as `generate_sources` in ../steps.sh makes it.
def write_listings():
    os.makedirs(work + '/listings')
    line = open('%s/%s/line.rt' % (proved, LISTINGS)).read()
    printed = subprocess.run([os.environ.get('ANTT') or own + '/build/cargo/release/antt', 'nf', '--whole', '--no-cache', proved + '/compiler/backend/abi/tables/assembly/src/Print.antt', 'text'],
                             stdout=subprocess.PIPE, check=True).stdout.decode()
    open(work + '/listings/lib.rt', 'w').write(line + printed.replace('"', ''))

# TREE's copies of the checked modules, with the same line as this tree's.
def lay_checked():
    modules = subprocess.run(['bash', '-c', 'set -euo pipefail; source bootstrap/steps.sh; printf "%s\\n" "${checked_modules[@]}"'], stdout=subprocess.PIPE, check=True).stdout.decode().split()
    changed = {}
    for module in modules:
        crate, inside = module.split('/src/')
        if not os.path.exists(os.path.join(proved, module)): continue
        copy = '%s/checked/%s' % (work, crate)
        if crate not in changed:
            shutil.copytree('%s/%s/src' % (proved, crate), copy + '/src')
            changed[crate] = copy + '/src'
        if '#![dialect(Rust)]' not in open(copy + '/src/' + inside).read():
            shell('check_module "$1"', copy + '/src/' + inside)
    return changed

write_listings()
os.makedirs(work + '/program')
open(work + '/program/lib.rt', 'w').write('fn main() {}\n')
checked, edited = lay_checked(), {}
for crate, file, old, new, _ in CHANGES if changed else []:
    copy = work + '/changed/' + crate
    if crate not in edited: shutil.copytree(folder_of(own, crate), copy)
    text = open(copy + '/' + file).read()
    if text.count(old) != 1: sys.exit('same_code.py: %s/%s has %d times: %s' % (crate, file, text.count(old), old))
    open(copy + '/' + file, 'w').write(text.replace(old, new))
    edited[crate] = copy
slots, failed, lock = threading.Semaphore(int(options['jobs'])), [], threading.Lock()

def compile_all(tree, at):
    os.makedirs(at)
    crates, below = order(tree)
    ready = {crate: threading.Event() for crate in crates}
    def build(crate):
        for it in below[crate]:
            ready[it].wait()
        try:
            if failed: return
            # Messages of panics have the path, so it is the same in both.
            folder, path = crate.partition(':')[0], 'crates/%s' % name(crate)
            os.makedirs(at + '/crates', exist_ok=True)
            os.symlink((checked if tree == proved else edited).get(folder) or folder_of(tree, crate), '%s/%s' % (at, path))
            interfaces = [word for it in below[crate] for kind in ('interface', 'codegen-interface') for word in ('--' + kind, '%s/%s.%s' % (at, name(it), kind))]
            for kind in ('interface', 'codegen-interface', 'mir'):
                with slots:
                    done = subprocess.run([compiler, kind, '--target', 'aarch64-darwin' if tree == own else 'x86_64-linux', '--library-crates', LIBRARY, '--crate-name', name(crate),
                                           '--output', '%s/%s.%s' % (at, name(crate), kind), *interfaces, path + '/lib.rt'], cwd=at, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                if done.returncode:
                    failed.append('%s of %s in %s:\n%s' % (kind, crate, tree, done.stdout.decode(errors='replace')[:3000]))
                    return
        finally:
            ready[crate].set()
    threads = [threading.Thread(target=build, args=(crate,)) for crate in crates]
    for it in threads: it.start()
    for it in threads: it.join()
    if failed: sys.exit(failed[0])
    return ['%s/%s.mir' % (at, name(crate)) for crate in crates]

ours, theirs = compile_all(own, work + '/built/mac'), compile_all(proved, work + '/built/proved')
tool = options['tool']
if not tool:
    tool = work + '/same_code'
    done = subprocess.run([sys.executable, 'bootstrap/darwin/rebuild.py', '--compiler', compiler, '--level', 'baseline', '--program', 'bootstrap/proof-a64/same_code',
                           '--jobs', options['jobs'], '--work', work + '/tool', *(['--image', options['image']] if options['image'] else []), tool], stdout=subprocess.PIPE)
    if done.returncode: sys.exit('same_code.py: the program that compares was not built')
found = subprocess.run([tool, name(TOP), FUNCTION, *ours, '--', *theirs], stdout=subprocess.PIPE)
if found.returncode: sys.exit('same_code.py: the comparison failed')
lines = found.stdout.decode().splitlines()
same = int(lines.pop().split()[1])

known = {}
for line in open(here + '/same_code.txt'):
    if line.strip() and line[0] != '#':
        sums, item, reason = re.split(r'  +', line.strip(), maxsplit=2)
        known[item] = (sums, reason)
beyond = [it for it in lines if it.startswith('first ') and it.split(' ')[1] not in known]
lines = [it for it in lines if it not in beyond]
wrong, seen = [], set()
for line in lines:
    kind, rest = line.split(' ', 1)
    item, first, second = rest.rsplit(' ', 2)
    sums = '%s/%s' % (first, second)
    seen.add(item)
    if show:
        print('%s  %s  ' % (sums, item))
    elif item not in known:
        wrong.append('%s differs, or only one has it: %s' % (item, sums))
    elif known[item][0] != sums:
        wrong.append('%s has changed since its difference was read: %s, not %s' % (item, sums, known[item][0]))
wrong += ['%s no longer differs' % item for item in known if item not in seen and not show]
print('%d items are the same. %d differ, of which %d are listed as they are. %d are only beyond those' % (same, len(lines), len(lines) - len([it for it in wrong if 'no longer' not in it]), len(beyond)), file=sys.stderr if show else sys.stdout)
for it in wrong: print('WRONG: ' + it)
if changed:
    unseen = [item for *_, item in CHANGES if not any(it.startswith(item) and not it.endswith('no longer differs') for it in wrong)]
    print('%d of %d changes are found' % (len(CHANGES) - len(unseen), len(CHANGES)))
    sys.exit(1 if unseen else 0)
sys.exit(1 if wrong else 0)
