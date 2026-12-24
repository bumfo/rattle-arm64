// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Runs the x86-64 side of pieces of code, under Linux. It uses no library, so that a Mac can build it, for which `link.py` stands in
// for a linker.
//
//   x86 PLAN          runs each piece of the plan that `host plan` wrote, and prints 8 bytes for each: a hash of the results, and
//                     the number of the signal that stopped it, or 0
//   x86 PLAN KEY      prints the states before and after the piece with this key

void *memcpy(void *, const void *, unsigned long);

#include "states.h"

static long call(long number, long a, long b, long c, long d, long e, long f) {
    register long r10 __asm__("r10") = d, r8 __asm__("r8") = e, r9 __asm__("r9") = f;
    __asm__ volatile("syscall" : "+a"(number) : "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9) : "rcx", "r11", "memory");
    return number;
}
enum { READ = 0, WRITE = 1, OPEN = 2, MMAP = 9, SIGACTION = 13, SIGALTSTACK = 131, EXIT = 231 };

void *memcpy(void *to, const void *from, unsigned long size) {
    for (unsigned long i = 0; i < size; i++) ((volatile u8 *)to)[i] = ((const u8 *)from)[i];
    return to;
}
void *memset(void *to, int byte, unsigned long size) {
    for (unsigned long i = 0; i < size; i++) ((volatile u8 *)to)[i] = byte;
    return to;
}

static void print(const void *data, u64 size) {
    for (u64 at = 0; at < size;) {
        long done = call(WRITE, 1, (long)data + at, size - at, 0, 0, 0);
        if (done <= 0) call(EXIT, 3, 0, 0, 0, 0, 0);
        at += done;
    }
}

static void fail(const char *what) {
    long size = 0;
    while (what[size]) size++;
    call(WRITE, 2, (long)what, size, 0, 0, 0);
    call(EXIT, 2, 0, 0, 0, 0, 0);
}

extern void enter(void), leave(void);

struct machine { u64 g[16], code, host; u64 v[16][2]; } in_state __asm__("in_state"), out_state __asm__("out_state");

__asm__(
    ".text\n.globl enter\nenter:\n"
    "push %rbx\n push %rbp\n push %r12\n push %r13\n push %r14\n push %r15\n mov %rsp, 136+in_state(%rip)\n"
#define EACH(X) X(0) X(1) X(2) X(3) X(4) X(5) X(6) X(7) X(8) X(9) X(10) X(11) X(12) X(13) X(14) X(15)
#define LOAD(n) "movups 144+16*" #n "+in_state(%rip), %xmm" #n "\n"
#define SAVE(n) "movups %xmm" #n ", 144+16*" #n "+out_state(%rip)\n"
#define WORDS_(X) X(0, rax) X(1, rcx) X(2, rdx) X(3, rbx) X(5, rbp) X(6, rsi) X(7, rdi) X(8, r8) X(9, r9) X(10, r10) X(11, r11) \
    X(12, r12) X(13, r13) X(14, r14) X(15, r15) X(4, rsp)
#define LOAD_WORD(n, r) "mov 8*" #n "+in_state(%rip), %" #r "\n"
#define SAVE_WORD(n, r) "mov %" #r ", 8*" #n "+out_state(%rip)\n"
    EACH(LOAD) WORDS_(LOAD_WORD) "jmp *128+in_state(%rip)\n"
    ".globl leave\nleave:\n" EACH(SAVE) WORDS_(SAVE_WORD) "mov 136+in_state(%rip), %rsp\n cld\n"
    "pop %r15\n pop %r14\n pop %r13\n pop %r12\n pop %rbp\n pop %rbx\n ret\n");

static long end_code(u8 *at) {
    static const u8 jump[] = {0xFF, 0x25, 0, 0, 0, 0}; // jmp *0(%rip)
    u64 to = (u64)leave;
    memcpy(at, jump, 6);
    memcpy(at + 6, &to, 8);
    return 14;
}

// A signal ends the piece as its last jump does.
static volatile int stopped;
static void caught(int number) {
    stopped = number;
    __asm__ volatile("jmp leave");
}
__asm__(".globl back\nback:\n mov $15, %eax\n syscall\n");
extern void back(void);

static void run(struct state *s) {
    memcpy(window, s->window, WINDOW);
    memcpy(in_state.g, s->word, sizeof s->word);
    memcpy(in_state.v, s->vector, sizeof s->vector);
    enter();
    memcpy(s->word, out_state.g, sizeof s->word);
    memcpy(s->vector, out_state.v, sizeof s->vector);
    memcpy(s->window, window, WINDOW);
}

static void print_state(const struct state *s) {
    const u64 *all = (const u64 *)s;
    for (unsigned i = 0; i < sizeof *s / 8; i++) {
        char text[17];
        for (int k = 0; k < 16; k++) text[k] = "0123456789abcdef"[all[i] >> (60 - 4 * k) & 15];
        text[16] = i % 4 == 3 ? '\n' : ' ';
        print(text, 17);
    }
}

static u8 other_stack[1 << 16];

static u8 *memory(u64 place, u64 size, int protection) {
    u8 *at = (u8 *)call(MMAP, place, size, protection, 0x22, -1, 0); // private, without a file
    if ((u64)at > -4096ull) fail("no memory\n");
    return at;
}

__attribute__((used)) static void start(long *arguments) {
    if (arguments[0] < 2) fail("x86 PLAN [KEY]\n");
    long file = call(OPEN, arguments[2], 0, 0, 0, 0, 0), size = 0, more;
    if (file < 0) fail("can't read the plan\n");
    enum { ROOM = 1 << 28 };
    u8 *plan = memory(0, ROOM, 3);
    while ((more = call(READ, file, (long)plan + size, ROOM - size, 0, 0, 0)) > 0) size += more;
    u64 shown = 0;
    if (arguments[0] > 2)
        for (const char *p = (const char *)arguments[3]; *p; p++) shown = shown << 4 | (*p <= '9' ? *p - '0' : *p - 'a' + 10);

    // Each piece gets its own place, since a translator keeps what it made of code.
    long count = size / sizeof(struct piece);
    if (memory(PLACE, PAGE, 3) != place) fail("the place for the memory is taken\n");
    u8 *codes = memory(0, (count + 1) * 256, 7);
    u32 *results = (u32 *)memory(0, 8 * count, 3);
    struct { void *base; long flags, size; } stack = {other_stack, 0, sizeof other_stack};
    call(SIGALTSTACK, (long)&stack, 0, 0, 0, 0, 0);
    // On the other stack, with a way back, and not blocked while it runs.
    struct { void (*to)(int); u64 flags; void (*back)(void); u64 mask; } action = {caught, 0x4C000000, back, 0};
    static const int numbers[] = {4, 5, 7, 8, 11};
    for (int i = 0; i < 5; i++) call(SIGACTION, numbers[i], (long)&action, 0, 8, 0, 0);

    for (long i = 0; i < count; i++) {
        const struct piece *p = (const struct piece *)plan + i;
        u8 *code = codes + 256 * i;
        if (shown && p->key != shown) continue;
        memcpy(code, p->x86, p->size);
        end_code(code + p->size);
        in_state.code = (u64)code;
        u64 h = 1;
        stopped = 0;
        for (int k = 0; k < STATES && !stopped; k++) {
            struct state s;
            begin(&s, p, k);
            if (shown) print_state(&s);
            run(&s);
            reduce(&s, p);
            if (shown) print_state(&s);
            h = hash(h, &s, sizeof s);
        }
        for (int k = 0; k < PAGE; k++)
            if ((k < PAGE / 2 || k >= PAGE / 2 + WINDOW) && place[k]) stopped = 99;
        memset(place, 0, stopped ? PAGE : 0);
        results[2 * i] = h >> 32;
        results[2 * i + 1] = stopped;
    }
    if (!shown) print(results, 8 * count);
    call(EXIT, 0, 0, 0, 0, 0, 0);
}

__asm__(".globl _start\n_start:\n mov %rsp, %rdi\n and $-16, %rsp\n call start\n");
