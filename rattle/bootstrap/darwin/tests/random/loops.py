#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# loops.py SEED: a random program of loops over slices: nested, with several variables that step, sums, exits, calls
# and strides.

import random, sys
R = random.Random(int(sys.argv[1]) * 17 + 3)
INT = ['u8','i8','u16','i16','u32','i32','u64','i64']
FL = ['f32','f64']
BITS = dict(u8=8,i8=8,u16=16,i16=16,u32=32,i32=32,u64=64,i64=64,usize=64,f32=32,f64=64)

class C:
    pass

def num(t):
    if t in FL:
        return R.choice(['0.0','1.0','-0.5','3.25','1e10','-0.0','255.0','0.1']) .join(['(', '_%s)' % t])
    b = BITS[t]
    v = R.choice([0,1,2,3,7,10,100,(1<<(b-1))-1,(1<<b)-1,R.getrandbits(b),R.getrandbits(7)]) & ((1 << b) - 1)
    if t[0] == 'i' and v >> (b-1):
        v -= 1 << b
        return '%s::MIN' % t if v == -(1 << (b-1)) else '(%d_%s)' % (v, t)
    return '%d_%s' % (v, t)

def leaf(c, t):
    x = R.random()
    v = [n for n, u in c.vars if u == t]
    if v and x < .6:
        return R.choice(v)
    o = [n for n, u in c.vars if u != t]
    if o and x < .85:
        return '(%s as %s)' % (R.choice(o), t)
    return num(t)

def ex(c, t, d):
    if d <= 0:
        return leaf(c, t)
    a = lambda: ex(c, t, d-1)
    x = R.random()
    if t in FL:
        if x < .7:
            return '(%s %s %s)' % (a(), R.choice('+-*+*/'), a())
        if x < .8:
            return '%s.mul_add(%s, %s)' % (a(), a(), a())
        if x < .9:
            return '%s.%s()' % (a(), R.choice(['abs','sqrt','floor','trunc']))
        return '(if %s { %s } else { %s })' % (cond(c), a(), a())
    if x < .4:
        return '%s.wrapping_%s(%s)' % (a(), R.choice(['add','sub','mul','add']), a())
    if x < .55:
        return '(%s %s %s)' % (a(), R.choice('&|^'), a())
    if x < .65:
        return '(%s %s %d)' % (a(), R.choice(['<<','>>']), R.randrange(BITS[t]))
    if x < .72:
        return '%s.%s(%s)' % (
            a(), R.choice(['min','max','saturating_add','saturating_sub','abs_diff' if t[0]=='u' else 'min']), a(),
        )
    if x < .78:
        return '(%s / %s)' % (a(), R.choice(['3','7','16','10']))
    if x < .85:
        return '(if %s { %s } else { %s })' % (cond(c), a(), a())
    if x < .9 and t != 'usize':
        return 'g_%s(%s, %s)' % (t, a(), a())
    if x < .93:
        return '(%s.count_ones() as %s)' % (a(), t)
    u = R.choice(INT + FL)
    return '(%s as %s)' % (ex(c, u, d-1), t)

def cond(c):
    t = R.choice(INT + ['usize'] + FL)
    return '%s %s %s' % (
        leaf(c, t) if R.random() < .7 else ex(c, t, 1), R.choice(['<','<=','==','!=','>','>=']), leaf(c, t),
    )

def new(c, p='v'):
    c.k += 1
    return '%s%d' % (p, c.k)

def body(c, ind, depth, n):
    out = []
    q = '    ' * ind
    saved = list(c.vars)
    for _ in range(n):
        x = R.random()
        m = [(v, t) for v, t in c.vars if v[0] == 's']
        if x < .35:
            v, t = R.choice(m)
            out.append(
                '%s%s = %s;' % (
                    q, v,
                    R.choice(
                        [
                            '%s.wrapping_add(%s)' % (v, ex(c, t, 1)) if t not in FL else '%s + %s' % (v, ex(c, t, 1)),
                            ex(c, t, 2),
                        ]
                    ),
                )
            )
        elif x < .5:
            v = new(c)
            t = R.choice(INT + FL)
            out.append('%slet %s = %s;' % (q, v, ex(c, t, 2)))
            c.vars.append((v, t))
        elif x < .62:
            a, t = R.choice(c.mut)
            i = leaf(c, 'usize')
            out.append('%slet i = %s; if i < %s.len() { %s[i] = %s; }' % (q, i, a, a, ex(c, t, 1)))
        elif x < .74:
            a, t = R.choice(c.mut + c.ref)
            v = new(c)
            i = '%s.wrapping_%s(%d)' % (leaf(c, 'usize'), R.choice(['add','sub']), R.randrange(4))
            out.append('%slet %s = %s.get(%s).copied().unwrap_or(%s);' % (q, v, a, i, num(t)))
            c.vars.append((v, t))
        elif x < .8 and depth:
            out.append('%sif %s {' % (q, cond(c)))
            out += body(c, ind+1, depth-1, R.randrange(1, 3))
            out.append(q + '}')
        elif x < .84 and c.inloop:
            out.append('%sif %s { %s; }' % (q, cond(c), R.choice(['break','continue','break'])))
        elif depth and c.inloop < 2:
            out += loop(c, ind, depth-1)
    c.vars = saved
    return out

