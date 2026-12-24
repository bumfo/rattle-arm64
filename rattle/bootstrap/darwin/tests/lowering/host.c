// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Compares what pieces of A64 code leave with what the x86-64 code that they stand for left. It runs on a Mac with Apple Silicon.
//
//   host plan CASES PLAN             writes what `x86.c` needs to run the x86-64 code
//   host record CASES RESULTS OTHER FILE
//                                    turns the results that `x86.c` printed into the file of recorded results, and says where those of
//                                    another emulator differ
//   host check CASES FILE            runs the A64 code, and compares with the file
//   host rules CASES FILE            compares the file with the rules of Intel's manual, for conversions to integers, for shifts of each
//                                    lane by its own count, and for comparisons, least and greatest of floats, without running any code
//   host show CASES KEY              prints the states before and after the A64 code with this key, as `x86 PLAN KEY` does for x86-64
//
// A line of CASES has a name, the x86-64 code, the A64 code, which is `.` for nothing and `-` if it is refused, and:
//
//   m0 m1            which map of registers the A64 code has. The lines `M` at the start are the maps.
//   K                the A64 code has to leave the flags as they were
//   A b,i,s,d,a      registers b and i have to make b + (i << s) + d a place in memory, a multiple of a. 99 is no register.
//   Fc Fs Fd         most values are shift counts, floats of 32 bits, floats of 64
//   Vn,s Vn,d        of register n only the low float counts, and a NaN is as good as another
//   Vn,S Vn,D        the same for all floats of register n
//   Vn,k             only the lanes of 32 bits with a bit in k count
//   Gn,b             of general register n only the low b bits count
//   Qub,n Qsb,n      a division of 2b bits by register n, or by the place if n is 99: no quotient may be too large
//   Cb               in half of the states the b bits at the place are those of rax, if the address doesn't have it
//   X...             a rule, see `by_rule`

#include <math.h>
#include <setjmp.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <libkern/OSCacheControl.h>
#include <sys/mman.h>

#include "states.h"

struct code {
    struct piece piece;
    char *name, *notes, *x86, *a64, *rule;
    int map, keeps;
    u8 *at;
};

static struct code *codes;
static size_t count;
static int maps[2][32];

static void fail(const char *what) { fprintf(stderr, "error: %s\n", what); exit(2); }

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

static const char *broken;

// The registers that the map doesn't have get random values, which have to be there afterwards, but for the scratch registers.
static void run(struct state *s, const struct code *c) {
    const int *map = maps[c->map];
    for (int i = 0; i < 31; i++) in_state.x[i] = next();
    for (int i = 0; i < 64; i++) in_state.v[i / 2][i & 1] = next();
    for (int i = 0; i < 16; i++) in_state.x[map[i]] = s->word[i];
    for (int i = 0; i < 16; i++) memcpy(in_state.v[map[16 + i]], s->vector[i], 16);
    in_state.flags = (next() & 15) << 28;
    in_state.code = (u64)c->at;
    enter();
    for (int i = 0; i < 16; i++) s->word[i] = out_state.x[map[i]];
    for (int i = 0; i < 16; i++) memcpy(s->vector[i], out_state.v[map[16 + i]], 16);
    for (int i = 0; i < 16; i++) out_state.x[map[i]] = in_state.x[map[i]];
    for (int i = 0; i < 16; i++) memcpy(out_state.v[map[16 + i]], in_state.v[map[16 + i]], 16);
    for (int i = 0; i < 31; i++)
        if (i != 9 && i != 16 && i != 17 && i != 18 && out_state.x[i] != in_state.x[i]) broken = "it changes another register";
    for (int i = 0; i < 29; i++)
        if (memcmp(out_state.v[i], in_state.v[i], 16)) broken = "it changes another vector register";
    if (c->keeps && (out_state.flags ^ in_state.flags) >> 28 & 15) broken = "it changes the flags";
}

static size_t end_code(u8 *at) {
    static const u32 jump[] = {0x58000051, 0xD61F0220}; // ldr x17, #8; br x17
    u64 to = (u64)leave;
    memcpy(at, jump, 8);
    memcpy(at + 8, &to, 8);
    return 16;
}

static sigjmp_buf back;
static void caught(int number) { siglongjmp(back, number); }

static void one_state(struct state *s, const struct code *c) {
    memcpy(window, s->window, WINDOW);
    run(s, c);
    memcpy(s->window, window, WINDOW);
    reduce(s, &c->piece);
}

