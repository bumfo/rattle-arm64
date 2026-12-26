#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# programs.py [--level LEVEL] [PACKAGE:NAME | FILE.rt ...]: builds test programs of this repository with the A64 bootstrap
# backend, runs each on this Mac, and checks its status and output as its `program_test` in BUILD.bazel
# says, or, for a file, as its "//=" lines say, as in reference/tests. With no names it takes the list
# below. Run it with the GNU tools first on PATH and ANTT set, as
# bootstrap-darwin.sh does; SCRATCH names the folder to work in.
#
# With RATTLE set to a compiler, that compiler builds them instead, with the native code generator
# (`--target aarch64-darwin`) and with std for macOS (library/darwin). It keeps the library's files in
# SCRATCH, and builds them again only with FRESH set. Without RATTLE, std is the one for Linux.
#
# LEVEL is baseline (the default), dev or o3, and the last two need RATTLE. All crates are then built at that
# level, the library's too. A generator that declines a function leaves it to the baseline, so a test may pass
# without it: the last lines say how many functions it compiled, and why it declined others.
#
# As in reference/tests/run.sh, the programs become modules of one crate, built once. Its `main` runs
# the one that RATTLE_CASE names, and gives its result to `Termination::report`, since stage 0 only takes
# a `main` that returns a status. A test that needs a network, a processor feature, a signal or O3, or
# with stage 0 a crate beside std, is passed over. A case with a global allocator is built alone. With
# RATTLE, so is one that calls C, uses other crates than the library's, or fails in the shared crate: it is
# built as the crate that it is in Bazel, with the C files of its `cc_deps`.

import builtins, collections, os, pathlib, re, shutil, signal, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
rattle = os.path.realpath(os.path.join(here, '..', '..', '..'))
scratch = os.path.realpath(os.environ.get('SCRATCH') or tempfile.mkdtemp())
os.makedirs(scratch, exist_ok=True)
words, level = sys.argv[1:], 'baseline'
if words[:1] == ['--level']:
    level, words = (words + [''])[1], words[2:]
    if level not in ('baseline', 'dev', 'o3') or level != 'baseline' and not os.environ.get('RATTLE'):
        sys.exit('usage: programs.py [--level baseline|dev|o3] [PACKAGE:NAME | FILE.rt ...], with RATTLE set for dev and o3')

default = [
    'bootstrap/darwin/tests/m2.rt',
    *(['bootstrap/darwin/tests/%s.rt' % it for it in ('m3s', 'races', 'atomics', 'frames', 'conditions', 'moves', 'casts', 'ways', 'large', 'offsets', 'shared', 'ends', 'tables', 'growth', 'growth_with_c')] if os.environ.get('RATTLE') else []),
    'tests/files:files',
    'tests/library/io:standard', 'tests/library/io:threads', 'tests/library/io:pipes',
    'tests/library/sync:sync', 'tests/library/locks:shared_guards',
    'tests/library/threads:atomics', 'tests/library/threads:detaching', 'tests/library/threads:handles',
    'tests/library/threads:locks', 'tests/library/threads:parking', 'tests/library/threads:lazy',
    'tests/library/threads:orphans', 'tests/library/threads:timeouts', 'tests/library/threads:turns',
    'tests/library/time:clocks', 'tests/library/time:seconds',
]

