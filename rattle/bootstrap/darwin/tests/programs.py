#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# programs.py [PACKAGE:NAME | FILE.rt ...]: builds test programs of this repository with the A64 bootstrap
# backend, runs each on this Mac, and checks its status and output as its `program_test` in BUILD.bazel
# says, or, for a file, as its "//=" lines say, as in reference/tests. With no names it takes the list
# below. Run it with the GNU tools first on PATH and ANTT set, as
# bootstrap-darwin.sh does; SCRATCH names the folder to work in.
#
# With RATTLE set to a compiler, that compiler builds them instead, with the native code generator
# (`--target aarch64-darwin`) and with std for macOS (library/darwin). It keeps the library's files in
# SCRATCH, and builds them again only with FRESH set. Without RATTLE, std is the one for Linux.
#
# As in reference/tests/run.sh, the programs become modules of one crate, built once. Its `main` runs
# the one that RATTLE_CASE names, and gives its result to `Termination::report`, since stage 0 only takes
# a `main` that returns a status. A test that needs a network, a processor feature, a signal or O3, or
# a crate beside std, is passed over. A case with a global allocator is built alone.

import builtins, os, re, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
rattle = os.path.realpath(os.path.join(here, '..', '..', '..'))
scratch = os.path.realpath(os.environ.get('SCRATCH') or tempfile.mkdtemp())
os.makedirs(scratch, exist_ok=True)