// A hash of the results from all states. A fault has its own.
static u32 result_of(const struct code *c) {
    static u8 empty[PAGE];
    u64 h = 1;
    broken = NULL;
    int number = sigsetjmp(back, 1);
    if (number) {
        broken = number == SIGILL ? "it stops with SIGILL" : number == SIGFPE ? "it stops with SIGFPE" : "it stops with a memory fault";
        memset(place, 0, PAGE);
        return number;
    }
    for (int k = 0; k < STATES; k++) {
        struct state s;
        begin(&s, &c->piece, k);
        one_state(&s, c);
        h = hash(h, &s, sizeof s);
    }
    memset(window, 0, WINDOW);
    if (memcmp(place, empty, PAGE)) {
        broken = "it writes elsewhere in memory";
        memset(place, 0, PAGE);
    }
    return h >> 32;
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

static int by_rule(struct state *s, const struct code *c) {
    int bits, f, a, b, d, cond;
    char kind;
    if (sscanf(c->rule, "uf%d,%d,%d,%d,%d", &f, &a, &b, &cond, &d) == 5) {
        // `ucomis` sets ZF, PF and CF for a NaN, ZF for equal and CF for less, and `setcc` writes a byte.
        u64 x = s->vector[a][0], y = s->vector[b][0];
        f = f == 64;
        int none = is_nan(f, x) || is_nan(f, y), zero = none || same(f, x, y), carry = none || less(f, x, y), holds;
        switch (cond & 14) {
            case 2: holds = carry; break;
            case 4: holds = zero; break;
            case 6: holds = carry || zero; break;
            case 10: holds = none; break;
            default: return 0;
        }
        s->word[d] = s->word[d] & ~0xFFull | (holds ^ (cond & 1));
        return 1;
    }
    if (sscanf(c->rule, "i%df%d,%d,%d", &bits, &f, &d, &a) == 4) {
        s->word[d] = to_integer(f == 64, bits, s->vector[a][0]);
        return 1;
    }
    if (sscanf(c->rule, "t,%d,%d,%d", &d, &b, &a) == 3) {
        u32 lane[4];
        memcpy(lane, s->vector[a], 16);
        for (int i = 0; i < 4; i++) lane[i] = to_integer(0, 32, lane[i]);
        memcpy(s->vector[d], lane, 16);
        return 1;
    }
    if (sscanf(c->rule, "T,%d,%d,%d", &d, &b, &a) == 3) {
        s->vector[d][0] = to_integer(1, 32, s->vector[a][0]) | to_integer(1, 32, s->vector[a][1]) << 32;
        s->vector[d][1] = 0;
        return 1;
    }
    char way[4];
    if (sscanf(c->rule, "h%3[a-z]%d,%d,%d,%d", way, &bits, &d, &a, &b) == 5) {
        // "If the unsigned integer value specified in the respective data element of the second source operand is greater than 31
        // (for doublewords), or 63 (for a quadword), then the destination data element is written with 0", or, for `sar`, with
        // copies of the sign.
        u64 left[2], right[2];
        memcpy(left, s->vector[a], 16);
        memcpy(right, s->vector[b], 16);
        for (int i = 0; i < 128 / bits; i++) {
            int at = i * bits % 64, word = i * bits / 64;
            u64 mask = ~0ull >> (64 - bits), x = left[word] >> at & mask, count = right[word] >> at & mask, r;
            int64_t sign = (int64_t)(x << (64 - bits)) >> (64 - bits);
            if (!strcmp(way, "shl")) r = count < bits ? x << count : 0;
            else if (!strcmp(way, "shr")) r = count < bits ? x >> count : 0;
            else r = sign >> (count < bits ? count : 63);
            s->vector[d][word] = s->vector[d][word] & ~(mask << at) | (r & mask) << at;
        }
        return 1;
    }
    if (sscanf(c->rule, "%cf%d,%d,%d,%d", &kind, &f, &d, &a, &b) != 5) return 0;
    u8 left[16], right[16], result[16];
    memcpy(left, s->vector[a], 16);
    memcpy(right, s->vector[b], 16);
    f = f == 64;
    for (int i = 0, step = f ? 8 : 4; i < 16; i += step) {
        u64 x = 0, y = 0, r;
        memcpy(&x, left + i, step);
        memcpy(&y, right + i, step);
        switch (kind) {
            case 'e': r = same(f, x, y) ? ~0ull : 0; break;
            case 'n': r = same(f, x, y) ? 0 : ~0ull; break;
            case 'l': r = less(f, x, y) ? ~0ull : 0; break;
            case 'q': r = less(f, x, y) || same(f, x, y) ? ~0ull : 0; break;
            // "If either is a NaN, or both are zeros, the second operand is returned."
            case 'm': r = less(f, x, y) ? x : y; break;
            case 'x': r = less(f, y, x) ? x : y; break;
            default: return 0;
        }
        memcpy(result + i, &r, step);
    }
    memcpy(s->vector[d], result, 16);
    return 1;
}

static u32 result_by_rule(const struct code *c) {
    u64 h = 1;
    for (int k = 0; k < STATES; k++) {
        struct state s;
        begin(&s, &c->piece, k);
        if (!by_rule(&s, c)) fail("unknown rule");
        reduce(&s, &c->piece);
        h = hash(h, &s, sizeof s);
    }
    return h >> 32;
}

// ---- Files.

static void read_notes(struct code *c) {
    struct piece *p = &c->piece;
    u64 h = 7;
    for (const char *x = c->x86; *x; x++) h = (h ^ (u8)*x) * 0x100000001B3ull;
    char *copy = strdup(c->notes), how;
    for (char *t = strtok(copy, " "); t; t = strtok(NULL, " ")) {
        int found = 1, expected = 1;
        long long distance;
        switch (t[0]) {
            // These don't change what the x86-64 code does.
            case 'm': c->map = t[1] - '0'; continue;
            case 'K': c->keeps = 1; continue;
            case 'X': c->rule = strdup(t + 1); continue;
            case 'A':
                found = sscanf(t, "A%d,%d,%d,%lld,%d", &p->base, &p->index, &p->scale, &distance, &p->align), expected = 5;
                p->address = 1;
                p->distance = distance;
                break;
            case 'F': p->values = t[1]; break;
            case 'G': found = sscanf(t, "G%d,%d", &p->low, &p->low_bits), expected = 2; break;
            case 'C': p->swap = atoi(t + 1); break;
            case 'Q': found = sscanf(t, "Q%c%d,%d", &how, &p->bits, &p->divisor), expected = 3; p->division = how; break;
            case 'V':
                found = sscanf(t, "V%d,%c", &p->floats, &how), expected = 2;
                p->kind = how;
                if (how >= '0' && how <= '9') p->lanes = atoi(strchr(t, ',') + 1);
                break;
            default: found = 0;
        }
        if (found != expected) fail(c->notes);
        for (const char *x = t; *x; x++) h = (h ^ (u8)*x) * 0x100000001B3ull;
        h = (h ^ ' ') * 0x100000001B3ull;
    }
    free(copy);
    h ^= h >> 29;
    p->key = h * 0xBF58476D1CE4E5B9ull & 0xFFFFFFFFFF;
    p->size = strlen(c->x86) / 2;
    if (p->size > LONGEST) fail("a piece of code is too long");
    for (int i = 0; i < p->size; i++) {
        unsigned byte;
        sscanf(c->x86 + 2 * i, "%2x", &byte);
        p->x86[i] = byte;
    }
}

static void read_cases(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) fail("can't read the cases");
    size_t room = 0, size = 0;
    char *line = NULL;
    while (getline(&line, &size, f) > 0) {
        if (line[0] == 'M') {
            int k, at = 0, used;
            sscanf(line, "M %d%n", &k, &at);
            for (int i = 0; i < 32; i++, at += used) if (sscanf(line + at, " %d%n", &maps[k][i], &used) != 1) fail("a bad map");
            continue;
        }
        if (count == room) codes = realloc(codes, (room = room * 2 + 1000) * sizeof *codes);
        struct code *c = &codes[count++];
        memset(c, 0, sizeof *c);
        char *copy = strdup(line);
        c->name = strtok(copy, " ");
        c->x86 = strtok(NULL, " ");
        c->a64 = strtok(NULL, " ");
        c->notes = strtok(NULL, "\n");
        if (!c->notes) fail(line);
        read_notes(c);
    }
    fclose(f);
}

