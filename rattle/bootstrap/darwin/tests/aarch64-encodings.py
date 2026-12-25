#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# aarch64-encodings.py: checks the AArch64 code that the compiler's assembler writes for each case here
# against the words that clang assembles from the A64 code beside it.
#
#   aarch64-encodings.py                     does both of the steps below, and builds and runs the program between them
#   aarch64-encodings.py generate FOLDER     writes FOLDER/main.rt, a program that prints each case's words
#   aarch64-encodings.py check FOLDER OUTPUT compares that program's output with clang's words
#
# The program uses the crate `assembler` and those below it, as they are for a compiler that is built on a
# Mac (../overlay): the cases choose AArch64 code for themselves. The check needs clang for arm64, and runs on
# a Mac after ../../../bootstrap-darwin.sh, with the GNU tools first on PATH. RATTLE is the compiler (build/rattle by
# default), and LIBRARY the folder with its crates (build/stage2).

import os, re, subprocess, sys, tempfile

# Each case: Rattle statements on `asm`, an Assembler that writes AArch64 code, and the A64 code that
# they must give. "refused" means that `finish` must refuse the code. Labels 1 and 2 are local to a case.
# A case may give fewer words than clang's code, which then has to continue with zeros only: `.space`
# makes room for a far jump.
cases = [
 ("asm.emit(Mov(Rax, Reg(Rcx)));", "mov x0, x1"),
 ("asm.emit(Mov(Rsp, Reg(Rax)));", "cbz x0, .+4\n mov sp, x0"),
 ("asm.emit(Mov(Rax, Reg(Rsp)));", "mov x0, sp"),
 ("asm.emit(Mov(Rbp, Mem(at(Rbp, 0))));", "ldr x29, [x29]"),
 ("asm.emit(Mov(R11, Mem(at(Rbp, -16))));", "ldur x8, [x29, #-16]"),
 ("asm.emit(Mov(Rax, Mem(at(Rbp, -264))));", "mov x17, #-264\n ldr x0, [x29, x17]"),
 ("asm.emit(Mov(Rax, Mem(at(Rsp, 4096))));", "add x17, sp, #1, lsl 12\n ldr x0, [x17]"),
 ("asm.emit(Mov(Rax, Mem(at(Rsp, 4100))));", "add x17, sp, #1, lsl 12\n add x17, x17, #4\n ldr x0, [x17]"),
 ("asm.emit(Mov(Rax, Imm(42)));", "mov x0, #42"),
 ("asm.emit(Mov(Rax, Imm(-1)));", "movn x0, #0"),
 ("asm.emit(Mov(Rax, Imm(-42)));", "movn x0, #41"),
 ("asm.emit(Mov(Rsp, Mem(at(Rbp, -8))));", "ldur x16, [x29, #-8]\n cbz x16, .+4\n mov sp, x16"),
 ("asm.emit(MovAbs(Rdx, 0x123456789abcdef0));",
  "movz x2, #0xdef0\n movk x2, #0x9abc, lsl 16\n movk x2, #0x5678, lsl 32\n movk x2, #0x1234, lsl 48"),
 ("asm.emit(MovAbs(Rdx, 0xffff0000ffff1234));", "movn x2, #0xedcb\n movk x2, #0, lsl 32"),
 ("asm.emit(MovAbs(Rdx, 0x10000));", "movz x2, #1, lsl 16"),
 ("asm.emit(Lea(Rax, at(Rsp, -24)));", "sub x0, sp, #24"),
 ("asm.emit(Lea(Rbp, at(Rsp, -8)));", "sub x29, sp, #8"),
 ("asm.emit(Lea(Rsp, at(Rbp, 8)));", "cbz x29, .+4\n add sp, x29, #8"),
 ("asm.emit(Lea(Rax, at(Rsp, -100001)));", "sub x0, sp, #24, lsl 12\n sub x0, x0, #1697"),
 ("asm.emit(Lea(Rax, at(Rsp, 0)));", "mov x0, sp"),
 ("asm.emit(Lea(Rsp, at(Rsp, -32768)));", "sub sp, sp, #8, lsl 12"),
 ("asm.emit(Lea(Rax, at(Rcx, 0x7fffffff)));", "movz x17, #0xffff\n movk x17, #0x7fff, lsl 16\n add x0, x1, x17, uxtx"),
 ("asm.emit(LeaWide(Rax, 70000));", "add x0, x0, #17, lsl 12\n add x0, x0, #368"),
 ("asm.emit(LeaWide(Rcx, 4294967295));", "sub x1, x1, #1"),
 ("asm.emit(LeaWide(Rcx, 0));", "add x1, x1, #0"),
 ("asm.emit(Load(Rax, Bits8, at(Rcx, 3)));", "ldrb w0, [x1, #3]"),
 ("asm.emit(Load(Rax, Bits16, at(Rcx, 300)));", "ldrh w0, [x1, #300]"),
 ("asm.emit(Load(Rax, Bits32, at(Rcx, 302)));", "ldur w0, [x1, #302]" if False else "mov x17, #302\n ldr w0, [x1, x17]"),
 ("asm.emit(Load(Rax, Bits32, at(Rcx, -4)));", "ldur w0, [x1, #-4]"),
 ("asm.emit(Store(Bits64, at(Rsp, -8), Rbp));", "sub x17, sp, #8\n str x29, [x17]"),
 ("asm.emit(Store(Bits8, at(Rdi, 1000), R8));", "strb w5, [x4, #1000]"),
 ("asm.emit(Store(Bits32, at(Rdi, -4), R15));", "stur w23, [x4, #-4]"),
 ("asm.emit(Store(Bits64, at(Rbp, -16), Rsp));", "mov x16, sp\n stur x16, [x29, #-16]"),
 ("asm.emit(ZeroExtend(Rax, Bits8));", "ubfx x0, x0, #0, #8"),
 ("asm.emit(ZeroExtend(Rax, Bits16));", "ubfx x0, x0, #0, #16"),
 ("asm.emit(ZeroExtend(Rax, Bits32));", "mov w0, w0"),
 ("asm.emit(SignExtend(Rcx, Bits8));", "sxtb x1, w1"),
 ("asm.emit(SignExtend(Rcx, Bits16));", "sxth x1, w1"),
 ("asm.emit(SignExtend(Rcx, Bits32));", "sxtw x1, w1"),
 ("asm.emit(Alu(AluOp::Add, Rax, Reg(Rcx)));", "adds x0, x0, x1"),
 ("asm.emit(Alu(AluOp::Sub, Rax, Reg(Rcx)));", "subs x0, x0, x1"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(R15)));", "cmp x0, x23"),
 ("asm.emit(Alu(AluOp::Cmp, Rsp, Reg(R15)));", "cmp sp, x23"),
 ("asm.emit(Alu(AluOp::And, Rax, Reg(Rcx)));", "ands x0, x0, x1"),
 ("asm.emit(Alu(AluOp::Or, Rax, Reg(Rcx)));", "orr x0, x0, x1\n tst x0, x0"),
 ("asm.emit(Alu(AluOp::Xor, Rax, Reg(Rcx)));", "eor x0, x0, x1"),
 ("asm.emit(Alu(AluOp::Add, Rax, Imm(7)));", "adds x0, x0, #7"),
 ("asm.emit(Alu(AluOp::Add, Rax, Imm(-7)));", "subs x0, x0, #7"),
 ("asm.emit(Alu(AluOp::Sub, Rax, Imm(4095)));", "subs x0, x0, #4095"),
 ("asm.emit(Alu(AluOp::Sub, Rax, Imm(-4096)));", "adds x0, x0, #1, lsl 12"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Imm(0)));", "cmp x0, #0"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Imm(-1)));", "cmn x0, #1"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Imm(0x12345)));", "mov x17, #0x2345\n movk x17, #1, lsl 16\n cmp x0, x17"),
 ("asm.emit(Alu(AluOp::And, Rax, Imm(255)));", "mov x17, #255\n ands x0, x0, x17"),
 ("asm.emit(Alu(AluOp::Add, Rax, Mem(at(Rbp, -32))));", "ldur x17, [x29, #-32]\n adds x0, x0, x17"),
 ("asm.emit(Alu(AluOp::Sub, Rsp, Imm(8)));", "subs x16, sp, #8\n mov sp, x16"),
 ("asm.emit(Alu(AluOp::Add, Rsp, Imm(8)));", "adds x16, sp, #8\n mov sp, x16"),
 ("asm.emit(Alu(AluOp::Sub, Rsp, Reg(Rax)));", "mov x16, sp\n subs x16, x16, x0\n cbz x16, .+4\n mov sp, x16"),
 ("asm.emit(Alu(AluOp::And, Rsp, Imm(-16)));", "mov x16, sp\n movn x17, #15\n ands x16, x16, x17\n cbz x16, .+4\n mov sp, x16"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); asm.emit(Alu(AluOp::Sbb, Rdx, Reg(R8)));",
  "cmp x0, x1\n sbcs x2, x2, x5"),
 ("asm.emit(Alu(AluOp::Add, Rax, Reg(Rcx))); asm.emit(Alu(AluOp::Adc, Rdx, Reg(R8)));",
  "adds x0, x0, x1\n adcs x2, x2, x5"),
 ("asm.emit(Alu(AluOp::Sub, Rax, Reg(Rcx))); asm.emit(Alu(AluOp::Adc, Rdx, Imm(0)));",
  "subs x0, x0, x1\n movz x17, #0\n adcs x2, x2, x17"),
 ("asm.emit(Alu(AluOp::Add, Rax, Reg(Rcx))); asm.emit(Alu(AluOp::Sbb, Rdx, Reg(Rdx)));",
  "adds x0, x0, x1\n sbcs x2, x2, x2"),
 ("asm.emit(Alu(AluOp::Sbb, Rdx, Reg(Rdx)));", "sbcs x2, x2, x2"),
 ("asm.emit(Imul(Rax, Reg(Rcx)));", "mul x0, x0, x1"),
 ("asm.emit(Imul(Rax, Imm(-1)));", "movn x17, #0\n mul x0, x0, x17"),
 ("asm.emit(Cqo);", "asr x2, x0, #63"),
 ("asm.emit(Mul(Rcx));", "umulh x16, x0, x1\n mul x0, x0, x1\n mov x2, x16"),
 ("asm.emit(Div(Rcx));",
  "mov x9, x1\n cmp x2, #0\n b.ne 1f\n udiv x16, x0, x9\n msub x2, x16, x9, x0\n mov x0, x16\n b 3f\n"
  "1: mov x10, #64\n2: adds x0, x0, x0\n adcs x2, x2, x2\n cset w12, hs\n subs x11, x2, x9\n"
  " csinc x12, x12, xzr, lo\n cmp x12, #0\n csel x2, x11, x2, ne\n cinc x0, x0, ne\n subs x10, x10, #1\n"
  " b.ne 2b\n3:"),
 ("asm.emit(Idiv(Rcx));", "sdiv x16, x0, x1\n msub x2, x16, x1, x0\n mov x0, x16"),
 ("asm.emit(Shift(ShiftOp::Shl, Rax));", "lsl x0, x0, x1"),
 ("asm.emit(Shift(ShiftOp::Shr, Rax));", "lsr x0, x0, x1"),
 ("asm.emit(Shift(ShiftOp::Sar, Rax));", "asr x0, x0, x1"),
 ("asm.emit(ShiftImm(ShiftOp::Shl, Rax, 3));", "lsl x0, x0, #3"),
 ("asm.emit(ShiftImm(ShiftOp::Shr, Rax, 63));", "lsr x0, x0, #63"),
 ("asm.emit(ShiftImm(ShiftOp::Sar, Rax, 1));", "asr x0, x0, #1"),
 ("asm.emit(ShiftImm(ShiftOp::Shl, Rax, 0));", "ubfm x0, x0, #0, #63"),
 ("asm.emit(Rorx(Rax, 7));", "ror x0, x0, #7"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); asm.emit(Set(Condition::Below, Rax));",
  "cmp x0, x1\n cset w16, lo\n bfxil x0, x16, #0, #8"),
 ("asm.emit(Alu(AluOp::Add, Rax, Reg(Rcx))); asm.emit(Set(Condition::Below, Rax));",
  "adds x0, x0, x1\n cset w16, lo\n bfxil x0, x16, #0, #8"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); asm.emit(Cmov(Condition::Less, Rax, Rcx));",
  "cmp x0, x1\n csel x0, x1, x0, lt"),
 ("asm.emit(Ucomis(Precision::Double, Xmm0, Xmm1)); asm.emit(Set(Condition::Parity, Rax));",
  "fcmp d0, d1\n cset w16, vs\n bfxil x0, x16, #0, #8"),
 ("asm.emit(Ucomis(Precision::Single, Xmm0, Xmm1)); asm.emit(Cmov(Condition::Above, Rax, Rcx));",
  "fcmp s0, s1\n csel x0, x1, x0, hi"),
 ("asm.emit(Alu(AluOp::And, Rax, Reg(Rcx))); asm.emit(Set(Condition::Above, Rax));",
  "ands x0, x0, x1\n cset w16, hi\n bfxil x0, x16, #0, #8"),
 ("asm.emit(Set(Condition::Equal, Rax));", "cset w16, eq\n bfxil x0, x16, #0, #8"),
 ("asm.emit(Alu(AluOp::Add, Rax, Reg(Rcx))); asm.emit(Set(Condition::Above, Rax));",
  "adds x0, x0, x1\n cset w16, hi\n bfxil x0, x16, #0, #8"),
 ("asm.emit(Bits(BitsOp::Popcnt, Rax, Rcx));",
  "fmov d16, x1\n cnt v16.8b, v16.8b\n addv b16, v16.8b\n fmov x0, d16"),
 ("asm.emit(Bits(BitsOp::Lzcnt, Rax, Rcx));", "clz x0, x1"),
 ("asm.emit(Bits(BitsOp::Tzcnt, Rax, Rcx));", "rbit x16, x1\n clz x0, x16"),
 ("asm.emit(Locked(LockedOp::Swap, Bits64, at(Rdi, 0), Rax));", "swpal x0, x0, [x4]"),
 ("asm.emit(Locked(LockedOp::Add, Bits32, at(Rdi, 8), Rsi));", "add x17, x4, #8\n ldaddal w3, w3, [x17]"),
 ("asm.emit(Locked(LockedOp::CompareSwap, Bits64, at(Rdi, 0), Rdx));",
  "eor x9, x0, x0\n add x17, x4, x9\n mov x16, x0\n casal x16, x2, [x17]\n cmp x0, x16\n mov x0, x16"),
 ("asm.emit(Locked(LockedOp::CompareSwap, Bits32, at(Rdi, 0), Rdx));",
  "eor x9, x0, x0\n add x17, x4, x9\n mov x16, x0\n casal w16, w2, [x17]\n cmp w0, w16\n mov x0, x16"),
 ("asm.emit(Locked(LockedOp::CompareSwap, Bits8, at(Rdi, 0), Rdx));",
  "eor x9, x0, x0\n add x17, x4, x9\n mov x16, x0\n casalb w16, w2, [x17]\n cmp w16, w0, uxtb\n mov x0, x16"),
 ("asm.emit(Locked(LockedOp::CompareSwap, Bits16, at(Rdi, 0), Rdx));",
  "eor x9, x0, x0\n add x17, x4, x9\n mov x16, x0\n casalh w16, w2, [x17]\n cmp w16, w0, uxth\n mov x0, x16"),
 ("asm.emit(Locked(LockedOp::CompareSwap, Bits64, at(Rdi, 8), Rdx));",
  "add x17, x4, #8\n eor x9, x0, x0\n add x17, x17, x9\n mov x16, x0\n casal x16, x2, [x17]\n cmp x0, x16\n mov x0, x16"),
 ("asm.emit(ToXmm(Xmm1, Rax));", "fmov d1, x0"),
 ("asm.emit(FromXmm(Precision::Double, Rax, Xmm1));", "fmov x0, d1"),
 ("asm.emit(FromXmm(Precision::Single, Rax, Xmm1));", "fmov w0, s1"),
 ("asm.emit(Float(FloatOp::Add, Precision::Double, Xmm0, Xmm1));", "fadd d0, d0, d1"),
 ("asm.emit(Float(FloatOp::Sub, Precision::Single, Xmm2, Xmm3));", "fsub s2, s2, s3"),
 ("asm.emit(Float(FloatOp::Mul, Precision::Double, Xmm0, Xmm1));", "fmul d0, d0, d1"),
 ("asm.emit(Float(FloatOp::Div, Precision::Single, Xmm0, Xmm1));", "fdiv s0, s0, s1"),
 ("asm.emit(Float(FloatOp::Sqrt, Precision::Double, Xmm0, Xmm1));", "fsqrt d0, d1"),
 ("asm.emit(Float(FloatOp::Round(Rounding::TiesEven), Precision::Double, Xmm0, Xmm1));", "frintn d0, d1"),
 ("asm.emit(Float(FloatOp::Round(Rounding::TowardNegative), Precision::Double, Xmm0, Xmm1));", "frintm d0, d1"),
 ("asm.emit(Float(FloatOp::Round(Rounding::TowardPositive), Precision::Single, Xmm0, Xmm1));", "frintp s0, s1"),
 ("asm.emit(Float(FloatOp::Round(Rounding::TowardZero), Precision::Double, Xmm0, Xmm1));", "frintz d0, d1"),
 ("asm.emit(MulAdd(Precision::Double, Xmm0, Xmm1, Xmm2));", "fmadd d0, d1, d2, d0"),
 ("asm.emit(MulAdd(Precision::Single, Xmm3, Xmm1, Xmm2));", "fmadd s3, s1, s2, s3"),
 ("asm.emit(IntToFloat(Precision::Double, Xmm0, Rax));", "scvtf d0, x0"),
 ("asm.emit(IntToFloat(Precision::Single, Xmm0, Rax));", "scvtf s0, x0"),
 ("asm.emit(FloatToInt(Precision::Double, Rax, Xmm0));",
  "frint64z d16, d0\n fcvtzs x0, d16"),
 ("asm.emit(FloatToInt(Precision::Single, Rax, Xmm0));",
  "frint64z s16, s0\n fcvtzs x0, s16"),
 ("asm.emit(FloatToFloat(Precision::Single, Xmm0, Xmm1));", "fcvt s0, d1"),
 ("asm.emit(FloatToFloat(Precision::Double, Xmm0, Xmm1));", "fcvt d0, s1"),
 ("asm.emit(LoadWide(at(Rsi, 32)));", "ldp q30, q31, [x3, #32]"),
 ("asm.emit(StoreWide(at(Rdi, 8)));", "add x17, x4, #8\n stp q30, q31, [x17]"),
 ("asm.emit(EqualWide(at(Rsi, 0)));", "ldp q28, q29, [x3]\n cmeq v30.2d, v30.2d, v28.2d\n cmeq v31.2d, v31.2d, v29.2d"),
 ("asm.emit(SignsWide(Rax));",
  "ushr v28.2d, v30.2d, #63\n ushr v29.2d, v31.2d, #63\n mov x16, v28.d[0]\n mov x17, v28.d[1]\n"
  " add x16, x16, x17, lsl #1\n mov x17, v29.d[0]\n add x16, x16, x17, lsl #2\n mov x17, v29.d[1]\n"
  " add x0, x16, x17, lsl #3"),
 ("asm.emit(SpreadWide(Xmm2));", "dup v30.2d, v2.d[0]\n mov v31.16b, v30.16b"),
 ("asm.emit(CallIndirect(Rax));", "cbz x0, .+4\n blr x0"),
 ("asm.emit(JumpIndirect(R11));", "cbz x8, .+4\n br x8"),
 ("asm.emit(Ret);", "mov x17, sp\n ldr x17, [x17]\n add sp, sp, #8\n cbz x17, .+4\n ret x17"),
 ("asm.emit(Ud2);", "udf #0"),
 ("asm.emit(Pause);", "isb"),
 ("asm.emit_ordered(Mov(Rax, Mem(at(Rdi, 0))));", "ldar x0, [x4]"),
 ("asm.emit_ordered(Load(Rax, Bits8, at(Rdi, 16)));", "add x17, x4, #16\n ldarb w0, [x17]"),
 ("asm.emit_ordered(Store(Bits32, at(Rdi, 0), Rsi));", "stlr w3, [x4]"),
 # Code that counts on x86-64's order of loads and stores.
 ("asm.keep_order(); asm.emit(Mov(Rax, Mem(at(Rdi, 8)))); asm.emit(Mov(Rax, Mem(at(Rsp, 8))));",
  "ldr x0, [x4, #8]\n dmb ishld\n add x17, sp, #8\n ldr x0, [x17]"),
 ("asm.keep_order(); asm.emit(Store(Bits32, at(Rdi, -4), Rcx)); asm.emit(Store(Bits64, at(Rsp, 0), Rcx));",
  "dmb ishst\n stur w1, [x4, #-4]\n mov x17, sp\n str x1, [x17]"),
 ("asm.keep_order(); asm.emit(Alu(AluOp::Add, Rax, Mem(at(Rdi, 0))));", "ldr x17, [x4]\n adds x0, x0, x17\n dmb ishld"),
 ("asm.keep_order(); asm.emit(Locked(LockedOp::CompareSwap, Bits64, at(Rdi, 0), Rcx));",
  "dmb ish\n eor x9, x0, x0\n add x17, x4, x9\n mov x16, x0\n casal x16, x1, [x17]\n cmp x0, x16\n mov x0, x16\n"
  " dmb ish"),
 ("asm.add_borrow(Rdx);", "add x16, x2, #1\n csel x2, x16, x2, lo"),
 ("asm.enter();", "sub sp, sp, #8\n mov x16, sp\n str x30, [x16]"),
 ("asm.prepare_jump();", "mov x16, sp\n ldr x30, [x16]\n cbz x30, .+4\n add sp, sp, #8"),
 # Functions keep their return address on the stack.
 ("asm.enter(); asm.emit(Mov(Rax, Mem(at(Rsp, -8)))); asm.emit(Store(Bits64, at(Rsp, -16), Rcx));"
  " asm.emit(Alu(AluOp::Sub, Rsp, Imm(104))); asm.emit(Alu(AluOp::Add, Rsp, Imm(104))); asm.emit(Ret);",
  "sub sp, sp, #8\n mov x16, sp\n str x30, [x16]\n sub x17, sp, #8\n ldr x0, [x17]\n sub x17, sp, #16\n"
  " str x1, [x17]\n subs x16, sp, #104\n mov sp, x16\n adds x16, sp, #104\n mov sp, x16\n mov x17, sp\n"
  " ldr x17, [x17]\n add sp, sp, #8\n cbz x17, .+4\n ret x17"),
 # A jump to a function takes it back first.
 ("asm.enter(); asm.prepare_jump(); asm.refer(RelativeOp::Jump, Symbol::Runtime(Runtime::Overflow));",
  "sub sp, sp, #8\n mov x16, sp\n str x30, [x16]\n mov x16, sp\n ldr x30, [x16]\n cbz x30, .+4\n add sp, sp, #8\n nop\n nop\n nop"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); asm.refer(RelativeOp::JumpIf(Condition::Equal),"
  " Symbol::Runtime(Runtime::Overflow));",
  "cmp x0, x1\n b.ne 1f\n nop\n nop\n nop\n1:"),
 ("let l = asm.new_label(); asm.jump(RelativeOp::Jump, l.label()); asm.emit(Pause); asm.bind(l);", "b 1f\n isb\n1:"),
 ("let l = asm.new_label(); asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); asm.jump(RelativeOp::JumpIf(Condition::Below),"
  " l.label()); asm.emit(Pause); asm.bind(l);",
  "cmp x0, x1\n b.lo 1f\n nop\n isb\n1:"),
 ("let l = asm.label_here(); asm.emit(Pause); asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx)));"
  " asm.jump(RelativeOp::JumpIf(Condition::NotEqual), l);",
  "1: isb\n cmp x0, x1\n b.ne 1b\n nop"),
 ("let l = asm.new_label(); asm.jump(RelativeOp::LoadAddress(Rcx), l.label()); asm.emit(Pause); asm.bind(l);",
  "adr x1, 1f\n isb\n1:"),
 ("let l = asm.new_label(); asm.jump(RelativeOp::Call, l.label()); asm.bind(l);", "bl 1f\n1:"),
 ("asm.refer(RelativeOp::Call, Symbol::Runtime(Runtime::Overflow));", "nop\n nop\n nop"),
 ("asm.emit(Alu(AluOp::Cmp, Rsp, Reg(R15))); asm.refer(RelativeOp::JumpIf(Condition::Less),"
  " Symbol::Runtime(Runtime::Overflow));",
  "cmp sp, x23\n b.ge 1f\n nop\n nop\n nop\n1:"),
 ("asm.refer(RelativeOp::Jump, Symbol::Runtime(Runtime::Overflow));", "nop\n nop\n nop"),
 ("asm.refer(RelativeOp::LoadAddress(Rdi), Symbol::Runtime(Runtime::Overflow));", "nop\n nop"),
 ("asm.emit(Relative(RelativeOp::LoadAddress(R11), 12));", "adr x8, 1f\n .space 12\n1:"),
 # The linker's fields, filled as if the code were at address 0 and the symbol at `*target`.
 ("asm.refer(RelativeOp::Call, Symbol::Runtime(Runtime::Overflow)); *target = 0x100;",
  "nop\n nop\n bl 1f\n .space 0xf4\n1:"),
 ("asm.refer(RelativeOp::Jump, Symbol::Runtime(Runtime::Overflow)); *target = 0x10000;",
  "nop\n nop\n b 1f\n .space 0xfff4\n1:"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); asm.refer(RelativeOp::JumpIf(Condition::Equal),"
  " Symbol::Runtime(Runtime::Overflow)); *target = 0x73457789;",
  "cmp x0, x1\n b.ne 1f\n .inst 0xf039a2b0\n add x16, x16, #0x789\n br x16\n1:"),
 ("asm.refer(RelativeOp::Call, Symbol::Runtime(Runtime::Overflow)); *target = 0x73456789;",
  ".inst 0xd039a2b0\n add x16, x16, #0x789\n blr x16"),
 ("asm.refer(RelativeOp::LoadAddress(Rdi), Symbol::Runtime(Runtime::Overflow)); *target = 0x73456789;",
  ".inst 0xd039a2a4\n add x4, x4, #0x789"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); let l = asm.new_label();"
  " asm.jump(RelativeOp::JumpIf(Condition::Equal), l.label()); pad(asm, 0x3ffff); asm.bind(l);",
  "cmp x0, x1\n b.ne 2f\n b 1f\n2:\n .space 0xffffc\n1:"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); let l = asm.new_label();"
  " asm.jump(RelativeOp::JumpIf(Condition::Equal), l.label()); pad(asm, 0x3fff9); asm.bind(l);",
  "cmp x0, x1\n b.eq 1f\n nop\n .space 0xfffe4\n1:"),
 # A branch reaches less than 128 MiB, so a function with a longer jump is refused.
 ("let l = asm.new_label(); asm.jump(RelativeOp::Jump, l.label()); pad(asm, 0x1ffffff); asm.bind(l);", "refused"),
 ("let l = asm.new_label(); asm.jump(RelativeOp::Call, l.label()); pad(asm, 0x1ffffff); asm.bind(l);", "refused"),
 ("asm.emit(Alu(AluOp::Cmp, Rax, Reg(Rcx))); let l = asm.new_label();"
  " asm.jump(RelativeOp::JumpIf(Condition::Equal), l.label()); pad(asm, 0x1ffffff); asm.bind(l);", "refused"),
]

