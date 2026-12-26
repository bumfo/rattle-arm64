#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""code.py TREE WORK: checks that the contracts of the Mac's routines refuse wrong code. It changes one place of each
routine in a copy of the crate runtime, proves the crate, and requires that the proof about each of them fails. A routine
that is changed in several ways takes a run for each, about 45 seconds. TREE is
a folder that bootstrap/proof-a64/tree.sh made, or one with this repository for x86-64, and WORK a folder of prove.py in
which the crate is proved. RATTLE and ANTT are set as for prove.py. It puts TREE's files back."""

import os, re, subprocess, sys

TREE, WORK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
CRATE = 'compiler/backend/runtime'

# The file, the function, its text, and the wrong text.
VARIANTS = [
    ('system_library.rt', 'enter', 'Alu(Sub, Rsp, Imm(8 + room))', 'Alu(Sub, Rsp, Imm(room))'),
    ('system_library.rt', 'leave', 'Alu(Add, Rsp, Imm(8 + room))', 'Alu(Add, Rsp, Imm(room))'),
    ('system_library.rt', 'call', 'ZeroExtend(Rax, Width::Bits32));\n    }\n    call_slot',
     'SignExtend(Rax, Width::Bits32));\n    }\n    call_slot'),
    ('system_library.rt', 'take_error', 'Condition::NotEqual', 'Condition::Equal'),
    ('system_library.rt', 'pass_arguments', 'Mov(Rax, Reg(Rdi))', 'Mov(Rax, Reg(Rcx))'),
    ('system_library.rt', 'call_slot', 'start + 8 * slot as u64', 'start + 4 * slot as u64'),
    ('system_library.rt', 'call_at', 'offset as i32', '8 + offset as i32'),
    ('system_library.rt', 'call_at', 'asm.emit_a64(a::DMB_ISH);\n    asm.emit(CallIndirect', 'asm.emit(CallIndirect'),
    ('system_library.rt', 'call_at', 'CallIndirect(register));\n    asm.emit_a64(a::DMB_ISH);', 'CallIndirect(register));'),
    ('system_library.rt', 'call_at', 'a::DMB_ISH', 'a::DMB_ISHST'),
    ('macos/library.rt', 'call', 'function as usize', 'function as usize + 1'),
    ('macos/pages.rt', 'map', 'Mov(Rsi, Imm(1))', 'Mov(Rsi, Imm(0))'),
    ('macos/pages.rt', 'wish_for_segment', 'ShiftOp::Shl', 'ShiftOp::Shr'),
    ('macos/pages.rt', 'unmap', 'Condition::Equal', 'Condition::NotEqual'),
    ('macos/pages.rt', 'remap', 'Mov(Rax, Imm(0))', 'Mov(Rax, Imm(1))'),
    ('macos/pages.rt', 'call_munmap', 'Function::Unmap', 'Function::Protect'),
    ('macos/threads.rt', 'run_child', 'pages::call_munmap(asm)', 'library::call(asm, Function::Protect)'),
    ('macos/threads.rt', 'spawn', 'pages::call_munmap(&mut asm)', 'library::call(&mut asm, Function::Protect)'),
    ('macos/pages.rt', 'call_mmap', 'Mov(Rdi, Imm(0))', 'Mov(Rsi, Imm(0))'),
    ('macos/pages.rt', 'call_mmap_at', 'Imm(PROT_READ_WRITE)', 'Imm(1)'),
    ('macos/pages.rt', 'round_up_to_pages', 'PAGE_BYTES - 1', 'PAGE_BYTES'),
    ('macos.rt', 'wait', 'Imm(CLOCK)', 'Imm(0)'),
    ('macos.rt', 'wake', 'Function::WakeAll', 'Function::WakeOne'),
    ('macos.rt', 'wake', 'Imm(WORD_BYTES - 1)', 'Imm(WORD_BYTES)'),
    ('macos.rt', 'wake', 'asm.jump(JumpIf(Condition::NotEqual), done.label());', ''),
    ('macos.rt', 'report', 'MovAbs(Rdi, REPORT_DESCRIPTOR)', 'MovAbs(Rdi, 2)'),
    ('inputs.rt', 'pass_list', 'Alu(Add, Rsi, Imm(1))', 'Alu(Add, Rsi, Imm(2))'),
    ('macos.rt', 'object', 'routine(Runtime::Wait, "_wait", wait())', 'routine(Runtime::Wait, "_wait", wake())'),
    ('macos.rt', 'object', 'Some(slot) => slot,', 'Some(slot) => slot / 2,'),
    ('macos.rt', 'object', 'names.len() - 1', 'names.len() - 2'),
    ('macos.rt', 'object', 'Runtime::SystemCall(report)', 'Runtime::SystemCall(ItemId::root("write"))'),
    ('macos.rt', 'object', 'definitions.push(darwin::listed(aarch64::BOUND_NAMES, &names));', ''),
    ('macos/library.rt', 'names', 'NAMES.to_vec()', 'let mut all = NAMES.to_vec(); all.push("write"); all'),
    ('darwin.rt', 'overflow', 'a::brk(1)', 'a::brk(2)'),
    ('darwin.rt', 'panic', 'a::udf(0)', 'a::udf(1)'),
    ('darwin.rt', 'words', 'asm.emit_a64(word);', 'asm.emit_a64(word);\n        asm.emit_a64(word);'),
    ('macos/threads.rt', 'prepare', 'Function::SetDetached', 'Function::PrepareAttributes'),
    ('macos/threads.rt', 'load_attributes', 'Alu(Add, register', 'Alu(Sub, register'),
    ('macos/threads.rt', 'jump_if_error', 'Condition::NotEqual', 'Condition::Equal'),
    ('macos/threads.rt', 'protect_first_page', 'Mov(Rdi, Reg(Rax))', 'Mov(Rdi, Reg(Rcx))'),
    ('macos/threads.rt', 'leave_record', '8 - RECORD_BYTES', '-RECORD_BYTES'),
    ('macos/threads.rt', 'leave_record', 'asm.emit_ordered(Store(Width::Bits64, at(Rsi, 16', 'asm.emit(Store(Width::Bits64, at(Rsi, 16'),
    ('macos/threads.rt', 'spawn', 'asm.bind(refused);', 'asm.bind(refused);\n    asm.emit(Mov(Rax, Imm(0)));'),
    ('macos/threads.rt', 'run_child', 'asm.emit_a64(a::DMB_ISH);', ''),
    ('macos/threads.rt', 'run_child', 'a::DMB_ISH', 'a::DMB_ISHST'),
    ('macos/threads.rt', 'run_child', 'asm.emit_a64(a::wait_for(C_STACK));', ''),
    ('macos/threads.rt', 'save_c', '19 + 2 * i, 20 + 2 * i', '20 + 2 * i, 19 + 2 * i'),
    ('macos/threads.rt', 'restore_c', 'a::wait_for(30)', 'a::wait_for(29)'),
    ('macos/start.rt', 'start', 'thread::fill_in_pointers(&mut asm);', ''),
    ('macos/start.rt', 'start', 'asm.jump(Jump, ready.label());', ''),
    ('macos/start.rt', 'start', 'last.refer(Call, main);', ''),
    ('fills.rt', 'impl-Fills-finish_between', 'self.make_tables(&mut rest);', ''),
    ('fills.rt', 'impl-Fills-finish_between', 'rest.append(&last.finish_short());', ''),
    ('fills.rt', 'start_all', 'start(asm, *id);', ''),
    ('fills.rt', 'fill_all', 'hole.fill(asm);', ''),
    ('macos/start.rt', 'enter_region', 'Mov(R12, Reg(R11))', 'Mov(R11, Reg(R12))'),
    ('macos/start.rt', 'enter_region', 'Alu(Add, R15, Imm(pages::PAGE_BYTES))', 'Alu(Add, R15, Imm(0))'),
    ('macos/start.rt', 'enter_region', 'stack_end + GAP_BYTES as u64', 'stack_end'),
    ('macos/start.rt', 'copy_strings', 'Mov(R10, Reg(R11))', 'Mov(R10, Reg(Rsi))'),
    ('macos/start.rt', 'copy_strings', 'end_list(asm);\n    asm.emit(Mov(Rcx', 'asm.emit(Mov(Rcx'),
    ('macos/start.rt', 'end_list', 'at(R11, -8)', 'at(R11, 0)'),
    ('macos/start.rt', 'ignore_broken_pipes', 'Imm(SIGPIPE)', 'Imm(SIGPIPE + 1)'),
]

