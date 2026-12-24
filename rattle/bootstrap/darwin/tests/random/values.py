#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# values.py SEED KIND: a random program of functions on values of all types, with branches, loops, matches, arrays and
# structs. KIND is one of:
#
#   int, float, mix    mostly these types
#   simd, lanes        vectors of the usual sizes, and of the others
#   flags              several conditions on the same two numbers
#   mem, frame         larger arrays, and frames of up to some 10,000 bytes
#   args               9 to 40 parameters
#   huge               3 functions of hundreds of statements
#   wide               closures, `dyn`, atomics, accesses of any width to the same bytes, and recursion
#   panic              the same with arithmetic that panics

import random, sys
seed, mode = int(sys.argv[1]), sys.argv[2]
R = random.Random(seed * 7919 + sum(map(ord, mode)))
# Whether there are closures, `dyn`, atomics, accesses of any width to the same bytes, and recursion.
WIDE = mode in ('wide', 'frame', 'panic')
BITS = {'u8':8,'i8':8,'u16':16,'i16':16,'u32':32,'i32':32,'u64':64,'i64':64,'u128':128,'i128':128,'usize':64,'isize':64}
FL = ['f32','f64']
# The shares of integers, floats and vectors among the types.
W = {
    'int': (1, 0, 0), 'float': (.45, .55, 0), 'simd': (.4, .15, .45), 'lanes': (.4, .1, .5), 'mem': (.9, .1, 0),
    'wide': (.8, .17, .03), 'huge': (.8, .15, .05), 'flags': (.88, .12, 0), 'args': (.75, .17, .08),
    'frame': (.85, .1, .05), 'panic': (.95, .05, 0), 'mix': (.7, .18, .12),
}[mode]
W = dict(zip(('ints', 'floats', 'simd'), W))
VEC = [
    ('u8',16), ('i8',16), ('u16',8), ('i16',8), ('u32',4), ('i32',4), ('u64',2), ('i64',2), ('f32',4), ('f64',2),
    ('u8',32), ('u32',8), ('i32',8), ('f64',4), ('u64',4), ('f32',8), ('i16',16),
]
if mode == 'lanes':
    VEC = [
        ('i8',32), ('u16',16), ('i64',4), ('u8',8), ('i8',8), ('u16',4), ('i16',4), ('u32',2), ('i32',2), ('f32',2),
        ('u8',64), ('u32',16), ('i32',16), ('f32',16), ('f64',8), ('u64',8), ('u8',16), ('u64',2), ('f32',4),
    ]

def integer_type():
    return R.choice(['u8','i8','u16','i16','u32','i32','u32','i32','u64','i64','u64','i64','usize','u128','i128'])

def any_type():
    x = R.random()
    if x < W['simd']:
        e, n = R.choice(VEC)
        return ('V', e, n)
    if x < W['simd'] + W['floats']:
        return R.choice(FL)
    if R.random() < .1:
        return 'bool'
    return integer_type()

def show(t):
    if isinstance(t, tuple):
        return 'Simd<%s, %d>' % (t[1], t[2])
    return t

def literal(t):
    if t == 'bool':
        return R.choice(['true','false'])
    if t in FL:
        v = R.choice(
            [
                '0.0', '-0.0', '1.0', '-1.0', '0.5', '2.0', '3.0', '1e10', '-1e10', '0.1', '1e-3', '255.0', '256.0',
                '65536.0', '2147483648.0', '4294967296.0', '9223372036854775808.0', '-7.25', '1e30', '%s::NAN'%t,
                '%s::INFINITY'%t, '%s::NEG_INFINITY'%t, '%s::MIN_POSITIVE'%t, '%s::MAX'%t, '%s::EPSILON'%t,
            ]
        )
        return '(%s%s)' % (v, '' if '::' in v else '_'+t)
    b = BITS[t]
    s = t[0] == 'i'
    x = R.random()
    if x < .35:
        v = R.choice([0,1,2,3,4,5,7,8,10,16,31,32,63,64,100])
    elif x < .7:
        k = R.randrange(b)
        v = (1 << k) + R.choice([-1,0,1,0])
    elif x < .85:
        v = R.getrandbits(b)
    else:
        v = (1 << b) - 1 - R.randrange(4)
    if R.random() < .3:
        v = -v
    v %= 1 << b
    if s and v >> (b-1):
        v -= 1 << b
        if v == -(1 << (b-1)):
            return '%s::MIN' % t
        return '(%d_%s)' % (v, t)
    return '%d_%s' % (v, t)

class Fn:
    pass

# The functions so far, which later ones may call.
fns = []

