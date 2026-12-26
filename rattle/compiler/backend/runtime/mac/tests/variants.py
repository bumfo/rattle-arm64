#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# variants.py: changes the code of a routine, a premise or a statement, and requires that antt refuses the proof that
# is named. It needs what ../check.sh writes to build. JOBS is how many run at a time, 4 unless it is set.

import concurrent.futures, json, os, re, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
project = os.path.dirname(here)
rattle = os.path.normpath(os.path.join(project, '../../../..'))
antt = os.environ.get('ANTT', os.path.join(rattle, 'build/cargo/release/antt'))

# (what is wrong, the file, its text, the wrong text, the proof that has to fail)
CODE = 'src/Code.antt'
VARIANTS = [
    ('x0 gets the second argument', CODE, '▹ Is (Mov Rax (Reg Rdi))\n    ▹ Is (Mov Rdi (Reg R8))',
     '▹ Is (Mov Rax (Reg Rcx))\n    ▹ Is (Mov Rdi (Reg R8))', 'passes_arguments'),
    ('the upper half of the descriptor stays', CODE, '▹ When is_write (Is (ZeroExtend Rax Bits32))',
     '▹ When is_write (Is (ZeroExtend Rcx Bits32))', 'writes_out'),
    ('a success is taken for a failure', CODE, '▹ RefersToLabel (JumpIf NotEqual) succeeded',
     '▹ RefersToLabel (JumpIf Equal) succeeded', 'takes_error'),
    ("the error's number isn't negated", CODE, '▹ Is (Alu Sub Rax (Reg Rcx))\n    ▹ Binds succeeded',
     '▹ Is (Alu Add Rax (Reg Rcx))\n    ▹ Binds succeeded', 'takes_error'),
    ('another function than __error', CODE, '▹ CallsSlot slots slot\n    ▹ Is (Load Rcx',
     '▹ CallsSlot slots (slot + 1)\n    ▹ Is (Load Rcx', 'takes_error'),
    ("errno is read from another address", CODE, '(Load Rcx Bits32 (offset_from Rax (pos 0)))',
     '(Load Rcx Bits32 (offset_from Rax (pos 4)))', 'takes_error'),
    ('a routine leaves with 8 bytes too few', CODE, 'Leaves room = Is (Alu Add Rsp (Imm (pos 8 +ℤ room)))',
     'Leaves room = Is (Alu Add Rsp (Imm room))', 'leaves'),
    ('pages that nobody may write', CODE, 'Is (Mov Rdx (Imm (pos 0x3)))', 'Is (Mov Rdx (Imm (pos 0x1)))', 'maps_at'),
    ('mmap gets no flag for private memory', CODE, 'Is (Mov Rcx (Imm (pos 0x1002)))',
     'Is (Mov Rcx (Imm (pos 0x1000)))', 'maps_at'),
    ('munmap in place of mmap', CODE, 'slot_of Function.Map = 2', 'slot_of Function.Map = 3', 'maps_at'),
    ('no byte is asked for', CODE, '▹ Is (Mov Rsi (Imm (pos 1)))', '▹ Is (Mov Rsi (Imm (pos 0)))', 'gets_pages'),
    ("a panic's message has no mark", CODE, '(MovAbs Rdi (2 ^ 32 + 2))', '(MovAbs Rdi 2)', 'reports'),
    ("the status is more than a byte", 'src/Exit.antt', '(s.register Rdi % 2 ^ 32 % 256)', '(s.register Rdi % 2 ^ 32)',
     'ends_process'),
    ("a program's write has a mark", 'src/Write.antt', '(s.register Rdi % 2 ^ 32)\n              0\n',
     '(s.register Rdi % 2 ^ 32)\n              1\n', 'writes_out'),
    ('a failure gives -1', 'src/Write.antt', '(negate reply.error) reply.result', '(2 ^ 64 - 1) reply.result',
     'bad_answer'),
    ("map's failure isn't null", 'src/Map.antt', '→ after.register Rax ≡ 0\n', '→ after.register Rax ≡ 2 ^ 64 - 1\n',
     'after_refusal'),
    ('the new pages hold what was there', 'src/Map.antt', 'with_zeros first count s = record s { bytes = zeroed first count s.bytes }',
     'with_zeros _ _ s = s', 'maps_at'),
    ('new pages change no other byte, errno neither', 'src/Inside.antt',
     '(a : ℕ) → (a < top - deep) ⊎ (top ≤ a) → ¬ is_errno errno_at a → after a ≡ before a',
     '(a : ℕ) → (a < top - deep) ⊎ (top ≤ a) → (¬ is_errno errno_at a → ⊥) ⊎ Unit → after a ≡ before a', 'returns_inside'),
    ("errno may be in a slot", 'src/Ready.antt',
     '      (slot_at task slot + 8 ≤ now.errno_at task.id)\n      ⊎ (now.errno_at task.id + 4 ≤ slot_at task slot)',
     '      (slot ≡ slot)',
     'still_bound'),
    ('the thread is in another call', 'src/Ready.antt', 'open_pages task.id now ≡ now', 'open_pages (task.id + 1) now ≡ now',
     'maps_at'),
    ('the slot may be on the stack', 'src/Ready.antt', 'pub is_apart : IsApart (s.register Rsp) (slot_at task slot) 8',
     'pub is_apart : slot ≡ slot', 'still_bound'),
    ('a function of libSystem may change x19', 'src/Runs.antt', '(r : Register) → 19 ≤ x_number r → after.register r ≡ s.register r',
     '(r : Register) → 20 ≤ x_number r → after.register r ≡ s.register r', 'returns_inside'),
    ('the return address may be anything', 'src/Ready.antt', 'pub returns : IsUserAddress s.link', 'pub returns : s.link ≡ s.link', 'writes_out'),
    ('a size of 0 is asked for', CODE, '▹ RefersToLabel (JumpIf Equal) done\n    ▹ Unmaps',
     '▹ RefersToLabel (JumpIf NotEqual) done\n    ▹ Unmaps', 'unmaps_pages'),
    ('no barrier before a call', CODE, '    ▹ Orders\n    ▹ Is (CallIndirect register)', '    ▹ Is (CallIndirect register)', 'calls_slot'),
    ('no barrier after a call', CODE, '▹ Is (CallIndirect register)\n    ▹ Orders', '▹ Is (CallIndirect register)', 'calls_slot'),
    ('barriers for stores alone', CODE, 'Orders = IsWord 0xD503_3BBF', 'Orders = IsWord 0xD503_3ABF', 'calls_slot'),
    ('barriers for loads alone', CODE, 'Orders = IsWord 0xD503_3BBF', 'Orders = IsWord 0xD503_39BF', 'calls_slot'),
    ('mprotect in place of munmap', CODE, 'slot_of Function.Unmap = 3', 'slot_of Function.Unmap = 4', 'unmaps_pages'),
    ('the pages may be the stack', 'src/Unmap.antt',
     'IsApart (s.register Rsp) (s.register Rdi) (pages_for (s.register Rsi) * page_bytes)',
     's.register Rdi ≡ s.register Rdi', 'unmaps_pages'),
    ('the address may be inside a page', 'src/Unmap.antt', 'pub is_aligned : s.register Rdi % page_bytes ≡ 0',
     'pub is_aligned : s.register Rdi ≡ s.register Rdi', 'unmaps_pages'),
    ('the page where the bytes end stays', 'src/Unmap.antt',
     '(unmap_pages (s.register Rdi / page_bytes) (pages_for (s.register Rsi)) now) s.link after',
     '(unmap_pages (s.register Rdi / page_bytes) (s.register Rsi / page_bytes) now) s.link after', 'unmaps_pages'),
    ("somebody else's pages may go", 'src/Unmap.antt',
     'AreOwn (world_of now s) (s.register Rdi / page_bytes) (pages_for (s.register Rsi))',
     'AreOwn (world_of now s) (s.register Rdi / page_bytes) 1', 'unmaps_pages'),
    ('remap gives the address back', CODE, 'RemapCode = Enters (pos 0) ▹ Is (Mov Rax (Imm (pos 0)))',
     'RemapCode = Enters (pos 0) ▹ Is (Mov Rax (Reg Rdi))', 'grows_nothing'),
    ('a count of 1 wakes all', CODE, 'RefersToLabel (JumpIf Above) all', 'RefersToLabel (JumpIf AboveOrEqual) all',
     'wakes_sleepers'),
    ('all are woken in place of one', CODE, 'slot_of Function.WakeOne = 10', 'slot_of Function.WakeOne = 11', 'wakes_sleepers'),
    ('wake is for a word of 8 bytes', CODE, 'Is (Mov Rsi (Imm (pos 4)))\n    ▹ Is (Mov Rdx (Imm (pos 0)))',
     'Is (Mov Rsi (Imm (pos 8)))\n    ▹ Is (Mov Rdx (Imm (pos 0)))', 'wakes_sleepers'),
    ("wake doesn't test the address", CODE, '    ▹ Is (Mov Rdx (Reg Rdi))\n    ▹ Is (Alu And Rdx (Imm (pos 3)))\n'
     '    ▹ RefersToLabel (JumpIf NotEqual) done\n    ▹ Is (ZeroExtend Rsi', '    ▹ Is (ZeroExtend Rsi', 'wakes_sleepers'),
    ('wake asks at every even address', CODE, 'Is (Alu And Rdx (Imm (pos 3)))', 'Is (Alu And Rdx (Imm (pos 1)))', 'wakes_sleepers'),
    ('wake returns at the multiples of four', CODE, 'RefersToLabel (JumpIf NotEqual) done\n    ▹ Is (ZeroExtend Rsi',
     'RefersToLabel (JumpIf Equal) done\n    ▹ Is (ZeroExtend Rsi', 'wakes_sleepers'),
    ('macOS takes any address for a wake', 'src/Wake.antt', 'is_word : address % 4 ≡ 0', 'is_word : address ≡ address',
     'asks_to_wake'),
    ('a count of 1 wakes all, as the statement has it', 'src/Wake.antt', 'Woke (ltb 1 (s.register Rsi % 2 ^ 32))',
     'Woke (ltb 0 (s.register Rsi % 2 ^ 32))', 'wakes_sleepers'),
    ('wait names another clock', CODE, 'Is (Mov R8 (Imm (pos 32)))', 'Is (Mov R8 (Imm (pos 33)))', 'sleeps_there'),
    ('a wait with no limit takes the function with one', CODE, 'RefersToLabel (JumpIf Equal) forever',
     'RefersToLabel (JumpIf NotEqual) forever', 'sleeps_there'),
    ('a limit of 0 goes to macOS', CODE, 'RefersToLabel (JumpIf NotEqual) ready', 'RefersToLabel (JumpIf Equal) ready',
     'waits_there'),
    ("the upper half of the expected word stays", CODE, '    Is (ZeroExtend Rsi Bits32)\n    ▹ Is (Mov R9',
     '    Is (ZeroExtend Rsi Bits64)\n    ▹ Is (Mov R9', 'sleeps_there'),
    ('the word may be on the stack', 'src/Wait.antt', 'pub is_apart : IsApart top address 4', 'pub is_apart : top ≡ top',
     'waits_is_defined'),
    ('the word may be at any address', 'src/Wait.antt', 'pub is_word : address % 4 ≡ 0', 'pub is_word : address ≡ address',
     'calls_waiter'),
    ('the thread sleeps already', 'src/Wait.antt', '(isnt_asleep : any_sleeper (is_sleeper task.id) now.sleepers ≡ false)',
     '(isnt_asleep : now.sleepers ≡ now.sleepers)', 'calls_waiter'),
]

