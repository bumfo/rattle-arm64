#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# programs.py [PACKAGE:NAME | FILE.rt ...]: builds test programs of this repository with the A64 bootstrap
# backend, runs each on this Mac, and checks its status and output as its `program_test` in BUILD.bazel
# says, or, for a file, as its "//=" lines say, as in reference/tests. With no names it takes the list
# below. Run it with the GNU tools first on PATH and ANTT set, as
# bootstrap-darwin.sh does; SCRATCH names the folder to work in.
#
# As in reference/tests/run.sh, the programs become modules of one crate, built once. Its `main` runs
# the one that RATTLE_CASE names, and gives its result to `Termination::report`, since stage 0 only takes
# a `main` that returns a status. A test that needs a network, a processor feature, a signal or O3, or
# a crate beside std, is passed over.

import builtins, os, re, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
rattle = os.path.realpath(os.path.join(here, '..', '..', '..'))
scratch = os.path.realpath(os.environ.get('SCRATCH') or tempfile.mkdtemp())
os.makedirs(scratch, exist_ok=True)

default = [
    'bootstrap/darwin/tests/m2.rt',
    'tests/files:files',
    'tests/library/io:standard', 'tests/library/io:threads', 'tests/library/io:pipes',
    'tests/library/sync:sync', 'tests/library/locks:shared_guards',
    'tests/library/threads:atomics', 'tests/library/threads:detaching', 'tests/library/threads:handles',
    'tests/library/threads:locks', 'tests/library/threads:parking', 'tests/library/threads:lazy',
    'tests/library/threads:orphans', 'tests/library/threads:timeouts', 'tests/library/threads:turns',
    'tests/library/time:clocks', 'tests/library/time:seconds',
]

# Reads a BUILD.bazel as Python, keeping the arguments of each program_test.
def tests_of(package):
    found = {}
    def program_test(**arguments):
        found[arguments['name']] = arguments
    def ignored(*_, **__):
        return None
    with open(os.path.join(rattle, package, 'BUILD.bazel')) as f:
        code = f.read()
    # Every other rule that the file calls does nothing.
    names = {name: ignored for name in re.findall(r'\b([A-Za-z_]\w*)\(', code) if not hasattr(builtins, name)}
    names.update({'__builtins__': builtins, 'program_test': program_test, 'glob': lambda *_, **__: [],
                  'PANICKED': 132, 'OVERFLOWED': 133})
    exec(compile(code, package, 'exec'), names)
    return found

def passed_over(test):
    if test.get('loopback') or test.get('processor') or test.get('signal') or test.get('o3'):
        return 'needs what this run lacks'
    if set(test.get('deps', [])) - {'//library/std', '//library/core'}:
        return 'needs %s' % ', '.join(test['deps'])
    return None

labels = sys.argv[1:] or default
cases, outcomes = [], {}
for label in labels:
    if label.endswith('.rt'):
        with open(os.path.join(rattle, label)) as f:
            expected = re.findall(r'^//= (.*)$', f.read(), flags=re.M)
        cases.append((label, os.path.dirname(label), {'root': os.path.basename(label), 'expected': expected}))
        continue
    package, name = label.split(':')
    test = tests_of(package).get(name)
    reason = 'no program_test of that name' if test is None else passed_over(test)
    if reason:
        outcomes[label] = reason
    else:
        cases.append((label, package, test))

# The crate: a module for each program, and a main that picks one.
app = os.path.join(scratch, 'app')
os.makedirs(app, exist_ok=True)
for i, (label, package, test) in enumerate(cases):
    with open(os.path.join(rattle, package, test.get('root', 'src/main.rt'))) as f:
        text = f.read()
    text = re.sub(r'^fn main', 'pub fn main', text, flags=re.M)
    text = re.sub(r'\bcrate::', 'crate::case%d::' % i, text).replace('pub(crate)', 'pub(in crate::case%d)' % i)
    if re.search(r'^\s*mod \w+;', text, flags=re.M):
        outcomes[label] = 'has modules in other files, which this script does not copy'
    with open(os.path.join(app, 'case%d.rt' % i), 'w') as f:
        f.write(text)
crates, earlier = [], ''
for crate in ['core', 'os', 'access', 'heap', 'global', 'alloc', 'std']:
    crates.append('%s %s/library/%s/src/lib.rt%s\n' % (crate, rattle, crate, earlier))
    earlier += ' ' + crate
crates.append('app %s/main.rt os std\n' % app)
with open(os.path.join(scratch, 'crates'), 'w') as f:
    f.write(''.join(crates))

