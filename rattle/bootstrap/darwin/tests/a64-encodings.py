#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# a64-encodings.py: checks that A64.antt translates each x86-64 instruction here to the words that clang
# assembles from the A64 code beside it. Runs on a Mac with antt built, from any folder:
#
#   ANTT=path/to/antt bootstrap/darwin/tests/a64-encodings.py
#
# It needs build/mounts, which bootstrap/mounts/generate.sh makes.

import json, os, re, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
rattle = os.path.realpath(os.path.join(here, '..', '..', '..'))
backend = os.path.join(rattle, 'bootstrap', 'backend-a64')
antt = os.environ.get('ANTT', 'antt')

# Each case: an x86-64 instruction, and the A64 code that it must become. Labels 1 and 2 are local to
# a case. The words of a zero extension differ from clang's, which writes the same thing in 32 bits.
cases = [
 ("Mov Rax (Reg Rcx)", "mov x0, x1"),
 ("Mov Rsp (Reg Rax)", "mov x27, x0"),
 ("Mov Rbp (Mem (record { base = Rbp; offset = pos 0 }))", "ldur x29, [x29, #0]"),
 ("Mov R11 (Mem (record { base = Rbp; offset = negsuc 15 }))", "ldur x9, [x29, #-16]"),
 ("Mov Rax (Mem (record { base = Rbp; offset = negsuc 263 }))", "mov x17, #-264\n ldr x0, [x29, x17]"),
 ("Mov Rax (Mem (record { base = Rsp; offset = pos 4096 }))", "ldr x0, [x27, #4096]"),
 ("Mov Rax (Mem (record { base = Rsp; offset = pos 4100 }))", "mov x17, #4100\n ldr x0, [x27, x17]"),
 ("Mov Rax (Imm (pos 42))", "movz x0, #42"),
 ("Mov Rax (Imm (negsuc 0))", "movn x0, #0"),
 ("Mov Rax (Imm (negsuc 41))", "movn x0, #41"),
 ("MovAbs Rdx 0x123456789abcdef0", "movz x2, #0xdef0\n movk x2, #0x9abc, lsl 16\n movk x2, #0x5678, lsl 32\n movk x2, #0x1234, lsl 48"),
 ("MovAbs Rdx 0xffff0000ffff1234", "movn x2, #0xedcb\n movk x2, #0, lsl 32"),
 ("MovAbs Rdx 0x10000", "movz x2, #1, lsl 16"),
 ("Lea Rax (record { base = Rsp; offset = negsuc 23 })", "sub x0, x27, #24"),
 ("Lea Rbp (record { base = Rsp; offset = negsuc 7 })", "sub x29, x27, #8"),
 ("Lea Rsp (record { base = Rbp; offset = pos 8 })", "add x27, x29, #8"),
 ("Lea Rax (record { base = Rsp; offset = negsuc 100000 })", "sub x0, x27, #24, lsl 12\n sub x0, x0, #1697"),
 ("Lea Rax (record { base = Rsp; offset = pos 0 })", "mov x0, x27"),
 ("LeaWide Rax 70000", "movz x16, #4464\n movk x16, #1, lsl 16\n add x0, x0, w16, sxtw"),
 ("LeaWide Rcx 4294967295", "movz x16, #0xffff\n movk x16, #0xffff, lsl 16\n add x1, x1, w16, sxtw"),
 ("LeaWide Rcx 0", "movz x16, #0\n movk x16, #0, lsl 16\n add x1, x1, w16, sxtw"),
 ("Load Rax Bits8 (record { base = Rcx; offset = pos 3 })", "ldurb w0, [x1, #3]"),
 ("Load Rax Bits16 (record { base = Rcx; offset = pos 300 })", "ldrh w0, [x1, #300]"),
 ("Load Rax Bits32 (record { base = Rcx; offset = pos 302 })", "mov x17, #302\n ldr w0, [x1, x17]"),
 ("Store Bits64 (record { base = Rsp; offset = negsuc 7 }) Rbp", "stur x29, [x27, #-8]"),
 ("Store Bits8 (record { base = Rdi; offset = pos 1000 }) R8", "strb w6, [x5, #1000]"),
 ("Store Bits32 (record { base = Rdi; offset = negsuc 3 }) R15", "stur w21, [x5, #-4]"),
 ("ZeroExtend Rax Bits8", "uxtb x0, w0"),
 ("ZeroExtend Rax Bits16", "uxth x0, w0"),
 ("ZeroExtend Rax Bits32", "mov w0, w0"),
 ("SignExtend Rcx Bits8", "sxtb x1, w1"),
 ("SignExtend Rcx Bits16", "sxth x1, w1"),
 ("SignExtend Rcx Bits32", "sxtw x1, w1"),
 ("Alu Add Rax (Reg Rcx)", "adds x0, x0, x1\n cfinv"),
 ("Alu Sub Rax (Reg Rcx)", "subs x0, x0, x1"),
 ("Alu Cmp Rax (Reg R15)", "cmp x0, x21"),
 ("Alu Adc Rax (Reg Rcx)", "cfinv\n adcs x0, x0, x1\n cfinv"),
 ("Alu Sbb Rax (Reg Rcx)", "sbcs x0, x0, x1"),
 ("Alu And Rax (Reg Rcx)", "ands x0, x0, x1\n cfinv"),
 ("Alu Or Rax (Reg Rcx)", "orr x0, x0, x1\n tst x0, x0\n cfinv"),
 ("Alu Xor Rax (Reg Rcx)", "eor x0, x0, x1\n tst x0, x0\n cfinv"),
 ("Alu Add Rax (Imm (pos 7))", "adds x0, x0, #7\n cfinv"),
 ("Alu Sub Rax (Imm (pos 4095))", "subs x0, x0, #4095"),
 ("Alu Cmp Rax (Imm (pos 0))", "cmp x0, #0"),
 ("Alu Cmp Rax (Imm (negsuc 0))", "movn x16, #0\n cmp x0, x16"),
 ("Alu And Rax (Imm (pos 255))", "movz x16, #255\n ands x0, x0, x16\n cfinv"),
 ("Alu Add Rax (Mem (record { base = Rbp; offset = negsuc 31 }))", "ldur x16, [x29, #-32]\n adds x0, x0, x16\n cfinv"),
 ("Imul Rax (Reg Rcx)", "mul x0, x0, x1"),
 ("Cqo", "asr x2, x0, #63"),
 ("Mul Rcx", "umulh x16, x0, x1\n mul x0, x0, x1\n mov x2, x16"),
 ("Div Rcx", "udiv x16, x0, x1\n msub x2, x16, x1, x0\n mov x0, x16"),
 ("Idiv Rcx", "sdiv x16, x0, x1\n msub x2, x16, x1, x0\n mov x0, x16"),
 ("Shift Shl Rax", "lsl x0, x0, x1"),
 ("Shift Shr Rax", "lsr x0, x0, x1"),
 ("Shift Sar Rax", "asr x0, x0, x1"),
 ("ShiftImm Shl Rax 3", "lsl x0, x0, #3"),
 ("ShiftImm Shr Rax 63", "lsr x0, x0, #63"),
 ("ShiftImm Sar Rax 1", "asr x0, x0, #1"),
 ("Set Equal Rax", "cset w16, eq\n bfxil x0, x16, #0, #8"),
 ("Set Below Rcx", "cset w16, lo\n bfxil x1, x16, #0, #8"),
 ("Set Above Rcx", "cset w16, hi\n bfxil x1, x16, #0, #8"),
 ("Set Less Rcx", "cset w16, lt\n bfxil x1, x16, #0, #8"),
 ("Set Parity Rcx", "cset w16, vs\n bfxil x1, x16, #0, #8"),
 ("Set GreaterOrEqual Rcx", "cset w16, ge\n bfxil x1, x16, #0, #8"),
 ("Cmov LessOrEqual Rax Rcx", "csel x0, x1, x0, le"),
 ("Bits Lzcnt Rax Rcx", "clz x0, x1"),
 ("Bits Tzcnt Rax Rcx", "rbit x16, x1\n clz x0, x16"),
 ("Bits Popcnt Rax Rcx", "fmov d16, x1\n cnt v16.8b, v16.8b\n addv b16, v16.8b\n fmov x0, d16"),
 ("Locked LockedOp.Swap Bits64 (record { base = Rcx; offset = pos 0 }) Rax", "swpal x0, x0, [x1]"),
 ("Locked LockedOp.Add Bits8 (record { base = Rsp; offset = pos 8 }) Rax", "add x17, x27, #8\n ldaddalb w0, w0, [x17]"),
 ("Locked LockedOp.Add Bits32 (record { base = Rcx; offset = pos 0 }) Rax", "ldaddal w0, w0, [x1]"),
 ("Locked LockedOp.CompareSwap Bits64 (record { base = Rcx; offset = pos 0 }) Rdx", "mov x16, x0\n casal x16, x2, [x1]\n mov x0, x16"),
 ("Locked LockedOp.CompareSwap Bits16 (record { base = Rcx; offset = pos 0 }) Rdx", "mov x16, x0\n casalh w16, w2, [x1]\n mov x0, x16"),
 ("ToXmm Xmm1 Rax", "fmov d1, x0"),
 ("FromXmm Double Rax Xmm0", "fmov x0, d0"),
 ("FromXmm Single Rax Xmm0", "fmov w0, s0"),
 ("Float FloatOp.Add Double Xmm0 Xmm1", "fadd d0, d0, d1"),
 ("Float FloatOp.Sub Single Xmm0 Xmm1", "fsub s0, s0, s1"),
 ("Float FloatOp.Mul Double Xmm0 Xmm1", "fmul d0, d0, d1"),
 ("Float FloatOp.Div Single Xmm0 Xmm1", "fdiv s0, s0, s1"),
 ("Float FloatOp.Sqrt Double Xmm0 Xmm1", "fsqrt d0, d1"),
 ("Float (FloatOp.Round TowardZero) Double Xmm0 Xmm1", "frintz d0, d1"),
 ("Float (FloatOp.Round TiesEven) Single Xmm0 Xmm1", "frintn s0, s1"),
 ("Float (FloatOp.Round TowardNegative) Double Xmm0 Xmm1", "frintm d0, d1"),
 ("Float (FloatOp.Round TowardPositive) Double Xmm0 Xmm1", "frintp d0, d1"),
 ("Ucomis Double Xmm0 Xmm1", "fcmp d0, d1\n b.vc 1f\n movz x16, #0x5000, lsl 16\n msr nzcv, x16\n1:"),
 ("Ucomis Single Xmm1 Xmm0", "fcmp s1, s0\n b.vc 1f\n movz x16, #0x5000, lsl 16\n msr nzcv, x16\n1:"),
 ("IntToFloat Double Xmm0 Rax", "scvtf d0, x0"),
 ("IntToFloat Single Xmm0 Rax", "scvtf s0, x0"),
 ("FloatToInt Double Rax Xmm0", "fcvtzs x0, d0"),
 ("FloatToInt Single Rax Xmm0", "fcvtzs x0, s0"),
 ("FloatToFloat Double Xmm1 Xmm0", "fcvt d1, s0"),
 ("FloatToFloat Single Xmm1 Xmm0", "fcvt s1, d0"),
 ("Relative Jump 0", "b 1f\n1:"),
 ("Relative Jump 4", "b 1f\n .word 0\n1:"),
 ("Relative Jump 4294967292", "1: b 1b"),
 ("Relative (JumpIf Less) 8", "b.ge 2f\n b 1f\n2: .word 0\n .word 0\n1:"),
 ("Relative (JumpIf Equal) 4294967288", "1: b.ne 2f\n b 1b\n2:"),
 ("Relative Call 0", "sub x27, x27, #8\n adr x16, 2f\n str x16, [x27]\n b 2f\n2:"),
 ("Relative (LoadAddress Rax) 4294967280", "1: adr x0, 1b\n movz x17, #0\n movk x17, #0, lsl 16\n add x0, x0, w17, sxtw"),
 ("Relative (LoadAddress Rax) 100", "1: adr x0, 1b\n movz x17, #116\n movk x17, #0, lsl 16\n add x0, x0, w17, sxtw"),
 ("CallIndirect Rax", "sub x27, x27, #8\n adr x16, 2f\n str x16, [x27]\n br x0\n2:"),
 ("JumpIndirect Rax", "br x0"),
 ("Ret", "ldr x16, [x27], #8\n br x16"),
 ("Ud2", "udf #1"),
]

