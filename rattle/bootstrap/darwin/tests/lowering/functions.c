// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// functions CASES [STATES [SEED]]: runs the code that `functions.rt` printed from random states, and compares with a model of each
// function in C. The comments of `functions.rt` have the format. It checks all registers but the scratch registers, memory, the
// flags where x86-64 keeps them, and that the words of atomic operations order memory.

#include <math.h>
#include <setjmp.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <libkern/OSCacheControl.h>
#include <sys/mman.h>

#include "states.h"
#include "machine.h"

typedef int64_t s64;
typedef __uint128_t u128;
typedef __int128_t s128;

enum { NOTHING = 255, SP = 31, CHANGES = 1, KEEPS = 2 };

struct machine_state { u64 x[32], v[32][2]; u8 memory[WINDOW]; };
struct test { char kind; s64 p[10]; int size; u32 *words; u8 *at; char *line; };
struct bits_after { int c, z, s, o; }; // CF, ZF, SF, OF

static const char *why;

static void fail(const char *what) { fprintf(stderr, "error: %s\n", what); exit(2); }

// ---- x86-64's rules for integers.

static u64 mask(int bits) { return ~0ull >> (64 - bits); }
static s64 as_signed(u64 v, int bits) { return (s64)(v << (64 - bits)) >> (64 - bits); }

static struct bits_after of_logic(int bits, u64 r) { return (struct bits_after){0, !(r & mask(bits)), r >> (bits - 1) & 1, 0}; }

static u64 sum(int bits, u64 a, u64 b, int carry, struct bits_after *f) {
    a &= mask(bits), b &= mask(bits);
    u128 all = (u128)a + b + carry;
    u64 r = (u64)all & mask(bits);
    *f = of_logic(bits, r);
    f->c = all >> bits & 1;
    f->o = ((a ^ r) & (b ^ r)) >> (bits - 1) & 1;
    return r;
}

static u64 difference(int bits, u64 a, u64 b, int borrow, struct bits_after *f) {
    a &= mask(bits), b &= mask(bits);
    u64 r = (a - b - borrow) & mask(bits);
    *f = of_logic(bits, r);
    f->c = (u128)a < (u128)b + borrow;
    f->o = ((a ^ b) & (a ^ r)) >> (bits - 1) & 1;
    return r;
}

static int holds(int condition, struct bits_after f) {
    int all[] = {f.o, f.c, f.z, f.c | f.z, f.s, 0, f.s != f.o, f.z | (f.s != f.o)};
    return all[condition >> 1] ^ (condition & 1);
}

// A shift or a turn by a count below the size.
static u64 shifted(int bits, int kind, u64 v, int count) {
    v &= mask(bits);
    switch (kind) {
        case 0: return v << count & mask(bits);
        case 1: return v >> count;
        case 2: return (u64)(as_signed(v, bits) >> count) & mask(bits);
        default: return count ? (v >> count | v << (bits - count)) & mask(bits) : v;
    }
}

// `Extend`'s number: 8 to 64 bits, by zeros and then by the sign.
static u64 extended(int extend, u64 v) {
    int bits = 8 << (extend & 3);
    return extend & 4 ? (u64)as_signed(v, bits) : v & mask(bits);
}

// ---- Lanes.

union lanes { u64 q[2]; u32 d[4]; int32_t sd[4]; uint16_t w[8]; int16_t sw[8]; u8 b[16]; int8_t sb[16]; };

static u64 get(const union lanes *v, int size, int i) { u64 r = 0; memcpy(&r, v->b + (i << size), 1 << size); return r; }
static void put(union lanes *v, int size, int i, u64 lane) { memcpy(v->b + (i << size), &lane, 1 << size); }
static int clamp(int v, int low, int high) { return v < low ? low : v > high ? high : v; }

// Counts from the size on leave zeros, or the sign.
static u64 shifted_lane(int bits, int way, u64 v, u64 count) {
    if (way == 2) return as_signed(v, bits) >> (count < bits ? count : bits - 1);
    return count >= bits ? 0 : way ? v >> count : v << count;
}

