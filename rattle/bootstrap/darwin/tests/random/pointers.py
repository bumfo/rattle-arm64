#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# pointers.py SEED: a random program of functions on three pointers into one buffer. The bytes that they lead to may
# overlap. There are accesses of every size, copies of structs, steps of the pointers, and loops.

import random, sys
R = random.Random(int(sys.argv[1]) * 31 + 5)
SIZE = {
    'u8':1, 'i8':1, 'u16':2, 'i16':2, 'u32':4, 'i32':4, 'u64':8, 'i64':8, 'f32':4, 'f64':8, 'u128':16, 'u8x16':16,
    'u32x4':16, '[u64; 2]':16, '[u64; 3]':24, '[u32; 3]':12, '[u64; 4]':32, '[u8; 16]':16, '[u64; 5]':40, '[u16; 3]':6,
    '(u32, u64)':16,
}
SC = ['u8','i8','u16','i16','u32','i32','u64','i64','u64','u32','f32','f64']
P = ['p','q','r']

class C:
    pass

def off(c, t, tight):
    s = SIZE[t]
    if tight:
        return R.randrange(0, 5) * s
    return R.choice([0, s, 2*s, 3*s, -s, -2*s, R.randrange(-40, 40), 8, 16, 24, R.randrange(-300, 300)])

def num(c):
    x = R.random()
    if x < .75:
        return R.choice(c.n)
    return '%du64' % R.choice([0, 1, 7, 255, 65535, R.getrandbits(32), R.getrandbits(63)])

def e(c, d=2):
    if d == 0 or R.random() < .2:
        return num(c)
    y = R.random()
    if y < .5:
        return '%s.wrapping_%s(%s)' % (R.choice(c.n), R.choice(['add','sub','mul']), e(c, d-1))
    if y < .8:
        return '(%s %s %s)' % (e(c, d-1), R.choice('^&|'), e(c, d-1))
    if y < .9:
        return '(%s >> %d)' % (e(c, d-1), R.randrange(1, 40))
    return '(if %s %s %s { %s } else { %s })' % (
        e(c, d-1), R.choice(['<','==','>','!=']), e(c, d-1), R.choice(c.n), num(c),
    )

def addr(c, t, tight):
    p = R.choice(P)
    x = R.random()
    if c.i and x < .4:
        return '%s.wrapping_offset((%s * %d) as isize + %d)' % (
            p, R.choice(c.i), R.choice([SIZE[t], SIZE[t], 1, 8]) if SIZE[t] <= 16 else 8, off(c, t, True),
        )
    if x < .5:
        return '%s.wrapping_add((%s & 7) as usize * %d)' % (p, R.choice(c.n), R.choice([1, 2, 4, 8, SIZE[t] % 24]))
    return '%s.wrapping_offset(%d)' % (p, off(c, t, tight))

def stmts(c, ind, count, depth):
    out = []
    q = '    ' * ind
    tight = R.random() < .6
    saved = list(c.n)
    fav = R.choice(SC) if R.random() < .5 else None
    base = R.choice(P)
    for _ in range(count):
        x = R.random()
        t = fav if fav and R.random() < .8 else R.choice(SC)
        if x < .3:
            c.k += 1
            v = 'v%d' % c.k
            a = addr(c, t, tight)
            if t in ('f32','f64'):
                out.append(
                    '%slet %s = %s;' % (
                        q, v,
                        '(%s as *const %s).read_unaligned() as u64' % (
                            a, 'u' + t[1:],
                        ) if R.random() < .5 else 'fl%s((%s as *const %s).read_unaligned())' % (t, a, t),
                    )
                )
            else:
                out.append('%slet mut %s = (%s as *const %s).read_unaligned() as u64;' % (q, v, a, t))
            c.n.append(v)
        elif x < .58:
            a = addr(c, t, tight)
            v = e(c, R.randrange(2))
            if t in ('f32','f64'):
                out.append('%s(%s as *mut %s).write_unaligned((%s & 0xFFFF) as %s);' % (q, a, t, v, t))
            else:
                out.append('%s(%s as *mut %s).write_unaligned(%s as %s);' % (q, a, t, v, t))
        elif x < .68:
            t = R.choice(
                [
                    '[u64; 2]', '[u64; 3]', '[u32; 3]', '[u64; 4]', '[u8; 16]', '[u64; 5]', '[u16; 3]', '(u32, u64)',
                    'u128', 'u8x16', 'u32x4',
                ]
            )
            a = addr(c, t, False)
            c.k += 1
            v = 's%d' % c.k
            out.append('%slet %s = (%s as *const %s).read_unaligned();' % (q, v, a, t))
            m = R.randrange(3)
            if m:
                out += stmts(c, ind, R.randrange(1, 3), 0)
            for _ in range(R.randrange(1, 3)):
                out.append('%s(%s as *mut %s).write_unaligned(%s);' % (q, addr(c, t, False), t, v))
        elif x < .8:
            p = R.choice(P)
            k = R.choice([1, 2, 4, 8, 16, 24, -8, -1, 32, 12])
            if c.moved[p] + abs(k) * c.times < 900:
                c.moved[p] += abs(k) * c.times
                out.append('%s%s = %s.wrapping_offset(%d);' % (q, p, p, k))
        elif x < .88:
            v = R.choice(['x', 'y', 'z'])
            out.append('%s%s = %s;' % (q, v, e(c)))
        elif depth and x < .93:
            out.append('%sif %s %s %s {' % (q, e(c, 1), R.choice(['<','==','>=','!=']), num(c)))
            out += stmts(c, ind+1, R.randrange(1, 5), depth-1)
            if R.random() < .5:
                out.append(q + '} else {')
                out += stmts(c, ind+1, R.randrange(1, 5), depth-1)
            out.append(q + '}')
        elif depth and x < .98 and c.times < 60:
            c.k += 1
            i = 'i%d' % c.k
            n = R.randrange(2, 9)
            c.times *= n
            old = list(c.i)
            y = R.random()
            if y < .5:
                out.append('%sfor %s in 0usize..%s {' % (q, i, 'n.min(%d)' % n if R.random() < .6 else n))
                c.i.append(i)
            elif y < .75:
                out.append(
                    '%slet mut %s = 0u32; while %s < %d {%s %s += 1;' % (
                        q, i, i, n, ' if %s == 77 { break; }' % R.choice(c.n) if R.random() < .5 else '', i,
                    )
                )
            else:
                out.append('%sfor %s in (0usize..%d).rev() {' % (q, i, n))
                c.i.append(i)
            out += stmts(c, ind+1, R.randrange(2, 9), depth-1)
            out.append(q + '}')
            c.times //= n
            c.i = old
        elif x < .99:
            out.append('%stouch(%s);' % (q, R.choice(P)))
    c.n = saved
    return out