class Ctx:
    def __init__(s):
        s.vars = []
        s.n = 0
        s.calls = 0
        s.loop = 0
        s.cost = 5
        s.arrs = []
        s.structs = []
        s.ret = None
    def new(s):
        s.n += 1
        return 'v%d' % s.n

# A variable of that type.
def pick(c, t):
    f = [v for v, u, m in c.vars if u == t]
    return R.choice(f) if f else None

CMP = ['==','!=','<','<=','>','>=']

def boolean(c, d):
    if d <= 0:
        return pick(c, 'bool') or '(%s %s %s)' % ((lambda t: (ex(c,t,0), R.choice(CMP), ex(c,t,0)))(integer_type()))
    x = R.random()
    if x < .5:
        t = integer_type() if R.random() > W['floats'] else R.choice(FL)
        return '(%s %s %s)' % (ex(c,t,d-1), R.choice(CMP), ex(c,t,d-1))
    if x < .6:
        return '(%s %s %s)' % (boolean(c,d-1), R.choice(['&&','||','^','&','|']), boolean(c,d-1))
    if x < .65:
        return '(!%s)' % boolean(c,d-1)
    t = integer_type()
    if x < .8:
        return '%s.overflowing_%s(%s).1' % (ex(c,t,d-1), R.choice(['add','sub','mul']), ex(c,t,d-1))
    if x < .9:
        return '((%s) & (1 << %d) != 0)' % (ex(c,t,d-1), R.randrange(BITS[t]-1))
    if x < .95 and W['floats']:
        return '%s.is_nan()' % ex(c, R.choice(FL), d-1)
    return '(%s %s 0)' % (ex(c,t,d-1), R.choice(CMP))

def call(c, d, want):
    cands = [f for f in fns if f.ret == want and f.cost * (6 ** c.loop) < 3000]
    if not cands or c.calls > 5:
        return None
    f = R.choice(cands)
    c.calls += 1
    c.cost += f.cost * (6 ** c.loop)
    args = []
    for t, k in f.params:
        if k == 'val':
            args.append(ex(c, t, d-1))
        elif k == 'rec':
            args.append(str(R.randrange(4)))
        elif k == 'arr':
            a = [x for x in c.arrs if x[1] == t and x[2] == 16]
            if not a or any(z.startswith('&mut ') for z in args):
                c.calls -= 1
                return None
            args.append('&mut ' + ('*q' if a[0][0] == 'q' else a[0][0]))
    return '%s(%s)' % (f.name, ', '.join(args))

def index(c, d, n):
    return '(%s as usize) & %d' % (ex(c, R.choice(['u32','u64','usize','i32','u8']), d-1), n-1)