static int lanes_after(const s64 *p, const struct machine_state *s, struct machine_state *e) {
    int how = p[0], d = p[1], to = d, size, f, way, bits;
    union lanes a, b, m, o = {{0, 0}};
    u64 t = 0;
    memcpy(&a, s->v[p[2]], 16);
    memcpy(&b, s->v[p[3]], 16);
    memcpy(&m, s->v[how == 48 || how == 49 ? d : 4], 16);
    switch (how) {
        case 0 ... 5: // least, greatest, differ
            size = 2 + (how & 1), f = how & 1;
            for (int i = 0; i < 16 >> size; i++) {
                u64 x = get(&a, size, i), y = get(&b, size, i);
                put(&o, size, i, how >= 4 ? (same(f, x, y) ? 0 : ~0ull) : (how < 2 ? less(f, x, y) : less(f, y, x)) ? x : y);
            }
            break;
        case 6: for (int i = 0; i < 4; i++) o.d[i] = to_integer(0, 32, b.d[i]); break;
        case 7: for (int i = 0; i < 2; i++) o.d[i] = to_integer(1, 32, b.q[i]); break;
        case 8: for (int i = 0; i < 2; i++) { double x = b.sd[i]; memcpy(&o.q[i], &x, 8); } break;
        case 9: case 46: case 48: // choose
            for (int i = 0; i < 2; i++) o.q[i] = a.q[i] & m.q[i] | b.q[i] & ~m.q[i];
            break;
        case 10: case 47: case 49: for (int i = 0; i < 16; i++) o.b[i] = m.b[i] & 0x80 ? a.b[i] : b.b[i]; break;
        case 11: case 57: for (int i = 0; i < 16; i++) o.b[i] = b.b[i] & 0x80 ? 0 : a.b[b.b[i] & 15]; break;
        case 12: for (int i = 0; i < 8; i++) o.sb[i] = clamp(a.sw[i], -128, 127), o.sb[i + 8] = clamp(b.sw[i], -128, 127); break;
        case 13: for (int i = 0; i < 4; i++) o.sw[i] = clamp(a.sd[i], -32768, 32767), o.sw[i + 4] = clamp(b.sd[i], -32768, 32767); break;
        case 14: for (int i = 0; i < 8; i++) o.b[i] = clamp(a.sw[i], 0, 255), o.b[i + 8] = clamp(b.sw[i], 0, 255); break;
        case 15: for (int i = 0; i < 4; i++) o.w[i] = clamp(a.sd[i], 0, 65535), o.w[i + 4] = clamp(b.sd[i], 0, 65535); break;
        case 16 ... 18: // the low halves
            size = how - 16;
            for (int i = 0; i < 16 >> size; i++) put(&o, size, i, get(i < 8 >> size ? &a : &b, size + 1, i % (8 >> size)));
            break;
        case 19: for (int i = 0; i < 8; i++) o.w[i] = (u32)a.w[i] * b.w[i] >> 16; break;
        case 20: for (int i = 0; i < 8; i++) o.w[i] = a.sw[i] * b.sw[i] >> 16; break;
        case 21: for (int i = 0; i < 8; i++) o.d[i / 2] += (u32)(a.sw[i] * b.sw[i]); break;
        case 22: for (int i = 0; i < 16; i += 2) o.sw[i / 2] = clamp(a.b[i] * b.sb[i] + a.b[i + 1] * b.sb[i + 1], -32768, 32767); break;
        case 23: for (int i = 0; i < 2; i++) o.q[i] = (u64)a.d[2 * i] * b.d[2 * i]; break;
        case 24: for (int i = 0; i < 2; i++) o.q[i] = (s64)a.sd[2 * i] * b.sd[2 * i]; break;
        case 25: for (int i = 0; i < 16; i++) o.q[i / 8] += abs(a.b[i] - b.b[i]); break;
        case 26: for (int i = 0; i < 16; i++) o.q[i / 8] += b.b[i]; break;
        case 27 ... 34: // all lanes by one count
            size = (how - 27) % 3 + 1;
            for (int i = 0; i < 16 >> size; i++) put(&o, size, i, shifted_lane(8 << size, (how - 27) / 3, get(&a, size, i), b.q[0]));
            break;
        case 35 ... 39: case 50 ... 52: // each lane by its own
            way = how < 50 ? (how - 35) / 2 : how - 50;
            size = how < 50 ? 2 + (how - 35) % 2 : how == 51 ? 3 : 2;
            for (int i = 0; i < 16 >> size; i++) put(&o, size, i, shifted_lane(8 << size, way, get(&a, size, i), get(&b, size, i)));
            break;
        case 40 ... 42: // signs
            bits = how == 40 ? 8 : how == 41 ? 32 : 64;
            for (int i = 0; i < 128 / bits; i++) t |= (u64)(b.b[(i + 1) * bits / 8 - 1] >> 7) << i;
            e->x[d] = t;
            return KEEPS;
        case 43: case 44: // Only whether it is 0, or all ones.
            t = out_state.x[d];
            if (how == 43 ? (t != 0) != ((b.q[0] | b.q[1]) != 0) : (t == ~0ull) != ((b.q[0] & b.q[1]) == ~0ull)) why = "the answer";
            e->x[d] = t;
            return KEEPS;
        case 45: for (int i = 0; i < 16; i++) t |= b.b[i] ? 15ull << (4 * i) : 0; e->x[d] = t; return KEEPS;
        case 53 ... 56: e->x[d] = to_integer(how >= 55, how & 1 ? 32 : 64, b.q[0]); return KEEPS;
        case 60 ... 62:
            for (int i = 0; i < 16 >> p[4]; i++) put(&o, p[4], i, shifted_lane(8 << p[4], how - 60, get(&a, p[4], i), p[5]));
            break;
        case 63: // Lanes that aren't read may have anything.
            for (int i = 0; i < 4; i++) o.d[i] = p[5] >> i & 1 ? b.d[p[4] >> (2 * i) & 3] : (u32)(out_state.v[d][i / 2] >> (32 * (i & 1)));
            break;
        default: fail("unknown function of lanes");
    }
    memcpy(e->v[how == 46 || how == 47 ? 4 : to], &o, 16);
    return KEEPS;
}

