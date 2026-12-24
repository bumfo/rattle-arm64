// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// What `host.c` and `functions.c` share: running a piece of A64 code from a given state, and the rules of Intel's manual for floats.
// `states.h` comes before it.

// ---- Running a piece of code. It ends with a jump to `leave`.

extern void enter(void), leave(void);

// In this order: x0 to x30, sp, the flags, the code, the host's sp, v0 to v31.
struct machine { u64 x[32], flags, code, host, pad; u64 v[32][2]; } in_state, out_state;

__asm__(
    ".text\n.p2align 2\n.globl _enter\n_enter:\n"
    "stp x29, x30, [sp, #-160]!\n stp x19, x20, [sp, #16]\n stp x21, x22, [sp, #32]\n stp x23, x24, [sp, #48]\n"
    "stp x25, x26, [sp, #64]\n stp x27, x28, [sp, #80]\n stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n"
    "stp d12, d13, [sp, #128]\n stp d14, d15, [sp, #144]\n"
    "adrp x16, _in_state@PAGE\n add x16, x16, _in_state@PAGEOFF\n"
    "mov x17, sp\n str x17, [x16, #272]\n"
    "add x17, x16, #288\n"
    "ldp q0, q1, [x17]\n ldp q2, q3, [x17, #32]\n ldp q4, q5, [x17, #64]\n ldp q6, q7, [x17, #96]\n"
    "ldp q8, q9, [x17, #128]\n ldp q10, q11, [x17, #160]\n ldp q12, q13, [x17, #192]\n ldp q14, q15, [x17, #224]\n"
    "ldp q16, q17, [x17, #256]\n ldp q18, q19, [x17, #288]\n ldp q20, q21, [x17, #320]\n ldp q22, q23, [x17, #352]\n"
    "ldp q24, q25, [x17, #384]\n ldp q26, q27, [x17, #416]\n ldp q28, q29, [x17, #448]\n ldp q30, q31, [x17, #480]\n"
    "ldr x17, [x16, #256]\n msr nzcv, x17\n ldr x17, [x16, #248]\n mov sp, x17\n"
    "ldp x0, x1, [x16]\n ldp x2, x3, [x16, #16]\n ldp x4, x5, [x16, #32]\n ldp x6, x7, [x16, #48]\n ldp x8, x9, [x16, #64]\n"
    "ldp x10, x11, [x16, #80]\n ldp x12, x13, [x16, #96]\n ldp x14, x15, [x16, #112]\n ldp x19, x20, [x16, #152]\n"
    "ldp x21, x22, [x16, #168]\n ldp x23, x24, [x16, #184]\n ldp x25, x26, [x16, #200]\n ldp x27, x28, [x16, #216]\n"
    "ldp x29, x30, [x16, #232]\n ldr x17, [x16, #264]\n br x17\n"
    ".globl _leave\n_leave:\n"
    "adrp x16, _out_state@PAGE\n add x16, x16, _out_state@PAGEOFF\n"
    "stp x0, x1, [x16]\n stp x2, x3, [x16, #16]\n stp x4, x5, [x16, #32]\n stp x6, x7, [x16, #48]\n stp x8, x9, [x16, #64]\n"
    "stp x10, x11, [x16, #80]\n stp x12, x13, [x16, #96]\n stp x14, x15, [x16, #112]\n stp x19, x20, [x16, #152]\n"
    "stp x21, x22, [x16, #168]\n stp x23, x24, [x16, #184]\n stp x25, x26, [x16, #200]\n stp x27, x28, [x16, #216]\n"
    "stp x29, x30, [x16, #232]\n mov x17, sp\n str x17, [x16, #248]\n mrs x17, nzcv\n str x17, [x16, #256]\n"
    "add x17, x16, #288\n"
    "stp q0, q1, [x17]\n stp q2, q3, [x17, #32]\n stp q4, q5, [x17, #64]\n stp q6, q7, [x17, #96]\n"
    "stp q8, q9, [x17, #128]\n stp q10, q11, [x17, #160]\n stp q12, q13, [x17, #192]\n stp q14, q15, [x17, #224]\n"
    "stp q16, q17, [x17, #256]\n stp q18, q19, [x17, #288]\n stp q20, q21, [x17, #320]\n stp q22, q23, [x17, #352]\n"
    "stp q24, q25, [x17, #384]\n stp q26, q27, [x17, #416]\n stp q28, q29, [x17, #448]\n stp q30, q31, [x17, #480]\n"
    "adrp x16, _in_state@PAGE\n add x16, x16, _in_state@PAGEOFF\n ldr x17, [x16, #272]\n mov sp, x17\n"
    "ldp x19, x20, [sp, #16]\n ldp x21, x22, [sp, #32]\n ldp x23, x24, [sp, #48]\n ldp x25, x26, [sp, #64]\n"
    "ldp x27, x28, [sp, #80]\n ldp d8, d9, [sp, #96]\n ldp d10, d11, [sp, #112]\n ldp d12, d13, [sp, #128]\n"
    "ldp d14, d15, [sp, #144]\n ldp x29, x30, [sp], #160\n ret\n");

static size_t end_code(u8 *at) {
    static const u32 jump[] = {0x58000051, 0xD61F0220}; // ldr x17, #8; br x17
    u64 to = (u64)leave;
    memcpy(at, jump, 8);
    memcpy(at + 8, &to, 8);
    return 16;
}

// ---- The rules of Intel's manual.

static int less(int f64, u64 a, u64 b) {
    double x, y;
    float p, q;
    if (f64) { memcpy(&x, &a, 8); memcpy(&y, &b, 8); return x < y; }
    memcpy(&p, &a, 4); memcpy(&q, &b, 4);
    return p < q;
}
static int is_nan(int f64, u64 a) { return f64 ? a << 1 > 0xFFE0000000000000 : (a & 0x7FFFFFFF) > 0x7F800000; }
static int same(int f64, u64 a, u64 b) { return !is_nan(f64, a) && !is_nan(f64, b) && !less(f64, a, b) && !less(f64, b, a); }

// "If a converted result is larger than the maximum signed integer, or the source is a NaN, the indefinite integer value is returned."
static u64 to_integer(int f64, int bits, u64 a) {
    double x;
    float p;
    if (f64) memcpy(&x, &a, 8); else { memcpy(&p, &a, 4); x = p; }
    double end = bits == 64 ? 0x1p63 : 0x1p31;
    x = trunc(x);
    if (!(x < end && x >= -end)) return bits == 64 ? 1ull << 63 : 0x80000000;
    return bits == 64 ? (u64)(int64_t)x : (u32)(int32_t)x;
}