def loop(c, ind, depth):
    q = '    ' * ind
    out = []
    saved = list(c.vars)
    c.inloop += 1
    x = R.random()
    n = R.randrange(1, 5)
    a, t = R.choice(c.mut)
    b, u = R.choice(c.ref)
    if x < .15:
        i = new(c, 'i')
        out.append('%sfor %s in 0..%s.len().min(%s.len()) {' % (q, i, a, b))
        c.vars.append((i, 'usize'))
        out.append('%s    %s[%s] = %s as %s;' % (q, a, i, ex_with(c, u, '%s[%s]' % (b, i)), t))
    elif x < .3:
        p, r = new(c), new(c)
        out.append('%sfor (%s, %s) in %s.iter_mut().zip(%s.iter()) { let %s = *%s;' % (q, p, r, a, b, r, r))
        c.vars.append((r, u))
        hold = c.mut
        c.mut = [z for z in c.mut if z[0] != a] or None
        if c.mut is None:
            c.mut = hold
            out[-1] = '%sfor &%s in %s.iter() {' % (q, r, b)
        else:
            out.append('%s    *%s = %s;' % (q, p, ex(c, t, 2)))
        out += body(c, ind+1, depth, n)
        c.mut = hold
        c.vars = saved
        c.inloop -= 1
        return out + [q + '}']
    elif x < .4:
        i = new(c, 'i')
        s = R.choice([1, 2, 3, 4, 8])
        out.append(
            '%slet mut %s = %s; while %s + %d <= %s.len() {' % (q, i, R.choice(['0usize', '1usize', '3usize']), i, s, a)
        )
        c.vars.append((i, 'usize'))
        for j in range(R.randrange(1, s + 1)):
            out.append('%s    %s[%s + %d] = %s;' % (q, a, i, j, ex_with(c, t, '%s[%s + %d]' % (a, i, R.randrange(s)))))
        k = c.inloop
        c.inloop = 0
        out += body(c, ind+1, 0, n)
        c.inloop = k
        out.append('%s    %s += %d;' % (q, i, s))
        c.vars = saved
        c.inloop -= 1
        return out + [q + '}']
    elif x < .5:
        v = new(c)
        s = R.choice([2, 3, 4, 8])
        out.append('%sfor %s in %s.chunks_exact(%d) {' % (q, v, b, s))
        [c.vars.append(('%s[%d]' % (v, j), u)) for j in range(s)]
    elif x < .6:
        i, v = new(c, 'i'), new(c)
        out.append(
            '%sfor (%s, &%s) in %s.iter().enumerate()%s {' % (
                q, i, v, b, R.choice(['', '.rev()', '.skip(2)', '.take(9)']),
            )
        )
        c.vars += [(i, 'usize'), (v, u)]
    elif x < .68:
        v = new(c)
        out.append('%sfor %s in %s.windows(3) {' % (q, v, b))
        c.vars += [('%s[0]' % v, u), ('%s[2]' % v, u)]
    elif x < .78:
        i = new(c, 'i')
        t2 = R.choice(['u8','i16','u32','i32','i64','u64'])
        lo, hi = R.randrange(-20 if t2[0] == 'i' else 0, 20), R.randrange(20, 90)
        out.append('%sfor %s in %s(%d_%s..%d)%s {' % (q, i, '', lo, t2, hi, R.choice(['', '.rev()', '.step_by(3)'])))
        c.vars.append((i, t2))
    elif x < .86:
        i, j = new(c, 'i'), new(c, 'j')
        out.append(
            '%slet (mut %s, mut %s) = (0usize, %s.len()); while %s < %s { %s -= 1; %s += %d;' % (
                q, i, j, b, i, j, j, i, R.choice([1, 1, 2]),
            )
        )
        c.vars += [(i, 'usize'), (j, 'usize')]
    elif x < .94:
        n0 = R.choice(['swap', 'move'])
        i = new(c, 'i')
        out.append('%sfor %s in 1..%s.len() {' % (q, i, a))
        c.vars.append((i, 'usize'))
        out.append(
            '%s    %s' % (
                q, '%s.swap(%s, %s - 1);' % (a, i, i) if n0 == 'swap' else '%s[%s - 1] = %s[%s];' % (a, i, a, i),
            )
        )
    else:
        v = new(c, 'w')
        out.append(
            '%slet mut %s = %s & 0xFFFF; while %s != 0 { %s %s;' % (
                q, v, ex(c, 'u32', 1), v, v, R.choice(['>>= 1', '&= %s - 1' % v, '-= %s / 2 + 1' % v]),
            )
        )
        c.vars.append(('(%s ^ 1)' % v, 'u32'))
    out += body(c, ind+1, depth, n)
    c.vars = saved
    c.inloop -= 1
    return out + [q + '}']