header = """// Generated by bootstrap/darwin/tests/aarch64-encodings.py.

use assembler::Instruction::*;
use assembler::Register::*;
use assembler::Source::{Imm, Mem, Reg};
use assembler::Width::{Bits16, Bits32, Bits64, Bits8};
use assembler::Xmm::{Xmm0, Xmm1, Xmm2, Xmm3};
use assembler::{
    Address, Assembler, AluOp, BitsOp, Condition, FloatOp, LockedOp, Precision, Register, RelativeOp,
    Rounding, ShiftOp,
};
use object::{Runtime, Symbol};

fn at(base: Register, offset: i32) -> Address {
    Address { base, offset }
}

/// Words of zero, which is AArch64's `udf #0`.
fn pad(asm: &mut Assembler, words: usize) {
    for _ in 0..words {
        asm.emit(Ud2);
    }
}

/// Prints the code's words that aren't zero, with the relocations filled in as if the code were at
/// address 0 and every symbol at `target`, if that isn't 0.
fn show(index: usize, asm: &Assembler, target: u64) {
    let Ok(code) = asm.finish() else {
        println!("case {index}: refused");
        return;
    };
    let mut bytes = Vec::new();
    bytes.extend_from_slice(code.bytes());
    if target != 0 {
        for relocation in code.relocations() {
            relocation.apply(&mut bytes, 0, target);
        }
    }
    print!("case {index}:");
    let mut i = 0;
    while i + 4 <= bytes.len() {
        let word = u32::from_le_bytes([bytes[i], bytes[i + 1], bytes[i + 2], bytes[i + 3]]);
        if word != 0 {
            print!(" {i}={word:08x}");
        }
        i += 4;
    }
    println!();
}
"""