// ---- The other kinds.

static u64 loaded(int kind, int size, const u8 *at) {
    u64 v = 0;
    memcpy(&v, at, size);
    return kind == 1 ? v : kind == 2 ? (u64)as_signed(v, 8 * size) : (u32)as_signed(v, 8 * size);
}

static int products_after(const s64 *p, const struct machine_state *s, struct machine_state *e) {
    int bits = p[0] ? 64 : 32, how = p[1];
    if (how < 4) {
        // d, n, m, number, condition
        u64 b = how < 2 ? s->x[p[4]] : (u64)p[5];
        s128 all = (s128)as_signed(s->x[p[3]], bits) * as_signed(b, bits);
        e->x[p[2]] = (u64)all & mask(bits);
        if (!(how & 1)) return KEEPS;
        e->x[10] = (all != as_signed((u64)all, bits)) ^ (p[6] & 1);
        return CHANGES;
    }
    int low = p[2], high = p[3], is_signed = p[6];
    u64 a = s->x[p[4]] & mask(bits), b = s->x[p[5]] & mask(bits), quotient = 0, rest;
    if (how == 4) {
        u128 all = is_signed ? (u128)((s128)as_signed(a, bits) * as_signed(b, bits)) : (u128)a * b;
        if (low != high) e->x[low] = (u64)all & mask(bits);
        e->x[high] = (u64)(all >> bits) & mask(bits);
        return KEEPS;
    }
    // Division by 0 gives 0, and the rest is then the number. A quotient that doesn't fit gives its low bits.
    if (how == 5) {
        if (b) quotient = is_signed ? (u64)(u128)((s128)as_signed(a, bits) / as_signed(b, bits)) : a / b;
        rest = a - quotient * b;
    } else {
        u128 number = (u128)(s->x[high] & mask(bits)) << bits | (s->x[low] & mask(bits));
        if (bits == 64 && is_signed && s->x[high] != (u64)((s64)s->x[low] >> 63)) return 0;
        if (bits == 64 && !is_signed && s->x[high] >= b) return 0;
        s128 wide = bits == 64 ? (s128)number : (s128)(s64)number;
        if (b) quotient = is_signed ? (u64)(u128)(wide / as_signed(b, bits)) : (u64)(number / b);
        rest = (u64)number - quotient * b;
    }
    if (high != NOTHING) e->x[high] = rest & mask(bits);
    if (low != NOTHING) e->x[low] = quotient & mask(bits);
    return bits == 64 && how == 6 && !is_signed ? CHANGES : KEEPS;
}

