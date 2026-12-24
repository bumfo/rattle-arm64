#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# structs.py SEED: a random program of functions that copy structs and small arrays among locals. Only constants name
# the fields, so most of these stay in registers or in the frame, and nothing takes their addresses.

import random, sys
R = random.Random(int(sys.argv[1]) * 11 + 9)
W = ['u64','u64','u32','u16','u8','i64','i32','f64','u128']
print(open(sys.path[0] + '/common.rt').read().split('use std::sync')[0])
print('#[inline(never)] fn far(x: u64) -> u64 { x.wrapping_mul(0x9E3779B97F4A7C15) ^ (x >> 9) }')
kinds = []
for k in range(5):
    fs = [R.choice(W if R.random() < .5 else ['u64']) for _ in range(R.randrange(3, 13))]
    print('#[derive(Clone, Copy)] struct S%d { %s }' % (k, ', '.join('f%d: %s' % z for z in enumerate(fs))))
    kinds.append(('S%d' % k, [('.f%d' % i, t) for i, t in enumerate(fs)]))

print('#[derive(Clone, Copy)] struct P { a: S0, b: [u64; 3], c: S1 }')
kinds.append(
    (
        'P',
        [('.a' + f, t) for f, t in kinds[0][1]] + [
            ('.b[%d]' % i, 'u64') for i in range(3)
        ] + [('.c' + f, t) for f, t in kinds[1][1]]
    )
)
for t, n in (('u64', 6), ('u32', 9), ('u8', 24)):
    kinds.append(('[%s; %d]' % (t, n), [('[%d]' % i, t) for i in range(n)]))

def make(k, e):
    n, fs = k
    if n[0] == '[':
        return '[%s; %s' % (e(fs[0][1]), n.split('; ')[1])
    if n == 'P':
        return 'P { a: %s, b: [%s, 5, %s], c: %s }' % (make(kinds[0], e), e('u64'), e('u64'), make(kinds[1], e))
    return '%s { %s }' % (n, ', '.join('%s: %s' % (f[1:], e(t)) for f, t in fs))

N = 20
for k in range(N):
    own = []
    out = []
    words = ['x', 'y', 'z']
    n = [0]
    def e(t):
        r = R.random()
        if r < .3:
            return '%d as %s' % (R.randrange(200), t)
        if own and r < .7:
            v, kd = R.choice(own)
            f, u = R.choice(kd[1])
            return '(%s%s as %s)' % (v, f, t)
        return '(%s.wrapping_add(%d) as %s)' % (R.choice(words), R.randrange(99), t)
    def body(ind, count, depth):
        q = '    ' * ind
        saved = list(own), list(words)
        for _ in range(count):
            r = R.random()
            if r < .2 or len(own) < 2:
                kd = R.choice(kinds)
                n[0] += 1
                out.append('%slet mut v%d: %s = %s;' % (q, n[0], kd[0], make(kd, e)))
                own.append(('v%d' % n[0], kd))
            elif r < .45:
                v, kd = R.choice(own)
                f, t = R.choice(kd[1])
                out.append('%s%s%s = %s;' % (q, v, f, e(t)))
            elif r < .65:
                v, kd = R.choice(own)
                o = [w for w, u in own if u is kd and w != v]
                if o:
                    out.append(
                        '%s%s = %s;' % (
                            q, v,
                            R.choice(
                                [
                                    '%s' % R.choice(o),
                                    'if %s & 1 == 0 { %s } else { %s }' % (
                                        R.choice(words), R.choice(o), R.choice(o + [v]),
                                    ),
                                ]
                            ),
                        )
                    )
                else:
                    n[0] += 1
                    out.append('%slet mut v%d = %s;' % (q, n[0], v))
                    own.append(('v%d' % n[0], kd))
            elif r < .75:
                v = R.choice('xyz')
                out.append('%s%s = far(%s ^ %s);' % (q, v, v, e('u64')))
            elif r < .82:
                n[0] += 1
                out.append('%slet w%d = %s;' % (q, n[0], e('u64')))
                words.append('w%d' % n[0])
            elif depth and r < .92:
                out.append('%sif %s > %s {' % (q, e('u64'), e('u64')))
                body(ind + 1, R.randrange(1, 5), depth - 1)
                out.append(q + '}')
            elif depth:
                n[0] += 1
                i = 'i%d' % n[0]
                out.append('%sfor %s in 0..%du64 { x ^= %s;' % (q, i, R.randrange(2, 7), i))
                body(ind + 1, R.randrange(2, 6), depth - 1)
                out.append(q + '}')
        own[:], words[:] = saved
        if ind == 1:
            own[:] = saved[0]
    # The locals of the outer block stay until the end.
    pre = R.randrange(3, 8)
    for _ in range(pre):
        kd = R.choice(kinds)
        n[0] += 1
        out.append('    let mut v%d: %s = %s;' % (n[0], kd[0], make(kd, e)))
        own.append(('v%d' % n[0], kd))
    body(1, R.randrange(8, 40), 3)
    for _ in range(R.randrange(1, 8)):
        v, kd = R.choice(own)
        f, t = R.choice(kd[1])
        out.append('    %s%s.h(&mut s);' % (v, f))
    print(
        '#[inline(never)]\nfn f%d(mut x: u64, mut y: u64, mut z: u64) -> u64 {\n    let mut s = 0u64;\n%s\n    s ^ x ^ y ^ z\n}' % (
            k, '\n'.join(out),
        )
    )

print('fn main() {\n    let mut r = Random(5);')
for k in range(N):
    print(
        '    let mut s = 0u64; for _ in 0..60 { mix(&mut s, f%d(r.g(), r.g(), r.g())); } println!("f%d {:016x}", s);' % (
            k, k,
        )
    )

print('}')