# Reads a BUILD.bazel as Python, keeping the arguments of each program_test, rattle_library and rattle_binary.
# `c_files` becomes the C files that one links with. compiler/typeck/tests/defs.bzl has another program_test, which runs
# the `program` that a rattle_binary makes: `package` is where that is.
def rules_of(package):
    found, crates, libraries, binaries = {}, {}, {}, {}
    def program_test(**arguments):
        found[arguments['name']] = arguments
    def rattle_library(**arguments):
        crates[arguments['name']] = arguments
    def rattle_binary(**arguments):
        binaries[arguments['name']] = arguments
    def files_like(patterns, **_):
        top = pathlib.Path(rattle, package)
        return sorted({str(it.relative_to(top)) for pattern in patterns for it in top.glob(pattern) if it.is_file()})
    def cc_library(**arguments):
        libraries[':' + arguments['name']] = arguments.get('srcs', [])
    def ignored(*_, **__):
        return None
    with open(os.path.join(rattle, package, 'BUILD.bazel')) as f:
        code = f.read()
    # Every other rule that the file calls does nothing.
    names = {name: ignored for name in re.findall(r'\b([A-Za-z_]\w*)\(', code) if not hasattr(builtins, name)}
    names.update({'__builtins__': builtins, 'program_test': program_test, 'rattle_library': rattle_library,
                  'rattle_binary': rattle_binary, 'runfile': lambda path: os.path.join(rattle, path),
                  'cc_library': cc_library, 'glob': files_like,
                  'PANICKED': 132, 'OVERFLOWED': 133})
    exec(compile(code, package, 'exec'), names)
    for name, test in found.items():
        if 'program' in test:
            at, _, binary = test['program'].removeprefix('//').partition(':')
            made = rules_of(at)[2][binary] if test['program'].startswith('//') else binaries[binary]
            found[name] = dict(made, name=name, arguments=test['args'], package=at or package)
    for test in [*found.values(), *crates.values()]:
        if all(library in libraries for library in test.get('cc_deps') or []):
            test['c_files'] = [os.path.join(package, file) for library in test.get('cc_deps') or []
                               for file in libraries[library] if file.endswith('.c')]
    return found, crates, binaries

def tests_of(package):
    return rules_of(package)[0]

library = ['core', 'os', 'access', 'heap', 'global', 'alloc', 'std']

# Has a crate that this script can't build.
class Unbuilt(Exception):
    pass

# Whether code has x86-64 assembly. The compiler's own crates name it in comments and messages.
def has_assembly(text):
    return re.search(r'^[^"/]*\basm( fn\b|!)', text, flags=re.M)

# The crates beside the library's seven that a test or crate in PACKAGE uses, each after those it uses.
def crates_below(package, deps, found=None):
    found = {} if found is None else found
    for dep in deps:
        at, _, name = dep.removeprefix('//').partition(':')
        at = at if dep.startswith('//') else package
        name = name or os.path.basename(at)
        if at == 'library/' + name and name in library or name in found:
            continue
        crate = rules_of(at)[1].get(name) if os.path.exists(os.path.join(rattle, at, 'BUILD.bazel')) else None
        if not crate:
            raise Unbuilt(dep)
        roots = [file for file in [crate.get('root'), 'src/lib.rt', 'src/lib.rs'] if file]
        roots = [file for file in roots if os.path.exists(os.path.join(rattle, at, file))]
        if not roots or 'rust_deps' in crate or crate.get('cc_deps') and 'c_files' not in crate:
            raise Unbuilt(dep)
        folder = os.path.dirname(os.path.join(rattle, at, roots[0]))
        for where, _, files in os.walk(folder):
            for file in files:
                if re.search(r'\.r[st]$', file) and has_assembly(open(os.path.join(where, file)).read()):
                    raise Unbuilt(dep + ', which has x86-64 assembly')
        crates_below(at, crate.get('deps', []), found)
        found[name] = dict(crate, root=os.path.join(rattle, at, roots[0]))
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
    'tests/buffer_lists:buffer_lists': 'wants 0 for a list of no buffers, which macOS refuses',
    'tests/buffer_lists/offsets:offsets': 'writes with flags that macOS lacks',
    'tests/ffi/environment:cleared': 'calls clearenv, which macOS lacks',
    'tests/ffi/environment:replaced': 'calls clearenv, which macOS lacks',
    'tests/library/io:streams': "has Linux's number for an error",
    'tests/library/io:unknown_codes': "has numbers that aren't Linux's errors, but are macOS's",
    'tests/library/paths:flags': "has Linux's numbers for flags",
    'tests/library/paths:tree': "has a file name that isn't UTF-8, which APFS refuses",
    'tests/library/process:variables': "prints Linux's name and x86-64's",
}

# Upstream runs these only at the other levels.
not_at_o3 = {
    'tests/ffi/reserve:reserve': 'recurses without end, which O3 makes a loop (compiler/backend/passes/recursion)',
}

