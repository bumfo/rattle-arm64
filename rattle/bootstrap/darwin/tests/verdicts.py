#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# verdicts.py [--by FILE] WORK [PACKAGE..]: runs the files that `rattle verdict` wrote for macOS, and checks the status and
# output of each as its `program_test` or `verdict_test` in BUILD.bazel says. WORK is the folder of
#
#   prove.py --target aarch64-darwin --verdicts --work WORK //PACKAGE:NAME..
#
# which names the programs, and --list prints that line's targets. With no PACKAGE it takes all of tests/programs and
# tests/darwin that can have a verdict for macOS. RATTLE is the compiler, as for prove.py.
#
#   --by FILE  the program of bootstrap/proof-a64/mac_program/run, built in the tree of tree.sh. It makes a file from the
#              verdict's MIR (`rattle verdict --mir`) with the code that is proved, and that file has to be the same byte for
#              byte as the one of the verdict. At last it puts wrong files in the place of a verdict's: another program's,
#              and the one that build-target.py makes of the same program without proofs. Both have to be found. LIBRARY is
#              then a folder with the library's files for build-target.py, by default build/stage2

import builtins, os, re, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.realpath(__file__))
rattle = os.path.realpath(os.path.join(here, '..', '..', '..'))
os.chdir(rattle)
words, by, only_list = sys.argv[1:], None, False
while words and words[0].startswith('--'):
    word = words.pop(0)
    if word == '--by' and words: by = os.path.abspath(words.pop(0))
    elif word == '--list': only_list = True
    else: sys.exit('usage: verdicts.py [--list | --by FILE] WORK [PACKAGE..]')
if not words and not only_list: sys.exit('usage: verdicts.py [--list | --by FILE] WORK [PACKAGE..]')
work = None if only_list else os.path.abspath(words.pop(0))

# These have no verdict for macOS.
WITHOUT = {
    'tests/programs/allowing/system:system': 'uses TCP, which std for macOS leaves out',
    'tests/programs/cp:cp': "claims Linux's numbers and its longest path",
    'tests/programs/cp/named:named': "claims Linux's numbers and its longest path",
    'tests/programs/reopen:reopen': "names Linux's numbers in its proofs",
    'tests/programs/replace:replace': "names Linux's numbers in its proofs",
    'tests/programs/replace/durable:durable': "names Linux's numbers in its proofs",
}

# These have a script as their test. `reports` panics.
STATUS = {'tests/programs/reports:reports': 132}

def programs_of(package):
    found, binaries, made = {}, {}, []
    def ignored(*_, **__): return []
    def program_test(**it): found[it['name']] = it
    def verdict_test(**it): found.setdefault(it['program'].lstrip(':'), dict(it, name=it['program'].lstrip(':')))
    def rattle_binary(**it): binaries[it['name']] = dict(it, status=STATUS.get('%s:%s' % (package, it['name']), 0))
    def genrule(**it): made.append(it)
    code = open(os.path.join(package, 'BUILD.bazel')).read()
    names = {name: ignored for name in re.findall(r'\b([A-Za-z_]\w*)\(', code) if not hasattr(builtins, name)}
    names.update({'__builtins__': builtins, 'program_test': program_test, 'verdict_test': verdict_test, 'rattle_binary': rattle_binary, 'genrule': genrule,
                  'PANICKED': 132, 'OVERFLOWED': 133})
    exec(compile(code, package, 'exec'), names)
    for name, it in binaries.items(): found.setdefault(name, it)
    for it in found.values(): it['made'] = made
    return found

def why_not(package, it):
    if it.get('proved') is False: return 'has no proof'
    if it.get('o3') and it.get('axioms') or it.get('cc_deps') or 'rust_deps' in it: return 'calls foreign code'
    if it.get('processor') or it.get('loopback') or it.get('signal'): return 'needs what macOS or this test lacks'
    if package.endswith('/refused'): return 'has to fail'
    if package.startswith('tests/darwin/uncovered/'): return 'is for uncovered.py'
    if it.get('o3') or it.get('baseline'): return 'is another build of the same program'
    folder = os.path.join(package, os.path.dirname(it.get('root', 'src/main.rt')))
    for at, _, files in os.walk(folder):
        for file in files:
            if re.search(r'\.r[st]$', file):
                text = open(os.path.join(at, file)).read()
                if re.search(r'^[^"/]*\basm( fn\b|!)', text, flags=re.M): return 'has x86-64 assembly'
                if re.search(r'\bos::linux\b|\bos::unix::net\b', text): return 'calls Linux'
    return WITHOUT.get('%s:%s' % (package, it['name']))

