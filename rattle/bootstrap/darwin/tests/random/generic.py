#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# generic.py SEED: a random program of generic functions that call each other with ever larger types, so that the
# compiler can't make a copy for each type, and shared code reads the types from tables.

import random, sys
R = random.Random(int(sys.argv[1]) * 13 + 1)
print(open(sys.path[0] + '/common.rt').read().split('macro_rules! atomics')[0])
print('''impl<T: Make> Make for Option<T> { fn make(r: &mut Random) -> Option<T> { if r.next() >> 62 == 0 { None } else { Some(T::make(r)) } } }
impl<A: Make, B: Make> Make for (A, B) { fn make(r: &mut Random) -> (A, B) { let a = A::make(r); (a, B::make(r)) } }
impl<A: Make, B: Make, C: Make> Make for (A, B, C) { fn make(r: &mut Random) -> (A, B, C) { let a = A::make(r); let b = B::make(r); (a, b, C::make(r)) } }
trait Shape { fn area(&self, x: u32) -> u64; fn twice(&mut self, f: f64) -> f64 { f * 2.0 } }
impl<T: H> Shape for (T, u8) { fn area(&self, x: u32) -> u64 { let mut s = x as u64; self.h(&mut s); s } }
impl<T: H + Clone> Shape for Vec<T> { fn area(&self, x: u32) -> u64 { let mut s = 3; for y in self.iter().take(x as usize & 7) { y.h(&mut s); } s } fn twice(&mut self, f: f64) -> f64 { if let Some(x) = self.first().cloned() { self.push(x); } f + self.len() as f64 } }''')

def ty(d, vs=('T',)):
    x = R.random()
    if d <= 0 or x < .3:
        return R.choice(list(vs) * 2 + ['u8', 'u32', 'i64', 'f64', 'u128', 'bool'])
    if x < .55:
        return '(%s, %s)' % (ty(d-1, vs), ty(d-1, vs))
    if x < .7:
        return '(%s, %s, %s)' % (ty(d-1, vs), ty(d-1, vs), ty(d-1, vs))
    if x < .85:
        return 'Option<%s>' % ty(d-1, vs)
    return '[%s; %d]' % (ty(d-1, vs), R.randrange(0, 4))

def has(t):
    return t if 'T' in t else '(T, %s)' % t

N = 6
for k in range(N):
    out = []
    ps = []
    vs = []
    n = 0
    def take(t, e):
        global n
        n += 1
        out.append('    let mut v%d: %s = %s;' % (n, t, e))
        vs.append(('v%d' % n, t))
        return 'v%d' % n
    ps = [ty(2) for _ in range(R.randrange(1, 5))]
    for i, t in enumerate(ps):
        vs.append(('p%d' % i, t))
    vs.append(('x', 'T'))
    for _ in range(R.randrange(3, 12)):
        x = R.random()
        v, t = R.choice(vs)
        if x < .2:
            take(ty(2), 'r.g()')
        elif x < .35:
            take(t, '%s.clone()' % v)
        elif x < .5:
            w, u = R.choice(vs)
            take('(%s, %s)' % (t, u), '(%s.clone(), %s.clone())' % (v, w))
        elif x < .6:
            out.append('    %s.h(s);' % v)
        elif x < .7:
            o = [w for w, u in vs if u == t and w != v]
            if o:
                out.append(
                    '    if *s & %d == 0 { std::mem::swap(&mut %s, &mut %s); } else { %s = %s.clone(); }' % (
                        1 << R.randrange(4), v, R.choice(o), v, R.choice(o),
                    )
                )
        elif x < .78:
            out.append('    { let mut c = |k: u64| { %s.h(s); mix(s, k); %s = r.g(); }; c(3); c(4); }' % (v, v))
        elif x < .88:
            out.append(
                '    { let mut o: (%s, u8) = (%s.clone(), 7); let mut w: Vec<%s> = vec![%s.clone(), %s.clone()]; let o: &mut dyn Shape = if *s & 1 == 0 { &mut o } else { &mut w }; let q = o.twice(1.5) as u64 + o.area(6); mix(s, q); }' % (
                    t, v, t, v, v,
                )
            )
        else:
            out.append(
                '    { let a: Vec<%s> = (0..5).map(|_| r.g()).collect(); for y in a.iter().rev() { y.h(s); } let i = (*s %% 5) as usize; %s = a[i].clone(); mix(s, size_of::<%s>() as u64); }' % (
                    t, v, t,
                )
            )
    args = ', '.join('r.g()' for _ in range(5))
    j = R.randrange(N)
    j2 = R.randrange(N)
    print(
        '#[inline(never)]\nfn f%d<T: H + Make + Clone>(d: u32, s: &mut u64, r: &mut Random, mut x: T, %s) -> (%s, u64) {' % (
            k, ', '.join('mut p%d: %s' % z for z in enumerate(ps)), ps[0],
        )
    )
    print('\n'.join(out))
    print(
        '    if d > 0 { let y = go%d::<%s>(d - 1, s, r); mix(s, y); if *s & 3 == 0 { let y = go%d::<%s>(d - 1, s, r); mix(s, y); } }' % (
            j, has(ty(1)), j2, has(ty(1)),
        )
    )
    v = R.choice(vs)[0]
    print('    let mut t = d as u64; %s.h(&mut t); (p0, t)\n}' % v)
    print(
        '#[inline(never)]\nfn go%d<T: H + Make + Clone>(d: u32, s: &mut u64, r: &mut Random) -> u64 { let x: T = r.g(); %s let (a, b) = f%d::<T>(d, s, r, x, %s); a.h(s); b }' % (
            k, ' '.join('let y%d = r.g();' % i for i in range(len(ps))), k, ', '.join('y%d' % i for i in range(len(ps)))
        )
    )

print('fn main() {\n    let mut r = Random(5);')
for k in range(N):
    for t in R.sample(
        [
            'u8', 'u16', 'f32', '()', 'u128', '[u8; 3]', '(u8, u64)', 'Option<u32>', 'Simd<f32, 4>', '[u64; 5]', 'bool',
            '(f64, i8, u16)',
        ],
        5,
    ):
        print(
            '    { let mut s = 0u64; for d in 0..5 { let y = go%d::<%s>(d, &mut s, &mut r); mix(&mut s, y); } println!("%d %s {:016x}", s); }' % (
                k, t, k, t,
            )
        )

print('}\nimpl H for () { fn h(&self, s: &mut u64) { mix(s, 1); } }\nimpl Make for () { fn make(_: &mut Random) {} }')