def check(scratch, change, jobs=1):
    """Checks a copy of the project after `change`: what antt says, and its status."""
    with open(os.path.join(project, 'antt-project.json')) as f:
        settings = json.load(f)
    settings['mounts'] = {name: os.path.normpath(os.path.join(project, path)) for name, path in settings['mounts'].items()}
    with open(os.path.join(scratch, 'antt-project.json'), 'w') as f:
        json.dump(settings, f)
    # The fragments are copied into the project, so that they can be changed.
    source = os.path.join(scratch, 'src')
    shutil.copytree(os.path.join(project, 'src'), source)
    for name in os.listdir(source):
        with open(os.path.join(source, name)) as f:
            text = f.read()
        with open(os.path.join(source, name), 'w') as f:
            f.write(text.replace('from Rattle.runtime.specs.Mac use', 'from RattleRuntimeMac.Code use'))
    shutil.copy(os.path.join(rattle, 'compiler/backend/runtime/specs/Mac.antt'), os.path.join(source, 'Code.antt'))
    with open(os.path.join(source, 'Lib.antt'), 'a') as f:
        f.write('pub mod Code\n')
    change()
    ran = subprocess.run([antt, 'check', '-j', str(jobs), scratch], capture_output=True, text=True,
                         env=dict(os.environ, ANTT_CACHE_DIR=cache))
    return ran.stdout + ran.stderr, ran.returncode

