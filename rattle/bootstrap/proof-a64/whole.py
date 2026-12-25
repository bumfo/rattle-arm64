#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# whole.py TREE: makes crates of the proofs about whole programs for the Mac, in the A64 tree that tree.sh makes.
#
# These proofs are three projects that antt checks alone: refinement/races/a64, refinement/races/a64/order and
# refinement/darwin/whole. They name the assembler's contracts (`Rattle.assembler`), so no library of a logic can hold
# them, and a crate's contract can only name the library of a logic or another crate. So each becomes a crate without
# code, with the same files: only the first name of a module changes, `RattleWhole.Stage` to `Rattle.whole.specs.Stage`.
# What they need and doesn't name a crate goes into a logic of its own, `//compiler:mac_logic`.

import os, re, sys

os.chdir(sys.argv[1])
R = 'compiler/backend/refinement/'
CRATES = {  # the project's name: its folder, the crate, and the crates that it names
    'RattleRacesA64': (R + 'races/a64/src', 'races_a64', ['//compiler/backend/x86/assembler']),
    'RattleRacesOrder': (R + 'races/a64/order/src', 'races_order', ['//compiler/backend/x86/assembler', 'races_a64']),
    'RattleWhole': (R + 'darwin/whole/src', 'whole', ['//compiler/backend/x86/assembler', 'races_a64', 'races_order']),
}
LIBRARIES = {
    '//a64-model/order/bytes': 'ByteOrder',
    '//a64-model/order/instructions': 'A64Order',
    '//a64-model/order/macos': 'MacOSOrder',
    '//' + R + 'races': 'RattleRaces',
    '//' + R + 'darwin/traces': 'RattleTraces',
    '//' + R + 'darwin/lemmas': 'RattleDarwinLemmas',
    '//' + R + 'darwin/order': 'RattleDarwinOrder',
}
HEAD = '# Copyright 2026 The rattle-arm64 authors\n# SPDX-License-Identifier: Apache-2.0\n\n'

def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').write(text)

def renamed(text):
    for project, (_, crate, _) in CRATES.items():
        text = re.sub(r'\b%s\.(?=[A-Z])' % project, 'Rattle.%s.specs.' % crate, text)
    return text

for project, (folder, crate, deps) in CRATES.items():
    at = 'bootstrap/proof-a64/' + crate
    for below, _, files in os.walk(folder):
        for file in files:
            if file.endswith('.antt'):
                path = os.path.join(below, file)
                write(at + '/specs/' + os.path.relpath(path, folder), renamed(open(path).read()))
    slashes = HEAD.replace('#', '//')
    write(at + '/src/lib.rt', slashes + '//! The proofs of %s as a crate, which bootstrap/proof-a64/whole.py makes. It has no Rattle code.\n' % folder)
    write(at + '/proofs/Lib.antt', HEAD.replace('#', '--') + 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n')
    deps = ''.join('        "%s",\n' % (it if it[0] == '/' else '//bootstrap/proof-a64/' + it) for it in [*deps, '//library/std'])
    write(at + '/BUILD.bazel', HEAD + '''load("//bazel:rules.bzl", "rattle_library")

rattle_library(
    name = "%s",
    proves_on_build = False,
    const_eval = True,
    logic = "//compiler:mac_logic",
    threads = 8,
    deps = [
%s    ],
)
''' % (crate, deps))

# Upstream's proof of how a trace grows, which names nothing of Linux but lies in its folder, as refinement/darwin/check.py has it.
write(R + 'darwin/traces/src/Traces.antt', open(R + 'linux/specs/Lemmas/Traces.antt').read())
write(R + 'darwin/traces/src/Lib.antt', 'pub mod Traces\n')

listed = ''.join('        "%s": "%s",\n' % it for it in LIBRARIES.items())
with open('compiler/BUILD.bazel', 'a') as out:
    out.write('''
# What the claim about a program's file on macOS is proved with.
rattle_logic(
    name = "mac_logic",
    tags = ["manual"],
    base = ":logic",
    libraries = {
%s    },
    visibility = ["//visibility:public"],
)
''' % listed)
path = 'bootstrap/darwin/prove.py'
text = open(path).read()
known = "    if label == '//a64-model/macos': return '../a64-model/macos/antt/MacOS'\n"
assert text.count(known) == 1
more = ''.join("    if label == '%s': return '..%s/%s'\n" % (label, label[1:], name) for label, name in LIBRARIES.items() if label.startswith('//a64-model/'))
open(path, 'w').write(text.replace(known, known + more))