def generate(folder):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, 'main.rt'), 'w') as f:
        f.write(header)
        for i, (code, _) in enumerate(cases):
            f.write('\n#[allow(unused_variables)]\nfn case_%d(asm: &mut Assembler, target: &mut u64) {\n    %s\n}\n' % (i, code))
        f.write('\nfn main() -> u8 {\n    aarch64::choose();\n')
        for i in range(len(cases)):
            f.write('    let (mut asm, mut target) = (Assembler::new(), 0);\n    case_%d(&mut asm, &mut target);\n    show(%d, &asm, target);\n' % (i, i))
        f.write('    0\n}\n')


def clang_words(folder):
    with open(os.path.join(folder, 'cases.s'), 'w') as f:
        f.write('.text\n')
        for i, (_, code) in enumerate(cases):
            if code == 'refused':
                code = ''
            for label in ('1', '2'):
                code = re.sub(r'\b%s([:fb])' % label, r'%d%s\1' % (i, label), code)
            f.write('case%d:\n %s\n' % (i, code))
        f.write('end:\n')
    subprocess.run(['clang', '-c', '-target', 'arm64-apple-macos', '-march=armv8.5-a+lse', 'cases.s', '-o', 'cases.o'],
                   cwd=folder, check=True)
    symbols = subprocess.run(['nm', '-n', 'cases.o'], cwd=folder, capture_output=True, text=True, check=True).stdout
    address = {p[2]: int(p[0], 16) for p in (line.split() for line in symbols.splitlines()) if len(p) == 3}
    dump = subprocess.run(['otool', '-t', 'cases.o'], cwd=folder, capture_output=True, text=True, check=True).stdout
    words = [int(w, 16) for line in dump.splitlines()[2:] for w in line.split()[1:]]
    found = []
    for i in range(len(cases)):
        start, end = address['case%d' % i] // 4, address.get('case%d' % (i + 1), address['end']) // 4
        found.append({4 * (k - start): w for k, w in enumerate(words[start:end], start) if w != 0})
    return found


