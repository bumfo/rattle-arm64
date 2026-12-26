#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# sparse_file.py WORK: proves compiler/cli/sparse, which writes a program's file, with std for macOS. Its own proofs name
# Linux's `pwrite64` in two places. This gives a copy of them the name of macOS's function, and nothing else is changed.
#
# WORK is a folder of prove.py --target aarch64-darwin, and RATTLE and ANTT are as for prove.py. With std proved there it
# takes seconds.

import os, shutil, subprocess, sys, tempfile

if len(sys.argv) != 2: sys.exit('usage: sparse_file.py WORK')
rattle = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', '..'))
work, crate = os.path.abspath(sys.argv[1]), 'compiler/cli/sparse'
CHANGES = [
    ('specs/Allows.antt', '"pwrite64"', '"pwrite"'),
    ('specs/Allows.antt', 'RattleGenerated.Prelude.Allowed {𝓁} use calls_named', 'RattleDarwinGlue.Names {𝓁} use calls_named'),
    ('lemmas/Writing.antt', '"pwrite64"', '"pwrite"'),
    ('lemmas/Writing.antt', 'RattleLinuxSignatures.Signatures use named', 'RattleDarwinSignatures.Signatures use named'),
]

# A tree of links to this one, but for the crate.
def link_all(at, to, path):
    os.mkdir(to)
    for name in os.listdir(at):
        inside = os.path.join(path, name)
        if inside == crate: shutil.copytree(os.path.join(at, name), os.path.join(to, name))
        elif crate.startswith(inside + '/'): link_all(os.path.join(at, name), os.path.join(to, name), inside)
        else: os.symlink(os.path.join(at, name), os.path.join(to, name))

with tempfile.TemporaryDirectory() as top:
    for name in os.listdir(os.path.dirname(rattle)):
        if name != os.path.basename(rattle): os.symlink(os.path.join(os.path.dirname(rattle), name), os.path.join(top, name))
    tree = os.path.join(top, 'rattle')
    link_all(rattle, tree, '')
    for file, old, new in CHANGES:
        path = os.path.join(tree, crate, file)
        text = open(path).read()
        if text.count(old) != 1: sys.exit('sparse_file.py: %s has %d times: %s' % (file, text.count(old), old))
        open(path, 'w').write(text.replace(old, new))
    done = subprocess.run([sys.executable, os.path.join(rattle, 'bootstrap/darwin/prove.py'), '--tree', tree, '--work', work, '--target', 'aarch64-darwin',
                           '--threads', '2', '--cpus', '2', '//compiler/cli/sparse:sparse_file'])
    sys.exit(done.returncode)
