#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# front-end.py [--list] [--jobs COUNT] [PACKAGE..]: runs those of upstream's tests on a Mac that run no compiled program.
# They look for mistakes in how the compiler reads source, which no proof covers:
#
#   errors_test        the compiler has to refuse a file with exactly the expected message
#   NAME_interpreter_test, of a program_test
#                      the compiler's interpreter runs the program's MIR, whose output and status have to be as expected
#
# A PACKAGE is like tests/errors, and takes those below it too. The default is all of them. RATTLE is the compiler to test
# (build/rattle by default). Its target is x86-64 Linux, as in upstream's run. The names are Bazel's, but not the runner:
# this reads each BUILD.bazel as Python and gives the compiler the options that bazel/rules.bzl and tests/defs.bzl do.
# It builds everything again each time, in a temporary folder. The status is 0 if every test passes and none is left out.
# All of them take 7 minutes on the M5 Max, most of that for a few long programs in the interpreter.

import builtins, collections, concurrent.futures, os, pathlib, re, shutil, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..', '..'))
rattle = os.path.realpath(os.environ.get('RATTLE') or os.path.join(tree, 'build/rattle'))
listing, jobs, wanted, words = False, os.cpu_count(), [], sys.argv[1:]
while words:
    word = words.pop(0)
    if word == '--list':
        listing = True
    elif word == '--jobs' and words:
        jobs = int(words.pop(0))
    elif word.startswith('-'):
        sys.exit('usage: front-end.py [--list] [--jobs COUNT] [PACKAGE..]')
    else:
        wanted.append(word.removeprefix('//').rstrip('/'))
os.chdir(tree)

# ---- The build files

# The statuses of tests/defs.bzl for a program that panics or overflows, which the interpreter calls aborted.
statuses = {'PANICKED': 132, 'OVERFLOWED': 133}
packages = {}

def rules_of(package):
    if package in packages:
        return packages[package]
    rules = packages[package] = []
    path = os.path.join(package, 'BUILD.bazel')
    code = open(path).read()

    def recorder(kind):
        def record(*_, **arguments):
            if 'name' in arguments:
                rules.append(dict(arguments, kind=kind))
            return ''
        return record
    def files_like(patterns, exclude=(), **_):
        top = pathlib.Path(package)
        found = {str(it.relative_to(top)) for pattern in patterns for it in top.glob(pattern) if it.is_file()}
        return sorted(found - {str(it.relative_to(top)) for pattern in exclude for it in top.glob(pattern)})

    names = {name: name for loaded in re.findall(r'^load\((.*?)\)', code, re.M | re.S) for name in re.findall(r'"([A-Z][A-Z_]*)"', loaded)}
    names.update({name: recorder(name) for name in re.findall(r'\b([A-Za-z_]\w*)\(', code) if not hasattr(builtins, name)})
    names.update({'__builtins__': builtins, 'glob': files_like, 'LIBRARY': [], 'LIMITS': [], **statuses})
    exec(compile(code, path, 'exec'), names)
    return rules

def rule_at(label, package):
    at, _, name = label.partition(':')
    at = at[2:] if at.startswith('//') else package
    name = name or os.path.basename(at)
    found = [rule for rule in rules_of(at) if rule['name'] == name]
    if found and found[0]['kind'] == 'alias':
        return rule_at(found[0]['actual'], at)
    if not found or found[0]['kind'] not in ('rattle_library', 'rattle_binary', 'program_test'):
        raise LookupError('//%s:%s is a crate that this script cannot build' % (at, name))
    return at, name, found[0]

# ---- The crates

work = tempfile.mkdtemp(prefix='front-end-')
Step = collections.namedtuple('Step', 'words needs')
Crate = collections.namedtuple('Crate', 'interface layouts mir below')
steps, crates = {}, {}

def each(option, values):
    return [word for value in values for word in (option, value)]

# Declares the steps that a crate takes. Its MIR is made only for what a test interprets.
def crate_of(label, package=''):
    at, name, rule = rule_at(label, package)
    key = '//%s:%s' % (at, name)
    if key in crates:
        return crates[key]
    if any(it['name'] == rule.get('root') for it in rules_of(at)):
        raise LookupError('the source of %s is generated' % key)
    deps = [crate_of(it, at) for it in (['//library/core'] if rule.get('uses_core', True) else []) + rule.get('deps', [])]
    short = name.partition('.')[0]
    stem = 'src/lib' if rule['kind'] == 'rattle_library' else 'src/main'
    roots = [os.path.join(at, it) for it in ([rule['root']] if 'root' in rule else [stem + '.rs', stem + '.rt'])]
    root = next((it for it in roots if os.path.exists(it)), None)
    if not root:
        raise LookupError('%s has no %s' % (key, roots[-1]))

    named = ['--crate-name', short] + (['--library-crates', short] if at == 'library/' + short else [])
    named += each('--feature', ['%s/%s' % (short, it) for it in rule.get('crate_features', [])])
    named += [] if rule.get('debug_assertions', True) else ['--no-debug-assertions', short]
    named += ['--edition', '%s/%s' % (short, rule['crate_edition'])] if rule.get('crate_edition') else []
    named += each('--env', ['%s/%s=%s' % (short, *it) for it in rule.get('crate_env', {}).items()])
    stem = os.path.join(work, at.replace('/', '-') + '-' + name)
    interfaces = each('--interface', [it.interface for it in deps])
    layouts = each('--codegen-interface', [it.layouts for it in deps])
    crate = Crate(stem + '.rti', stem + '.rtc', stem + '.rtm', list(dict.fromkeys(m for it in deps for m in [it.mir, *it.below])))
    steps[crate.interface] = Step(
        ['interface', *named, '--output', crate.interface, *interfaces, *layouts, '--codegen-output', crate.layouts, root],
        [it.interface for it in deps])
    steps[crate.mir] = Step(['mir', *named, '--output', crate.mir, *interfaces, *(layouts if rule.get('const_eval') else []), root],
        [it.interface for it in deps])
    crates[key] = crate
    return crate