static int bits_after(const s64 *p, const struct machine_state *s, struct machine_state *e) {
    int bits = p[0] ? 64 : 32, how = p[1], at = p[5];
    u64 whole = s->x[p[3]], a = whole & mask(bits), b = s->x[p[4]], r = 0;
    struct bits_after f;
    switch (how) {
        case 0: r = __builtin_popcountll(a); break;
        case 1: r = a ? __builtin_clzll(a) - (64 - bits) : bits; break;
        case 2: r = a ? __builtin_ctzll(a) : bits; break;
        case 3: r = a & -a; break;
        case 4: r = a & (a - 1); e->x[10] = r == 0; break;
        case 5: r = bits == 64 ? __builtin_bswap64(a) : __builtin_bswap32(a); break;
        case 6: r = a | 1ull << (b & (bits - 1)); break;
        case 7: r = a ^ 1ull << (b & (bits - 1)); break;
        case 8: r = a | 1ull << at; break;
        case 9: r = a ^ 1ull << at; break;
        case 10: for (int i = 0, k = 0; i < bits; i++) if (b >> i & 1) r |= (a >> k++ & 1) << i; break;
        case 11: for (int i = 0, k = 0; i < bits; i++) if (b >> i & 1) r |= (a >> i & 1) << k++; break;
        case 12: r = a & ~b; break;
        case 13: r = whole & mask(8 << at); break;
        case 14: r = as_signed(whole, 8 << at) & mask(bits); break;
        case 15: e->x[p[2]] = whole; e->x[p[3]] = s->x[p[2]]; return KEEPS;
        case 16: r = ~a & mask(bits); break;
        case 17: r = as_signed(a, bits) < 0 ? mask(bits) : 0; break;
        case 18: r = difference(bits, 0, a, 0, &f); e->x[10] = f.c; break;
        case 19: r = -a & mask(bits); break;
        case 20: r = a; break;
        default: fail("unknown function of bits");
    }
    e->x[p[2]] = r;
    return how == 4 || how == 18 ? CHANGES : KEEPS;
}

static int is_atomic(const struct test *t) {
    static const u32 all[] = {0x08DFFC00, 0x089FFC00, 0x38E08000, 0x08E0FC00, 0x38E00000}; // ldar stlr swpal casal ldaddal
    static const u32 masks[] = {0x3FFFFC00, 0x3FFFFC00, 0x3FE0FC00, 0x3FE0FC00, 0x3FE0FC00};
    u32 word = t->words[t->size - 1], how = t->p[0];
    if (how == 5) return word == 0xD5033BBF && t->size == 1; // dmb ish
    // Without a register for the old value, `swpal` and `ldaddal` wouldn't acquire.
    if ((how == 2 || how == 4) && (word & 31) == 31) return 0;
    return (word & masks[how]) == (all[how] | (how == 4 ? t->p[7] << 12 : 0)) && word >> 30 == t->p[1];
}

static int atomic_after(const s64 *p, const struct machine_state *s, struct machine_state *e, int place) {
    int how = p[0], size = 1 << p[1], bits = 8 * size, a = p[2], b = p[3];
    if (how == 5) return KEEPS;
    u64 old = 0, v = (b == 31 ? 0 : s->x[b]) & mask(bits), new = v;
    memcpy(&old, s->memory + place, size);
    s64 x = as_signed(old, bits), y = as_signed(v, bits);
    if (how == 0) new = old;
    if (how == 3 && (s->x[a] & mask(bits)) != old) new = old;
    if (how == 4) {
        u64 all[] = {old + v, old & ~v, old ^ v, old | v, x > y ? old : v, x < y ? old : v, old > v ? old : v, old < v ? old : v};
        new = all[p[7]];
    }
    memcpy(e->memory + place, &new, size);
    if (how != 1 && a != 31) e->x[a] = old;
    return KEEPS;
}

