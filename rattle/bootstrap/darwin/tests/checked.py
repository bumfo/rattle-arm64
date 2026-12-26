#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# checked.py: checks that the code that only a Mac's compiler has stops at a bad index or a number that doesn't fit in an
# instruction's field. No proof covers what that compiler calls it with. It calls functions of two crates with arguments
# that no caller gives, and looks at how each program ends. It also checks that every module for AArch64 or macOS alone
# has these tests, unless it is proved as it stands, and that a call of an imported C function keeps x8, however many are
# imported. Run it on a Mac after ../../../bootstrap-darwin.sh, with the GNU tools first on PATH. RATTLE is the compiler
# (build/rattle by default), and LIBRARY the folder with its crates (build/stage2).

import os, re, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
top = os.path.realpath(os.path.join(here, '..', '..', '..'))
compiler = os.environ.get('RATTLE') or top + '/build/rattle'
crates = os.environ.get('LIBRARY') or top + '/build/stage2'

# What each case does, and the status of a program that stops there, which is a panic's.
cases = [
    ('a field', 'aarch64::add_number(0, 0, 4096, false);', 132),
    ('a distance', 'aarch64::b(1 << 27);', 132),
    ('an index', 'object::Relocation::new(2, object::Field::Branch(false), ()).apply(&mut [0; 4], 0, 0);', 132),
]

# The code of the last of 2^21 + 1 imported functions, whose address is 16 MiB into the list of them.
last_import = '''let object = runtime::foreign_functions(&vec![base::Name::new("f"); (1 << 21) + 1]);
            let all = object.batches()[0].definitions();
            if let object::Contents::Code(code) = all[all.len() - 3].contents() {
                for word in code.bytes().chunks(4) { print!("{:08x} ", u32::from_le_bytes([word[0], word[1], word[2], word[3]])); }
            }
            return;'''

folder = tempfile.mkdtemp()
with open(folder + '/main.rt', 'w') as f:
    f.write('#![dialect(Rust)]\n#![allow(warnings)]\nfn main() {\n    aarch64::choose();\n    match std::env::args().nth(1).unwrap().as_str() {\n')
    f.write(''.join('        "%d" => { %s }\n' % (i, code) for i, (_, code, _) in enumerate(cases)))
    f.write('        "import" => { %s }\n' % last_import)
    f.write('        _ => {}\n    }\n    println!("not stopped");\n}\n')

names = subprocess.run(['bash', '-c', 'source bootstrap/steps.sh; for c in $(crates compiler/backend/runtime); do name $c; done'],
                       cwd=top, env=dict(os.environ, TARGET='aarch64-darwin'), capture_output=True, text=True, check=True).stdout.split()
options = ['--target', 'aarch64-darwin', '--library-crates', 'core,os,access,heap,global,alloc,std', '--crate-name', 'checked']
uses = [word for name in names for step in ('interface', 'codegen-interface') for word in ('--' + step, '%s/%s.%s' % (crates, name, step))]
subprocess.run([compiler, 'object', '--baseline', *options, *uses, '--output', folder + '/object', folder + '/main.rt'], check=True)
subprocess.run([compiler, 'link', '--unproved', *options, '--output', folder + '/image',
                *['%s/%s.object' % (crates, name) for name in names], folder + '/object'], check=True)
subprocess.run([here + '/../link-image.sh', folder + '/image', folder + '/program'], check=True)

failed = 0
for i, (what, code, wanted) in enumerate(cases):
    ran = subprocess.run([folder + '/program', str(i)], capture_output=True, text=True)
    status = ran.returncode if ran.returncode >= 0 else 128 - ran.returncode
    if status != wanted:
        failed += 1
        print('%s: %s gives status %d, not %d: %s' % (what, code, status, wanted, (ran.stdout + ran.stderr).strip()))

# x8 is where a large result goes. The code first moves it to another register, which nothing else may change, and at the
# end moves it back, waits for the address, and jumps.
printed = subprocess.run([folder + '/program', 'import'], capture_output=True, text=True).stdout
words = [int(word, 16) for word in printed.split()]
keeper = words[0] & 31 if words else None
if len(words) < 9 or words[0] != 0xAA0803E0 | keeper or words[-3] != 0xAA0003E8 | keeper << 16 or \
        any(word & 31 == keeper for word in words[1:-3]):
    failed += 1
    print('the call of a far import loses x8: ' + printed)

# A module has the tests if it or one above it is in the Rust dialect. generate_sources wrote what a Mac compiles.
def is_checked(path):
    while True:
        if '\n#![dialect(Rust)]\n' in open(path).read():
            return True
        above, name = os.path.split(path)
        if name == 'lib.rt':
            return False
        path = above + '.rt' if os.path.exists(above + '.rt') else above + '/lib.rt'

# This crate, mac_program, needs no tests. ../../proof-a64 proves its code as it stands, and what other crates call there asks
# nothing of its arguments. ../../proof-a64/same_code.py checks that the compiler on a Mac has the code that is proved.
PROVED = 'compiler/cli/mac/whole/src'

ours = 0
for where in ('compiler', 'library/darwin'):
    for at, _, files in os.walk('%s/build/%s' % (top, where)):
        for file in files:
            path = os.path.join(at, file)
            if at == '%s/build/%s' % (top, PROVED):
                continue
            if '/src' in at and file.endswith('.rt') and 'The rattle-arm64 authors' in open(path).readline():
                ours += 1
                text = open(path).read()
                # Some modules only stand for what overlay/ will have, or name other modules.
                if not is_checked(path) and re.search(r'\w\[|[\w)] ([-+*/%]|<<|>>) [\w(]', re.sub(r'//.*', '', text)):
                    failed += 1
                    print('%s is not in the Rust dialect' % os.path.relpath(path, top))
if not ours:
    failed += 1
    print('no module is in %s/build' % top)
print('%d cases and %d modules, of which %d are wrong' % (len(cases) + 1, ours, failed))
sys.exit(1 if failed else 0)
