#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# fetch-held-out.py [TREE]: gets the held-out programs of run.py, which are measured but never tuned on. TREE is the
# folder `rattle` of a repository, by default the one that this script is in. They go to TREE/build/held-out, so they
# have labels like //build/held-out/kernel.
#
# They are of RattleProof, a study of Rattle by Strategic Agentic Acceleration (Apache-2.0), at a pinned commit:
#   kernel   benchmarks/track-a-same-source: compression, trees, graphs, 128-bit arithmetic and an interpreter, unchanged
#   gate     policy-gate/rattle: rules matched against requests, without its proofs, and the requests of its results
# Nothing is sent but the request for that commit.

import os, shutil, subprocess, sys, tempfile

SOURCE, COMMIT = 'https://gitlab.com/rattleproof/rattleproof.git', '64c30477dbda54ea35cde98f0a38a266806daada'
FILES = {
    'LICENSE': 'LICENSE', 'NOTICE': 'NOTICE',
    **{'benchmarks/track-a-same-source/src/%s.rs' % it: 'kernel/src/%s.rs' % it for it in ('main', 'graph', 'lz77', 'machine', 'rng')},
    'policy-gate/rattle/src/lib.rt': 'gate/src/lib.rt',
    'policy-gate/rattle/cli/src/main.rt': 'gate/cli/src/main.rt',
    'benchmarks/results/goep-rp-002/track-c-rattle/output/workload.txt': 'gate/workload.txt',
}
RULE = 'load("//bazel:rules.bzl", "%s")\n\n%s(\n    name = "%s",\n    proved = False,\n%s    deps = [%s],\n)\n'
WHOLE = '    whole_program = True,\n'
STD = '"//library/std"'
RULES = {
    'kernel': RULE % ('rattle_binary', 'rattle_binary', 'kernel', WHOLE, STD),
    'gate': RULE % ('rattle_library', 'rattle_library', 'policy_gate_lib', '', STD),
    'gate/cli': RULE % ('rattle_binary', 'rattle_binary', 'gate', WHOLE, '"//build/held-out/gate:policy_gate_lib", ' + STD),
}

here = os.path.dirname(os.path.realpath(__file__))
if len(sys.argv) > 2 or sys.argv[1:2] and sys.argv[1].startswith('-'):
    sys.exit('usage: fetch-held-out.py [TREE]')
folder = os.path.join(os.path.realpath(sys.argv[1] if len(sys.argv) == 2 else os.path.join(here, '..', '..', '..')), 'build/held-out')

def git(*words):
    subprocess.run(['git', '-C', work, *words], check=True)

with tempfile.TemporaryDirectory() as work:
    git('init', '--quiet')
    # git checks the commit's own hash, and with it each file.
    git('fetch', '--quiet', '--depth', '1', SOURCE, COMMIT)
    git('-c', 'advice.detachedHead=false', 'checkout', '--quiet', COMMIT)
    for source, target in FILES.items():
        path = os.path.join(folder, target)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(os.path.join(work, source), path)
for package, text in RULES.items():
    with open(os.path.join(folder, package, 'BUILD.bazel'), 'w') as file:
        file.write(text)
print('the held-out programs are in ' + folder)