def changed(text, function, old, new):
    """The text with the first `old` in the body of `function` replaced. A method's name is as in the proofs."""
    found = re.search(r'^( *)(?:pub(?:.crate.)? )?fn %s(?:<[^>]*>)?\(' % function.split('-')[-1], text, flags=re.M)
    start = found.start()
    end = text.index('\n%s}\n' % found[1], start)
    assert old in text[start:end], (function, old)
    return text[:start] + text[start:end].replace(old, new, 1) + text[end:]

def rounds():
    """The variants in as few lists as there can be, where no list has two of one function."""
    lists = []
    for it in VARIANTS:
        for some in lists:
            if all(it[:2] != other[:2] for other in some):
                some.append(it)
                break
        else:
            lists.append([it])
    return lists

def refusals(variants, right):
    """Which functions of the crate with these changes have a proof that fails, and what the proofs' log says."""
    source = os.path.join(TREE, 'rattle', CRATE, 'src')
    wrong = dict(right)
    for file, function, old, new in variants:
        path = os.path.join(source, file)
        wrong[path] = changed(wrong[path], function, old, new)
    log = os.path.join(WORK, CRATE, 'runtime.theorem.log')
    if os.path.exists(log):
        os.remove(log)
    try:
        for path, text in wrong.items():
            with open(path, 'w') as f:
                f.write(text)
        subprocess.run([sys.executable, TREE + '/rattle/bootstrap/darwin/prove.py', '--work', WORK, '//' + CRATE],
                       stdout=subprocess.DEVNULL, cwd=TREE + '/rattle')
    finally:
        for path, text in right.items():
            with open(path, 'w') as f:
                f.write(text)
    if not os.path.exists(log):
        with open(log.replace('theorem', 'contracts')) as f:
            sys.exit('the changed code is no program: ' + f.read()[:1000])
    with open(log) as f:
        said = f.read()
    refused = set(re.findall(r'^error: `([\w-]+)` has goals', said, flags=re.M))
    # The log names the place of a written proof or invariant, and its name is the last above it.
    for file, line in re.findall(r'(proofs/[\w/]+\.antt):(\d+):', said):
        with open(os.path.join(TREE, 'rattle', CRATE, file)) as f:
            names = re.findall(r'^(?:abbrev )?(?:pub )?([\w-]+) :', ''.join(f.readlines()[:int(line)]), flags=re.M)
        refused.update(names[-1:])
    return refused, said

def main():
    source, right = os.path.join(TREE, 'rattle', CRATE, 'src'), {}
    for file in {it[0] for it in VARIANTS}:
        with open(os.path.join(source, file)) as f:
            right[os.path.join(source, file)] = f.read()
    kept = 0
    for variants in rounds():
        refused, said = refusals(variants, right)
        for file, function, old, new in variants:
            name = file[:-3].replace('/', '-') + '-' + function
            if not any(it == name or it.startswith(name + '-') for it in refused):
                kept += 1
                print('not refused: %s with %r\n%s' % (name, new, said[-3000:]))
    print('%d of %d changed routines are refused' % (len(VARIANTS) - kept, len(VARIANTS)))
    sys.exit(1 if kept else 0)

if __name__ == '__main__':
    main()
