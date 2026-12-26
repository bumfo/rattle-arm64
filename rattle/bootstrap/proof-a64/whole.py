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
CRATES = {  # the project's name: its folder, and the crate
    'RattleRacesA64': (R + 'races/a64/src', 'races_a64'),
    'RattleRacesOrder': (R + 'races/a64/order/src', 'races_order'),
    'RattleWhole': (R + 'darwin/whole/src', 'whole'),
}
BACKEND = '//compiler/backend/'
LABELS = {  # of the crates that they name
    'assembler': BACKEND + 'x86/assembler',
    'base': '//compiler/base',
    'layout': BACKEND + 'abi/layout',
    'limits': '//compiler/limits',
    'link': BACKEND + 'link',
    'object': BACKEND + 'object',
    'runtime': BACKEND + 'runtime',
    'x64_refinement': BACKEND + 'codegen/baseline/refinement:x64_refinement',
    **{crate: '//bootstrap/proof-a64/' + crate for _, crate in CRATES.values()},
}
LIBRARIES = {
    '//a64-model/order/bytes': 'ByteOrder',
    '//a64-model/order/instructions': 'A64Order',
    '//a64-model/order/macos': 'MacOSOrder',
    '//' + R + 'races': 'RattleRaces',
    '//' + R + 'darwin/traces': 'RattleTraces',
    '//' + R + 'darwin/lemmas': 'RattleDarwinLemmas',
    '//' + R + 'darwin/order': 'RattleDarwinOrder',
    # For the example of mac_program.
    '//logic/semantics/language/tests': 'RattleLanguageTests',
    '//logic/semantics/machine/tests': 'RattleMachineTests',
    '//' + R + 'darwin/starting': 'RattleStarting',
}
HEAD = '# Copyright 2026 The rattle-arm64 authors\n# SPDX-License-Identifier: Apache-2.0\n\n'

def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').write(text)

def renamed(text):
    for project, (_, crate) in CRATES.items():
        text = re.sub(r'\b%s\.(?=[A-Z])' % project, 'Rattle.%s.specs.' % crate, text)
    return text

def modules(project, folder):
    """The text of each module by its name. A crate's file can't have another named module in it, as some examples do.
    Those stay out, and so do the modules that import them."""
    found = {}
    for below, _, files in os.walk(folder):
        for file in files:
            if file.endswith('.antt'):
                path = os.path.join(below, file)
                found[os.path.relpath(path, folder)[:-5].replace('/', '.')] = open(path).read()
    out = {name for name, text in found.items() if re.search(r'^ *(?:pub )?mod [A-Z]\w*\b.*\bwhere$', text, re.M)}
    while True:
        more = {name for name, text in found.items() if name not in out
                and any(re.search(r'^(?:pub )?(?:from|use) %s\.%s\b(?!\.)' % (project, re.escape(it)), text, re.M) for it in out)}
        if not more:
            break
        out |= more
    for name in out:
        above, _, last = name.rpartition('.')
        found[above or 'Lib'] = re.sub(r'^(?:pub )?mod %s\n' % last, '', found[above or 'Lib'], flags=re.M)
    return {name: text for name, text in found.items() if name not in out}

for project, (folder, crate) in CRATES.items():
    at, named = 'bootstrap/proof-a64/' + crate, set()
    for name, text in modules(project, folder).items():
        text = renamed(text)
        named.update(re.findall(r'^(?:pub )?(?:from|use) Rattle\.([a-z0-9_]+)\.', text, re.M))
        write('%s/specs/%s.antt' % (at, name.replace('.', '/')), text)
    slashes = HEAD.replace('#', '//')
    write(at + '/src/lib.rt', slashes + '//! The proofs of %s as a crate, which bootstrap/proof-a64/whole.py makes. It has no Rattle code.\n' % folder)
    write(at + '/proofs/Lib.antt', HEAD.replace('#', '--') + 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n')
    deps = ''.join('        "%s",\n' % it for it in sorted(LABELS[name] for name in named - {crate}) + ['//library/std'])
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
# One file of the tests of refinement/behavior, for the target of this tree. Others there are about pages of Linux's size.
text = open(R + 'behavior/tests/src/Starting.antt').read()
used = 'from RattleLanguage.Target use max_type_size, x86_64\n'
assert text.count(used) == 1
text = text.replace(used, 'from RattleBehavior.TheTarget use the_target\nfrom RattleLanguage.Target use max_type_size\n')
write(R + 'darwin/starting/src/Starting.antt', re.sub(r'\bx86_64\b', 'the_target', text))
write(R + 'darwin/starting/src/Lib.antt', 'pub mod Starting\n')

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
