#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# broken-proofs.py [--recheck] WORK [CASE..]: checks that prove.py refuses wrong code, wrong claims and wrong proofs.
#
# With --recheck it checks bootstrap/recheck instead, on the caches of tests/programs/cat, which `prove.py --verdicts
# --caches` left in WORK. That is given proofs of something other than the claim, as a faulty compiler might write them,
# and each has to be refused. KERNEL is recheck.sh's, and ANTT and ANTT_CORE are the two programs. With LISTING and
# RUN_UNDER, as recheck.sh takes them, there is a case more: proofs of another program than the source's.
#
# WORK is prove.py's work folder, in which the targets below have passed. Each case edits one file in a copy of this
# tree, proves its target there in a copy of WORK, and has to fail in the step that it names. Cases with no step are
# controls, which have to pass. RATTLE is the compiler. The copies share their blocks with the originals (APFS).

import os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

tree = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
CAT, ASSEMBLER, OBJECT, LINK = '//tests/programs/cat', '//compiler/backend/x86/assembler', '//compiler/backend/object', '//compiler/backend/link'
SOURCE, CLAIMS = 'tests/programs/cat/src/main.rt', 'tests/programs/cat/specs/Lib.antt'
PROOFS = 'tests/programs/cat/proofs/'
ENCODE, RELOCATION = 'compiler/backend/x86/assembler/src/encode.rt', 'compiler/backend/object/src/relocation.rt'
SECTION = 'compiler/backend/link/src/section.rt'

# name, target, file, old text (once in the file), new text, the step that has to fail
cases = [
    ('control-comment', CAT, SOURCE, '//! Copies its input to its output.', '//! Copies all its input to its output.', None),
    ('control-assembler', ASSEMBLER, ENCODE, '//! ', '//!  ', None),
    ('wrong-status', CAT, SOURCE, 'Ok(()) => 0,', 'Ok(()) => 1,', 'theorem'),
    ('wrong-file', CAT, SOURCE, 'const OUTPUT: u32 = 1;', 'const OUTPUT: u32 = 2;', 'theorem'),
    ('drops-bytes', CAT, SOURCE, 'write_all(buffer.split_at(count).0)', 'write_all(buffer.split_at(count / 2).0)', 'theorem'),
    ('ignores-short-writes', CAT, SOURCE, 'bytes.split_at(written).1', 'bytes.split_at(bytes.len()).1', 'theorem'),
    ('false-claim', CAT, CLAIMS, '((status ≡ 0) × IsDone calls)', '((status ≡ 7) × IsDone calls)', 'theorem'),
    ('false-guarantee', CAT, PROOFS + 'Guarantee.antt', 'may_panic = false;', 'may_panic = true;', 'theorem'),
    ('hole', CAT, PROOFS + 'Lib.antt', 'split_at-requires = λ known. grind;', 'split_at-requires = λ known. ?;', 'theorem'),
    ('missing-goal', CAT, PROOFS + 'Lib.antt', '  copy-always = λ _ _ copying. copying;\n', '', 'theorem'),
    ('wrong-opcode', ASSEMBLER, ENCODE, 'Ret => head(out, NO_REX, 0xC3, 0, 0)', 'Ret => head(out, NO_REX, 0xC2, 0, 0)', 'theorem'),
    ('wrong-trap', ASSEMBLER, ENCODE, 'Ud2 => head(out, NO_REX, 0x0F0B, 0, 0)', 'Ud2 => head(out, NO_REX, 0x0F0A, 0, 0)', 'theorem'),
    ('wrong-field', OBJECT, RELOCATION, '| Field::Adr(_) => distance.wrapping_sub(4),', '| Field::Adr(_) => distance.wrapping_sub(8),', 'theorem'),
    ('wrong-page', LINK, SECTION, '    (size / page() + 1) * page()', '    (size / page()) * page()', 'theorem'),
]