def ex_with(c, t, first):
    s = list(c.vars)
    c.vars.append((first, t))
    c.vars.append((first, t))
    e = ex(c, t, 2)
    c.vars = s
    return e if first in e else (('(%s + %s)' if t in FL else '%s.wrapping_add(%s)') % (first, e))

print(open(sys.path[0] + '/common.rt').read().split('use std::sync')[0])
print(
    '\n'.join(
        '#[inline(never)] fn g_%s(a: %s, b: %s) -> %s { %s }' % (
            t, t, t, t, 'a.wrapping_mul(3) ^ b' if t not in FL else 'a * 0.5 - b',
        ) for t in INT + FL
    )
)
fns = []
N = 24
for k in range(N):
    c = C()
    c.k = 0
    c.inloop = 0
    ps = []
    c.vars = [('n', 'usize')]
    pt = []
    c.mut = [('a', R.choice(INT + FL)), ('d', R.choice(INT + FL))]
    c.ref = [('b', R.choice(INT + FL)), ('e', R.choice(INT + FL))]
    if R.random() < .3:
        c.mut[1] = ('d', c.mut[0][1])
        c.ref[0] = ('b', c.mut[0][1])
    ss = [R.choice(INT + FL) for _ in range(R.randrange(2, 7))]
    out = []
    for i, t in enumerate(ss):
        out.append('    let mut s%d: %s = %s;' % (i, t, 'z%d' % i))
        c.vars.append(('s%d' % i, t))
    for _ in range(R.randrange(1, 4)):
        out += loop(c, 1, 2)
    zs = ['z%d: %s' % (i, t) for i, t in enumerate(ss)]
    print(
        '#[inline(never)]\nfn f%d(a: &mut [%s], d: &mut [%s], b: &[%s], e: &[%s], n: usize, %s) -> (%s,) {' % (
            k, c.mut[0][1], c.mut[1][1], c.ref[0][1], c.ref[1][1], ', '.join(zs), ', '.join(ss),
        )
    )
    print('\n'.join(out))
    print('    (%s,)\n}' % ', '.join('s%d' % i for i in range(len(ss))))
    fns.append((c.mut + c.ref, ss))

print('fn main() {\n    let mut r = Random(99);')
for k, (ar, ss) in enumerate(fns):
    print('    let mut s = 0u64; for turn in 0..30usize { let n = [0, 1, 2, 3, 5, 8, 16, 17, 31, 40][turn % 10];')
    for v, t in ar:
        print('        let mut %s: Vec<%s> = (0..n + %d).map(|_| r.g()).collect();' % (v, t, R.randrange(4)))
    print('        let x = f%d(&mut a, &mut d, &b, &e, n, %s);' % (k, ', '.join('r.g()' for _ in ss)))
    print(
        '        %s for x in a.iter() { x.h(&mut s); } for x in d.iter() { x.h(&mut s); }' % ' '.join(
            'x.%d.h(&mut s);' % i for i in range(len(ss))
        )
    )
    print('    }\n    println!("f%d {:016x}", s);' % k)

print('}')
