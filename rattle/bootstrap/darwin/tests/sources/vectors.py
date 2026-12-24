# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Vectors of 2 to 128 bytes with lanes of all numbers: arithmetic, comparisons, masks, shuffles, casts, sums and
# accesses to memory, with up to 60 of them live at once, across calls and in loops.

import random

INTEGERS, FLOATS = ['i8', 'u8', 'i16', 'u16', 'i32', 'u32', 'i64', 'u64'], ['f32', 'f64']

START = '''#![dialect(Rust)]
use std::hint::black_box;
use std::simd::StdFloat;
use std::simd::prelude::*;
use std::sync::atomic::{AtomicU64, Ordering};

static SEEN: AtomicU64 = AtomicU64::new(0);

#[inline(never)]
fn note(acc: u64) {
    SEEN.store((SEEN.load(Ordering::Relaxed).rotate_left(7) ^ acc).wrapping_mul(0x9E3779B97F4A7C15), Ordering::Relaxed);
}

fn take() -> u64 {
    SEEN.swap(0, Ordering::Relaxed)
}

#[inline(never)]
fn hide<T>(it: &mut T) {
    black_box(it);
}
'''

# Which NaN an operation gives isn't specified, so all count as one.
HASH = '''
fn hash_{t}(it: &[{t}], mut acc: u64) -> u64 {{
    for &x in it {{ acc = (acc.rotate_left(9) ^ {bits}).wrapping_mul(0x9E3779B97F4A7C15); }}
    acc
}}
'''

def bits(ty):
    return int(ty[1:])

# A shape is a lane's type and how many lanes there are.
def simd(shape):
    return 'Simd::<%s, %d>' % shape

def splat(shape, value):
    return '%s::splat(%s)' % (simd(shape), value)