# name, what differs, and what recheck.sh has to say
CLAIM, CLAIMED = 'bootstrap/recheck/claims/cat.antt', '(Exits status calls)'
OTHER = [(SOURCE, 'Ok(()) => 0,', 'Ok(()) => 7,'), (CLAIMS, '((status ≡ 0) × IsDone calls)', '((status ≡ 7) × IsDone calls)')]
rechecks = [
    ('recheck-control', None, None),
    # The claim asks for more than was proved.
    ('recheck-stronger-claim', lambda it: it.edit(CLAIM, CLAIMED, '(Exits 0 calls)'), ''),
    # The specs are no longer those of the proof.
    ('recheck-other-specs', lambda it: it.edit(CLAIMS, '((status ≡ 1) × HasFailed calls)', '((status ≡ 2) × HasFailed calls)'), "the caches' specs differ from the source's"),
    # A true proof, but of a program that gives 7 when it succeeds, and of specs that say so.
    ('recheck-other-program', lambda it: it.prove_other(OTHER), "the caches' specs differ from the source's"),
    # That program's verdict beside the right program's proofs.
    ('recheck-mixed-program', lambda it: it.prove_other(OTHER, 'cat.verdict.cache'), ''),
    # damaged-proofs.py has more of these, with the file's checksum repaired.
    ('recheck-changed-bit', lambda it: it.change_bit(), ''),
    ('recheck-missing-proofs', lambda it: it.leave_out('library/heap/heap.theorem.cache'), ''),
]
if os.environ.get('LISTING'):
    # As if the compiler had misread the source, and then proved what it took it for.
    rechecks.append(('recheck-misread-source', lambda it: it.take_mir([(SOURCE, 'Ok(()) => 0,', 'Ok(()) => 7,')]), ''))

def copy(source, to):
    clone = ['/bin/cp', '-Rc'] if sys.platform == 'darwin' else ['cp', '-a', '--reflink=auto']
    subprocess.run(clone + (source if isinstance(source, list) else [source]) + [to], check=True)

# Copies WORK without antt's caches, which only a recheck reads.
def copy_results(to):
    for at, folders, files in os.walk(work):
        folders[:] = [it for it in folders if not it.endswith('.cache')]
        into = os.path.join(to, os.path.relpath(at, work))
        os.makedirs(into, exist_ok=True)
        if files:
            copy([os.path.join(at, it) for it in files], into)

def copy_tree(scratch):
    os.makedirs(scratch + '/rattle')
    # The tree has antt's libraries and the two models of processors beside it.
    for beside in ('antt', 'x86-model', 'a64-model'):
        os.symlink(os.path.realpath(os.path.join(tree, '..', beside)), os.path.join(scratch, beside))
    for part in os.listdir(tree):
        if part not in ('build', '.git'):
            copy(os.path.join(tree, part), scratch + '/rattle/')

def edit_file(path, old, new):
    text = open(path).read()
    if text.count(old) != 1:
        raise SystemExit('error: the text is %d times in %s' % (text.count(old), path))
    with open(path, 'w') as f:
        f.write(text.replace(old, new))