# Each case has a function of its own that calls its main, so that a refusal names the case.
def write_main(included):
    with open(os.path.join(app, 'main.rt'), 'w') as f:
        f.write(''.join('mod case%d;\n' % i for i in included))
        f.write('use std::process::{ExitCode, Termination};\n\n')
        # A file's main gives a status, as in reference/tests.
        for i in included:
            call = 'ExitCode::from(case%d::main())' if 'expected' in cases[i][2] else 'Termination::report(case%d::main())'
            f.write('fn run_case%d() -> ExitCode { %s }\n' % (i, call % i))
        f.write('\nfn main() -> ExitCode {\n'
                '    let mut which = 0usize;\n'
                '    match std::env::var_bytes(b"RATTLE_CASE") {\n'
                '        Some(digits) => { for &digit in digits { which = which * 10 + (digit - b\'0\') as usize; } }\n'
                '        None => return ExitCode::from(255),\n'
                '    }\n    match which {\n')
        f.write(''.join('        %d => run_case%d(),\n' % (i, i) for i in included))
        f.write('        _ => ExitCode::from(255),\n    }\n}\n')

def build():
    program = os.path.join(scratch, 'program')
    if os.path.exists(program):
        os.remove(program)
    # Stage 0 goes on from the steps in WORK, which hold the last crate's. With RESUME set, the first
    # build goes on from them, for a crate that hasn't changed since.
    work = os.path.join(scratch, 'work')
    if not os.environ.pop('RESUME', None):
        shutil.rmtree(work, ignore_errors=True)
    environment = dict(os.environ, BOOTSTRAP_TARGET='a64', WORK=work)
    with open(os.path.join(scratch, 'build.log'), 'w') as log:
        built = subprocess.run([os.path.join(rattle, 'reference', 'stage0', 'stage0.sh'), '--unproved', 'crates',
                                'image'], cwd=scratch, env=environment, stdout=log, stderr=log)
        if built.returncode == 0:
            built = subprocess.run([os.path.join(rattle, 'bootstrap', 'darwin', 'link-image.sh'), 'image',
                                    'program'], cwd=scratch, stdout=log, stderr=log)
    return built.returncode == 0

# Stage 0 refuses some programs, and a program that needs what it refuses can't be built. Those are
# left out, and the crate is built again.
# LEAVE_OUT lists the numbers of cases that an earlier run left out, so that RESUME finds the same crate.
left_out = [int(i) for i in os.environ.get('LEAVE_OUT', '').split()]
for i in left_out:
    outcomes[cases[i][0]] = 'left out, as LEAVE_OUT asks'
included = [i for i, (label, _, _) in enumerate(cases) if label not in outcomes]
while True:
    write_main(included)
    if build():
        break
    with open(os.path.join(scratch, 'work', 'skipped')) as f:
        refusals = f.read()
    refused = {}
    for case, what in re.findall(r' app::(?:run_)?case(\d+)(\S*: [^\n]*)', refusals):
        if int(case) in included:
            refused.setdefault(int(case), []).append(what.lstrip(':'))
    if not refused:
        sys.exit('not built: see %s/build.log' % scratch)
    for case, reasons in refused.items():
        outcomes[cases[case][0]] = 'stage 0 refuses ' + '; '.join(reasons)
        included.remove(case)
program = os.path.join(scratch, 'program')

# Stage 0 skips what it refuses, so a case could pass without the item that it is about.
skipped = open(os.path.join(scratch, 'work', 'skipped')).read()

def run(i, package, test):
    folder = tempfile.mkdtemp()
    arguments = test.get('arguments') or [folder]
    variables = dict(os.environ, RATTLE_CASE=str(i), **test.get('variables', {}))
    given = open(os.path.join(rattle, package, test['input'])) if test.get('input') else subprocess.DEVNULL
    try:
        ran = subprocess.run([program] + arguments, cwd=folder, env=variables, stdin=given,
                             capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return 'took more than 120 s'
    problems = []
    status = ran.returncode if ran.returncode >= 0 else 128 - ran.returncode
    if 'expected' in test:
        found = ran.stdout.decode(errors='replace') + 'returns %d' % status
        if re.sub(r'\s', '', found) != re.sub(r'\s', '', ''.join(test['expected'])):
            problems.append('printed and returned %r, not %r' % (found, '\n'.join(test['expected'])))
        test = dict(test, status=status)
    if status != test.get('status', 0):
        problems.append('returned %d, not %d' % (status, test.get('status', 0)))
    if test.get('output'):
        with open(os.path.join(rattle, package, test['output']), 'rb') as f:
            wanted = f.read()
        if ran.stdout != wanted:
            found = os.path.join(scratch, 'case%d.stdout' % i)
            with open(found, 'wb') as f:
                f.write(ran.stdout)
            problems.append('printed other output: diff %s %s/%s' % (found, package, test['output']))
    if problems and ran.stderr:
        problems.append('stderr: ' + ran.stderr.decode(errors='replace')[-500:])
    refused = re.findall(r' app::case%d::(\S+: [^\n]*)' % i, skipped)
    if refused:
        problems.append('stage 0 skipped ' + '; '.join(refused))
    return '; '.join(problems) or None

for i in included:
    outcomes[cases[i][0]] = run(i, cases[i][1], cases[i][2])

failed = 0
for label in labels:
    problem = outcomes[label]
    print('%-45s %s' % (label, 'ok' if problem is None else problem))
    failed += problem is not None
print('%d of %d programs fail' % (failed, len(labels)))
sys.exit(1 if failed else 0)