same_meaning = {
    "ZeroExtend Rax Bits8": [0xd3401c00],
    "ZeroExtend Rax Bits16": [0xd3403c00],
    "ZeroExtend Rax Bits32": [0xd3407c00],
}

with open(os.path.join(backend, 'src', 'A64.antt')) as f:
    text = f.read()
imports = text[text.index('from Rattle.assembler.specs.Instructions use'):text.index('from RattleIntegers')]

work = tempfile.mkdtemp()
os.mkdir(os.path.join(work, 'src'))
project = json.load(open(os.path.join(backend, 'antt-project.json')))
mounts = {name: os.path.normpath(os.path.join(backend, path)) for name, path in project['mounts'].items()}
mounts['RattleMini'] = backend
json.dump({'name': 'A64Encodings', 'mounts': mounts, 'native-extensions': project['native-extensions']},
          open(os.path.join(work, 'antt-project.json'), 'w'))
with open(os.path.join(work, 'src', 'Lib.antt'), 'w') as f:
    f.write('from Prim.Native.Nat use ℕ\nfrom RattleMini.A64 use translate\n' + imports +
            'from RattleIntegers.Integer use negsuc, pos\nfrom std.List use List, [], ◌∷◌\n'
            'from std.Option use Option\n\ncases : List (Option (List ℕ))\ncases = [\n' +
            ',\n'.join('  translate (%s)' % c for c, _ in cases) + '\n]\n')