class Program:
    def __init__(self, seed):
        self.r = r = random.Random(seed)
        self.lines, self.names = [], 0
        self.size = r.choice([16, 16, 16, 8, 32, 64, 128, 4, 2])
        types = r.choice([INTEGERS + FLOATS, INTEGERS, ['i8', 'u8'], ['i8', 'u8', 'i16', 'u16'], ['i32', 'u32', 'f32'], ['f32', 'f64'], ['i64', 'u64', 'f64']])
        self.shapes = []
        for ty in types:
            for count in (1, 2, 4, 8, 16, 32, 64):
                least = self.size if r.random() < 0.7 else self.size // 2
                if least <= count * bits(ty) // 8 <= self.size:
                    self.shapes.append((ty, count))
        self.shapes = self.shapes or [('u8', 16)]

    def name(self):
        self.names += 1
        return 'v%d' % self.names

    def constant(self, ty):
        r = self.r
        if ty in FLOATS:
            return r.choice(['0.0', '-0.0', '1.5', '-2.25', '300.5', '-1e10', '1e30', ty + '::NAN', ty + '::INFINITY', '16777217.0', '65535.0', '%d.5' % r.randint(-200, 200)])
        width = bits(ty)
        low, high = (0, 2 ** width - 1) if ty[0] == 'u' else (-2 ** (width - 1), 2 ** (width - 1) - 1)
        value = r.choice([0, 1, 2, 3, low, low + 1, high - 1, high, min(127, high), 1 << r.randrange(width - 1), r.randint(low, high), r.randint(low, high)])
        return ty + '::MIN' if value == low and ty[0] == 'i' else str(value)

    def constants(self, shape):
        if self.r.random() < 0.3:
            return splat(shape, self.constant(shape[0]))
        return '%s::from_array([%s])' % (simd(shape), ', '.join(self.constant(shape[0]) for _ in range(shape[1])))

    def shuffled(self, count):
        r = self.r
        kind = r.random()
        if kind < 0.25:
            start = r.randrange(count + 1)
            return [min(i + start, 2 * count - 1) for i in range(count)]
        if kind < 0.4:
            return [r.randrange(2 * count)] * count
        return [r.randrange(2 * count) for _ in range(count)]

    def vector(self, shape, depth):
        r, (ty, count) = self.r, shape
        known = [name for name, own in self.scope if own == shape]
        if depth <= 0 or r.random() < 0.1:
            return r.choice(known) if known and r.random() < 0.9 else self.constants(shape)
        one, other = self.vector(shape, depth - 1), lambda: self.vector(shape, depth - 1)
        kind = r.random()
        if kind < 0.10:
            return '%s.select(%s, %s)' % (self.mask(shape, depth - 1), one, other())
        if kind < 0.18:
            sources = [it for it in self.shapes if it[1] == count and it != shape]
            if sources:
                return '%s.cast::<%s>()' % (self.vector(r.choice(sources), depth - 1), ty)
        if kind < 0.22:
            return one + '.reverse()'
        if kind < 0.26:
            return '%s.rotate_elements_%s::<%d>()' % (one, r.choice(['left', 'right']), r.randrange(count + 2))
        if kind < 0.33:
            return '%s.%s(%s).%d' % (one, r.choice(['interleave', 'interleave', 'deinterleave']), other(), r.randrange(2))
        if kind < 0.42:
            return '%s.shuffle(%s, [%s])' % (one, other(), ', '.join(map(str, self.shuffled(count))))
        if kind < 0.44:
            return self.loaded(shape, one, depth)
        if kind < 0.46:
            return splat(shape, self.lane(shape, depth - 1))
        return self.of_floats(shape, one, other, kind) if ty in FLOATS else self.of_integers(shape, one, other, kind)

    # From the slice, whose lanes are those of the function's result.
    def loaded(self, shape, one, depth):
        r, (ty, count) = self.r, shape
        if ty != self.result[0]:
            return '%s.swizzle_dyn(%s)' % (one, self.vector(shape, depth - 1)) if ty == 'u8' else one
        kind = r.random()
        if kind < 0.3:
            return '%s::load_or(&slice[..(x as usize) %% %d], %s)' % (simd(shape), count + 3, one)
        if kind < 0.6 or count > 16:
            return '%s::load_select(&slice[..], %s, %s)' % (simd(shape), self.mask(shape, depth - 1), one)
        indices = [r.choice([str(r.randrange(66)), 'x as usize %% %d' % r.randrange(1, 70)]) for _ in range(count)]
        return '%s::gather_or(&slice[..], Simd::<usize, %d>::from_array([%s]), %s)' % (simd(shape), count, ', '.join(indices), one)

    def of_floats(self, shape, one, other, kind):
        r = self.r
        if kind < 0.80:
            return '(%s %s %s)' % (one, r.choice('+-*/'), other())
        if kind < 0.88:
            return '%s.simd_%s(%s)' % (one, r.choice(['min', 'max']), other())
        if kind < 0.92:
            return '%s.mul_add(%s, %s)' % (one, other(), other())
        return one + r.choice(['.abs()', '.abs().sqrt()', '.floor()', '.ceil()', '.trunc()'])

    def of_integers(self, shape, one, other, kind):
        r, ty = self.r, shape[0]
        width, is_signed = bits(ty), ty[0] == 'i'
        if kind < 0.62:
            return '(%s %s %s)' % (one, r.choice('+-*+-'), other())
        if kind < 0.70:
            return '(%s %s %s)' % (one, r.choice('&|^'), other())
        if kind < 0.72:
            return '(!%s)' % one
        if kind < 0.78:
            return '(%s %s %s)' % (one, r.choice(['<<', '>>']), splat(shape, r.randrange(width)))
        if kind < 0.82:
            return '(%s %s (%s & %s))' % (one, r.choice(['<<', '>>']), other(), splat(shape, width - 1))
        if kind < 0.86:
            return '%s.simd_%s(%s)' % (one, r.choice(['min', 'max']), other())
        if kind < 0.90:
            return '%s.saturating_%s(%s)' % (one, r.choice(['add', 'sub']), other())
        if kind < 0.92 and not is_signed:
            return '%s.abs_diff(%s)' % (one, other())
        if kind < 0.94:
            # A quotient of `MIN` and -1 would panic.
            return '(%s / (%s | %s))' % ('(%s & %s)' % (one, splat(shape, ty + '::MAX')) if is_signed else one, other(), splat(shape, 1))
        return r.choice(['%s.abs()', '(-%s)', '%s.saturating_neg()']) % one if is_signed else one + '.wrapping_neg()'

    def mask(self, shape, depth):
        r, kind = self.r, self.r.random()
        if kind < 0.15 and depth > 0:
            return '(%s %s %s)' % (self.mask(shape, depth - 1), r.choice('&|^'), self.mask(shape, depth - 1))
        if kind < 0.20 and depth > 0:
            return '(!%s)' % self.mask(shape, depth - 1)
        if kind < 0.25:
            return 'Mask::<i%d, %d>::from_bitmask(%d)' % (bits(shape[0]), shape[1], r.getrandbits(shape[1]))
        if kind < 0.30 and shape[0] in FLOATS:
            return self.vector(shape, depth - 1) + '.is_nan()'
        return '%s.simd_%s(%s)' % (self.vector(shape, depth - 1), r.choice(['eq', 'ne', 'lt', 'le', 'gt', 'ge']), self.vector(shape, depth - 1))

    # A number of the lanes' type.
    def lane(self, shape, depth):
        r, (ty, count) = self.r, shape
        kind, one = r.random(), self.vector(shape, depth - 1)
        if kind < 0.3:
            return '%s[%d]' % (one, r.randrange(count))
        if kind < 0.5:
            return '%s[(x as usize) %% %d]' % (one, count)
        if kind < 0.7 and ty in FLOATS:
            return one + '.reduce_sum()'
        if kind < 0.9 and ty not in FLOATS:
            return '%s.reduce_%s()' % (one, r.choice(['sum', 'product', 'min', 'max', 'and', 'or', 'xor']))
        return self.constant(ty)

    def statement(self, indent):
        r, kind = self.r, self.r.random()
        put = lambda text: self.lines.append(indent + text)
        name, own = r.choice(self.scope)
        if kind < 0.35:
            shape, new = r.choice(self.shapes), self.name()
            put('let mut %s: Simd<%s, %d> = %s;' % (new, *shape, self.vector(shape, r.randint(1, 3))))
            self.scope.append((new, shape))
        elif kind < 0.62:
            put('%s = %s;' % (name, self.vector(own, r.randint(1, 3))))
        elif kind < 0.70:
            put('%s[%s] = %s;' % (name, r.choice([str(r.randrange(own[1])), '(x as usize) %% %d' % own[1]]), self.lane(own, 2)))
        elif kind < 0.76:
            put('acc = (acc ^ %s.to_bitmask()).wrapping_mul(0x9E3779B97F4A7C15);' % self.mask(own, 2))
        elif kind < 0.79:
            put('if %s.%s() { acc = acc.rotate_left(7); } else { x = x.wrapping_add(5); }' % (self.mask(own, 2), r.choice(['any', 'all'])))
        elif kind < 0.82:
            put('x = x.wrapping_mul(31) ^ %s.first_set().unwrap_or(77) as u64;' % self.mask(own, 2))
        elif kind < 0.84:
            put('%s.copy_to_slice(slice);' % self.vector(self.result, 1))
        elif kind < 0.86:
            put('%s.store_select(&mut slice[(x as usize) %% 60..], %s);' % (self.vector(self.result, 1), self.mask(self.result, 1)))
        elif kind < 0.88:
            new = self.name()
            put('let mut %s = %s::from_slice(slice);' % (new, simd(self.result)))
            self.scope.append((new, self.result))
        else:
            put('hide(&mut %s);' % name)

    def function(self, index):
        r = self.r
        parameters, self.result, self.scope = [r.choice(self.shapes) for _ in range(r.choice([1, 2, 3, 6, 10, 18]))], r.choice(self.shapes), []
        for shape in parameters:
            self.scope.append((self.name(), shape))
        self.lines += ['', '#[inline(never)]', 'fn f%d(%s, mut x: u64, slice: &mut [%s]) -> Simd<%s, %d> {'
                       % (index, ', '.join('mut %s: Simd<%s, %d>' % (name, *shape) for name, shape in self.scope), self.result[0], *self.result), '    let mut acc = 1u64;']
        # How many vectors were there at each open block's start.
        blocks = []
        for _ in range(r.choice([4, 10, 24, 40])):
            indent, kind = '    ' * (len(blocks) + 1), r.random()
            if kind < 0.05 and len(blocks) < 2:
                self.lines.append(indent + r.choice(['for _ in 0..%d {' % r.randint(1, 4), 'if x & %d == 0 {' % (1 << r.randrange(8))]))
                blocks.append(len(self.scope))
            elif kind < 0.09 and blocks:
                del self.scope[blocks.pop():]
                self.lines.append('    ' * (len(blocks) + 1) + '}')
            else:
                self.statement(indent)
        while blocks:
            del self.scope[blocks.pop():]
            self.lines.append('    ' * (len(blocks) + 1) + '}')
        self.lines += ['    acc = hash_%s(&%s.to_array(), acc);' % (shape[0], name) for name, shape in self.scope]
        self.lines += ['    note(acc ^ x);', '    ' + self.vector(self.result, 1), '}']
        return parameters, self.result[0]

    def text(self):
        r, main = self.r, []
        for index in range(5):
            parameters, ty = self.function(index)
            for _ in range(4):
                values = ', '.join('black_box(%s)' % self.constants(shape) for shape in parameters)
                main += ['    {', '        let mut slice = [%s; 64];' % ('0.0' if ty in FLOATS else '0'),
                         '        for i in 0..64 { slice[i] = (i as i32 * %d - 40) as %s; }' % (r.randint(1, 9), ty),
                         '        let it = f%d(%s, black_box(%d), &mut slice);' % (index, values, r.getrandbits(r.choice([4, 16, 60]))),
                         '        println!("f%d {:x} {:x}", hash_%s(&slice, hash_%s(&it.to_array(), 3)), take());' % (index, ty, ty), '    }']
        hashes = [HASH.format(t=ty, bits='(if x.is_nan() { 77 } else { x.to_bits() as u64 })' if ty in FLOATS else 'x as u64') for ty in INTEGERS + FLOATS]
        return START + ''.join(hashes) + '\n'.join(self.lines + ['', 'fn main() -> u8 {'] + main + ['    0', '}', ''])

def program(seed):
    return Program(seed).text()