# An expression of a type, with at most D levels. C has what the function has so far.
def ex(c, t, d):
    if isinstance(t, tuple):
        return vec(c, t, d)
    if t == 'bool':
        return boolean(c, d)
    if d <= 0 or R.random() < .12:
        v = pick(c, t)
        if v and R.random() < .8:
            return v
        if R.random() < .5:
            return literal(t)
        o = [(v, w) for v, w, m in c.vars if not isinstance(w, tuple) and w != 'bool']
        if o:
            v, w = R.choice(o)
            return '(%s as %s)' % (v, t) if w != t else v
        return literal(t)
    x = R.random()
    if x < .06:
        k = call(c, d, t)
        if k:
            return k
    if x < .12:
        a = [x for x in c.arrs if x[1] == t]
        if a:
            a = R.choice(a)
            return '%s[%s]' % (a[0], index(c, d, a[2]))
    if x < .16 and c.structs:
        s = R.choice(c.structs)
        fs = [i for i, u in enumerate(s[1]) if u == t]
        if fs:
            return '%s.f%d' % (s[0], R.choice(fs))
    if WIDE and x < .18 and t in BITS:
        if R.random() < .5 and t not in ('u128','i128','isize'):
            return 'at_%s(%d, %s, %s, %s)' % (t, R.randrange(14), index(c, 1, 4), ex(c, t, d-1), ex(c, t, d-1))
        b = [z for z in c.arrs if z[1] == 'u8' and z[2] == 64]
        if b:
            return 'rd_%s(&%s, %s)' % (t, R.choice(b)[0], index(c, 1, 64))
        if t == 'u32':
            return 'TABLE[%s]' % index(c, 1, 64)
    if WIDE and .18 < x < .19 and t in BITS and c.calls < 6 and c.cost < 2000:
        a = [z for z in c.arrs if z[2] <= 64]
        if a:
            c.calls += 1
            z = R.choice(a)
            c2 = Ctx()
            c2.vars = [('x', z[1], True), ('s', t, True)]
            c2.loop = 2
            c2.calls = 9
            c2.n = 900 + R.randrange(1 << 30)
            n = R.randrange(1, z[2] + 1)
            w = R.choice(['%s[..]', '%s[..]', '%s[' + str(z[2] - n) + '..]', '%s[..' + str(n) + ']']) % z[0]
            return '%s(&%s, |x: %s, s: %s| %s)' % (R.choice(['sum', 'sum_here']), w, z[1], t, ex(c2, t, 2))
    if mode == 'panic' and .19 < x < .22 and t in BITS:
        return '(%s %s %s)' % (ex(c, t, d-1), R.choice(['+', '-', '*', '+', '/', '%', '+']), ex(c, t, 0))
    if x < .22:
        return '(if %s { %s } else { %s })' % (boolean(c,d-1), ex(c,t,d-1), ex(c,t,d-1))
    if W['simd'] and x < .25:
        return reduction(c, t, d)
    if t in FL:
        a = lambda: ex(c, t, d-1)
        y = R.random()
        if y < .5:
            return '(%s %s %s)' % (a(), R.choice('+-*/+-*'), a())
        if y < .6:
            return '%s.%s()' % (a(), R.choice(['abs','sqrt','floor','ceil','trunc','round_ties_even','round']))
        if y < .68:
            return '%s.mul_add(%s, %s)' % (a(), a(), a())
        if y < .75:
            return 'm%s_%s(%s, %s)' % (R.choice(['in','ax']), t, a(), a())
        if y < .8:
            return '(-%s)' % a()
        if y < .85:
            o = 'f32' if t == 'f64' else 'f64'
            return '(%s as %s)' % (ex(c,o,d-1), t)
        if y < .88:
            return '%s::from_bits(%s)' % (t, ex(c, 'u32' if t == 'f32' else 'u64', d-1))
        return '(%s as %s)' % (ex(c, integer_type(), d-1), t)
    b = BITS[t]
    s = t[0] == 'i'
    a = lambda: ex(c, t, d-1)
    y = R.random()
    if y < .28:
        return '%s.wrapping_%s(%s)' % (a(), R.choice(['add','sub','mul','add','sub']), a())
    if y < .4:
        return '(%s %s %s)' % (a(), R.choice('&|^'), a())
    if y < .44:
        return '(!%s)' % a()
    if y < .47:
        return '%s.wrapping_neg()' % a()
    if y < .53:
        return '%s.wrapping_%s(%s)' % (a(), R.choice(['shl','shr']), ex(c,'u32',d-1))
    if y < .57:
        return '(%s %s %d)' % (a(), R.choice(['<<','>>']), R.randrange(b))
    if y < .6:
        return '%s.rotate_%s(%s)' % (
            a(), R.choice(['left','right']) if t in ('u8','u16','u32','u64','u128') else 'left',
            R.choice([str(R.randrange(b)), ex(c,'u32',d-1)]),
        )
    if y < .64:
        k = R.choice([3,5,7,10,16,60,100,1,2,4,8])
        return '(%s %s %d)' % (a(), R.choice('/%'), k)
    if y < .67:
        return ('div%s_%s(%s, %s)' % (R.choice(['','r']), t, a(), a()))
    if y < .7:
        return '%s.checked_%s(%s).unwrap_or(%s)' % (a(), R.choice(['add','sub','mul']), a(), a())
    if y < .73:
        return '%s.saturating_%s(%s)' % (a(), R.choice(['add','sub']), a())
    if y < .75:
        return '%s.overflowing_%s(%s).0' % (a(), R.choice(['add','sub','mul']), a())
    if y < .79:
        return '%s.%s(%s)' % (a(), R.choice(['min','max']), a())
    if y < .82:
        return '(%s.%s() as %s)' % (a(), R.choice(['count_ones','leading_zeros','trailing_zeros','count_zeros']), t)
    if y < .84:
        return '%s.%s()' % (a(), R.choice(['swap_bytes','reverse_bits']))
    if y < .85:
        return ('(%s.abs_diff(%s) as %s)' % (a(), a(), t))
    if y < .87 and not s and t != 'u128':
        return '{ let (x, y) = %s.carrying_add(%s, %s); x ^ (y as %s) }' % (a(), a(), boolean(c,d-1), t)
    if y < .89 and not s and t != 'u128':
        return '{ let (x, y) = %s.borrowing_sub(%s, %s); x ^ (y as %s) }' % (a(), a(), boolean(c,d-1), t)
    if y < .91:
        return '(%s as %s)' % (boolean(c,d-1), t)
    if y < .93 and W['floats']:
        return '(%s as %s)' % (ex(c, R.choice(FL), d-1), t)
    o = integer_type()
    return '(%s as %s)' % (ex(c, o, d-1), t)

