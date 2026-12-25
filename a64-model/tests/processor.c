// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Runs single instructions on this processor, on macOS: processor CASES RESULTS.
// Each case and each result is a `struct machine`. All registers of a case are set by returning from a signal handler.
// The words around the instruction are 0, which is UDF, so the processor goes on to a signal, whose handler keeps the
// registers and sets those of the next case. macOS doesn't keep x18, so its value in a result means nothing.

#include <fcntl.h>
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/ucontext.h>
#include <unistd.h>

// 128 MB of code, 64 KB of data and 128 MB of code follow each other at a fixed address.
#define CODE 0x7200000000ull
#define HALF 0x8000000ull
#define DATA (CODE + HALF)
#define DATA_SIZE 0x10000ull
#define WINDOW (DATA + DATA_SIZE / 2)

struct machine {
    uint32_t word;
    uint32_t signal;  // of a result: which one ended it
    uint64_t syndrome;
    uint64_t x[31], sp, pc, nzcv, fpcr, fpsr;
    __uint128_t v[32];
    uint8_t window[64];
};

static struct machine *cases, *results;
static long count, current = -1;
static sigjmp_buf done;

static void put(uint64_t at, uint32_t word) {
    pthread_jit_write_protect_np(0);
    *(volatile uint32_t *)at = word;
    pthread_jit_write_protect_np(1);
    sys_icache_invalidate((void *)at, 4);
}

static void handler(int number, siginfo_t *info, void *context) {
    mcontext_t m = ((ucontext_t *)context)->uc_mcontext;
    if (current >= 0) {
        struct machine *r = &results[current];
        r->word = cases[current].word;
        r->signal = number;
        r->syndrome = m->__es.__esr;
        for (int i = 0; i < 29; i++) r->x[i] = m->__ss.__x[i];
        r->x[29] = m->__ss.__fp;
        r->x[30] = m->__ss.__lr;
        r->sp = m->__ss.__sp;
        r->pc = m->__ss.__pc;
        r->nzcv = m->__ss.__cpsr >> 28;
        r->fpcr = m->__ns.__fpcr;
        r->fpsr = m->__ns.__fpsr;
        memcpy(r->v, m->__ns.__v, sizeof r->v);
        memcpy(r->window, (void *)WINDOW, sizeof r->window);
        put(cases[current].pc, 0);
    }
    if (++current == count) siglongjmp(done, 1);
    struct machine *c = &cases[current];
    for (int i = 0; i < 29; i++) m->__ss.__x[i] = c->x[i];
    m->__ss.__fp = c->x[29];
    m->__ss.__lr = c->x[30];
    m->__ss.__sp = c->sp;
    m->__ss.__pc = c->pc;
    m->__ss.__cpsr = (m->__ss.__cpsr & 0x0FFFFFFF) | (uint32_t)c->nzcv << 28;
    m->__ns.__fpcr = (uint32_t)c->fpcr;
    m->__ns.__fpsr = (uint32_t)c->fpsr;
    memcpy(m->__ns.__v, c->v, sizeof c->v);
    memcpy((void *)WINDOW, c->window, sizeof c->window);
    put(c->pc, c->word);
}

static char **arguments;

static void *map(uint64_t at, uint64_t size, int protection, int flags) {
    void *got = mmap((void *)at, size, protection, MAP_PRIVATE | MAP_ANON | flags, -1, 0);
    if (got != (void *)at) {
        // In some runs the system has put something else there. Another run has another layout.
        const char *before = getenv("PROCESSOR_RUNS");
        int runs = before ? atoi(before) : 0;
        char number[8];
        snprintf(number, sizeof number, "%d", runs + 1);
        setenv("PROCESSOR_RUNS", number, 1);
        if (runs < 20) execv(arguments[0], arguments);
        fprintf(stderr, "no memory at %llx\n", at);
        exit(1);
    }
    return got;
}

int main(int argc, char **argv) {
    arguments = argv;
    // First, before the system puts something else there.
    map(CODE, HALF, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_JIT);
    map(DATA, DATA_SIZE, PROT_READ | PROT_WRITE, 0);
    map(DATA + DATA_SIZE, HALF, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_JIT);
    int in = open(argv[1], O_RDONLY), out = open(argv[2], O_RDWR | O_CREAT | O_TRUNC, 0644);
    struct stat s;
    if (argc != 3 || in < 0 || out < 0 || fstat(in, &s) || ftruncate(out, s.st_size)) return perror("files"), 1;
    count = s.st_size / (long)sizeof(struct machine);
    cases = mmap(0, s.st_size, PROT_READ, MAP_PRIVATE, in, 0);
    results = mmap(0, s.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, out, 0);

    static char stack[1 << 16];
    stack_t other = {.ss_sp = stack, .ss_size = sizeof stack};
    struct sigaction action = {.sa_sigaction = handler, .sa_flags = SA_SIGINFO | SA_ONSTACK};
    sigfillset(&action.sa_mask);
    sigaltstack(&other, 0);
    int signals[] = {SIGILL, SIGTRAP, SIGBUS, SIGSEGV, SIGFPE};
    for (int i = 0; i < 5; i++) sigaction(signals[i], &action, 0);
    if (!sigsetjmp(done, 1)) __asm__ volatile("udf #0");
    printf("%ld instructions run\n", current);
    return 0;
}