def passed_over(test, package, named):
    if level == 'o3' and '%s:%s' % (package, test['name']) in not_at_o3:
        return not_at_o3['%s:%s' % (package, test['name'])]
    if test.get('loopback') or test.get('processor') or test.get('signal') or test.get('o3') and level != 'o3':
        return 'needs what this run lacks'
    if 'manual' in test.get('tags', []) and not named:
        return 'runs only when named, as in Bazel'
    settings = [name for name in ['ulimits', 'stack_size', 'table_space', 'foreign_stack', 'rust_deps'] if name in test]
    # This is what Bazel sets for a test that names none, and what the runtime takes on macOS.
    if test.get('ulimits') == ['-s 8192']:
        settings.remove('ulimits')
    if test.get('input') and not os.path.exists(os.path.join(rattle, package, test['input'])):
        settings.append('an input that Bazel generates')
    if 'cc_deps' in test and not (os.environ.get('RATTLE') and 'c_files' in test):
        settings.append('cc_deps')
    if settings:
        return 'needs settings that this script does not make: ' + ', '.join(settings)
    if not os.environ.get('RATTLE') and set(test.get('deps', [])) - {'//library/std', '//library/core'}:
        return 'needs %s' % ', '.join(test['deps'])
    try:
        test['crates'] = crates_below(package, test.get('deps', []))
    except Unbuilt as error:
        return 'needs %s' % error
    if (test.get('crate_env') or test.get('crate_edition')) and not os.environ.get('RATTLE'):
        return 'needs a crate of its own, for its crate_env or crate_edition'
    try:
        with open(os.path.join(rattle, package, root_of(test, package))) as f:
            text = f.read()
    except OSError:
        return 'has no root file'
    if has_assembly(text):
        return 'has x86-64 assembly'
    if re.search(r'extern\s+"C"', text) and not os.environ.get('RATTLE'):
        return 'calls foreign code, which stage 0 leaves out'
    if re.search(r'extern\s+"C"\s+fn\s+\w', text):
        return 'has a function for C to call, which AArch64 code leaves out'
    if os.environ.get('RATTLE'):
        if re.search(r'\bos::linux\b|\bos::unix::net\b|\bnet::dns\b|\b(Tcp|Udp|Unix)(Listener|Stream|Socket|Datagram)\b', text):
            return 'needs sockets, signals or calls of Linux, which std for macOS leaves out'
        return for_linux.get('%s:%s' % (package, test['name']))
    return None

given = words or default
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
        own = (test or {}).get('package', package)
        reason = 'no program_test of that name' if test is None else passed_over(test, own, bool(only))
        if test and reason:
            outcomes[whole] = 'passed over: ' + reason
        elif reason:
            outcomes[whole] = reason
        else:
            cases.append((whole, own, test))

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
    # C's names are the whole program's, and the rest are a crate's.
    if test.get('c_files') or test.get('crates') or test.get('crate_env') or test.get('crate_edition') or re.search(r'extern\s+"C"', text):
        test['needs_crate'] = True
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

# std for macOS is made of upstream's.
def root_of_library(crate):
    if crate != 'std':
        return '%s/library/%s/src/lib.rt' % (rattle, crate)
    subprocess.run([os.path.join(rattle, 'library', 'darwin', 'make-std.sh')], check=True)
    return os.path.join(rattle, 'build', 'library', 'darwin', 'std', 'src', 'lib.rt')

# Where the compiler's files go. Each level has a folder, since the library's files are kept.
out = os.path.join(scratch, 'rattle' if level == 'baseline' else 'rattle-' + level)

# For each crate, by its root's file: its name, how many functions the level's generator declined, how many there
# are, and the reasons.
counts = {}