def check(folder, output):
    wanted = clang_words(folder)
    got = {}
    for line in open(output):
        m = re.match(r'case (\d+):(.*)', line)
        if m:
            rest = m.group(2).split()
            got[int(m.group(1))] = rest if rest[:1] == ['refused'] else \
                {int(o): int(w, 16) for o, w in (item.split('=') for item in rest)}
    wrong = 0
    for i, (code, asm) in enumerate(cases):
        expected = [asm] if asm == 'refused' else wanted[i]
        if got.get(i) != expected:
            wrong += 1
            show = lambda ws: ws if isinstance(ws, list) else ' '.join('%d=%08x' % it for it in sorted(ws.items()))
            print('wrong %d: %s\n  got  %s\n  want %s' % (i, code, show(got.get(i, ['missing'])), show(expected)))
    print('%d of %d cases are wrong' % (wrong, len(cases)))
    return 1 if wrong else 0


def run():
    top = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', '..'))
    compiler, crates = (os.path.realpath(os.environ.get(name) or top + own) for name, own in (('RATTLE', '/build/rattle'), ('LIBRARY', '/build/stage2')))
    names = subprocess.run(['bash', '-c', 'source bootstrap/steps.sh; for c in $(crates compiler/backend/x86/assembler); do name $c; done'],
                           cwd=top, env=dict(os.environ, TARGET='aarch64-darwin'), capture_output=True, text=True, check=True).stdout.split()
    options = ['--target', 'aarch64-darwin', '--library-crates', 'core,os,access,heap,global,alloc,std', '--crate-name', 'encodings']
    uses = [word for name in names for step in ('interface', 'codegen-interface') for word in ('--' + step, '%s/%s.%s' % (crates, name, step))]
    with tempfile.TemporaryDirectory() as folder:
        generate(folder)
        subprocess.run([compiler, 'object', '--baseline', *options, *uses, '--output', folder + '/object', folder + '/main.rt'], check=True)
        subprocess.run([compiler, 'link', '--unproved', *options, '--output', folder + '/image',
                        *['%s/%s.object' % (crates, name) for name in names], folder + '/object'], check=True)
        subprocess.run([top + '/bootstrap/darwin/link-image.sh', folder + '/image', folder + '/program'], check=True)
        with open(folder + '/output', 'w') as output:
            ended = subprocess.run([folder + '/program'], stdout=output).returncode
        if ended:
            print('the program ends with %d' % ended)
        return check(folder, folder + '/output') or (1 if ended else 0)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        sys.exit(run())
    elif len(sys.argv) == 3 and sys.argv[1] == 'generate':
        generate(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == 'check':
        sys.exit(check(sys.argv[2], sys.argv[3]))
    else:
        sys.exit('usage: aarch64-encodings.py [generate FOLDER | check FOLDER OUTPUT]')
