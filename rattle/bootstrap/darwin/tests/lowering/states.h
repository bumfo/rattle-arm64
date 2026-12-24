// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// The states that a piece of code runs from, and what counts of those that it leaves. `host.c` and `x86.c` share this, so
// that both processors begin with the same states. They come from a hash of the x86-64 code, so a recorded result stays right
// whatever comes before the piece in the list. A state is 16 general registers, 16 vector registers of 128 bits, and 512
// bytes of memory at an address that is the same everywhere.

#include <stdint.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef uint8_t u8;

enum { STATES = 32, WINDOW = 512, PAGE = 1 << 14, NONE = 99, LONGEST = 160 };

// Where the memory is.
#define PLACE 0x200000000000ull

struct state { u64 word[16]; u64 vector[16][2]; u64 window[WINDOW / 8]; };

// What `cases.rt` says of a piece of code. The comments of `host.c` have the notes that these come from.
struct piece {
    u64 key;
    int64_t distance;
    int address, base, index, scale, align;       // A
    int values;                                   // F
    int floats, kind, lanes;                      // V
    int low, low_bits;                            // G
    int division, bits, divisor;                  // Q
    int swap;                                     // C
    int size;
    u8 x86[LONGEST];
};

static u8 *const place = (u8 *)PLACE;
static u8 *const window = (u8 *)PLACE + PAGE / 2;

// ---- The values of a state.

static u64 seed;
static u64 next(void) {
    seed += 0x9E3779B97F4A7C15ull;
    u64 x = seed;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
    return x ^ (x >> 31);
}

static const u64 WORDS[] = {
    0, 1, 2, 3, ~0ull, ~1ull, 0x7F, 0x80, 0x81, 0xFF, 0x100, 0x7FFF, 0x8000, 0x8001, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000,
    0x80000001, 0xFFFFFFFF, 0x100000000, 0xFFFFFFFF80000000, 0xFFFFFFFF7FFFFFFF, 0x7FFFFFFFFFFFFFFF, 0x8000000000000000,
    0x8000000000000001, 0xFFFFFFFFFFFFFF80, 0xFFFFFFFFFFFF8000,
};
static const u32 SINGLES[] = {
    0, 0x80000000, 0x3F800000, 0xBF800000, 1, 0x80000001, 0x007FFFFF, 0x00800000, 0x7F7FFFFF, 0xFF7FFFFF, 0x7F800000, 0xFF800000,
    0x7FC00000, 0xFFC00000, 0x7F800001, 0xFFA00000, 0x7FC12345, 0x3F000000, 0x3FC00000, 0x40200000, 0xBF000000, 0xC0200000,
    0x4EFFFFFF, 0x4F000000, 0xCF000000, 0xCF000001, 0x4F7FFFFF, 0x4F800000, 0x5EFFFFFF, 0x5F000000, 0xDF000000, 0xDF000001,
    0x5F800000, 0x4B000000, 0x4B000001, 0x4AFFFFFF, 0x3EFFFFFF, 0x40400000, 0x3EAAAAAB,
};
static const u64 DOUBLES[] = {
    0, 0x8000000000000000, 0x3FF0000000000000, 0xBFF0000000000000, 1, 0x8000000000000001, 0x000FFFFFFFFFFFFF, 0x0010000000000000,
    0x7FEFFFFFFFFFFFFF, 0xFFEFFFFFFFFFFFFF, 0x7FF0000000000000, 0xFFF0000000000000, 0x7FF8000000000000, 0xFFF8000000000000,
    0x7FF0000000000001, 0xFFF4000000000000, 0x7FF8000000012345, 0x3FE0000000000000, 0x3FF8000000000000, 0x4004000000000000,
    0xBFE0000000000000, 0xC004000000000000,
    0x41DFFFFFFFC00000, 0x41DFFFFFFFE00000, 0x41DFFFFFFFFFFFFF, 0x41E0000000000000, // 2^31 - 1, half more, below 2^31, 2^31
    0xC1E0000000000000, 0xC1E0000000100000, 0xC1E0000000200000, 0xC1E00000001FFFFF, // -2^31, half less, 1 less, less than 1 less
    0x41EFFFFFFFE00000, 0x41F0000000000000, 0x43DFFFFFFFFFFFFF, 0x43E0000000000000, 0xC3E0000000000000, 0xC3E0000000000001,
    0x43F0000000000000, 0x4330000000000000, 0x4330000000000001, 0x432FFFFFFFFFFFFF, 0x3FDFFFFFFFFFFFFF, 0x4008000000000000,
    0x3FD5555555555555, 0x47EFFFFFE0000000, 0x47EFFFFFF0000000, 0x36A0000000000000, 0x3690000000000000, 0x380FFFFFC0000000,
};
#define PICK(table, r) table[(r) % (sizeof(table) / sizeof(table[0]))]