def mask(c, t, d):
    e = t[1]
    x = R.random()
    if x < .8 or d <= 0:
        return '%s.simd_%s(%s)' % (vec(c,t,d-1), R.choice(['eq','ne','lt','le','gt','ge']), vec(c,t,d-1))
    return '(%s %s %s)' % (mask(c,t,d-1), R.choice('&|^'), mask(c,t,d-1))

def reduction(c, t, d):
    c2 = [v for v in VEC if v[0] == t]
    if not c2:
        v = R.choice(VEC)
        return '(%s.to_bitmask() as u64 as %s)' % (mask(c, ('V',)+v, d-1), t) if t not in FL else literal(t)
    v = ('V',) + R.choice(c2)
    if t in FL:
        return '%s[%d]' % (vec(c,v,d-1), R.randrange(v[2]))
    return R.choice(
        [
            '%s.reduce_sum()', '%s.reduce_xor()', '%s.reduce_max()', '%s.reduce_min()', '%s.reduce_or()',
            '%s.reduce_and()', '%s['+str(R.randrange(v[2]))+']',
        ]
    ) % vec(c,v,d-1)

def vec(c, t, d):
    e, n = t[1], t[2]
    f = e in FL
    v = pick(c, t)
    if d <= 0:
        if v and R.random() < .85:
            return v
        if R.random() < .5:
            return 'Simd::<%s, %d>::splat(%s)' % (e, n, ex(c, e, 0))
        return 'Simd::<%s, %d>::from_array([%s])' % (e, n, ', '.join(literal(e) for _ in range(n)))
    a = lambda: vec(c, t, d-1)
    y = R.random()
    if y < .1:
        return '%s.select(%s, %s)' % (mask(c,t,d-1), a(), a())
    if y < .16:
        return R.choice(
            [
                '%s.reverse()', '%s.rotate_elements_left::<'+str(R.randrange(n))+'>()',
                '%s.rotate_elements_right::<'+str(R.randrange(n))+'>()',
            ]
        ) % a()
    if y < .22:
        return '%s.interleave(%s).%d' % (a(), a(), R.randrange(2))
    if y < .26:
        return '%s.shuffle(%s, [%s])' % (a(), a(), ', '.join(str(R.randrange(2*n)) for _ in range(n)))
    if y < .30:
        return 'Simd::<%s, %d>::splat(%s)' % (e, n, ex(c, e, d-1))
    if y < .36:
        o = [x for x in VEC if x[1] == n]
        if o:
            o = R.choice(o)
            return '%s.cast::<%s>()' % (vec(c, ('V',)+o, d-1), e)
    if y < .40:
        return '{ let mut a = %s.to_array(); a[%d] = %s; Simd::<%s, %d>::from_array(a) }' % (
            a(), R.randrange(n), ex(c,e,d-1), e, n,
        )
    if f:
        if y < .75:
            return '(%s %s %s)' % (a(), R.choice('+-*/'), a())
        if y < .83:
            return '%s.mul_add(%s, %s)' % (a(), a(), a())
        if y < .9:
            return '%s.%s()' % (a(), R.choice(['abs','sqrt','floor','ceil','trunc','round']))
        return '(-%s)' % a()
    if y < .6:
        return '(%s %s %s)' % (a(), R.choice('+-*'), a())
    if y < .75:
        return '(%s %s %s)' % (a(), R.choice('&|^'), a())
    if y < .8:
        return '(%s %s Simd::<%s, %d>::splat(%d))' % (a(), R.choice(['<<','>>']), e, n, R.randrange(BITS[e] - 1))
    if y < .88:
        return '%s.simd_%s(%s)' % (a(), R.choice(['min','max']), a())
    if y < .94:
        return '%s.saturating_%s(%s)' % (a(), R.choice(['add','sub']), a())
    if e == 'u8' and n in (16, 32):
        return '%s.swizzle_dyn(%s)' % (a(), a())
    return '(!%s)' % a()

STRUCTS = []