with open(os.path.join(work, 'cases.s'), 'w') as f:
    f.write('.text\n')
    for i, (_, code) in enumerate(cases):
        for label in ('1', '2'):
            code = re.sub(r'\b%s([:fb])' % label, r'%d%s\1' % (i, label), code)
        f.write('case%d:\n %s\n' % (i, code))
    f.write('end:\n')

found = subprocess.run([antt, 'nf', 'src/Lib.antt', 'cases'], cwd=work, capture_output=True, text=True)
if found.returncode != 0:
    sys.exit(found.stdout + found.stderr)
results = re.findall(r'std\.Option\.(?:some \(([0-9 ∷]*)\[\]\)|(none))', found.stdout)
got = [None if none else [int(n) for n in words.replace('∷', ' ').split()] for words, none in results]

subprocess.run(['clang', '-c', '-target', 'arm64-apple-macos', '-march=armv8.4-a+lse', 'cases.s', '-o', 'cases.o'],
               cwd=work, check=True)
symbols = subprocess.run(['nm', '-n', 'cases.o'], cwd=work, capture_output=True, text=True, check=True).stdout
address = {p[2]: int(p[0], 16) for p in (line.split() for line in symbols.splitlines()) if len(p) == 3}
dump = subprocess.run(['otool', '-t', 'cases.o'], cwd=work, capture_output=True, text=True, check=True).stdout
words = [int(w, 16) for line in dump.splitlines()[2:] for w in line.split()[1:]]

wrong = 0
for i, (case, _) in enumerate(cases):
    start, end = address['case%d' % i] // 4, address.get('case%d' % (i + 1), address['end']) // 4
    wanted = same_meaning.get(case, words[start:end])
    # A case may pad with zero words after its code, to give a jump room.
    if got[i] is None or got[i] != wanted[:len(got[i])] or any(wanted[len(got[i]):]):
        wrong += 1
        print('wrong:', case, [hex(w) for w in got[i] or []], 'not', [hex(w) for w in wanted])
print('%d of %d cases are wrong' % (wrong, len(cases)))
sys.exit(1 if wrong else 0)
