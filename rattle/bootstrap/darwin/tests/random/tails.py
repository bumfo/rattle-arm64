#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# tails.py SEED: a random program of functions with up to 26 parameters that end with calls of each other, with their
# parameters in another order.

import random, sys
R = random.Random(int(sys.argv[1]) * 7 + 1)
T = ['u8','i16','u32','i64','u64','u64','f64','f32','u128','bool','Simd<u32, 4>','(u32, u64)','[u64; 3]','S']
print(open(sys.path[0] + '/common.rt').read().split('use std::sync')[0])
print('''impl<A: Make, B: Make> Make for (A, B) { fn make(r: &mut Random) -> (A, B) { let a = A::make(r); (a, B::make(r)) } }
#[derive(Clone, Copy)] struct S { a: u8, b: f64, c: u16 }
impl Make for S { fn make(r: &mut Random) -> S { S { a: u8::make(r), b: f64::make(r), c: u16::make(r) } } }
impl H for S { fn h(&self, s: &mut u64) { self.a.h(s); self.b.h(s); self.c.h(s); } }''')
N = 20
sig = []
rets = ['u64', '(u64, f64)', '[u64; 5]', 'u8', 'f32', 'S']
few = R.random() < .4
for k in range(N):
    n = R.choice([1, 2, 3, 4, 6, 8] if R.random() < .4 else [9, 12, 15, 20, 26])
    ts = R.sample(T, 3) if few else T
    sig.append(([R.choice(ts) for _ in range(n)], R.choice(rets[:3] if few else rets)))

def arg(t, mine, d):
    o = ['p%d' % i for i, u in enumerate(mine) if u == t]
    x = R.random()
    if o and x < .85:
        return R.choice(o)
    if o and x < .95 and t in ('u8','u32','u64','i64','i16','u128'):
        return '%s.wrapping_add(%s)' % (R.choice(o), R.choice(o))
    return {
        'bool': 'd & 2 == 0', 'Simd<u32, 4>': 'Simd::<u32, 4>::splat(d)', '(u32, u64)': '(d, 9)',
        '[u64; 3]': '[d as u64, 2, 3]', 'S': 'S { a: d as u8, b: 1.5, c: 9 }',
    }.get(t) or 'd as %s' % t

for k, (ps, r) in enumerate(sig):
    print(
        '#[inline(never)]\nfn f%d(d: u32, s: &mut u64, %s) -> %s {' % (
            k, ', '.join('p%d: %s' % z for z in enumerate(ps)), r,
        )
    )
    if R.random() < .5:
        print('    %s' % ' '.join('p%d.h(s);' % i for i in R.sample(range(len(ps)), min(len(ps), R.randrange(1, 4)))))
    if R.random() < .3:
        print(
            '    let mut own = [d; %d]; own[(*s & 1) as usize] = 5; std::hint::black_box(&mut own); mix(s, own[1] as u64);' % R.choice(
                [4, 40, 5000]
            )
        )
    print(
        '    if d == 0 { %s let mut r = Random(*s); return %s; }' % (
            ' '.join('p%d.h(s);' % i for i in range(len(ps))), 'make(&mut r)',
        )
    )
    o = [j for j in range(N) if sig[j][1] == r]
    call = lambda: (lambda j: 'f%d(d - 1, s, %s)' % (j, ', '.join(arg(t, ps, k) for t in sig[j][0])))(R.choice(o))
    y = R.random()
    if y < .5:
        print('    %s\n}' % call())
    elif y < .8:
        print('    if *s & %d == 0 { %s } else { %s }\n}' % (1 << R.randrange(3), call(), call()))
    else:
        print('    match *s & 7 { 0 => %s, 1 => %s, 2 => %s, 3 => %s, _ => %s }\n}' % tuple(call() for _ in range(5)))

print('fn make<T: Make>(r: &mut Random) -> T { T::make(r) }\nfn main() {\n    let mut r = Random(5);')
print('    std::thread::Builder::new().stack_size(1 << 29).spawn(|| { let mut r = Random(5);')
for k, (ps, _) in enumerate(sig):
    print(
        '    let mut s = 0u64; for d in 0..60u32 { %s let x = f%d(d, &mut s, %s); x.h(&mut s); } println!("f%d {:016x}", s);' % (
            ' '.join('let a%d = r.g();' % i for i in range(len(ps))), k, ', '.join('a%d' % i for i in range(len(ps))),
            k,
        )
    )

print('    }).unwrap().join().unwrap();\n}')
