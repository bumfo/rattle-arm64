#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# tree.sh OUT: makes in OUT/rattle the tree of a compiler that only writes A64 code, to prove its crates:
#
#   RATTLE=.. ANTT=.. python3 OUT/rattle/bootstrap/darwin/prove.py --work OUT/proofs //compiler/backend/x86/assembler
#
# The files in assembler, object and tree take the place of those with the same path, and the assembler's a64.rt and
# a64/floats.rt are those that Mac builds use. The answers about x86-64's encoder are left out. link/a64/tree.py gives
# the tree the Mac's linker, and runtime.py the contracts of the Mac's runtime. These crates are proved in full there:
# aarch64, object, assembler, limits and runtime; link and the crates below it; abi/layout, abi/tables and the crates
# below it, abi/ffi/{foreign,adapters,hosted}; codegen/baseline/refinement and codegen/baseline; codegen/common/{linking,
# interface,graph}; codegen, whose theorem is about a linked program; and passes/prune, the baseline's only pass.
# bootstrap/proof-a64/{functions,program} exist only there: the theorem about a function on its own, and the baseline's
# build of a whole program with an example. So do the crates that whole.py makes of the proofs about whole runs, and
# mac_program, whose contract is about whole runs of the file, and compiler/cli/mac, which `rattle verdict` calls on a Mac
# to write the file of a verdict. mac_program/verified is a program around mac_program::compile. The theorem of a crate
# assumes the contracts below it, and this program's verdict checks it together with the crates below it:
#
#   .. prove.py --work OUT/proofs --verdicts //bootstrap/proof-a64/mac_program/verified:mac_verified
#
# These crates aren't proved there: codegen/quick, codegen/optimizing and the crates of
# codegen/common that only they need, the other passes, and build, whose theorems are about Linux and about O3.