def make_structs():
    out = []
    for i in range(3):
        fs = [any_type() if R.random() < .8 else 'u64' for _ in range(R.randrange(2, 12))]
        fs = [f for f in fs if f != 'bool'] or ['u32']
        STRUCTS.append(('S%d' % i, fs))
        out.append(
            '#[derive(Clone, Copy)]\nstruct S%d { %s }' % (
                i, ', '.join('f%d: %s' % (j, show(f)) for j, f in enumerate(fs))
            )
        )
        if WIDE:
            c = Ctx()
            c.vars = [('x', 'u32', True), ('y', 'u64', True), ('self.f0', fs[0], True)]
            c.ret = ('one', 'u64')
            c.structs = [('self', fs, 'S%d' % i)]
            c.calls = 9
            b = block(c, 1, 2, 4)
            out.append('impl Turn for S%d { fn turn(&mut self, mut x: u32, mut y: u64) -> u64 {' % i)
            out.extend(b)
            out.append(
                '        %s } %s }' % (ex(c, 'u64', 2), 'fn scale(&self, x: f64) -> f64 { x + %d.0 }' % i if i else '')
            )
        out.append(
            'impl H for S%d { fn h(&self, s: &mut u64) { %s } }' % (
                i, ' '.join('self.f%d.h(s);' % j for j in range(len(fs)))
            )
        )
    return out

# Several conditions on the same two numbers, or on what an operation on them gives, one after the other.
def chain(c, depth, ind):
    p = '    ' * ind
    out = []
    a, b = c.new(), c.new()
    x = R.random()
    t = R.choice(FL) if R.random() < .15 else integer_type()
    out.append(
        '%slet (%s, %s): (%s, %s) = (%s, %s);' % (
            p, a, b, t, t, ex(c, t, R.randrange(3)), ex(c, t, R.randrange(3)) if R.random() < .7 else literal(t),
        )
    )
    few = lambda: block(c, depth - 1, ind + 1, R.randrange(1, 3)) if depth > 1 else assign(c, ind + 1)
    if x < .3:
        out.append('%smatch %s {' % (p, '%s.cmp(&%s)' % (a, b) if t not in FL else '%s.partial_cmp(&%s)' % (a, b)))
        for k in R.sample(['Less', 'Equal', 'Greater'], R.randrange(1, 4)):
            out.append(
                '%s    %s => {' % (p, 'std::cmp::Ordering::' + k if t not in FL else 'Some(std::cmp::Ordering::%s)' % k)
            )
            out += few()
            out.append(p + '    }')
        return out + [p + '    _ => { %s } }' % ' '.join(assign(c, 0))]
    conds = ['%s %s %s' % (a, o, b) for o in CMP]
    if t not in FL:
        o = ('i' if t[0] == 'u' else 'u') + t[1:]
        conds += ['(%s as %s) %s (%s as %s)' % (a, o, q, b, o) for q in R.sample(CMP, 3)]
        if x < .7:
            op = R.choice(['add', 'sub', 'sub', 'mul'])
            d, e = c.new(), c.new()
            out.append('%slet (%s, %s) = %s.overflowing_%s(%s);' % (p, d, e, a, op, b))
            conds = [
                e, '!' + e, '%s == 0' % d, '%s != 0' % d, '(%s as i%s) < 0' % (d, t[1:]),
                '(%s as i%s) >= 0' % (d, t[1:]), '(%s as i%s) > 0' % (d, t[1:]), '(%s as i%s) <= 0' % (d, t[1:]),
                '%s & %s != 0' % (a, b), '%s == %s' % (a, d), '%s < %s' % (d, a),
            ] + conds[:6]
            c.vars.append((d, t, False))
        elif x < .8:
            conds = [
                '%s & %s == 0' % (a, b), '%s & %s != 0' % (a, b), '((%s & %s) as i%s) < 0' % (a, b, t[1:]),
                '(%s ^ %s) == 0' % (a, b), '(%s | %s) == 0' % (a, b),
            ] + conds
    n = R.randrange(2, 5)
    for k, cond in enumerate(R.sample(conds, n)):
        if R.random() < .3:
            cond = '%s %s %s' % (cond, R.choice(['&&', '||']), R.choice(conds))
        out.append('%s%sif %s {' % (p, '} else ' if k else '', cond))
        out += few()
    out += [p + '} else {'] + few() if R.random() < .7 else []
    out.append(p + '}')
    o = [v for v in c.vars if v[1] in BITS and v[2]]
    if o:
        v = R.choice(o)
        out.append(
            '%s%s = if %s { %s } else if %s { %s } else { %s };' % (
                p, v[0], R.choice(conds), ex(c, v[1], 0), R.choice(conds), ex(c, v[1], 0), ex(c, v[1], 0),
            )
        )
    return out

