#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# choices.py SEED: a random program of functions on vectors that choose lanes by masks, half of them in a loop. The two parts
# of a choice are often made far apart, and masks, parts and operands are read in several places.

import random, sys
R = random.Random(int(sys.argv[1]) * 23 + 11)
print(open(sys.path[0] + '/common.rt').read())
KINDS = [('u32', 4), ('u32', 4), ('u64', 2), ('i32', 4), ('u16', 8), ('u8', 16)]
N = 60
for f in range(N):
    t, n = R.choice(KINDS)
    V, S = 'Simd<%s, %d>' % (t, n), 'Simd::<%s, %d>' % (t, n)
    count = R.randrange(3, 7)
    print('#[inline(never)]\nfn f%d(%s) -> [%s; 4] {' % (f, ', '.join('p%d: &%s' % (i, V) for i in range(count)), V))
    # The variables that a loop changes, whose registers its choices then go to.
    carried = R.randrange(1, count + 1) if R.random() < .5 else 0
    for i in range(count):
        print('    let %sv%d = *p%d;' % ('mut ' if i < carried else '', i, i))
    if carried:
        print('    for _ in 0..%d {' % R.randrange(1, 5))
    values, masks, parts, k = ['v%d' % i for i in range(count)], [], [], count
    recent = lambda: R.choice(values[-7:])
    def let(value):
        global k
        print('    let v%d = %s;' % (k, value))
        k += 1
        return 'v%d' % (k - 1)
    for _ in range(R.randrange(8, 26)):
        x = R.random()
        if x < .22:
            mask = let('v%d.simd_%s(v%d).select(%s::splat(!0), %s::splat(0))' % (
                R.randrange(count), R.choice(['lt', 'gt', 'le', 'eq']), R.randrange(count), S, S))
            masks.append(mask)
            values.append(mask)
        elif x < .6 and masks:
            mask, yes, no = R.choice(masks), recent(), recent()
            parts.append((let('%s & %s' % (yes, mask)), let('%s & !%s' % (no, mask))))
            if R.random() < .3:
                values.append(parts[-1][0])
            values.append(parts[-1][1])
        elif x < .85 and parts:
            one, other = parts.pop(R.randrange(len(parts)))
            if R.random() < .4:
                parts.append((one, other))
            if R.random() < .2 and parts:
                other = R.choice(parts)[1]
            values.append(let('%s | %s' % (one, other)))
        else:
            values.append(let('%s %s %s' % (recent(), R.choice('^+&|-'), recent())))
    for one, other in parts:
        values.append(let('%s | %s' % (one, other)))
    if carried:
        chosen = [values[-1]] + [R.choice(values[-6:]) for _ in range(carried - 1)]
        print('    (%s,) = (%s,);\n    }' % (', '.join('v%d' % i for i in range(carried)), ', '.join(chosen)))
        # What the loop changes comes first in the result.
        values = ['v%d' % i for i in reversed(range(count))]
    results = values[:-5:-1] if carried else values[-1:]
    print('    [%s]\n}' % ', '.join(results + [R.choice(values[-6:]) for _ in range(4 - len(results))]))
    print('fn t%d(r: &mut Random, s: &mut u64) {' % f)
    print('    %s' % ' '.join('let a%d: %s = r.g();' % (i, V) for i in range(count)))
    print('    f%d(%s).h(s);\n}' % (f, ', '.join('&a%d' % i for i in range(count))))
print('fn main() {\n    let mut r = Random(%d);' % R.getrandbits(60))
for f in range(N):
    print('    let mut s = 0u64; for _ in 0..40 { t%d(&mut r, &mut s); } println!("f%d {:016x}", s);' % (f, f))
print('}')
