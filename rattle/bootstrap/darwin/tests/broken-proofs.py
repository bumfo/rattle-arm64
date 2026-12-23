#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# broken-proofs.py WORK [CASE..]: checks that prove.py refuses wrong code, wrong claims and wrong proofs.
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
    ('stops-early', CAT, SOURCE, 'if count == 0 {', 'if count <= 1 {', 'theorem'),
    ('ignores-short-writes', CAT, SOURCE, 'bytes.split_at(written).1', 'bytes.split_at(bytes.len()).1', 'theorem'),
    ('false-claim', CAT, CLAIMS, '((status ≡ 0) × IsDone calls)', '((status ≡ 7) × IsDone calls)', 'theorem'),
    ('false-guarantee', CAT, PROOFS + 'Guarantee.antt', 'may_panic = false;', 'may_panic = true;', 'theorem'),
    ('hole', CAT, PROOFS + 'Lib.antt', 'split_at-requires = λ known. grind;', 'split_at-requires = λ known. ?;', 'theorem'),
    ('missing-goal', CAT, PROOFS + 'Lib.antt', '  copy-always = λ _ _ copying. copying;\n', '', 'theorem'),
    ('wrong-opcode', ASSEMBLER, ENCODE, 'Ret => head(out, NO_REX, 0xC3, 0, 0)', 'Ret => head(out, NO_REX, 0xC2, 0, 0)', 'theorem'),
    ('wrong-trap', ASSEMBLER, ENCODE, 'Ud2 => head(out, NO_REX, 0x0F0B, 0, 0)', 'Ud2 => head(out, NO_REX, 0x0F0A, 0, 0)', 'theorem'),
    ('wrong-field', OBJECT, RELOCATION, '| Field::Adr => distance.wrapping_sub(4),', '| Field::Adr => distance.wrapping_sub(8),', 'theorem'),
    ('wrong-page', LINK, SECTION, '    (size / PAGE_BYTES + 1) * PAGE_BYTES', '    (size / PAGE_BYTES) * PAGE_BYTES', 'theorem'),
]

def copy(source, to):
    clone = ['/bin/cp', '-Rc'] if sys.platform == 'darwin' else ['cp', '-a', '--reflink=auto']
    subprocess.run(clone + [source, to], check=True)

def run(case):
    name, target, file, old, new, step = case
    start, scratch = time.time(), os.path.join(top, name)
    os.makedirs(scratch + '/rattle')
    # The tree has antt's libraries and the model of x86-64 beside it.
    for beside in ('antt', 'x86-model'):
        os.symlink(os.path.realpath(os.path.join(tree, '..', beside)), os.path.join(scratch, beside))
    for part in os.listdir(tree):
        if part not in ('build', '.git'):
            copy(os.path.join(tree, part), scratch + '/rattle/')
    copy(work, scratch + '/work')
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

work = os.path.realpath(sys.argv[1])
chosen = [case for case in cases if not sys.argv[2:] or case[0] in sys.argv[2:]]
top = tempfile.mkdtemp(prefix='broken-', dir=os.path.dirname(work))
bad = 0
try:
    with ThreadPoolExecutor(4) as pool:
        for name, good, why in pool.map(run, chosen):
            bad += not good
            print('%-22s %s  %s' % (name, 'ok   ' if good else 'WRONG', why), flush=True)
finally:
    shutil.rmtree(top, ignore_errors=True)
print('%d of %d cases are wrong' % (bad, len(chosen)))
sys.exit(bool(bad))