// The state after the code by the rules, for one that has memory at `place` in the window. The result says whether the flags stay. It is 0
// if this state may not be used.
static int after(const struct test *test, const struct machine_state *s, struct machine_state *e, int place) {
    const s64 *p = test->p;
    struct bits_after f = {0}, g;
    u64 a, b, r;
    int bits;
    *e = *s;
    switch (test->kind) {
        case 'A':
            bits = p[1] ? 64 : 32;
            a = s->x[p[3]];
            b = p[4] == 1 ? (u64)p[8] : p[4] == 0 ? s->x[p[5]] :
                p[4] == 2 ? shifted(bits, p[6], s->x[p[5]], p[7]) : extended(p[6], s->x[p[5]]) << p[7];
            r = p[0] == 0 ? sum(bits, a, b, 0, &f) : p[0] == 1 || p[0] == 5 ? difference(bits, a, b, 0, &f) :
                (p[0] == 2 ? a & b : p[0] == 3 ? a | b : a ^ b) & mask(bits);
            if (p[0] > 1 && p[0] < 5) f = of_logic(bits, r);
            if (p[0] != 5) e->x[p[2]] = r;
            if (p[9] == 16) return KEEPS;
            e->x[10] = holds(p[9], f);
            return CHANGES;
        case 'B':
            bits = p[0] ? 64 : 32;
            a = s->x[3], b = s->x[4];
            switch (p[1]) {
                case 0: difference(bits, a, b, 0, &f); break;
                case 1: e->x[5] = sum(bits, a, b, 0, &f); break;
                case 2: e->x[5] = difference(bits, a, b, 0, &f); break;
                case 3: e->x[5] = difference(bits, 0, a, 0, &f); break;
                case 4: f.c = a >> (b & (bits - 1)) & 1; break;
                case 5: f.c = a >> p[2] & 1; break;
                case 6: break;
                case 7: e->x[5] = a & b & mask(bits); break;
            }
            a = s->x[p[5]];
            b = p[6] < 5 ? (u64)p[8] : p[6] == 5 ? s->x[p[7]] : shifted(bits, 0, s->x[p[7]], 3);
            e->x[p[4]] = p[3] ? difference(bits, a, b, f.c, &g) : sum(bits, a, b, f.c, &g);
            if (p[9] != 16) e->x[10] = p[9] == 17 ? s->x[11] + g.c : holds(p[9], g);
            return CHANGES;
        case 'C':
            bits = p[0];
            a = s->x[p[2]];
            b = p[1] == 0 || p[1] == 2 || p[1] == 3 || p[1] == 7 ? s->x[p[3]] : (u64)p[4];
            if (p[1] < 6) difference(bits, a, b, 0, &f); else f = of_logic(bits, p[1] == 6 ? a : a & b);
            e->x[10] = holds(p[5], f);
            return CHANGES;
        case 'D':
            // By a register, a turn to the left by one, a turn by a number, a shift by a number with flags. `rol` is a `ror` the other way.
            bits = p[0] ? 64 : 32;
            a = s->x[p[4]];
            r = p[1] < 2 ? s->x[p[5]] & (bits - 1) : p[6] & (bits - 1);
            r = p[1] == 1 ? shifted(bits, 3, a, (bits - r) % bits) : shifted(bits, p[2], a, r);
            e->x[p[3]] = r;
            if (p[1] < 3) return KEEPS;
            // A count of 0 leaves the flags of the comparison before.
            difference(64, s->x[3], s->x[4], 0, &f);
            if (p[6] & (bits - 1)) f = of_logic(bits, r);
            if (p[7] < 16) e->x[10] = holds(p[7], f);
            return CHANGES;
        case 'E': return products_after(p, s, e);
        case 'F': return bits_after(p, s, e);
        case 'G': return lanes_after(p, s, e);
        case 'H': {
            // `ucomis` sets ZF, PF and CF for a NaN, ZF for equal and CF for less.
            a = s->v[p[1]][0], b = s->v[p[2]][0];
            int none = is_nan(p[0], a) || is_nan(p[0], b), carry = none || less(p[0], a, b), zero = none || same(p[0], a, b);
            int it = (p[3] >> 1 == 1 ? carry : p[3] >> 1 == 2 ? zero : p[3] >> 1 == 3 ? carry | zero : none) ^ (p[3] & 1);
            if (p[4]) e->x[p[5]] = s->x[it ? p[6] : p[7]] & (p[4] == 2 ? ~0ull : mask(32)); else e->x[10] = it;
            return CHANGES;
        }
        case 'I':
            if (p[0] == 0) memcpy(e->memory + place, &s->x[p[2]], 1 << p[1]);
            else if (p[0] == 4) memcpy(e->memory + place, s->v[p[2]], 1 << p[1]);
            else if (p[0] == 5) memset(e->v[p[2]], 0, 16), memcpy(e->v[p[2]], s->memory + place, 1 << p[1]);
            else e->x[p[2]] = loaded(p[0], 1 << p[1], s->memory + place);
            return KEEPS;
        case 'J':
            r = (p[2] == NOTHING ? 0 : s->x[p[2]]) + (p[3] == NOTHING ? 0 : extended(p[4], s->x[p[3]]) << p[5]) + (u64)p[6];
            e->x[p[1]] = p[0] ? r : (u32)r;
            return KEEPS;
        case 'K':
            if (!is_atomic(test)) why = "an order";
            return atomic_after(p, s, e, place);
        case 'L':
            if (p[0] == 0) e->x[0] = p[1] ? (u64)p[3] : (u32)p[3];
            if (p[0] == 1) for (int i = 0; i < 16 >> p[1]; i++) memcpy((u8 *)e->v[0] + (i << p[1]), &p[3], 1 << p[1]);
            if (p[0] > 1) e->v[0][0] = p[1] ? (u64)p[3] : (u32)p[3], e->v[0][1] = p[4];
            return KEEPS;
        case 'M':
            if (p[2] == NOTHING) {
                difference(p[0] ? 64 : 32, s->x[3], s->x[4], 0, &f);
                e->x[0] = s->x[0] & ~0xFFull | holds(p[4], f);
                return CHANGES;
            }
            difference(64, s->x[3], s->x[4], 0, &f);
            r = holds(p[4], f) ? p[2] : p[3];
            e->x[p[1]] = (r == 31 ? 0 : s->x[r]) & (p[0] ? ~0ull : mask(32));
            return CHANGES;
        case 'N':
            for (int i = 0, size = 1 << p[1]; i < 2; i++) {
                int t = p[2 + i], at = place + i * size;
                if (p[0] == 0) memcpy(e->memory + at, &s->x[t], size);
                else if (p[0] == 4) memcpy(e->memory + at, s->v[t], size);
                else if (p[0] == 5) memset(e->v[t], 0, 16), memcpy(e->v[t], s->memory + at, size);
                else e->x[t] = loaded(p[0], size, s->memory + at);
            }
            return KEEPS;
        case 'O':
            if (p[0]) { e->x[SP] &= ~0ull << p[1]; return KEEPS; }
            difference(64, s->x[SP] - p[1], s->x[23], 0, &f);
            e->x[10] = holds(p[2], f);
            return CHANGES;
    }
    fail("unknown kind");
    return 0;
}