packages = words or sorted(at for top in ('tests/programs', 'tests/darwin') for at, _, files in os.walk(top) if 'BUILD.bazel' in files)
cases, left_out = [], []
for package in packages:
    for name, it in sorted(programs_of(package).items()):
        reason = None if words else why_not(package, it)
        (left_out if reason else cases).append((package, name, reason or it))
if only_list:
    print(' '.join('//%s:%s' % case[:2] for case in cases))
    sys.exit()

def run(program, package, it):
    folder = tempfile.mkdtemp()
    # The files that a rule of the package writes, such as an input.
    files = {name: os.path.join(package, name) for name in (it.get('input'), it.get('output')) if name}
    for rule in it['made']:
        outs = {name: os.path.join(tempfile.mkdtemp(), name) for name in rule['outs']}
        if not set(outs) & set(files): continue
        subprocess.run(['bash', '-c', re.sub(r'\$\(location ([^)]*)\)', lambda found: outs[found[1]], rule['cmd'])], check=True)
        files.update(outs)
    given = open(files[it['input']]) if it.get('input') else subprocess.DEVNULL
    with tempfile.TemporaryFile() as output:
        try:
            ran = subprocess.run([program] + (it.get('arguments') or [folder]), cwd=folder, env=dict(os.environ, **it.get('variables', {})),
                                 stdin=given, stdout=output, stderr=subprocess.DEVNULL, timeout=120)
        except subprocess.TimeoutExpired:
            return 'took more than 120 s'
        output.seek(0)
        found = output.read()
    status = ran.returncode if ran.returncode >= 0 else 128 - ran.returncode
    if status != it.get('status', 0):
        return 'returned %d, not %d' % (status, it.get('status', 0))
    if it.get('output') and found != open(files[it['output']], 'rb').read():
        return 'printed other output than %s/%s' % (package, it['output'])

# The words of the verdict's step, for a file of MIR.
def by_the_proved(at, file=None):
    words = open(at + '.words', 'rb').read().decode().strip('\0\n').split('\0' if b'\0' in open(at + '.words', 'rb').read() else '\n')
    with tempfile.TemporaryDirectory() as folder:
        mir, made = folder + '/mir', folder + '/made'
        words[0] = os.environ.get('RATTLE') or words[0]
        words[words.index('--output') + 1] = mir
        words.insert(2, '--mir')
        done = subprocess.run(words, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if done.returncode: return 'gave no MIR: ' + done.stdout.decode(errors='replace')[:300]
        done = subprocess.run([by, mir, made], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if done.returncode: return 'is refused by the proved code: ' + done.stdout.decode(errors='replace')[:300]
        if open(made, 'rb').read() != open(file or at, 'rb').read(): return 'is another file than the proved code makes of its MIR'

wrong, right, compared = [], 0, []
for package, name, it in cases:
    at, start = os.path.join(work, package, name + '.verdict'), time.time()
    if not os.path.exists(at): problem = 'has no file'
    else: problem = run(at, package, it) or (by and by_the_proved(at))
    if problem: wrong.append('%s:%s %s' % (package, name, problem))
    else:
        right += 1
        compared.append((package, name, at))
if by and len(compared) > 1:
    (package, name, at), (_, _, other) = compared[:2]
    with tempfile.TemporaryDirectory() as folder:
        library = ['--library', os.environ['LIBRARY']] if os.environ.get('LIBRARY') else []
        subprocess.run([sys.executable, 'bootstrap/darwin/build-target.py', '--level', 'baseline', *library, '//%s:%s' % (package, name), folder + '/made'], stderr=subprocess.DEVNULL)
        for what, file in ('of another program', other), ('built without proofs', folder + '/made'):
            if 'is another file' not in (os.path.exists(file) and by_the_proved(at, file) or ''): wrong.append('a file %s is taken for the one of %s' % (what, name))
for package, name, reason in left_out: print('left out: %s:%s %s' % (package, name, reason))
for it in wrong: print('WRONG: ' + it)
print('%d of %d programs are right%s, %d are left out' % (right, len(cases), ', and each file is the one that the proved code makes' if by else '', len(left_out)))
sys.exit(1 if wrong else 0)