# The compiler's steps for one crate, given the crates that it uses.
def compile_crate(log, name, root, uses, settings={}):
    options = ['--library-crates', ','.join(library), '--crate-name', name]
    for variable, value in settings.get('crate_env', {}).items():
        options += ['--env', '%s/%s=%s' % (name, variable, value)]
    for feature in settings.get('crate_features', []):
        options += ['--feature', '%s/%s' % (name, feature)]
    if not settings.get('debug_assertions', True):
        options += ['--no-debug-assertions', name]
    if settings.get('crate_edition'):
        options += ['--edition', '%s/%s' % (name, settings['crate_edition'])]
    for used in uses:
        options += ['--interface', os.path.join(out, used + '.interface'),
                    '--codegen-interface', os.path.join(out, used + '.codegen-interface')]
    def path(crate, step):
        return os.path.join(out, '%s.%s' % (crate, step))
    steps = [('interface', options + [root]), ('codegen-interface', options + [root])]
    if level == 'baseline':
        steps.append(('object', ['--baseline'] + options + [root]))
    else:
        # As in bazel/rules.bzl: a dev build reads what the crates below export, and one at O3 all of their bodies.
        steps.append(('bodies', ['--export-output', path(name, 'rtg')] + options + [root]))
        steps.append(('object', (['-O3'] if level == 'o3' else []) + ['--notes'] + options[:4] + [path(name, 'bodies')]
                      + [path(used, 'bodies' if level == 'o3' else 'rtg') for used in uses]))
    for step, more in steps:
        ran = subprocess.run([os.environ['RATTLE'], step, '--target', 'aarch64-darwin', '--output', path(name, step)] + more,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        text = ran.stdout.decode(errors='replace')
        log.write(text)
        log.flush()
        if ran.returncode != 0:
            return False
        found = re.search(r'(\d+) of (\d+) functions are left to the baseline generator', text)
        if found:
            reasons = re.findall(r'is left to the baseline generator \((.*)\)$', text, flags=re.M)
            counts[root] = (name, int(found.group(1)), int(found.group(2)), collections.Counter(reasons))
    return True

# Writes SCRATCH/image, of a crate with `main` and those crates that it uses beside the library's.
def build_with_compiler(log, name, root, crates, settings={}):
    os.makedirs(out, exist_ok=True)
    for i, crate in enumerate(library):
        if os.environ.get('FRESH') or not os.path.exists(os.path.join(out, crate + '.object')):
            if not compile_crate(log, crate, root_of_library(crate), library[:i]):
                return False
    used = list(library)
    for below, crate in crates.items():
        if not compile_crate(log, below, crate['root'], used, crate):
            return False
        used.append(below)
    if not compile_crate(log, name, root, used, settings):
        return False
    objects = [os.path.join(out, crate + '.object') for crate in used + [name]]
    image = os.path.join(scratch, 'image')
    ran = subprocess.run([os.environ['RATTLE'], 'link', '--unproved', '--target', 'aarch64-darwin',
                          '--library-crates', ','.join(library), '--crate-name', name, '--output', image]
                         + objects, stdout=log, stderr=log)
    return ran.returncode == 0

# Without optimization, as Bazel compiles them by default.
def compile_c(log, files):
    objects = []
    for file in sorted(set(files)):
        objects.append(os.path.join(scratch, 'c%d.o' % len(objects)))
        subprocess.run(['clang', '-arch', 'arm64', '-mmacosx-version-min=14.4', '-c', os.path.join(rattle, file),
                        '-o', objects[-1]], stdout=log, stderr=log, check=True)
    return objects

def link_image(log, program, more=[]):
    return subprocess.run([os.path.join(rattle, 'bootstrap', 'darwin', 'link-image.sh'), os.path.join(scratch, 'image'),
                           program] + more, stdout=log, stderr=log).returncode == 0

def build():
    program = os.path.join(scratch, 'program')
    if os.path.exists(program):
        os.remove(program)
    if os.environ.get('RATTLE'):
        with open(os.path.join(scratch, 'build.log'), 'w') as log:
            return build_with_compiler(log, 'app', os.path.join(app, 'main.rt'), {}) and link_image(log, program)
    # Stage 0 goes on from the steps in WORK, which hold the last crate's. With RESUME set, the first
    # build goes on from them, for a crate that hasn't changed since.
    work = os.path.join(scratch, 'work')
    if not os.environ.pop('RESUME', None):
        shutil.rmtree(work, ignore_errors=True)
    environment = dict(os.environ, BOOTSTRAP_TARGET='a64', WORK=work)
    with open(os.path.join(scratch, 'build.log'), 'w') as log:
        built = subprocess.run([os.path.join(rattle, 'reference', 'stage0', 'stage0.sh'), '--unproved', 'crates',
                                'image'], cwd=scratch, env=environment, stdout=log, stderr=log)
        return built.returncode == 0 and link_image(log, program)

# Builds a case as the crate that it is in Bazel, and runs it.
def run_own_crate(label, package, test):
    name = re.split('[:/]', label)[-1].removesuffix('.rt')
    program, crates = os.path.join(scratch, name + '.program'), test.get('crates', {})
    log_file = os.path.join(scratch, name + '.log')
    files = [file for it in [test, *crates.values()] for file in it.get('c_files', [])]
    with open(log_file, 'w') as log:
        if not build_with_compiler(log, name, os.path.join(rattle, package, root_of(test, package)), crates, test):
            with open(log_file) as f:
                return 'refused: ' + (re.findall(r'error: ([^\n]*)', f.read()) or ['see ' + log_file])[0]
        try:
            if not link_image(log, program, compile_c(log, files)):
                return 'not linked: see ' + log_file
        except subprocess.CalledProcessError:
            return 'has C that clang refuses: see ' + log_file
    return run(program, name, package, test)

# Stage 0 refuses some programs, and a program that needs what it refuses can't be built. Those are
# left out, and the crate is built again.
# LEAVE_OUT lists the numbers of cases that an earlier run left out, so that RESUME finds the same crate.
left_out = [int(i) for i in os.environ.get('LEAVE_OUT', '').split()]
for i in left_out:
    outcomes[cases[i][0]] = 'left out, as LEAVE_OUT asks'
included = [i for i, (label, _, _) in enumerate(cases) if label not in outcomes]
# A global allocator would be every case's, so a case that has one is built alone, after the others. So is
# one that needs a crate of its own.
alone = [i for i in included if cases[i][2].get('allocates') or cases[i][2].get('needs_crate')]
if len(included) == 1 and not os.environ.get('RATTLE'):
    alone = []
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

def run(program, i, package, test):
    folder = tempfile.mkdtemp()
    arguments = test.get('arguments') or [folder]
    variables = dict(os.environ, RATTLE_CASE=str(i), RATTLE_LEVEL=level, **test.get('variables', {}))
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
    # The guard page below a stack gives SIGBUS on macOS, and SIGSEGV on Linux.
    if test.get('status') == 128 + 11 and status == 128 + signal.SIGBUS:
        status = 128 + 11
    if status != test.get('status', 0):
        problems.append('returned %d, not %d' % (status, test.get('status', 0)))
    if test.get('output'):
        with open(os.path.join(rattle, package, test['output']), 'rb') as f:
            wanted = f.read()
        if ran.stdout != wanted:
            found = os.path.join(scratch, 'case%s.stdout' % i)
            with open(found, 'wb') as f:
                f.write(ran.stdout)
            problems.append('printed other output: diff %s %s/%s' % (found, package, test['output']))
    if problems and ran.stderr:
        problems.append('stderr: ' + ran.stderr.decode(errors='replace')[-500:])
    refused = re.findall(r' app::case%s::(\S+: [^\n]*)' % i, skipped)
    if refused:
        problems.append('stage 0 skipped ' + '; '.join(refused))
    return '; '.join(problems) or None

for i in included:
    outcomes[cases[i][0]] = run(program, i, cases[i][1], cases[i][2])

# This script again, for one case, in a folder of its own.
def run_alone(label, folder):
    ran = subprocess.run([sys.executable, os.path.realpath(__file__), label], env=dict(os.environ, SCRATCH=folder),
                         capture_output=True, text=True)
    for line in ran.stdout.splitlines():
        if line.startswith(label + ' '):
            found = line[len(label):].strip()
            return None if found == 'ok' else found
    return 'not built alone: see %s' % folder

# Sharing a crate changes names and places in the source, so a case that fails there gets one of its own.
for i, (label, package, test) in enumerate(cases):
    if os.environ.get('RATTLE') and (i in alone or outcomes.get(label)):
        outcomes[label] = run_own_crate(label, package, test)
    elif i in alone:
        outcomes[label] = run_alone(label, os.path.join(scratch, 'alone%d' % i))

failed, passed = 0, 0
for label in labels:
    problem = outcomes[label]
    print('%-45s %s' % (label, 'ok' if problem is None else problem))
    if problem and problem.startswith('passed over: '):
        passed += 1
    else:
        failed += problem is not None
for whose, is_library in [("the library's", True), ("the tests'", False)]:
    found = [it for it in counts.values() if (it[0] in library) == is_library]
    if found:
        declined, functions = sum(it[1] for it in found), sum(it[2] for it in found)
        print('of %s %d functions, %s compiled %d and declined %d' % (whose, functions, level, functions - declined, declined))
        for reason, times in sum((it[3] for it in found), collections.Counter()).most_common(8):
            print('%9d  %s' % (times, reason))
print('%d of %d programs fail, and %d are passed over' % (failed, len(labels), passed))
# A generator that declines everything would pass every test.
own = [it for it in counts.values() if it[0] not in library]
if level != 'baseline' and len(labels) > passed and all(it[1] == it[2] for it in own):
    print('error: %s compiled none of the functions of the tests' % level)
    failed += 1
sys.exit(1 if failed else 0)