// ---- The states.

static u64 any_float(int f64) { return f64 ? value('d') : (u64)single(next()) << 32 | single(next()); }

// Counts near the size, and also some with a bit above them.
static u64 count_near(void) { u64 r = next(); return (r & 15 ? next() % 70 : 0) | (r & 0x70 ? 0 : 1ull << (r >> 8 & 63)); }

static int begin_lanes(const s64 *p, struct machine_state *s) {
    int how = p[0], n = p[2], m = p[3], floats = how <= 7 || (how >= 53 && how <= 56);
    int f64 = how >= 53 ? how >= 55 : how >= 6 ? how - 6 : how & 1;
    u64 r = next();
    for (int i = 0; i < 2; i++) {
        if (floats) {
            s->v[n][i] = any_float(f64), s->v[m][i] = any_float(f64);
            u64 some = next(), signs = f64 ? 1ull << 63 : 0x8000000080000000;
            if ((some & 3) == 0) s->v[m][i] = s->v[n][i];
            // Zeros of either sign.
            if ((some & 3) == 1) s->v[n][i] = next() & signs, s->v[m][i] = next() & signs;
        }
        if (how >= 27 && how <= 34 && r & 1) s->v[m][i] = count_near();
        if (how >= 35 && how <= 39 && r & 1) s->v[m][i] = (how - 35) % 2 ? count_near() : (u32)count_near() | count_near() << 32;
        // The caller promises that the counts are small, or that a byte is an index or has its top bit.
        if (how >= 50 && how <= 52) s->v[m][i] = how == 51 ? next() & 63 : next() & 0x1F0000001F;
        if (how == 57) { u64 top = next() & 0x8080808080808080; s->v[m][i] = next() & 0x0F0F0F0F0F0F0F0F | top; }
    }
    // Lanes of zeros or ones.
    if (how >= 43 && how <= 45) {
        int size = how == 45 ? 0 : r >> 8 & 3, all = r & 3;
        u64 ones = all == 0 ? 0 : all == 1 ? ~0ull : next() & next();
        if (r & 4) ones ^= 1ull << (r >> 16 & 15);
        for (int i = 0; i < 16 >> size; i++) memset((u8 *)s->v[m] + (i << size), ones >> i & 1 ? 255 : 0, 1 << size);
    }
    return 1;
}