# ---- The tests

def said(text):
    lines = [it for it in text.decode(errors='replace').splitlines() if it.strip()]
    return ' / '.join(lines[:3])[:400] if lines else 'it said nothing'

def errors_test(at, rule):
    deps = [crate_of(it, at) for it in rule.get('deps', [])]
    constants = rule.get('const_eval', True)
    source, expected = os.path.join(at, rule['src']), os.path.join(at, rule['expected'])
    output = os.path.join(work, 'refused-' + (at + '-' + rule['name']).replace('/', '-'))
    command = [rattle, *(['object', '--baseline'] if constants else ['interface']), '--crate-name', 'app', '--output', output,
               *([] if deps else ['--library-crates', 'app']), *each('--interface', [it.interface for it in deps]),
               *each('--codegen-interface', [it.layouts for it in deps] if constants else []), os.path.basename(source)]
    def run():
        done = subprocess.run(command, cwd=os.path.dirname(source), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        if done.returncode != 1:
            return 'status %d, not 1: %s' % (done.returncode, said(done.stderr))
        return None if done.stderr == open(expected, 'rb').read() else 'another message: ' + said(done.stderr)
    return run, [it.interface for it in deps]

def interpreter_test(at, rule):
    crate = crate_of('//%s:%s' % (at, rule['name']))
    outcome = os.path.join(work, 'outcome-' + (at + '-' + rule['name']).replace('/', '-'))
    status, output = rule.get('status', 0), rule.get('output')
    command = [rattle, 'interpret', '--crate-name', rule['name'], '--output', outcome, crate.mir, *crate.below]
    def run():
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        if done.returncode:
            return 'the interpreter failed: ' + said(done.stderr)
        ended = (open(outcome).read().splitlines() or [''])[0]
        if not (ended.startswith('aborted') if status in statuses.values() else ended == 'returned %d' % status):
            return 'it %s, but %d was expected' % (ended, status)
        return None if done.stdout == (open(os.path.join(at, output), 'rb').read() if output else b'') else 'another output: ' + said(done.stdout)
    return run, [crate.mir, *crate.below]

tests, left_out = {}, {}
for path in sorted(pathlib.Path('.').glob('**/BUILD.bazel')):
    at = str(path.parent)
    if at.split('/')[0] == 'build' or wanted and not any(at == it or at.startswith(it + '/') for it in wanted):
        continue
    if not re.search(r'\b(errors_test|program_test)\(', path.read_text()):
        continue
    for rule in rules_of(at):
        if rule['kind'] == 'errors_test' and 'manual' not in rule.get('tags', []):
            name, make = rule['name'], errors_test
        # compiler/typeck/tests/defs.bzl has another rule of that name, which runs a given `program`.
        elif rule['kind'] == 'program_test' and 'program' not in rule and rule.get('interpret', True) and not rule.get('input'):
            name, make = rule['name'] + '_interpreter_test', interpreter_test
        else:
            continue
        name = '//%s:%s' % (at, name)
        try:
            tests[name] = make(at, rule)
        except LookupError as error:
            left_out[name] = str(error)
if not tests and not left_out:
    sys.exit('error: no such test is in ' + (' or '.join(wanted) or tree))
if listing:
    print('\n'.join(tests))
    shutil.rmtree(work)
    sys.exit()

# ---- The run

needed, stack = set(), [it for _, needs in tests.values() for it in needs]
while stack:
    it = stack.pop()
    if it not in needed:
        needed.add(it)
        stack.extend(steps[it].needs)

def build(output):
    done = subprocess.run([rattle, *steps[output].words], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return None if done.returncode == 0 else said(done.stderr)

begun = time.time()
waiting = {it: (lambda it=it: build(it), steps[it].needs) for it in needed}
waiting.update(tests)
passed, failed, running = set(), dict(left_out), {}
with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
    while waiting or running:
        for name, (run, needs) in list(waiting.items()):
            broken = [it for it in needs if it in failed]
            if broken:
                failed[name] = 'not run, since this failed: ' + os.path.basename(broken[0])
            elif all(it in passed for it in needs):
                running[pool.submit(run)] = name
            else:
                continue
            del waiting[name]
        for done in concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED).done if running else ():
            name = running.pop(done)
            try:
                problem = done.result()
            except (OSError, subprocess.TimeoutExpired) as error:
                problem = str(error)[-300:]
            if problem is None:
                passed.add(name)
            else:
                failed[name] = problem
shutil.rmtree(work)

for name, problem in sorted(failed.items()):
    print('FAILED %s: %s' % (name, problem))
for kind, chosen in [('errors', [it for it in tests if not it.endswith('_interpreter_test')]), ('interpreter', [it for it in tests if it.endswith('_interpreter_test')])]:
    print('%s: %d of %d tests pass' % (kind, sum(it in passed for it in chosen), len(chosen)))
print('%d left out, %d s' % (len(left_out), time.time() - begun))
sys.exit(1 if failed else 0)