def attempt(it):
    what, file, old, new, proof = it
    with tempfile.TemporaryDirectory() as scratch:
        def change():
            path = os.path.join(scratch, file)
            with open(path) as f:
                text = f.read()
            assert text.count(old) == 1, 'the text of "%s" is there %d times' % (what, text.count(old))
            with open(path, 'w') as f:
                f.write(text.replace(old, new))
        said, status = check(scratch, change)
        # A refusal's first line names the kind and the declaration.
        refused = re.findall(re.escape(scratch) + r'/src/[A-Z]\w+\.antt:\d+:\d+: (\w+): .*?in `([^`]+)`', said, flags=re.M)
        refused = {name for kind, name in refused if kind not in ('note', 'Parse', 'Scope', 'DependsOnUnadmitted')}
        errors = [line for line in said.split('\n') if line.startswith(scratch) and ': note: ' not in line and ': warning: ' not in line]
        if status != 1 or proof not in refused:
            return '"%s" is not refused in %s (status %d; %s; %s)' % (what, proof, status, sorted(refused), errors[:3])

if __name__ == '__main__':
    cache = tempfile.mkdtemp()
    try:
        with tempfile.TemporaryDirectory() as scratch:
            said, status = check(scratch, lambda: None, 4)
            if status:
                sys.exit('the project itself is refused: ' + said[-2000:])
        chosen = [it for it in VARIANTS if not sys.argv[1:] or any(word in it[0] for word in sys.argv[1:])]
        with concurrent.futures.ThreadPoolExecutor(int(os.environ.get('JOBS', '4'))) as pool:
            failures = [it for it in pool.map(attempt, chosen) if it]
    finally:
        shutil.rmtree(cache)
    for it in failures:
        print(it)
    print('%d of %d variants are refused' % (len(chosen) - len(failures), len(chosen)))
    sys.exit(1 if failures else 0)