def assign(c, ind):
    m = [v for v in c.vars if v[2]]
    if not m:
        return []
    v = R.choice(m)
    return ['%s%s = %s;' % ('    ' * ind, v[0], ex(c, v[1], 1))]

# Statements.
def block(c, depth, ind, budget):
    out = []
    saved = (len(c.vars), len(c.arrs), len(c.structs))
    for _ in range(budget):
        if mode == 'flags' and R.random() < .5:
            keep = list(c.vars)
            out += chain(c, depth, ind)
            c.vars = keep
            continue
        x = R.random()
        p = '    ' * ind
        if x < .33:
            t = any_type()
            e = ex(c, t, R.randrange(1, 4))
            v = c.new()
            out.append('%slet mut %s: %s = %s;' % (p, v, show(t), e))
            c.vars.append((v, t, True))
        elif x < .5:
            m = [v for v in c.vars if v[2]]
            if m:
                v = R.choice(m)
                e = ex(c, v[1], R.randrange(1, 4))
                out.append('%s%s = %s;' % (p, v[0], e))
        elif x < .58 and c.arrs:
            a = R.choice(c.arrs)
            op = R.choice(['=', '=', '^=', '|=', '&=']) if a[1] not in FL else '='
            i = index(c, 2, a[2])
            e = ex(c, a[1], 2)
            out.append('%s%s[%s] %s %s;' % (p, a[0], i, op, e))
        elif x < .64 and c.structs:
            s = R.choice(c.structs)
            if R.random() < .6:
                i = R.randrange(len(s[1]))
                e = ex(c, s[1][i], 2)
                out.append('%s%s.f%d = %s;' % (p, s[0], i, e))
            else:
                o = [z for z in c.structs if z[1] is s[1] and z[0] != s[0]]
                if o:
                    out.append(
                        '%s%s = %s;' % (
                            p, '*self' if s[0] == 'self' else s[0],
                            (lambda z: '*self' if z == 'self' else z)(R.choice(o)[0]),
                        )
                    )
        elif x < .68 and len(c.arrs) < 5:
            v = c.new()
            t = integer_type() if R.random() < .7 or not W['floats'] else R.choice(FL)
            n = R.choice([4, 8, 16, 16, 64, 256, 1024] if mode == 'mem' else [4, 8, 16, 16, 64])
            e = ex(c, t, 1)
            out.append('%slet mut %s: [%s; %d] = [%s; %d];' % (p, v, t, n, e, n))
            c.arrs.append((v, t, n))
        elif x < .72 and len(c.structs) < 6:
            s = R.choice(STRUCTS)
            v = c.new()
            out.append(
                '%slet mut %s = %s { %s };' % (
                    p, v, s[0], ', '.join('f%d: %s' % (j, ex(c, f, 1)) for j, f in enumerate(s[1]))
                )
            )
            c.structs.append((v, s[1], s[0]))
        elif x < .82 and depth > 0:
            b = boolean(c, 2)
            out.append('%sif %s {' % (p, b))
            out += block(c, depth-1, ind+1, R.randrange(1, 4))
            if R.random() < .6:
                out.append(p + '} else {')
                out += block(c, depth-1, ind+1, R.randrange(1, 4))
            out.append(p + '}')
        elif x < .9 and depth > 0 and c.loop < 2:
            v = c.new()
            k = R.randrange(2, 12)
            y = R.random()
            if y < .5:
                out.append('%sfor %s in 0usize..%d {' % (p, v, k))
                t = 'usize'
            else:
                t = R.choice(['u8','i16','u32','i32','u64','i64'])
                b = boolean(c, 1)
                out.append(
                    '%slet mut %s: %s = 0; while %s < %d && (%s || %s < 3) { %s += 1;' % (p, v, t, v, k, b, v, v)
                )
            c.vars.append((v, t, False))
            c.loop += 1
            c.cost += 10 * 6 ** c.loop
            # Elementwise work, which may become vectors.
            sized = [a for a in c.arrs if a[2] >= 16]
            if y < .5 and sized and R.random() < .6:
                a = R.choice(sized)
                same = [z for z in c.arrs if z[1] == a[1] and z[2] == a[2]]
                o = R.choice(same)[0]
                op = R.choice(['wrapping_add','wrapping_sub','wrapping_mul','min','max']) if a[1] not in FL else None
                out.append(
                    '%s    %s[%s] = %s;' % (
                        p, a[0], v,
                        '%s[%s].%s(%s)' % (o, v, op, ex(c, a[1], 0)) if op else '%s[%s] * %s' % (o, v, ex(c, a[1], 0)),
                    )
                )
            out += block(c, depth-1, ind+1, R.randrange(1, 4))
            if R.random() < .25:
                out.append('%s    if %s { %s; }' % (p, boolean(c, 1), R.choice(['break', 'continue'])))
            c.loop -= 1
            out.append(p + '}')
            if y < .5:
                c.vars.remove((v, t, False))
        elif x < .95 and depth > 0:
            n = R.randrange(3, 24)
            t = R.choice(['u8','u32','i32','u64','i16'])
            out.append('%smatch %s & 31 {' % (p, ex(c, t, 1)))
            m = [v for v in c.vars if v[2]]
            for i in range(n):
                q = R.random()
                if m and q < .7:
                    v = R.choice(m)
                    body = '%s = %s;' % (v[0], ex(c, v[1], 1))
                elif q < .75:
                    body = 'return %s;' % ret(c)
                else:
                    body = ''
                out.append('%s    %d => { %s }' % (p, i, body))
            out.append('%s    _ => {} }' % p)
        elif WIDE and x < .985 and depth > 0:
            y = R.random()
            if y < .3:
                b = [z for z in c.arrs if z[1] == 'u8' and z[2] == 64]
                if b:
                    for _ in range(R.randrange(1, 5)):
                        t = integer_type()
                        out.append('%swr_%s(&mut %s, %s, %s);' % (p, t, R.choice(b)[0], index(c, 1, 64), ex(c, t, 1)))
                else:
                    v = c.new()
                    out.append('%slet mut %s = [%s; 64];' % (p, v, ex(c, 'u8', 1)))
                    c.arrs.append((v, 'u8', 64))
            elif y < .6 and c.loop < 2 and c.calls < 5:
                # A closure that changes what it captures.
                c.calls += 1
                m = [v for v in c.vars if v[2]]
                v = c.new()
                w = c.new()
                k = R.randrange(1, 9)
                c.loop += 1
                c.cost += 10 * 6 ** c.loop
                saved2 = list(c.vars)
                c.vars = c.vars + [('x', 'u64', True), ('y', 'i32', False)]
                r0 = c.ret
                c.ret = ('one', 'u64')
                body = block(c, 1, ind+1, R.randrange(1, 4))
                e = ex(c, 'u64', 2)
                c.ret = r0
                c.vars = saved2
                c.loop -= 1
                a, b = ex(c, 'u64', 1), ex(c, 'i32', 1)
                h = R.choice(['times', 'times_dyn', 'times_here'])
                pre = '%slet (%s, %s) = (%s, %s);' % (p, v + 'a', v + 'b', a, b)
                a, b = v + 'a', v + 'b'
                out.append(pre)
                out.append('%slet %s = { let mut %s = |mut x: u64, y: i32| -> u64 {' % (p, v, w))
                out += body
                out.append('%s    %s };' % (p, e))
                out.append('%s    %s(%s, %s, %s, %d) };' % (p, h, '&mut ' + w if h == 'times_dyn' else w, a, b, k))
                c.vars.append((v, 'u64', False))
            elif c.structs and y < .85:
                v = c.new()
                s1 = R.choice(c.structs)
                s2 = R.choice(c.structs)
                out.append(
                    '%slet %s = { let b = %s; let (e1, e2, e3) = (%s, %s, %s); if b { let o: &mut dyn Turn = %s; o.turn(e1, e2) } else { let o: &mut dyn Turn = %s; o.scale(e3).to_bits().min(1 << 62) } };' % (
                        p, v, boolean(c, 1), ex(c, 'u32', 1), ex(c, 'u64', 1),
                        'if %s.is_nan() { 0.0 } else { 1.5 }' % ex(c, 'f64', 1),
                        *['self' if z == 'self' else '&mut ' + z for z in (s1[0], s2[0])]
                    )
                )
                c.vars.append((v, 'u64', False))
                c.cost += 20 * 6 ** c.loop
            elif mode == 'frame':
                v = c.new()
                n = R.choice([512, 1024, 4096, 5000])
                t = R.choice(['u8', 'u16', 'u32', 'u64'])
                out.append(
                    '%slet mut %s: [%s; %d] = [%s; %d]; %s[%d] = %s;' % (
                        p, v, t, 1 << (n.bit_length() - 1), ex(c, t, 1), 1 << (n.bit_length() - 1), v, R.randrange(512),
                        ex(c, t, 1),
                    )
                )
                c.arrs.append((v, t, 1 << (n.bit_length() - 1)))
                c.cost += 200 * 6 ** c.loop
        elif x < .97 and depth > 0:
            out.append('%sif %s { return %s; }' % (p, boolean(c, 2), ret(c)))
    # The rest of the block's variables end here.
    c.vars, c.arrs, c.structs = c.vars[:saved[0]], c.arrs[:saved[1]], c.structs[:saved[2]]
    return out