// Makes base and index so that the address is `to`.
static int aim(struct machine_state *s, u64 to, int base, int index, int extend, int scale, s64 offset) {
    u64 rest = to - offset;
    if (base == NOTHING) {
        if (rest & ((1 << scale) - 1)) return 0;
        s->x[index] = rest >> scale;
    } else if (base == index) {
        u64 times = 1 + (1ull << scale);
        if (rest % times) return 0;
        s->x[base] = rest / times;
    } else {
        // `sp` has to be a multiple of 16.
        if (index != NOTHING && base == SP) s->x[index] = s->x[index] & ~15ull | (rest & 15) >> scale;
        if (index != NOTHING) rest -= extended(extend, s->x[index]) << scale;
        if (base == SP && rest & 15) return 0;
        s->x[base] = rest;
    }
    return 1;
}

static int begin_test(const struct test *test, struct machine_state *s, int place) {
    const s64 *p = test->p;
    u64 to = (u64)window + place, r = next();
    for (int i = 0; i < 31; i++) s->x[i] = value('w');
    s->x[SP] = PLACE + 0x1000 + 16 * (r >> 32 & 63);
    for (int i = 0; i < 64; i++) s->v[i / 2][i & 1] = value('w');
    for (int i = 0; i < WINDOW; i += 8) { u64 v = value('w'); memcpy(s->memory + i, &v, 8); }
    int near = (int)(r >> 8 & 3) - 1;
    switch (test->kind) {
        case 'A': case 'B': case 'M':
            if ((r & 3) == 0) s->x[2] = s->x[1] + near, s->x[4] = s->x[3] + near;
            if (test->kind == 'A' && p[4] == 1 && (r & 7) == 1) s->x[1] = p[8] + near;
            return 1;
        case 'C': {
            u64 low = mask(p[0]), old = s->x[1] & ~low, new = r & 6 ? s->x[1] & low : p[4] + near & low;
            // The number is extended already.
            if (p[1] == 2 || p[1] == 4) old &= ~mask(32), new = (u32)as_signed(new, p[0]);
            if (p[1] == 3 || p[1] == 5) old &= ~mask(32);
            s->x[1] = old | new;
            return 1;
        }
        case 'E':
            if (p[0] && p[1] == 6) {
                // The quotient has to fit.
                u64 *low = &s->x[p[2]], *high = &s->x[p[3]], *divisor = &s->x[p[5]];
                if (r & 1) *divisor = next() >> (r >> 8 & 31) | (r & 2 ? mask(32) : 0);
                if (r & 4) *low = r & 8 ? ~0ull : next();
                if (!p[6] && !*divisor) *divisor = 1;
                *high = p[6] ? (u64)((s64)*low >> 63) : r & 16 ? *divisor - 1 - (r >> 20 & 3) % *divisor : next() % *divisor;
            }
            return 1;
        case 'G': return begin_lanes(p, s);
        case 'H':
            s->v[p[1]][0] = any_float(p[0]), s->v[p[2]][0] = r & 3 ? any_float(p[0]) : s->v[p[1]][0];
            return 1;
        case 'I': return aim(s, to, p[3], p[4], p[5], p[6], p[7]);
        case 'N': return aim(s, to, p[4], NOTHING, 0, 0, p[5]);
        case 'K':
            if (p[0] == 5) return 1;
            if (!aim(s, to, p[4], p[5], 3, 0, p[6])) return 0;
            // Half of the comparisons find what they ask for.
            if (p[0] == 3 && r & 1 && p[2] != p[4] && p[2] != p[5]) memcpy(&s->x[p[2]], s->memory + place, 1 << p[1]);
            return 1;
        case 'O':
            // The limit is x23.
            if (p[0] == 0) s->x[23] = r & 1 ? s->x[SP] - p[1] + near : PLACE;
            return 1;
        default: return 1;
    }
}

// ---- Running.

static sigjmp_buf back;
static void caught(int number) { siglongjmp(back, number); }

