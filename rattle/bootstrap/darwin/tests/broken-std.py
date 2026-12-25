#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# broken-std.py WORK: checks that the proof of std for macOS fails if its code, its contracts or its limits are wrong.
#
# WORK is prove.py's work folder, in which `prove.py --target aarch64-darwin //library/std` has passed. All the changes
# below are made at once in a copy of this tree, each to another function, and the theorem has to name each of those in an
# error. The changes that make a contract meaningless stop an earlier step, so they aren't here. RATTLE is the compiler.
# It takes as long as one proof of std, and about 9 GB of memory. The copies share their blocks with the originals (APFS).

import os, re, shutil, subprocess, sys, tempfile

tree = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STD = 'build/library/darwin/std/'

# What is wrong, the file, the old text (once in the file), the new text, and the definition that has to fail.
changes = [
    ('write_all asks for more than macOS writes at once', 'src/io.rt', 'match write(file, at_once(rest)) {', 'match write(file, rest) {', 'io-write_all'),
    ('at_once gives a byte too many', 'src/io.rt', 'const MOST_AT_ONCE: usize = 0x7fff_ffff;', 'const MOST_AT_ONCE: usize = 0x8000_0000;', 'io-at_once'),
    ("a sync with F_FULLFSYNC's number off by one", 'src/fs/control.rt', 'const F_FULLFSYNC: u32 = 51;', 'const F_FULLFSYNC: u32 = 50;', 'fs-.*sync'),
    ("Instant asks CLOCK_MONOTONIC_RAW", 'src/time/clock.rt', 'const CLOCK_MONOTONIC: u32 = 8;', 'const CLOCK_MONOTONIC: u32 = 4;', 'time-clock'),
    ("a file's size is read from another place", 'src/fs/status.rt', 'size: u64_at(bytes, 96)', 'size: u64_at(bytes, 104)', 'fs-status'),
    ("the working folder has Linux's number", 'src/fs/file.rt', 'const AT_FDCWD: u32 = 0xffff_fffe;', 'const AT_FDCWD: u32 = 0xffff_ff9c;', 'fs-(rename|remove|tree|system)'),
    ('File::create does not truncate', 'src/fs/file.rt', 'const CREATING: u32 = 0x102_0601;', 'const CREATING: u32 = 0x102_0201;', 'fs-file-.*create'),
    ("a refused flag has EINVAL's number", 'src/io/vectored.rt', 'const ENOTSUP: Errno = Errno(45);', 'const ENOTSUP: Errno = Errno(22);', 'io-vectored-(read|write)_vectored_with'),
    ('fchmod has its arguments the other way round', 'src/os/macos/calls.rt', 'raw::fchmod(number_1, number_2)', 'raw::fchmod(number_2, number_1)', 'os-macos-calls-fchmod'),
    ('read is limited to writes', 'specs/Allows.antt', '("io::read_some", calls_named [ "read" ])', '("io::read_some", calls_named [ "write" ])', 'io-read_some'),
]

def copy(source, to):
    subprocess.run(['/bin/cp', '-Rc', source, to], check=True)

if len(sys.argv) != 2:
    sys.exit('usage: broken-std.py WORK')
work = os.path.realpath(sys.argv[1])
scratch = tempfile.mkdtemp()
try:
    os.makedirs(scratch + '/rattle/build')
    for beside in ('antt', 'x86-model'):
        os.symlink(os.path.realpath(os.path.join(tree, '..', beside)), os.path.join(scratch, beside))
    for part in os.listdir(tree):
        if part not in ('build', '.git'):
            copy(os.path.join(tree, part), scratch + '/rattle/')
    for part in os.listdir(os.path.join(tree, 'build')):
        if part in ('library', 'call-table'):
            copy(os.path.join(tree, 'build', part), scratch + '/rattle/build/')
    os.makedirs(scratch + '/work')
    for part in ('bazel', 'library', 'call-table'):
        if os.path.exists(os.path.join(work, part)):
            copy(os.path.join(work, part), scratch + '/work/')
    for what, file, old, new, _ in changes:
        path = os.path.join(scratch, 'rattle', STD, file)
        text = open(path).read()
        if text.count(old) != 1:
            sys.exit('error: the text for "%s" is %d times in %s' % (what, text.count(old), file))
        with open(path, 'w') as f:
            f.write(text.replace(old, new))
    done = subprocess.run([sys.executable, os.path.join(tree, 'bootstrap/darwin/prove.py'), '--tree', scratch + '/rattle',
                           '--work', scratch + '/work', '--threads', '4', '--target', 'aarch64-darwin', '//library/std'],
                          capture_output=True, text=True)
    log = os.path.join(scratch, 'work/library/std/std.theorem.log')
    if 'std:std theorem failed' not in done.stdout or not os.path.exists(log):
        sys.exit('error: it is not the theorem that failed: ' + (done.stdout + done.stderr)[-1500:])
    errors = open(log).read()
    copy(log, os.environ['LOG']) if os.environ.get('LOG') else None
finally:
    shutil.rmtree(scratch)

# An error names the function whose goals are left, or is at a definition in proofs/, whose name begins with the function's.
missing = 0
for what, _, _, _, name in changes:
    is_found = re.search(r'(`|\b)%s' % name, errors)
    print('%-10s %s' % ('refused' if is_found else 'ACCEPTED', what))
    missing += not is_found
print('%d of %d changes are refused, with %d errors' % (len(changes) - missing, len(changes), len(re.findall(r'^error', errors, flags=re.M))))
sys.exit(bool(missing))