static void load_codes(void) {
    size_t size = PAGE, at = 0;
    for (size_t i = 0; i < count; i++) size += strlen(codes[i].a64) / 2 + 48;
    u8 *all = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (all == MAP_FAILED) fail("no memory for the code");
    for (size_t i = 0; i < count; i++) {
        struct code *c = &codes[i];
        c->at = all + at;
        if (c->a64[0] == '-') continue;
        for (const char *text = c->a64; *text && *text != '.'; text += 8) {
            u32 word = 0;
            sscanf(text, "%8x", &word);
            memcpy(all + at, &word, 4);
            at += 4;
        }
        at += end_code(all + at);
    }
    if (mprotect(all, size, PROT_READ | PROT_EXEC)) fail("the code can't be made executable");
    sys_icache_invalidate(all, size);
}

struct result { u64 key; u32 hash; };
enum { ENTRY = 9 };

static int in_order(const void *a, const void *b) {
    u64 x = ((const struct result *)a)->key, y = ((const struct result *)b)->key;
    return x < y ? -1 : x > y;
}

static struct result *read_results(const char *path, size_t *entries) {
    FILE *f = fopen(path, "rb");
    if (!f) fail("can't read the recorded results");
    struct result *all = NULL;
    size_t n = 0, room = 0;
    u8 e[ENTRY];
    while (fread(e, 1, ENTRY, f) == ENTRY) {
        if (n == room) all = realloc(all, (room = room * 2 + 1000) * sizeof *all);
        all[n].key = all[n].hash = 0;
        memcpy(&all[n].key, e, 5);
        memcpy(&all[n++].hash, e + 5, 4);
    }
    fclose(f);
    *entries = n;
    return all;
}