// Whether there is a state with memory at `place` that may be used.
static int one_state(const struct test *test, int place) {
    struct machine_state s, e;
    if (!begin_test(test, &s, place) || !after(test, &s, &e, place)) return 0;
    why = NULL;
    memcpy(in_state.x, s.x, sizeof s.x);
    memcpy(in_state.v, s.v, sizeof s.v);
    // The code starts with a move from x9 to x17, since getting there takes x17.
    in_state.x[9] = s.x[17];
    in_state.flags = (next() & 15) << 28;
    in_state.code = (u64)test->at;
    memcpy(window, s.memory, WINDOW);
    enter();
    int found = after(test, &s, &e, place);
    for (int i = 0; i < 32; i++) {
        // The two reads of the flags.
        if (i == 12 && test->words[test->size - 1] == 0xD53B420D) {
            if (out_state.x[12] != out_state.x[13]) why = "the flags around a reader";
            i = 14;
        }
        if (i != 9 && i != 16 && i != 17 && i != 18 && out_state.x[i] != e.x[i]) why = "a register";
    }
    if (memcmp(out_state.v, e.v, 29 * 16)) why = "a vector register";
    if (memcmp(window, e.memory, WINDOW)) why = "memory";
    if (found == KEEPS && (in_state.flags ^ out_state.flags) >> 28 & 15) why = "the flags";
    return 1;
}

static struct test *read_tests(const char *path, size_t *count, size_t *refused) {
    FILE *f = fopen(path, "r");
    if (!f) fail("can't open the cases");
    struct test *all = NULL;
    size_t room = 0, size = 0;
    char *line = NULL;
    while (getline(&line, &size, f) > 0) {
        if (line[0] == 'R') { ++*refused; printf("refused: %s", line + 2); continue; }
        if (*count == room) all = realloc(all, (room = room * 2 + 1000) * sizeof *all);
        struct test test = {line[0]};
        char *at = line + 1;
        int n = 0;
        // Numbers above 2^63 have no sign.
        while (*at == ' ' && at[1] != ':') { test.p[n++] = at[1] == '-' ? strtoll(at, &at, 10) : (s64)strtoull(at, &at, 10); }
        test.words = malloc(strlen(at) / 9 * 4 + 4);
        for (at += 2; *at == ' ';) test.words[test.size++] = strtoul(at, &at, 16);
        test.line = strndup(line, strcspn(line, "\n"));
        all[(*count)++] = test;
    }
    fclose(f);
    return all;
}

static void load(struct test *all, size_t count) {
    size_t size = PAGE;
    for (size_t i = 0; i < count; i++) size += 4 * all[i].size + 20;
    size &= -PAGE;
    u8 *code = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0), *at = code;
    if (code == MAP_FAILED) fail("no memory for the code");
    for (size_t i = 0; i < count; i++) {
        static const u32 first = 0xAA0903F1; // mov x17, x9
        all[i].at = at;
        memcpy(at, &first, 4);
        memcpy(at + 4, all[i].words, 4 * all[i].size);
        at += 4 + 4 * all[i].size;
        at += end_code(at);
    }
    if (mprotect(code, size, PROT_READ | PROT_EXEC)) fail("the code can't be run");
    sys_icache_invalidate(code, size);
}

int main(int argc, char **argv) {
    if (argc < 2) fail("functions CASES [STATES [SEED]]");
    int states = argc > 2 ? atoi(argv[2]) : 12;
    seed = argc > 3 ? strtoull(argv[3], NULL, 10) : 1;
    size_t count = 0, refused = 0;
    struct test *all = read_tests(argv[1], &count, &refused);
    load(all, count);
    if (mmap(place, PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0) != place) fail("the place for the memory is taken");
    static u8 other_stack[1 << 16];
    stack_t stack = {.ss_sp = other_stack, .ss_size = sizeof other_stack};
    sigaltstack(&stack, NULL);
    struct sigaction action = {.sa_handler = caught, .sa_flags = SA_ONSTACK};
    static const int numbers[] = {SIGILL, SIGFPE, SIGSEGV, SIGBUS, SIGTRAP};
    for (int i = 0; i < 5; i++) sigaction(numbers[i], &action, NULL);

    volatile size_t wrong = 0;
    for (volatile size_t i = 0; i < count; i++) {
        const struct test *test = &all[i];
        int unit = test->kind == 'K' && test->p[1] < 4 ? 1 << test->p[1] : 1;
        volatile int done = 0, tries = 0;
        why = NULL;
        if (sigsetjmp(back, 1)) {
            why = "a signal";
        } else {
            while (tries++ < 100 * states && done < states) {
                done += one_state(test, 96 + (next() & 63) / unit * unit);
                if (done && why) break;
            }
            if (!done) why = "no state";
        }
        if (why && wrong++ < 50) printf("wrong: %s: %s\n", why, test->line);
    }
    printf("%zu calls of functions, each from %d states: %zu wrong, %zu refused that shouldn't be\n", count, states, wrong, refused);
    return wrong || refused;
}