print('''// seed %s
#![dialect(Rust)]
#![allow(unused)]
use std::simd::prelude::*;
#[inline(never)] fn touch(p: *mut u8) { unsafe { *p = (*p).wrapping_mul(3).wrapping_add(1); } }
fn flf32(x: f32) -> u64 { if x == x { x.to_bits() as u64 } else { 3 } }
fn flf64(x: f64) -> u64 { if x == x { x.to_bits() } else { 5 } }
fn next(s: &mut u64) -> u64 { *s = s.wrapping_mul(0x5851_f42d_4c95_7f2d).wrapping_add(0x14057B7EF767814F); (*s ^ (*s >> 29)).wrapping_mul(0x9E37_79B9_7F4A_7C15) >> 7 }''' % sys.argv[1])
N = 24
for k in range(N):
    c = C()
    c.k = 0
    c.n = ['x', 'y', 'z']
    c.i = []
    c.times = 1
    c.moved = dict(p=0, q=0, r=0)
    b = stmts(c, 1, R.randrange(5, 30), 3)
    print(
        '#[inline(never)]\nunsafe fn f%d(mut p: *mut u8, mut q: *mut u8, mut r: *mut u8, mut x: u64, mut y: u64, mut z: u64, n: usize) -> u64 { unsafe {\n%s\n    x ^ y.rotate_left(9) ^ z.rotate_left(20) ^ (*p as u64) ^ (*r as u64) << 8\n} }' % (
            k, '\n'.join(b),
        )
    )

print('''fn main() {
    let mut s = 7u64; let mut b = vec![0u8; 8192];
    type F = unsafe fn(*mut u8, *mut u8, *mut u8, u64, u64, u64, usize) -> u64;
    let all: [F; %d] = [%s];
    for k in 0..%d {
        let mut h = 0u64;
        for turn in 0..60u64 {
            for x in b.iter_mut() { *x = next(&mut s) as u8; }
            let near = if turn < 40 { 24 } else { 200 };
            let p = b.as_mut_ptr().wrapping_add(4096);
            let (d, e) = ((next(&mut s) %% near) as usize, (next(&mut s) %% near) as usize);
            let (d, e) = if turn & 1 == 0 { (d & !7, e & !7) } else { (d, e) };
            let x = unsafe { all[k](p, p.wrapping_add(d), p.wrapping_sub(e), next(&mut s), next(&mut s) & 0xFF, turn, (next(&mut s) & 15) as usize) };
            h = (h.rotate_left(5) ^ x).wrapping_mul(0x517c_c1b7_2722_0a95);
            for x in b.iter() { h = (h.rotate_left(5) ^ *x as u64).wrapping_mul(0x517c_c1b7_2722_0a95); }
        }
        println!("f{} {:016x}", k, h);
    }
}''' % (N, ', '.join('f%d' % k for k in range(N)), N))