default = [
    'bootstrap/darwin/tests/m2.rt', *(['bootstrap/darwin/tests/m3s.rt'] if os.environ.get('RATTLE') else []),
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

# The file of a test's root module. With no `root`, it is src/main.rs or src/main.rt, as in
# bazel/rules.bzl.
def root_of(test, package):
    if 'root' in test:
        return test['root']
    found = [name for name in ['src/main.rs', 'src/main.rt'] if os.path.exists(os.path.join(rattle, package, name))]
    return found[0] if found else 'src/main.rt'

# These can't pass with std for macOS. m3s.rt has what they test, with macOS's numbers.
for_linux = {
    'library/std/tests/system/refused_flags:refused_flags': "has Linux's numbers for flags",
    'tests/buffer_lists/offsets:offsets': 'writes with flags that macOS lacks',
    'tests/library/io:streams': "has Linux's number for an error",
    'tests/library/io:unknown_codes': "has numbers that aren't Linux's errors, but are macOS's",
    'tests/library/paths:flags': "has Linux's numbers for flags",
    'tests/library/paths:tree': "has a file name that isn't UTF-8, which APFS refuses",
    'tests/library/process:variables': "prints Linux's name and x86-64's",
}

def passed_over(test, package, named):
    if test.get('loopback') or test.get('processor') or test.get('signal') or test.get('o3'):
        return 'needs what this run lacks'
    if 'manual' in test.get('tags', []) and not named:
        return 'runs only when named, as in Bazel'
    settings = [name for name in ['ulimits', 'stack_size', 'table_space', 'cc_deps'] if name in test]
    if settings:
        return 'needs settings that this script does not make: ' + ', '.join(settings)
    if set(test.get('deps', [])) - {'//library/std', '//library/core'}:
        return 'needs %s' % ', '.join(test['deps'])
    if test.get('crate_env') or test.get('crate_edition'):
        return 'needs a crate of its own, for its crate_env or crate_edition'
    try:
        with open(os.path.join(rattle, package, root_of(test, package))) as f:
            text = f.read()
    except OSError:
        return 'has no root file'
    if re.search(r'\basm fn\b|\basm!', text):
        return 'has x86-64 assembly'
    if re.search(r'extern\s+"C"', text):
        return 'calls foreign code, which needs --image'
    if os.environ.get('RATTLE'):
        if re.search(r'\bos::linux\b|\bos::unix::net\b|\bnet::dns\b|\b(Tcp|Udp|Unix)(Listener|Stream|Socket|Datagram)\b', text):
            return 'needs sockets, signals or calls of Linux, which std for macOS leaves out'
        return for_linux.get('%s:%s' % (package, test['name']))
    return None

given = sys.argv[1:] or default
labels, cases, outcomes = [], [], {}
for label in given:
    if label.endswith('.rt'):
        labels.append(label)
        with open(os.path.join(rattle, label)) as f:
            expected = re.findall(r'^//= (.*)$', f.read(), flags=re.M)
        cases.append((label, os.path.dirname(label), {'root': os.path.basename(label), 'expected': expected}))
        continue
    # A package alone stands for each of its tests.
    package, _, only = label.partition(':')
    found = tests_of(package)
    for name in [only] if only else sorted(found):
        whole = '%s:%s' % (package, name)
        if whole in labels:
            continue
        labels.append(whole)
        test = found.get(name)
        reason = 'no program_test of that name' if test is None else passed_over(test, package, bool(only))
        if test and reason:
            outcomes[whole] = 'passed over: ' + reason
        elif reason:
            outcomes[whole] = reason
        else:
            cases.append((whole, package, test))

# The crate: a module for each program, and a main that picks one.
app = os.path.join(scratch, 'app')
os.makedirs(app, exist_ok=True)
for old in os.listdir(app):
    if re.fullmatch(r'case\d+\.r[st]', old):
        os.remove(os.path.join(app, old))
    elif re.fullmatch(r'case\d+', old):
        shutil.rmtree(os.path.join(app, old))

# A case's paths start at its module.
def rewrite(text, i):
    text = re.sub(r'\bcrate::', 'crate::case%d::' % i, text)
    return text.replace('pub(crate)', 'pub(in crate::case%d)' % i)

# Copies the file of the module `name` declared in FOLDER's root, and the folder of its own modules, to
# TO. It returns whether it found the file.
def copy_module(folder, name, to, i):
    for file, folder_of_its_modules in [(name + '.rt', name), (name + '.rs', name),
                                        (os.path.join(name, 'mod.rt'), name), (os.path.join(name, 'mod.rs'), name)]:
        if os.path.isfile(os.path.join(folder, file)):
            break
    else:
        return False
    below = os.path.join(folder, folder_of_its_modules)
    files = [file] + ([os.path.join(folder_of_its_modules, os.path.relpath(os.path.join(at, other), below))
                       for at, _, others in os.walk(below) for other in others if re.search(r'\.r[st]$', other)]
                      if os.path.isdir(below) else [])
    for each in set(files):
        os.makedirs(os.path.dirname(os.path.join(to, each)), exist_ok=True)
        with open(os.path.join(folder, each)) as f:
            text = rewrite(f.read(), i)
        with open(os.path.join(to, each), 'w') as f:
            f.write(text)
    return True

# A case keeps its file's extension, since a `.rs` file is read in the Rust dialect.
extensions = {}
for i, (label, package, test) in enumerate(cases):
    root = root_of(test, package)
    extensions[i] = os.path.splitext(root)[1]
    with open(os.path.join(rattle, package, root)) as f:
        text = f.read()
    text = re.sub(r'^fn main', 'pub fn main', text, flags=re.M)
    text = rewrite(text, i)
    folder = os.path.dirname(os.path.join(rattle, package, root))
    for module in re.findall(r'^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(?:r#)?(\w+)\s*;', text, flags=re.M):
        if not copy_module(folder, module, os.path.join(app, 'case%d' % i), i):
            outcomes[label] = 'has a module `%s` whose file this script does not find' % module
    # A main may return a status, perhaps through an alias, or not return.
    returns = re.search(r'^pub fn main(<[^>]*>)?\(\)\s*->\s*(!|\w+)', text, flags=re.M)
    if returns:
        kind = dict(re.findall(r'^type (\w+) = (\w+);', text, flags=re.M)).get(returns.group(2), returns.group(2))
        test['returns_status'] = kind == 'u8'
        test['diverges'] = kind == '!'
    if re.search(r'#\[global_allocator\]', text):
        test['allocates'] = True
    # Bazel runs a test at the repository's root, where it finds such a file.
    if re.search(r'"(library|tests)/', text):
        test['reads_repository'] = True
    # Only a crate takes these marks. They are claims for the prover, which an unproved build doesn't
    # check, so a case can do without them.
    text = re.sub(r'^#!\[(total|never_panics)\]\n', '', text, flags=re.M)
    # The crate is in the Rust dialect, as many tests' own crates are, which makes it unconfined by
    # default: what may print, and how a panic reads, depend on that. A case that picks no dialect
    # stays in Rattle's.
    if os.environ.get('RATTLE') and extensions[i] == '.rt' and '#![dialect(' not in text:
        text = '#![dialect(Rattle)]\n' + text
    with open(os.path.join(app, 'case%d%s' % (i, extensions[i])), 'w') as f:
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
        if os.environ.get('RATTLE'):
            f.write('#![dialect(Rust)]\n')
        f.write(''.join('mod case%d;\n' % i for i in included))
        f.write('use std::process::{ExitCode, Termination};\n\n')
        # A file's main gives a status, as in reference/tests.
        for i in included:
            gives_status = 'expected' in cases[i][2] or cases[i][2].get('returns_status')
            call = 'ExitCode::from(case%d::main())' if gives_status else 'Termination::report(case%d::main())'
            if cases[i][2].get('diverges'):
                call = 'case%d::main()'
            f.write('fn run_case%d() -> ExitCode { %s }\n' % (i, call % i))
        f.write('\nfn main() -> ExitCode {\n'
                '    let mut which = 0usize;\n'
                '    match std::env::var_bytes(b"RATTLE_CASE") {\n'
                '        Some(digits) => { for &digit in digits { which = which * 10 + (digit - b\'0\') as usize; } }\n'
                '        None => return ExitCode::from(255),\n'
                '    }\n    match which {\n')
        f.write(''.join('        %d => run_case%d(),\n' % (i, i) for i in included))
        f.write('        _ => ExitCode::from(255),\n    }\n}\n')

library = ['core', 'os', 'access', 'heap', 'global', 'alloc', 'std']

# std for macOS is made of upstream's.
def root_of_library(crate):
    if crate != 'std':
        return '%s/library/%s/src/lib.rt' % (rattle, crate)
    subprocess.run([os.path.join(rattle, 'library', 'darwin', 'make-std.sh')], check=True)
    return os.path.join(rattle, 'build', 'library', 'darwin', 'std', 'src', 'lib.rt')

# The compiler's steps for one crate, given the crates that it uses.
def compile_crate(log, name, root, uses):
    out = os.path.join(scratch, 'rattle')
    options = ['--library-crates', ','.join(library), '--crate-name', name]
    for used in uses:
        options += ['--interface', os.path.join(out, used + '.interface'),
                    '--codegen-interface', os.path.join(out, used + '.codegen-interface')]
    for step, more in [('interface', []), ('codegen-interface', []), ('object', ['--baseline'])]:
        file = os.path.join(out, '%s.%s' % (name, step))
        ran = subprocess.run([os.environ['RATTLE'], step, '--target', 'aarch64-darwin', '--output', file]
                             + more + options + [root],
                             stdout=log, stderr=log)
        if ran.returncode != 0:
            return False
    return True

def build_with_compiler(log):
    out = os.path.join(scratch, 'rattle')
    os.makedirs(out, exist_ok=True)
    for i, crate in enumerate(library):
        if os.environ.get('FRESH') or not os.path.exists(os.path.join(out, crate + '.object')):
            if not compile_crate(log, crate, root_of_library(crate), library[:i]):
                return False
    if not compile_crate(log, 'app', os.path.join(app, 'main.rt'), library):
        return False
    objects = [os.path.join(out, crate + '.object') for crate in library + ['app']]
    image = os.path.join(scratch, 'image')
    ran = subprocess.run([os.environ['RATTLE'], 'link', '--unproved', '--target', 'aarch64-darwin',
                          '--library-crates', ','.join(library), '--crate-name', 'app', '--output', image]
                         + objects, stdout=log, stderr=log)
    return ran.returncode == 0

def build():
    program = os.path.join(scratch, 'program')
    if os.path.exists(program):
        os.remove(program)
    if os.environ.get('RATTLE'):
        with open(os.path.join(scratch, 'build.log'), 'w') as log:
            built = build_with_compiler(log)
            if built:
                built = subprocess.run([os.path.join(rattle, 'bootstrap', 'darwin', 'link-image.sh'),
                                        os.path.join(scratch, 'image'), program],
                                       stdout=log, stderr=log).returncode == 0
        return built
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
# A global allocator would be every case's, so a case that has one is built alone, after the others.
alone = [i for i in included if cases[i][2].get('allocates')] if len(included) > 1 else []
included = [i for i in included if i not in alone]
while included:
    write_main(included)
    if build():
        break
    if os.environ.get('RATTLE'):
        # The compiler names the files of the cases that it refuses.
        with open(os.path.join(scratch, 'build.log')) as f:
            log = f.read()
        refused = sorted({int(i) for i in re.findall(r'app/case(\d+)\.r[st]:\d+', log)} & set(included))
        if not refused:
            sys.exit('not built: see %s/build.log' % scratch)
        for case in refused:
            first = re.search(r'error: ([^\n]*)\n\s*--> [^\n]*app/case%d\.r[st]' % case, log)
            outcomes[cases[case][0]] = 'refused: ' + (first.group(1) if first else 'see build.log')
            included.remove(case)
        continue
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
skipped = '' if os.environ.get('RATTLE') or not included else open(os.path.join(scratch, 'work', 'skipped')).read()

def run(i, package, test):
    folder = tempfile.mkdtemp()
    arguments = test.get('arguments') or [folder]
    variables = dict(os.environ, RATTLE_CASE=str(i), **test.get('variables', {}))
    given = open(os.path.join(rattle, package, test['input'])) if test.get('input') else subprocess.DEVNULL
    # Standard output is a file, as in tests/defs.bzl, so that a program may seek in it.
    with tempfile.TemporaryFile() as output:
        try:
            ran = subprocess.run([program] + arguments, cwd=rattle if test.get('reads_repository') else folder, env=variables, stdin=given,
                                 stdout=output, stderr=subprocess.PIPE, timeout=120)
        except subprocess.TimeoutExpired:
            return 'took more than 120 s'
        output.seek(0)
        ran.stdout = output.read()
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

# This script again, for one case, in a folder of its own that starts with the library's files.
def run_alone(label, folder):
    if os.environ.get('RATTLE') and os.path.isdir(os.path.join(scratch, 'rattle')):
        os.makedirs(os.path.join(folder, 'rattle'), exist_ok=True)
        for name in os.listdir(os.path.join(scratch, 'rattle')):
            if name.split('.')[0] in library:
                shutil.copy(os.path.join(scratch, 'rattle', name), os.path.join(folder, 'rattle', name))
    ran = subprocess.run([sys.executable, os.path.realpath(__file__), label], env=dict(os.environ, SCRATCH=folder),
                         capture_output=True, text=True)
    for line in ran.stdout.splitlines():
        if line.startswith(label + ' '):
            found = line[len(label):].strip()
            return None if found == 'ok' else found
    return 'not built alone: see %s' % folder

for i in alone:
    outcomes[cases[i][0]] = run_alone(cases[i][0], os.path.join(scratch, 'alone%d' % i))

failed, passed = 0, 0
for label in labels:
    problem = outcomes[label]
    print('%-45s %s' % (label, 'ok' if problem is None else problem))
    if problem and problem.startswith('passed over: '):
        passed += 1
    else:
        failed += problem is not None
print('%d of %d programs fail, and %d are passed over' % (failed, len(labels), passed))
sys.exit(1 if failed else 0)
