#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# broken-crates.py std|prover WORK: checks that the proof of a crate fails if its code, its contracts or its limits are wrong.
#
# `std` is std for macOS: `prove.py --target aarch64-darwin //library/std` has passed in the work folder WORK. `prover` is
# the crate that writes a verdict's statement: `prove.py //compiler/proving/prover` has. All the changes to a crate are made
# at once in a copy of this tree, each to another function, and each has to give an error that names it or its number. The
# changes that make a contract meaningless stop an earlier step, so they aren't here. RATTLE is the compiler. It takes as
# long as one proof of the crate, and about 9 GB of memory. The copies share their blocks with the originals (APFS).

import os, re, shutil, subprocess, sys, tempfile

tree = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))

# What is wrong, the file, the old text (once in the file), the new text, and what an error has to say: the function whose
# goals are left, or for a proof by hand the number or the call that differs.
std = [
    ('write_all asks for more than macOS writes at once', 'src/io.rt', 'match write(file, at_once(rest)) {', 'match write(file, rest) {', 'io-write_all'),
    ('at_once gives a byte too many', 'src/io.rt', 'const MOST_AT_ONCE: usize = 0x7fff_ffff;', 'const MOST_AT_ONCE: usize = 0x8000_0000;', 'io-at_once'),
    ("a sync with F_FULLFSYNC's number off by one", 'src/fs/control.rt', 'const F_FULLFSYNC: u32 = 51;', 'const F_FULLFSYNC: u32 = 50;', 'fs-.*sync'),
    ("Instant asks CLOCK_MONOTONIC_RAW", 'src/time/clock.rt', 'const CLOCK_MONOTONIC: u32 = 8;', 'const CLOCK_MONOTONIC: u32 = 4;', 'time-clock'),
    ("a file's size is read from another place", 'src/fs/status.rt', 'size = u64_at(bytes, 96)', 'size = u64_at(bytes, 104)', 'fs-status'),
    ("the working folder has Linux's number", 'src/fs/file.rt', 'const AT_FDCWD: u32 = 0xffff_fffe;', 'const AT_FDCWD: u32 = 0xffff_ff9c;', '4294967196'),
    ('File::create does not truncate', 'src/fs/file.rt', 'const CREATING: u32 = 0x102_0601;', 'const CREATING: u32 = 0x102_0201;', '16908801'),
    ("a refused flag has EINVAL's number", 'src/io/vectored.rt', 'const ENOTSUP: Errno = Errno(45);', 'const ENOTSUP: Errno = Errno(22);', 'io-vectored-(read|write)_vectored_with'),
    ('fchmod has its arguments the other way round', 'src/os/macos/calls.rt', 'raw::fchmod(number_1, number_2)', 'raw::fchmod(number_2, number_1)', 'system_call "fchmod"'),
    ('read is limited to writes', 'specs/Allows.antt', '("io::read_some", calls_named [ "read" ])', '("io::read_some", calls_named [ "write" ])', 'io-read_some'),
]

# Who proves these proves that a verdict's statement is of the platform that was asked for.
prover = [
    ("macOS's target has pages of 4 KiB", 'src/target.rt', 'Term::Number(16384)', 'Term::Number(4096)', '`target-target`'),
    ("a verdict for macOS names Linux's table", 'src/verdict/staged.rt', 'Platform::Arm64Mac => cite("RattleDarwinCalls", "Calls", "darwin_calls")', 'Platform::Arm64Mac => cite("RattleLinux", "SystemCalls", "linux_calls")', '`verdict-staged-calls`'),
    ("a verdict for Linux names macOS's loader", 'src/verdict/staged.rt', 'Platform::X64Linux => cite("RattleLinuxInputs", "Inputs", "linux_loader")', 'Platform::X64Linux => cite("RattleDarwinCalls", "Loading", "darwin_loader")', '`verdict-staged-loader`'),
]

# The changes, the crate's folder, what prove.py takes for it, and the crate's theorem in the work folder.
crates = {
    'std': (std, 'build/library/darwin/std/', ['--target', 'aarch64-darwin', '//library/std'], 'library/std/std.theorem'),
    'prover': (prover, 'compiler/proving/prover/', ['//compiler/proving/prover'], 'compiler/proving/prover/prover.theorem'),
}

def copy(source, to):
    subprocess.run(['/bin/cp', '-Rc', source, to], check=True)

if len(sys.argv) != 3 or sys.argv[1] not in crates:
    sys.exit('usage: broken-crates.py std|prover WORK')
changes, folder, words, theorem = crates[sys.argv[1]]
work = os.path.realpath(sys.argv[2])
scratch = tempfile.mkdtemp()
try:
    os.makedirs(scratch + '/rattle/build')
    for beside in ('antt', 'x86-model', 'a64-model'):
        os.symlink(os.path.realpath(os.path.join(tree, '..', beside)), os.path.join(scratch, beside))
    for part in os.listdir(tree):
        if part not in ('build', '.git'):
            copy(os.path.join(tree, part), scratch + '/rattle/')
    for part in os.listdir(os.path.join(tree, 'build')):
        if part in ('library', 'call-table'):
            copy(os.path.join(tree, 'build', part), scratch + '/rattle/build/')
    os.makedirs(scratch + '/work')
    for part in os.listdir(work):
        copy(os.path.join(work, part), scratch + '/work/')
    for what, file, old, new, _ in changes:
        path = os.path.join(scratch, 'rattle', folder, file)
        text = open(path).read()
        if text.count(old) != 1:
            sys.exit('error: the text for "%s" is %d times in %s' % (what, text.count(old), file))
        with open(path, 'w') as f:
            f.write(text.replace(old, new))
    done = subprocess.run([sys.executable, os.path.join(tree, 'bootstrap/darwin/prove.py'), '--tree', scratch + '/rattle',
                           '--work', scratch + '/work', '--threads', '4', *words],
                          capture_output=True, text=True)
    log = os.path.join(scratch, 'work', theorem + '.log')
    if sys.argv[1] + ' theorem failed' not in done.stdout or not os.path.exists(log):
        sys.exit('error: it is not the theorem that failed: ' + (done.stdout + done.stderr)[-1500:])
    errors = open(log).read()
    copy(log, os.environ['LOG']) if os.environ.get('LOG') else None
finally:
    shutil.rmtree(scratch)

missing = 0
for what, _, _, _, name in changes:
    is_found = re.search(name, errors)
    print('%-10s %s' % ('refused' if is_found else 'ACCEPTED', what))
    missing += not is_found
print('%d of %d changes are refused, with %d errors' % (len(changes) - missing, len(changes), len(re.findall(r'^error', errors, flags=re.M))))
sys.exit(bool(missing))