static void print_state(const struct state *s) {
    const u64 *all = (const u64 *)s;
    for (size_t i = 0; i < sizeof *s / 8; i++) printf("%016llx%c", (unsigned long long)all[i], i % 4 == 3 ? '\n' : ' ');
}

static struct result *find(const struct code *c, struct result *recorded, size_t entries) {
    struct result key = {c->piece.key, 0};
    return bsearch(&key, recorded, entries, sizeof key, in_order);
}

static int plan(const char *path) {
    FILE *f = fopen(path, "wb");
    if (!f) fail("can't write the plan");
    size_t planned = 0;
    for (size_t i = 0; i < count; i++)
        if (codes[i].a64[0] != '-') planned++, fwrite(&codes[i].piece, sizeof(struct piece), 1, f);
    fclose(f);
    fprintf(stderr, "%zu pieces planned, states of %zu bytes\n", planned, sizeof(struct state));
    return 0;
}

static int record(const char *results, const char *others, const char *path) {
    FILE *r = fopen(results, "rb"), *o = fopen(others, "rb"), *f = fopen(path, "wb");
    if (!r || !o || !f) fail("can't open the results");
    struct result *all = malloc(count * sizeof *all);
    size_t n = 0, stopped = 0, written = 0, differ = 0;
    u32 result[2], other[2];
    for (size_t i = 0; i < count; i++) {
        struct code *c = &codes[i];
        if (c->a64[0] == '-') continue;
        if (fread(result, 4, 2, r) != 2 || fread(other, 4, 2, o) != 2) fail("the results end too early");
        if (result[1]) {
            stopped++;
            printf("signal %d stopped %s %s %s\n", result[1], c->name, c->x86, c->notes);
            continue;
        }
        if (memcmp(result, other, 8)) differ++, printf("the emulators differ: %s %s %s\n", c->name, c->x86, c->notes);
        all[n++] = (struct result){c->piece.key, result[0]};
    }
    if (fgetc(r) != EOF || fgetc(o) != EOF) fail("there are more results than pieces");
    qsort(all, n, sizeof *all, in_order);
    for (size_t i = 0; i < n; i++) {
        if (i && all[i].key == all[i - 1].key) {
            if (all[i].hash != all[i - 1].hash) fail("one key has two results");
            continue;
        }
        fwrite(&all[i].key, 5, 1, f);
        fwrite(&all[i].hash, 4, 1, f);
        written++;
    }
    fclose(f);
    printf("%zu results recorded, %zu pieces were stopped, the emulators differ in %zu\n", written, stopped, differ);
    return stopped != 0;
}