# What the function returns.
def ret(c):
    k, t = c.ret
    if k == 'one':
        return ex(c, t, 2)
    if k == 'tuple':
        return '(%s)' % ', '.join(ex(c, u, 1) for u in t)
    if k == 'opt':
        return 'None' if R.random() < .4 else 'Some(%s)' % ex(c, t, 2)
    return '%s { %s }' % (t[0], ', '.join('f%d: %s' % (j, ex(c, f, 1)) for j, f in enumerate(t[1])))

def function(i):
    c = Ctx()
    f = Fn()
    f.name = 'f%d' % i
    f.params = []
    ps = []
    for j in range(R.choice([1,2,3,4,5,6,8,10,14] if mode != 'args' else [9,12,16,20,30,40])):
        t = any_type()
        f.params.append((t, 'val'))
        ps.append('mut p%d: %s' % (j, show(t)))
        c.vars.append(('p%d' % j, t, True))
    if R.random() < .4:
        t = integer_type()
        f.params.append((t, 'arr'))
        ps.append('q: &mut [%s; 16]' % t)
        c.arrs.append(('q', t, 16))
    x = R.random()
    rec = WIDE and R.random() < .3 and not any(k == 'arr' for t, k in f.params)
    if x < .6 or rec:
        t = any_type()
        c.ret = ('one', t)
        f.ret = t
        r = show(t)
    elif x < .8:
        ts = [any_type() for _ in range(R.randrange(2, 7))]
        c.ret = ('tuple', ts)
        f.ret = None
        r = '(%s)' % ', '.join(map(show, ts))
    elif x < .88:
        t = any_type()
        c.ret = ('opt', t)
        f.ret = None
        r = 'Option<%s>' % show(t)
    else:
        s = R.choice(STRUCTS)
        c.ret = ('st', s)
        f.ret = None
        r = s[0]
    body = block(
        c, 3, 1,
        R.randrange(2, 6) if mode == 'flags' else R.randrange(3, 12) if mode != 'huge' else R.choice([60, 150, 400]),
    )
    if rec:
        # It calls itself in the middle, at most 5 deep.
        f.params.append(('rec', 'rec'))
        ps.append('rec: u32')
        c.cost *= 6
        v = 'v0'
        me = '%s(%s)' % (f.name, ', '.join([ex(c, t, 1) for t, k in f.params[:-1]] + ['rec - 1']))
        if R.random() < .3:
            body.append('    if rec > 0 && %s { return %s; }' % (boolean(c, 1), me))
        else:
            body.append('    let v0: %s = if rec > 0 { %s } else { %s };' % (show(c.ret[1]), me, ex(c, c.ret[1], 1)))
            c.vars.append(('v0', c.ret[1], False))
        body += block(c, 2, 1, R.randrange(1, 5))
    f.cost = c.cost
    out = [
        '%s\nfn %s(%s) -> %s {' % (
            R.choice(['#[inline(never)]', '#[inline(never)]', '#[inline]']), f.name, ', '.join(ps), r,
        )
    ] + body + ['    ' + ret(c), '}']
    fns.append(f)
    return out

def main():
    n = 8 if mode == 'panic' else 3 if mode == 'huge' else 24
    print('// seed %d %s' % (seed, mode))
    print(open(sys.path[0] + '/common.rt').read())
    print('\n'.join(make_structs()))
    for i in range(n):
        print('\n'.join(function(i)))
    print('fn main() {\n    let mut r = Random(%d);' % (seed + 1))
    if WIDE:
        print('    std::thread::spawn(|| A8[1].fetch_add(3, Ordering::SeqCst)).join().unwrap();')
    for f in fns:
        print('    let mut s = 0u64; for _ in 0..%d {' % (40 if f.cost < 5000 else 8))
        args = []
        pre = []
        post = []
        for j, (t, k) in enumerate(f.params):
            if k == 'val':
                args.append('r.g()')
            elif k == 'rec':
                args.append('4')
            else:
                pre.append('let mut a%d: [%s; 16] = r.g();' % (j, t))
                args.append('&mut a%d' % j)
                post.append('a%d.h(&mut s);' % j)
        print('        %s let x = %s(%s); x.h(&mut s); %s' % (' '.join(pre), f.name, ', '.join(args), ' '.join(post)))
        print('    }\n    println!("%s {:016x}", s);' % f.name)
    print('}')

main()