set -euo pipefail
w=$(cd "$(dirname "$0")/../../.." && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
for it in antt x86-model a64-model; do [ -e "$out/$it" ] || ln -s "$w/$it" "$out/$it"; done
mkdir -p "$out/new/rattle"
rsync -a --delete --exclude /build --exclude __pycache__ "$w/rattle/" "$out/new/rattle/"
cd "$out/new/rattle"
python3 - <<'P'
import os, re, shutil
a = 'compiler/backend/x86/assembler'
def put(o, a):
    for folder, _, files in os.walk(o):
        for f in files:
            if f.endswith(('.antt', '.rt', '.a64')):
                src = os.path.join(folder, f); to = (a + src[len(o):]).replace('BUILD.a64', 'BUILD.bazel')
                os.makedirs(os.path.dirname(to), exist_ok=True)
                shutil.copyfile(src, to)
def edit(p, *pairs):
    s = open(p).read()
    for old, new in pairs:
        assert old in s, (p, old)
        s = s.replace(old, new, 1)
    open(p, 'w').write(s)
put('bootstrap/proof-a64/assembler', a)
put('bootstrap/proof-a64/object', 'compiler/backend/object')
put('bootstrap/darwin/overlay/' + a + '/src', a + '/src')
# The build of a file for a program with a verdict: what the compiler on a Mac calls is this same code.
for it, to in (('/program', 'bootstrap/proof-a64/program'), ('/whole', 'bootstrap/proof-a64/mac_program'), ('', 'compiler/cli/mac')):
    put('bootstrap/darwin/overlay/compiler/cli/mac' + it + '/src', to + '/src')
for it in 'program', 'whole': shutil.rmtree('compiler/cli/mac/' + it)
os.remove(a + '/proofs/Answers/Encode.antt')
put('bootstrap/proof-a64/tree', '.')
# These crates are also about Linux, x86-64's features or O3. Only these files of theirs stay, beside those in `tree`.
def only(crate, *kept):
    crate = 'compiler/backend/' + crate
    kept = {os.path.join(crate, it + '.antt') for it in kept} | {crate + '/proofs/Lib.antt'}
    for folder, _, files in os.walk(crate):
        for f in files:
            it = os.path.join(folder, f)
            if f.endswith('.antt') and it not in kept and not os.path.exists('bootstrap/proof-a64/tree/' + it): os.remove(it)
only('runtime/theory', 'lemmas/Initial', 'lemmas/Bounds', *('lemmas/Memory/' + it for it in ('Lists', 'Targets', 'Pointers', 'Statics', 'Locals', 'FirstMemory/Arrays')))
edit('compiler/backend/runtime/theory/lemmas/Bounds.antt', ('Lemmas.Bridge use', 'Lemmas.Bytes use'))
only('codegen/common/interface', *('specs/' + it for it in ('Lib', 'Direct', 'Compiled', 'Names', 'Held', 'Frame', 'Boundary', 'Emitted', 'Lowered', 'Instance')))
edit('compiler/backend/codegen/common/interface/specs/Compiled.antt', ('use IsVersion3, X86, host_of', 'use X86, host_of'))
only('codegen/common/linking', *('specs/' + it for it in ('Objects', 'Foreign', 'Statics', 'Fills', 'Lemmas/Foreign')),
    *('lemmas/' + it for it in ('Optimized', 'Optimized/Compiling', 'Optimized/Signatures', 'Optimized/Ways', 'Runtime', 'Recipes', 'Serving', 'Words', 'Tables', 'Locals', 'Statics', 'Loads', 'Functions', 'Holes', 'Values', 'CompiledStatics')))
# The image's entries are where the linker's file has them, and the inputs are elsewhere.
edit('compiler/backend/codegen/common/linking/lemmas/Functions.antt', ('    entry = λ _. refl;\n', '    entry = entries_are_linked source choices mapped space growth;\n'),
    ('from Rattle.x64_linking.specs.Lemmas.Loads use', 'from Rattle.x64_linking.specs.Lemmas.Entries use entries_are_linked\nfrom Rattle.x64_linking.specs.Lemmas.Loads use'))
# What Linux's executable does is left out of these, and the names of the lemmas' files stay.
pruned = 'passes/prune/executable'
only(pruned, 'specs/Hollowed', 'specs/Pruned', 'specs/Vacated', 'lemmas/Closed', 'lemmas/Crates')
def cut(p, start, end=None):
    s = open(p).read()
    first = s.index(start)
    open(p, 'w').write((s[:first] + (s[s.index(end, first):] if end else '')).rstrip('\n') + '\n')
unused = [(it, '') for it in ('from Rattle.beside.specs.Beside use BuildsBeside\n', 'from Rattle.object.specs.Object use Definition\n', 'from RattleBehavior.Budget use RuntimeConfig\n')]
pruned = 'compiler/backend/' + pruned
for it in 'Hollowed', 'Vacated':
    edit('%s/specs/%s.antt' % (pruned, it), *unused)
    cut('%s/specs/%s.antt' % (pruned, it), '-- It can stand before any other pass')
edit(pruned + '/specs/Pruned.antt', ('IsBuiltFrom, code_of', 'code_of'), unused[2])
cut(pruned + '/specs/Pruned.antt', 'abbrev pub PruningBuilds', '-- ## The same')
cut(pruned + '/specs/Pruned.antt', '-- Before or after the other passes.')
edit(pruned + '/lemmas/Crates.antt', ('from Rattle.pruned.specs.Lemmas.Theorem use pruned_build\n', ''), ('PruningBuilds, ', ''))
cut(pruned + '/lemmas/Crates.antt', 'pub pruning_builds')
# The crate with the theorem about compiled functions, a program that uses it, and the build of a whole program.
for folder in ('functions', 'functions/example', 'program', 'program/run', 'program/random', 'mac_program', 'mac_program/run', 'mac_program/verified'):
    folder = 'bootstrap/proof-a64/' + folder
    shutil.copyfile(folder + '/BUILD.a64', folder + '/BUILD.bazel')
# How the program of mac_program/verified reads and writes is upstream's.
filters = 'bootstrap/proof-a64/mac_program/verified/'
for it in 'src/streams.rt', 'specs/Streams.antt', 'proofs/Calls.antt', 'proofs/Streams.antt', 'proofs/Invariants.antt':
    s = open('compiler/cli/verified/' + it).read()
    open(filters + it, 'w').write(s.replace('Rattle.verified.', 'Rattle.mac_verified.'))
# The words of A64 may be refused, and then the compiler doesn't end.
for it in (a, 'compiler/backend/abi/tables', 'compiler/backend/abi/ffi/hosted'):
    edit(it + '/src/lib.rt', ('#![total]\n', '#![total(derives)]\n#![never_panics]\n'))
# This crate links ELF files, for x86-64. Its theorem says that its functions don't panic, also where the code is longer.
hosted = 'compiler/backend/abi/ffi/hosted/'
for folder, _, files in os.walk(hosted + 'src'):
    for it in files:
        s = open(folder + '/' + it).read()
        s = re.sub(r'(SettlesWithin asm\.old asm\.new )(\d+)', lambda it: it[1] + str(5 * int(it[2])), s)
        open(folder + '/' + it, 'w').write(s)
for it, old, new in ('Routines', r'\(15 \*', '(72 *'), ('Symbols', r'\n  loop-section(-\d)?-measure = .*;', ''):
    s = open(hosted + 'proofs/Invariants/%s.antt' % it).read()
    open(hosted + 'proofs/Invariants/%s.antt' % it, 'w').write(re.sub(old, new, s))
# Lemmas about x86-64's bytes.
os.remove(a + '/specs/OneStep.antt')
edit(a + '/specs/Lib.antt', ('pub mod OneStep\n', ''), ('pub mod Encoding\n', 'pub mod Encoding\npub mod Aarch64\n'), ('pub mod TheConstants\n', ''))
os.remove(a + '/specs/TheConstants.antt')
os.makedirs(a + '/specs/Lemmas', exist_ok=True)
listed = re.findall(r'^pub mod (\w+)$', open(a + '/specs/Lemmas.antt').read(), re.M)
for top in ('lemmas', 'specs/Lemmas'):
    for f in os.listdir(a + '/' + top):
        if f.endswith('.antt') and f[:-5] not in listed: os.remove(a + '/' + top + '/' + f)
s = open(a + '/specs/Aarch64.antt').read()
if 'Emission' not in s: open(a + '/specs/Aarch64.antt', 'w').write(s.rstrip('\n') + '\npub mod Emission\n')
# The meaning of A64's floats is that of x86-64's model. A library may use those before it.
model = '        "//compiler/backend/refinement/model/%s": "%s",\n'
edit('compiler/BUILD.bazel', ('        "//compiler/lemmas": "RattleLemmas",\n', '        "//compiler/lemmas": "RattleLemmas",\n'
    + model % ('source:x86', 'X86') + model % ('words', 'RattleX86Words') + model % ('arithmetic', 'RattleX86Arithmetic') + model % ('floats', 'RattleX86Floats') + '        "//a64-model": "A64",\n'))
edit('bootstrap/darwin/prove.py', ("def folder_of(label, package):\n", "def folder_of(label, package):\n    if label == '//a64-model': return '../a64-model/a64/antt/A64'\n"))
P
# The linker of a compiler that only writes for the Mac.
python3 "$w/rattle/compiler/backend/link/a64/tree.py" "$PWD"
python3 - <<'P'
import os, re
def edit(p, *pairs):
    s = open(p).read()
    for old, new in pairs:
        assert old in s, (p, old)
        s = s.replace(old, new)
    open(p, 'w').write(s)
# What the MIR's system calls are on the Mac.
model = '        "//a64-model/macos": "MacOS",\n'
more = model + '        "//compiler/backend/refinement/darwin": "RattleDarwin",\n'
edit('compiler/BUILD.bazel', (model, more))
# The passes' logic.
s = open('compiler/BUILD.bazel').read()
last = '        "//compiler/backend/refinement/model/process": "RattleX86Process",\n'
at = s.index(last, s.index('    name = "logic",\n')) + len(last)
open('compiler/BUILD.bazel', 'w').write(s[:at] + '        "//a64-model": "A64",\n' + more + s[at:])
other = "    if label == '//a64-model/macos': return '../a64-model/macos/antt/MacOS'\n"
edit('bootstrap/darwin/prove.py', (other, other + "    if label == '//compiler/backend/refinement/darwin': return label[2:] + '/specs'\n"))
# The runtime's object is the Mac's (specs/MacObject.antt). That file needs the definitions of Object.antt, so they go
# into a file of their own, Defined.antt, and Object.antt has their names too.
p = 'compiler/backend/runtime/specs/'
s = open(p + 'Object.antt').read()
start, end = s.index('pub record IsRuntime '), s.index('abbrev pub IsRuntimeWith')
open(p + 'Defined.antt', 'w').write(s[:start])
edit(p + 'Lib.antt', ('pub mod Inputs\n', 'pub mod Defined\npub mod Inputs\n'))
edit(p + 'MacObject.antt', ('from Rattle.runtime.specs.Object use', 'from Rattle.runtime.specs.Defined use'))
names = sorted(re.findall(r'^(?:abbrev pub|pub record) (\w+)', s[:start], re.M))
open(p + 'Object.antt', 'w').write(s[:s.index('from ')] + '''from Prim.Native.Nat use ℕ, ◌<◌, ◌^◌
from Rattle.object.specs.Object use Object
from Rattle.object.types use symbol-Symbol as Symbol
pub from Rattle.runtime.specs.Defined use
    ''' + ', '.join(names) + '''
from Rattle.runtime.specs.Library use AreListed, list_name
from Rattle.runtime.specs.MacObject use IsMacRuntime, runtime_names
from Rattle.runtime.specs.Routines use Hole
from RattleBehavior.Budget use RuntimeConfig
from RattleIntegers.Integer use pos
from std.Bool use Bool
from std.List use List, ◌++◌
from std.Path use ◌≡◌

pub record IsRuntime (wanted : ℕ → Bool) (main : Symbol) (defaults : RuntimeConfig) (reserve : ℕ)
    (object : Object) : Type 0 where
  pub ids : List ℕ
  pub holes : List Hole
  pub is_mac :
      IsMacRuntime wanted list_name main defaults.stack_size (pos reserve) ids holes object
  pub reserve_fits : reserve < 2 ^ 31
  pub counts_reserve : CountsReserve defaults reserve
  -- dyld binds a slot for each of these.
  pub are_listed : AreListed (runtime_names ++ is_mac.others)

''' + s[end:])
# The driver. A64 code uses no AVX-512, and the Mac's linker has no fact of its own about the file's form.
p = 'compiler/backend/codegen/'
edit(p + 'lemmas/Theorem.antt', ('HoldsForeign config.uses_avx512', 'HoldsForeign false'))
edit(p + 'src/linked.rt', ('HoldsForeign config.uses_avx512', 'HoldsForeign false'))
for it in ('Linked', 'Linked/LinkPieces'): edit(p + 'proofs/Answers/' + it + '.antt', ('linked.succeeds.0 (search rules), linked.format, ', 'linked.succeeds refl, '))
edit(p + 'proofs/Answers/Linked/LinkPieces.antt', ('from std.Logic use inl, inr\n', 'from std.Logic use inl, inr\nfrom std.Path use refl\n'))
edit(p + 'src/program.rt', ('#[total]\nfn hosted_reserve', '#[never_panics]\nfn hosted_reserve'))
edit(p + 'specs/Lemmas.antt', ('pub mod AnyClaim\n', ''))
os.remove(p + 'specs/Lemmas/AnyClaim.antt')
edit(p + 'BUILD.bazel', ('        "//compiler/backend/refinement/linux",\n', ''))
P
python3 "$w/rattle/bootstrap/proof-a64/runtime.py" "$PWD"
python3 "$w/rattle/bootstrap/proof-a64/whole.py" "$PWD"
# The projects of refinement/darwin mount the copies of these folders that darwin/check.py makes for the Mac. Here the
# folders are the Mac's themselves. Only recheck.sh reads these projects.
sed -i -E 's#build/(behavior|function|instances|threads)-darwin#compiler/backend/refinement/\1#' compiler/backend/refinement/darwin/{,lemmas/,order/}antt-project.json
mkdir -p "$out/rattle/build"
# Only what changed, so that the times of the rest stay.
rsync -rlpc --delete --exclude /build --exclude __pycache__ "$out/new/rattle/" "$out/rattle/"
[ -e "$out/rattle/build/call-table" ] || cp -R "$w/rattle/build/call-table" "$out/rattle/build/"