static u64 pool[4];

static u32 single(u64 r) { return r & 0xC000 ? PICK(SINGLES, r >> 16) : (u32)(r >> 32); }
static u64 shift_count(u64 r) {
    static const u64 COUNTS[] = {0, 1, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 255, 256, 0x100000000, 0x8000000000000000, ~0ull};
    return r & 0x100 ? PICK(COUNTS, r >> 16) : (r >> 16) & 63;
}

static u64 value(int kind) {
    u64 r = next(), x = next(), part = 0;
    if (kind == 's' && r & 3) return (u64)single(x) << 32 | single(next());
    if (kind == 'd' && r & 3) return r & 0x30 ? PICK(DOUBLES, x) : x & 0x800FFFFFFFFFFFFFull | (u64)(1023 - 40 + (r >> 8) % 110) << 52;
    if (kind == 'c' && r & 1) return r & 2 ? shift_count(x) : (u32)shift_count(x) | shift_count(next()) << 32;
    switch ((r >> 8) % 8) {
        case 0: case 1: return PICK(WORDS, x);
        case 2: return x;
        case 3: for (int i = 0; i < 4; i++) part = part << 16 | (PICK(WORDS, x >> (16 * i) & 0xFFFF) & 0xFFFF); return part;
        case 4: for (int i = 0; i < 8; i++) part = part << 8 | (PICK(WORDS, x >> (8 * i) & 0xFF) & 0xFF); return part;
        case 5: return (u64)(u32)PICK(WORDS, x) << 32 | (u32)PICK(WORDS, x >> 32);
        case 6: return x & 0xFF;
        default: return 1ull << (x & 63);
    }
}

// Every second value is one of four, so that many are equal. Of some only the low part is.
static u64 pooled(int kind) {
    u64 r = next();
    if (r & 1) return value(kind);
    u64 same = pool[r >> 1 & 3];
    if ((r >> 3 & 7) == 0) {
        u64 low = ~0ull >> (64 - (8 << (r >> 6) % 3));
        return same & low | next() & ~low;
    }
    return same;
}

static void set_address(struct state *s, const struct piece *c, u64 *found) {
    u64 at = (u64)window + 128 + next() % 200, base, index;
    at &= -(u64)c->align;
    int64_t d = c->distance;
    if (c->index == NONE) {
        if (c->base == 4) at += (d - at) & 15;
        s->word[c->base] = at - d;
    } else if (c->base == NONE) {
        at += (d - at) & ((1 << c->scale) - 1);
        s->word[c->index] = (at - d) >> c->scale;
    } else if (c->base == c->index) {
        u64 times = 1 + (1 << c->scale), rest = (at - d) % times;
        at += rest ? times - rest : 0;
        s->word[c->base] = (at - d) / times;
    } else if (c->base == 4) {
        base = s->word[4];
        at += (d + base - at) & ((1 << c->scale) - 1);
        s->word[c->index] = (u64)((int64_t)(at - d - base) >> c->scale);
    } else {
        index = next();
        index = index & 1 ? (index >> 8) % 1000 : index & 2 ? index : -((index >> 8) % 1000);
        s->word[c->index] = index;
        s->word[c->base] = at - d - (index << c->scale);
    }
    *found = at;
}