# A copy of the tree, and a list of caches, for one run of recheck.sh.
class Recheck:
    def __init__(self, name):
        self.scratch = os.path.join(top, name)
        copy_tree(self.scratch)
        self.caches = open(work + '/tests/programs/cat/cat.verdict.caches').read().split()
        self.variables = dict(os.environ, WORK=self.scratch + '/recheck')
        self.variables.pop('MIR', None)

    # Has recheck.sh compare the proof with the MIR that LISTING makes of an edited source.
    def take_mir(self, edits):
        for file, old, new in edits:
            self.edit(file, old, new)
        os.makedirs(self.scratch + '/rattle/build/cargo')
        os.symlink(os.path.dirname(os.path.realpath(os.environ['ANTT'])), self.scratch + '/rattle/build/cargo/release')
        self.variables['MIR'] = self.scratch + '/source.mir'
        with open(self.variables['MIR'], 'wb') as f:
            done = subprocess.run(['bash', self.scratch + '/rattle/bootstrap/recheck/mir.sh', os.environ['LISTING'], 'tests/programs/cat'],
                                  stdout=f, stderr=subprocess.PIPE, text=True)
        if done.returncode:
            raise RuntimeError('the source has no MIR: ' + re.sub(r'\s+', ' ', done.stderr)[-900:])

    def edit(self, file, old, new):
        edit_file(os.path.join(self.scratch, 'rattle', file), old, new)

    # Proves an edited copy of the program, and takes its caches, or only those that end with END.
    def prove_other(self, edits, end=''):
        other = self.scratch + '/other'
        copy_tree(other)
        for file, old, new in edits:
            edit_file(os.path.join(other, 'rattle', file), old, new)
        # Only the library's results are of use to it.
        os.makedirs(other + '/work')
        for part in ('bazel', 'library', 'call-table'):
            copy(os.path.join(work, part), other + '/work/')
        done = subprocess.run([sys.executable, os.path.join(tree, 'bootstrap/darwin/prove.py'), '--tree', other + '/rattle',
                               '--work', other + '/work', '--verdicts', '--caches', CAT], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError('the other program has no proof: ' + re.sub(r'\s+', ' ', done.stdout + done.stderr)[-900:])
        others = open(other + '/work/tests/programs/cat/cat.verdict.caches').read().split()
        self.caches = [new if new.endswith(end) else old for old, new in zip(self.caches, others)]

    # One bit of the first item in the largest file of the program's own theorem.
    def change_bit(self):
        own = next(it for it in self.caches if it.endswith('cat.theorem.cache'))
        copy(own, self.scratch + '/changed.cache')
        file = max((os.path.join(at, it) for at, _, files in os.walk(self.scratch + '/changed.cache') for it in files if it.endswith('.oantt')), key=os.path.getsize)
        data = bytearray(open(file, 'rb').read())
        data[data.index(b'\n', data.index(b'\n--@ body ') + 1) + 20] ^= 1
        with open(file, 'wb') as f:
            f.write(data)
        self.caches[self.caches.index(own)] = self.scratch + '/changed.cache'

    def leave_out(self, end):
        self.caches = [it for it in self.caches if not it.endswith(end)]

def run_recheck(case):
    name, change, words = case
    start, it = time.time(), Recheck(name)
    if change:
        try:
            change(it)
        except RuntimeError as error:
            return name, False, str(error)
    done = subprocess.run(['bash', it.scratch + '/rattle/bootstrap/recheck/recheck.sh', 'cat', '-', *it.caches],
                          env=it.variables, capture_output=True, text=True)
    lines = [line for line in done.stderr.splitlines() if line.strip()]
    good = done.returncode != 0 and words in done.stderr and 'the claim, from source' in lines if change else done.returncode == 0
    shutil.rmtree(it.scratch)
    return name, good, 'status %d: %s (%.0f s)' % (done.returncode, ' '.join(lines[-3:])[-260:], time.time() - start)

def run(case):
    name, target, file, old, new, step = case
    start, scratch = time.time(), os.path.join(top, name)
    copy_tree(scratch)
    copy_results(scratch + '/work')
    path = os.path.join(scratch, 'rattle', file)
    text = open(path).read()
    found = text.count(old) if step else min(text.count(old), 1)
    if found != 1:
        return name, False, 'its text is %d times in %s' % (found, file)
    with open(path, 'w') as f:
        f.write(text.replace(old, new, 1))
    done = subprocess.run([sys.executable, os.path.join(tree, 'bootstrap/darwin/prove.py'), '--tree', scratch + '/rattle',
                           '--work', scratch + '/work', '--verdicts', target], capture_output=True, text=True)
    failed = re.findall(r'FAILED  (\S+) (\S+) ', done.stdout)
    passed = re.findall(r'passed  (\S+) (\S+) ', done.stdout)
    label = '%s:%s' % (target, target.split('/')[-1])
    why = re.search(r'failed:\n((?:  .*\n)+)', done.stdout)
    why = re.sub(r'\s+', ' ', why.group(1))[:170] if why else done.stderr[-300:]
    # A control that isn't proved again shows nothing.
    good = failed == [(label, step)] and done.returncode != 0 if step else not failed and done.returncode == 0 and (label, 'theorem') in passed
    shutil.rmtree(scratch)
    return name, good, 'proved, as it should' if good and not step else '%s: %s (%.0f s)' % (' '.join(it[1] for it in failed) or 'passed', why, time.time() - start)

words = sys.argv[1:]
kind, run_one = (rechecks, run_recheck) if '--recheck' in words else (cases, run)
words = [word for word in words if word != '--recheck']
work = os.path.realpath(words[0])
chosen = [case for case in kind if not words[1:] or case[0] in words[1:]]
top = tempfile.mkdtemp(prefix='broken-', dir=os.path.dirname(work))
bad = 0
try:
    with ThreadPoolExecutor(4) as pool:
        for name, good, why in pool.map(run_one, chosen):
            bad += not good
            print('%-22s %s  %s' % (name, 'ok   ' if good else 'WRONG', why), flush=True)
finally:
    shutil.rmtree(top, ignore_errors=True)
print('%d of %d cases are wrong' % (bad, len(chosen)))
sys.exit(bool(bad))