static int rules(const char *path) {
    size_t entries, tried = 0, wrong = 0;
    struct result *recorded = read_results(path, &entries);
    for (size_t i = 0; i < count; i++) {
        struct code *c = &codes[i];
        struct result *found = c->rule ? find(c, recorded, entries) : NULL;
        if (!found) continue;
        tried++;
        if (found->hash != result_by_rule(c)) wrong++, printf("not by the rule: %s %s %s\n", c->name, c->x86, c->notes);
    }
    printf("%zu recorded results compared with the manual's rules, %zu differ\n", tried, wrong);
    return wrong != 0;
}

static int show(const char *text) {
    u64 key = strtoull(text, NULL, 16);
    for (size_t i = 0; i < count; i++) {
        struct code *c = &codes[i];
        if (c->piece.key != key || c->a64[0] == '-') continue;
        for (int k = 0; k < STATES; k++) {
            struct state s;
            begin(&s, &c->piece, k);
            print_state(&s);
            fflush(stdout);
            if (sigsetjmp(back, 1)) fail("it stops");
            one_state(&s, c);
            print_state(&s);
        }
        return 0;
    }
    fail("no code has this key");
    return 1;
}

struct shape { const char *name; int tested, refused, wrong; };
static int by_name(const void *a, const void *b) { return strcmp(((const struct shape *)a)->name, ((const struct shape *)b)->name); }

static int check(const char *path) {
    size_t entries, tested = 0, wrong = 0, refused = 0, unknown = 0;
    size_t shapes = 0, wrong_shapes = 0, refused_shapes = 0, partly = 0;
    struct result *recorded = read_results(path, &entries);
    struct shape *list = calloc(count, sizeof *list);
    for (size_t i = 0; i < count; i++) {
        struct code *c = &codes[i];
        list[i].name = c->name;
        if (c->a64[0] == '-') { list[i].refused = 1; refused++; continue; }
        struct result *found = find(c, recorded, entries);
        if (!found) { unknown++; continue; }
        u32 hash = result_of(c);
        tested++;
        list[i].tested = 1;
        if (broken || hash != found->hash) {
            list[i].wrong = 1;
            if (wrong++ < 200)
                printf("wrong: %s x86-64 %s A64 %s %s key %010llx%s%s\n", c->name, c->x86, c->a64, c->notes,
                    (unsigned long long)c->piece.key, broken ? ": " : "", broken ? broken : "");
        }
    }
    // The pieces of a shape don't follow each other in the list.
    qsort(list, count, sizeof *list, by_name);
    for (size_t i = 0, end; i < count; i = end) {
        struct shape sum = list[i];
        for (end = i + 1; end < count && !strcmp(list[end].name, sum.name); end++)
            sum.tested += list[end].tested, sum.refused += list[end].refused, sum.wrong += list[end].wrong;
        shapes++;
        wrong_shapes += sum.wrong != 0;
        refused_shapes += sum.refused && !sum.tested;
        partly += sum.refused && sum.tested;
    }
    printf("%zu shapes: %zu tested, %zu refused, %zu wrong; of those tested, %zu are refused for some operands\n", shapes,
        shapes - refused_shapes, refused_shapes, wrong_shapes, partly);
    printf("%zu pieces of code, each from %d states: %zu tested, %zu refused, %zu wrong, %zu without a recorded result\n", count,
        STATES, tested, refused, wrong, unknown);
    return wrong != 0 || unknown != 0;
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "";
    int records = !strcmp(mode, "record");
    if (argc != (records ? 6 : 4)) fail("host plan|check|rules|show CASES FILE|KEY, or host record CASES RESULTS OTHER FILE");
    read_cases(argv[2]);
    if (records) return record(argv[3], argv[4], argv[5]);
    if (!strcmp(mode, "plan")) return plan(argv[3]);
    if (!strcmp(mode, "rules")) return rules(argv[3]);

    if (mmap(place, PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0) != place) fail("the place for the memory is taken");
    load_codes();
    static u8 other_stack[1 << 16];
    stack_t stack = {.ss_sp = other_stack, .ss_size = sizeof other_stack};
    sigaltstack(&stack, NULL);
    struct sigaction action = {.sa_handler = caught, .sa_flags = SA_ONSTACK};
    static const int numbers[] = {SIGILL, SIGFPE, SIGSEGV, SIGBUS, SIGTRAP};
    for (int i = 0; i < 5; i++) sigaction(numbers[i], &action, NULL);
    if (!strcmp(mode, "show")) return show(argv[3]);
    if (!strcmp(mode, "check")) return check(argv[3]);
    fail("unknown mode");
}