static void set_divisor(struct state *s, const struct piece *c, u64 at) {
    u64 d, r = next(), low = c->bits == 64 ? ~0ull : 0xFFFFFFFF, rax = s->word[0], rdx = s->word[2];
    u8 *in = (u8 *)s->window + (at - (u64)window);
    if (c->divisor == NONE) memcpy(&d, in, 8); else d = s->word[c->divisor];
    if ((d & low) == 0) d += 1 + r % 1000;
    if (c->divisor == 0) rax = d;
    if (c->division == 'u') {
        rdx = rdx & ~low | (r & 0x10000 ? 0 : (rdx & low) % (d & low));
    } else if (c->bits == 64) {
        rdx = (int64_t)rax >> 63;
        if (rax == 1ull << 63 && d == ~0ull) d = 3;
    } else {
        int64_t size = (int32_t)d < 0 ? -(int64_t)(int32_t)d : (int32_t)d;
        u32 high = (int32_t)rax >> 31;
        if (r & 0x10000 && size > 4) high = (u32)((int64_t)(r >> 20) % (size / 2 - 1)) ^ (r & 0x20000 ? -1 : 0);
        else if ((u32)rax == 0x80000000 && (u32)d == 0xFFFFFFFF) d = d & ~low | 3;
        rdx = rdx & ~low | high;
    }
    if (c->divisor == NONE) memcpy(in, &d, 8); else s->word[c->divisor] = d;
    s->word[2] = rdx;
}

static void begin(struct state *s, const struct piece *c, int k) {
    seed = c->key + k * 0x5851F42D4C957F2Dull;
    u64 at = 0;
    for (int i = 0; i < 4; i++) pool[i] = value(c->values);
    for (int i = 0; i < 16; i++) s->word[i] = pooled(c->values);
    for (int i = 0; i < 32; i++) s->vector[i / 2][i & 1] = pooled(c->values);
    for (int i = 0; i < WINDOW / 8; i++) s->window[i] = pooled(c->values);
    s->word[4] = (u64)window + 16 * (next() % 32);
    if (c->address) set_address(s, c, &at);
    if (c->division) set_divisor(s, c, at);
    if (c->swap && k & 1 && c->base && c->index) memcpy(&s->word[0], (u8 *)s->window + (at - (u64)window), c->swap / 8);
}

// ---- What counts of a state.

static u32 same_nan(u32 x) { return (x & 0x7FFFFFFF) > 0x7F800000 ? 0x7FC00000 : x; }
static u64 same_nan_64(u64 x) { return (x & ~(1ull << 63)) > 0x7FF0000000000000 ? 0x7FF8000000000000 : x; }

static void reduce(struct state *s, const struct piece *c) {
    if (c->low_bits) s->word[c->low] &= ~0ull >> (64 - c->low_bits);
    if (!c->kind) return;
    u64 *v = s->vector[c->floats];
    u32 lane[4];
    memcpy(lane, v, 16);
    switch (c->kind) {
        case 's': lane[0] = same_nan(lane[0]); lane[1] = lane[2] = lane[3] = 0; break;
        case 'd': v[0] = same_nan_64(v[0]); v[1] = 0; return;
        case 'S': for (int i = 0; i < 4; i++) lane[i] = same_nan(lane[i]); break;
        case 'D': for (int i = 0; i < 2; i++) v[i] = same_nan_64(v[i]); return;
        default: for (int i = 0; i < 4; i++) if (!(c->lanes >> i & 1)) lane[i] = 0;
    }
    memcpy(v, lane, 16);
}

static u64 hash(u64 h, const void *data, u64 size) {
    for (u64 i = 0; i < size / 8; i++) {
        u64 x;
        memcpy(&x, (const u8 *)data + 8 * i, 8);
        h = (h ^ x) * 0x9FB21C651E98DF25ull;
        h ^= h >> 32;
    }
    return h;
}
