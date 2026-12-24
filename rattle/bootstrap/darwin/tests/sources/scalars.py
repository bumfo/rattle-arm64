# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Integers of all widths, floats and `bool`s: every operator and cast at the edges of the types, in branches, matches and
# loops, with up to 24 parameters and 60 live values, atomics, arrays, and calls. In some programs, sums may overflow,
# which ends them.

import random

WIDTHS = {'i8': 8, 'u8': 8, 'i16': 16, 'u16': 16, 'i32': 32, 'u32': 32, 'i64': 64, 'u64': 64, 'i128': 128, 'u128': 128, 'isize': 64, 'usize': 64}
INTEGERS, FLOATS = list(WIDTHS), ['f32', 'f64']
COMPARISONS = ['<', '<=', '>', '>=', '==', '!=']
ORDERINGS = ['Relaxed', 'AcqRel', 'SeqCst', 'Acquire', 'Release']

# What a program mostly uses.
KINDS = [
    INTEGERS + FLOATS * 3 + ['bool'],
    INTEGERS + FLOATS * 3 + ['bool'],
    ['i8', 'u8', 'i16', 'u16', 'i32', 'u32', 'bool'],
    FLOATS * 6 + ['i32', 'i64', 'u64', 'u8', 'bool'],
    ['i128', 'u128', 'i128', 'u128', 'u64', 'i64', 'u8', 'f64', 'bool'],
    ['i64', 'u64', 'i32', 'u32', 'usize', 'u64', 'bool'],
]

# Which NaN an operation gives isn't specified, so all count as one.
START = '''#![dialect(Rust)]
#![allow(warnings)]
use std::hint::black_box;
use std::sync::atomic::{AtomicU64, Ordering};

static SEEN: AtomicU64 = AtomicU64::new(0);

#[inline(never)]
fn note(site: u64, acc: u64) {
    SEEN.store((SEEN.load(Ordering::Relaxed).rotate_left(7) ^ acc).wrapping_mul(0x9E3779B97F4A7C15).wrapping_add(site), Ordering::Relaxed);
}

fn take() -> u64 {
    SEEN.swap(0, Ordering::Relaxed)
}

fn bits(x: f64) -> u64 {
    if x.is_nan() { 0x7ff8000000000000 } else { x.to_bits() }
}

fn bits32(x: f32) -> u32 {
    if x.is_nan() { 0x7fc00000 } else { x.to_bits() }
}

#[inline(always)]
fn mix(x: u128) -> u64 {
    (x as u64).rotate_left(29) ^ (x >> 64) as u64
}

#[inline(never)]
fn hide<T>(it: &mut T) {
    black_box(it);
}

'''

def is_signed(ty):
    return ty[0] == 'i'

def as_word(value, ty):
    return {'f64': 'bits(%s) as u128', 'f32': 'bits32(%s) as u128'}.get(ty, '%s as u128') % value

class Program:
    def __init__(self, seed):
        self.r = r = random.Random(seed)
        self.may_overflow = r.random() < 0.12
        self.types = r.choice(KINDS)
        self.integers = [ty for ty in self.types if ty in WIDTHS]
        self.functions, self.lines, self.names, self.indent = [], [], 0, 1

    def any_type(self):
        return self.r.choice(self.types)

    def another_type(self, ty):
        return self.r.choice([it for it in self.types if it != ty])

    def name(self):
        self.names += 1
        return 'v%d' % self.names

    def put(self, text):
        self.lines.append('    ' * self.indent + text)

    def constant(self, ty):
        r = self.r
        if ty == 'bool':
            return r.choice(['true', 'false'])
        if ty in FLOATS:
            it = r.choice(['0.0', '-0.0', '1.0', '-1.0', '0.5', '2.0', '3.25', '1e10', '-1e10', '1e20', '1e38', '1e-30', '255.5', '-129.0', '65536.0', '2147483648.0', '-2147483649.0',
                           '9223372036854775808.0', '18446744073709551616.0', 'NAN', 'INFINITY', 'NEG_INFINITY', 'MIN_POSITIVE', '%d.%d' % (r.randint(-99, 99), r.randint(0, 99))])
            return '%s::%s' % (ty, it) if it[0] in 'NIM' else '(%s_%s)' % (it, ty)
        width, kind = WIDTHS[ty], r.random()
        low, high = (-2 ** (width - 1), 2 ** (width - 1) - 1) if is_signed(ty) else (0, 2 ** width - 1)
        if kind < 0.45:
            value = r.choice([0, 1, 2, 3, 4, 5, 7, 8, 10, 16, 31, 32, 63, 64, 100, 127, 255, 256, 4095, 4096, 65535])
        elif kind < 0.6:
            value = r.choice([low, high, low + 1, high - 1])
        elif kind < 0.75:
            value = 1 << r.randrange(width)
        elif kind < 0.85:
            value = (1 << r.randrange(1, width + 1)) - 1
        else:
            value = r.getrandbits(width)
        if is_signed(ty) and r.random() < 0.35:
            value = -value
        value = low + (value - low) % 2 ** width
        return ty + '::MIN' if value == low and is_signed(ty) else '(%d_%s)' % (value, ty)

    def known(self, ty):
        return [name for name, own, _ in self.scope if own == ty]

    def value(self, ty, depth):
        r, known = self.r, self.known(ty)
        element = self.element(ty)
        if depth <= 0 or r.random() < 0.12:
            if known and r.random() < 0.85:
                return r.choice(known)
            return element if element and r.random() < 0.35 else self.constant(ty)
        if ty == 'bool':
            return self.condition(depth)
        kind = r.random()
        if kind < 0.06:
            return '(if %s { %s } else { %s })' % (self.value('bool', depth - 1), self.value(ty, depth - 1), self.value(ty, depth - 1))
        if kind < 0.20:
            source = self.any_type()
            if source != 'bool' or ty not in FLOATS:
                return '(%s as %s)' % (self.value(source, depth - 1), ty)
        if kind < 0.24 and element:
            return element
        if kind < 0.27 and self.functions:
            function = r.choice(self.functions)
            if function[2] == ty:
                return self.call(function, depth - 1)
        return self.of_floats(ty, depth) if ty in FLOATS else self.of_integers(ty, depth)

    def element(self, ty):
        r = self.r
        arrays = [it for it in self.arrays if it[1] == ty]
        if not arrays:
            return None
        name, _, count = r.choice(arrays)
        return '%s[%s]' % (name, self.index(count))

    def index(self, count):
        r = self.r
        if r.random() < 0.4:
            return str(r.randrange(count))
        known = [name for name, own, _ in self.scope if own in ('u8', 'u32', 'u64', 'usize', 'i32')]
        return '(%s as usize) %% %d' % (r.choice(known) if known else '1', count)

    def of_floats(self, ty, depth):
        r = self.r
        one, other = self.value(ty, depth - 1), lambda: self.value(ty, depth - 1)
        kind = r.randrange(15)
        if kind < 8:
            return '(%s %s %s)' % (one, r.choice('+-*/'), other())
        if kind == 8:
            return '%s::%s(%s, %s)' % (ty, r.choice(['min', 'max', 'copysign']), one, other())
        if kind < 11:
            return r.choice(['(-%s)', '%s.abs()', '%s.abs().sqrt()', '%s.floor()', '%s.ceil()', '%s.trunc()']) % one
        if kind == 11:
            return '%s::from_bits(%s)' % (ty, self.value('u32' if ty == 'f32' else 'u64', depth - 1))
        if kind == 12:
            return '%s.mul_add(%s, %s)' % (one, other(), other())
        second = other()
        return '(if %s %s %s { %s } else { %s })' % (one, r.choice(COMPARISONS), second, r.choice([one, second, other()]), r.choice([one, second, other()]))

    def count(self, width, depth):
        r = self.r
        if r.random() < 0.4:
            return str(r.choice([0, 1, width // 2, width - 1, width, width + 1, 2 * width, 31, 32, 63, 64, 127, 128, 200, r.randrange(width)]))
        return self.value('u32', depth - 1)

    def of_integers(self, ty, depth):
        r, width = self.r, WIDTHS[ty]
        one, other, by = self.value(ty, depth - 1), lambda: self.value(ty, depth - 1), lambda: self.count(width, depth)
        if self.may_overflow and r.random() < 0.15:
            return '(%s %s %s)' % (one, r.choice('+-*'), other())
        some = [
            (30, lambda: '%s.wrapping_%s(%s)' % (one, r.choice(['add', 'sub', 'mul', 'add', 'sub']), other())),
            (12, lambda: '(%s %s %s)' % (one, r.choice('&|^'), other())),
            (5, lambda: '(!%s)' % one),
            (9, lambda: '%s.wrapping_%s(%s)' % (one, r.choice(['shl', 'shr']), by())),
            (4, lambda: '%s.rotate_%s(%s)' % (one, r.choice(['left', 'right']), by())),
            (4, lambda: '%s.checked_%s(%s).unwrap_or(%s)' % (one, r.choice(['shl', 'shr']), by(), other())),
            (6, lambda: '%s.wrapping_%s(%s | 1)' % (one, r.choice(['div', 'rem']), other())),
            (3, lambda: '%s.checked_%s(%s).unwrap_or(%s)' % (one, r.choice(['div', 'rem']), other(), other())),
            (3, lambda: '%s.wrapping_%s(%s)' % (one, r.choice(['div', 'rem']), r.choice(['3', '7', '10', '16', '100', '127'] + (['-1', '-3', '-8'] if is_signed(ty) else [])))),
            (5, lambda: '%s.checked_%s(%s).unwrap_or(%s)' % (one, r.choice(['add', 'sub', 'mul']), other(), other())),
            (4, lambda: '%s.saturating_%s(%s)' % (one, r.choice(['add', 'sub', 'mul']), other())),
            (4, lambda: '{ let (p, q) = %s.overflowing_%s(%s); if q { %s } else { p } }' % (one, r.choice(['add', 'sub', 'mul']), other(), other())),
            (3, lambda: '%s.%s(%s)' % (one, r.choice(['min', 'max']), other())),
            (3, lambda: '(%s.%s() as %s)' % (one, r.choice(['count_ones', 'count_zeros', 'leading_zeros', 'leading_ones', 'trailing_zeros']), ty)),
            (3, lambda: '%s.%s()' % (one, r.choice(['swap_bytes', 'reverse_bits', 'wrapping_neg']))),
            (1, lambda: '(%s.abs_diff(%s) as %s)' % (one, other(), ty)),
        ]
        if is_signed(ty):
            some.append((2, lambda: one + r.choice(['.wrapping_abs()', '.signum()'])))
        elif width > 8:
            some.append((1, lambda: '(%s %% 9).pow(2 & (%s as u32)).wrapping_add(1)' % (one, self.value('u32', depth - 1))))
        if ty in ('u32', 'u64'):
            some.append((3, lambda: '%s(%s)' % (('bits32', self.value('f32', depth - 1)) if ty == 'u32' else ('bits', self.value('f64', depth - 1)))))
        return r.choices([it[1] for it in some], [it[0] for it in some])[0]()

    def condition(self, depth):
        r, kind = self.r, self.r.random()
        ty = r.choice(self.integers)
        one = self.value(ty, depth - 1)
        if kind < 0.62:
            ty = self.another_type('bool')
            return '(%s %s %s)' % (self.value(ty, depth - 1), r.choice(COMPARISONS), self.constant(ty) if r.random() < 0.3 else self.value(ty, depth - 1))
        if kind < 0.72:
            return '(%s %s %s)' % (self.value('bool', depth - 1), r.choice(['&&', '||', '&', '|', '^']), self.value('bool', depth - 1))
        if kind < 0.77:
            return '(!%s)' % self.value('bool', depth - 1)
        if kind < 0.84:
            return '((%s & %s) %s 0)' % (one, self.constant(ty), r.choice(['==', '!=']))
        if kind < 0.90:
            return '%s.overflowing_%s(%s).1' % (one, r.choice(['add', 'sub', 'mul']), self.value(ty, depth - 1))
        if kind < 0.94:
            return '%s.checked_%s(%s).is_some()' % (one, r.choice(['add', 'sub', 'mul', 'div']), self.value(ty, depth - 1))
        float_type = r.choice(FLOATS)
        first, second = self.value(float_type, 0), self.value(float_type, 0)
        return r.choice(['{0}.is_nan()', '({0} != {0})', '({0} >= {1})', '({0}.is_sign_negative() && !{0}.is_nan())', 'matches!({0}.partial_cmp(&{1}), Some(std::cmp::Ordering::Less))']).format(first, second)

    def call(self, function, depth):
        return '%s(%s)' % (function[0], ', '.join(self.value(ty, min(depth, 1)) for ty in function[1]))

    def block(self, count, depth):
        values, arrays = len(self.scope), len(self.arrays)
        self.indent += 1
        for _ in range(count):
            self.statement(depth - 1)
        self.indent -= 1
        del self.scope[values:], self.arrays[arrays:]

    def new(self, ty, value, may_change=False):
        name = self.name()
        self.put('let %s%s: %s = %s;' % ('mut ' if may_change else '', name, ty, value))
        self.scope.append((name, ty, may_change))

    def add(self, value, ty):
        self.put('acc = (acc ^ mix(%s)).wrapping_mul(0x9E3779B97F4A7C15);' % as_word(value, ty))

    def statement(self, depth):
        r, kind = self.r, self.r.random()
        variables = [(name, ty) for name, ty, may_change in self.scope if may_change]
        if depth <= 0:
            kind *= 0.62
        if kind < 0.22:
            ty = self.any_type()
            self.new(ty, self.value(ty, r.randint(1, 3)), r.random() < 0.7)
        elif kind < 0.50 and variables:
            name, ty = r.choice(variables)
            operator = r.choice('&|^') if ty in WIDTHS and r.random() < 0.3 else r.choice('+-*') if ty in FLOATS and r.random() < 0.4 else ''
            self.put('%s %s= %s;' % (name, operator, self.value(ty, r.randint(1, 4))))
        elif kind < 0.57 and self.arrays:
            name, ty, count = r.choice(self.arrays)
            self.put('{ let at = %s; %s[at] = %s; }' % (self.index(count), name, self.value(ty, 2)))
        elif kind < 0.60:
            name, ty, count = self.name(), self.any_type(), r.choice([2, 3, 4, 8, 16, 33, 70])
            self.put('let mut %s: [%s; %d] = [%s; %d];' % (name, ty, count, self.value(ty, 1), count))
            self.arrays.append((name, ty, count))
            if r.random() < 0.4:
                self.put('hide(&mut %s);' % name)
        elif kind < 0.62:
            self.atomic()
        elif kind < 0.75:
            self.put('if %s {' % self.value('bool', 2))
            self.block(r.randint(1, 4), depth)
            if r.random() < 0.5:
                self.put('} else {')
                self.block(r.randint(1, 4), depth)
            self.put('}')
        elif kind < 0.85:
            name, ty = self.name(), r.choice(['u32', 'usize', 'i32', 'u8', 'u64'])
            self.put('for %s in 0..%d_%s {' % (name, r.randint(1, 7), ty))
            self.scope.append((name, ty, False))
            self.block(r.randint(1, 6), depth)
            if r.random() < 0.3:
                self.put('    if %s { %s; }' % (self.value('bool', 1), r.choice(['break', 'continue'])))
            self.scope.pop()
            self.put('}')
        elif kind < 0.92:
            self.match(variables, depth)
        elif kind < 0.94:
            self.put('if %s { return %s; }' % (self.value('bool', 2), self.value(self.result, 1)))
        elif kind < 0.97 or not self.functions:
            ty = self.any_type()
            self.add(self.value(ty, 2), ty)
        else:
            function = r.choice(self.functions)
            self.new(function[2], self.call(function, 1))

    def atomic(self):
        r, ty = self.r, self.r.choice(self.integers)
        if WIDTHS[ty] > 64:
            return
        value, order = lambda: self.value(ty, 1), lambda: 'std::sync::atomic::Ordering::' + r.choice(ORDERINGS)
        self.new(ty, ('{{ let cell = std::sync::atomic::Atomic{}::new({}); let old = cell.fetch_{}({}, {}); let more = cell.compare_exchange({}, {}, {}, std::sync::atomic::Ordering::Relaxed); '
                      'let seen = match more {{ Ok(x) => x, Err(x) => !x }}; old ^ seen ^ cell.swap({}, {}) }}').format(
            ty.capitalize(), value(), r.choice(['add', 'sub', 'and', 'or', 'xor', 'min', 'max']), value(), order(), value(), value(), order(), value(), order()))

    def match(self, variables, depth):
        r, ty = self.r, self.r.choice(self.integers)
        high, start, step = 2 ** (WIDTHS[ty] - is_signed(ty)) - 1, r.choice([0, 0, 1, 5]), r.choice([1, 1, 1, 2, 7, 1000])
        self.put('match %s {' % self.value(ty, 1))
        self.indent += 1
        for index in range(r.choice([3, 5, 9, 20, 40])):
            if start + index * step > high:
                break
            if variables and r.random() < 0.8:
                name, own = r.choice(variables)
                arm = '%s = %s;' % (name, self.value(own, 1))
            else:
                arm = 'acc = acc.rotate_left(%d) ^ %d;' % (r.randrange(1, 60), r.getrandbits(40))
            self.put('%d => { %s }' % (start + index * step, arm))
        self.put('_ => {')
        self.block(r.randint(1, 2), depth)
        self.put('}')
        self.indent -= 1
        self.put('}')

    def function(self, index):
        r = self.r
        parameters, self.result = [self.any_type() for _ in range(r.choice([1, 2, 3, 5, 8, 9, 12, 17, 24]))], self.any_type()
        self.scope, self.arrays = [(self.name(), ty, r.random() < 0.5) for ty in parameters], []
        listed = ', '.join('%s%s: %s' % ('mut ' if may_change else '', name, ty) for name, ty, may_change in self.scope)
        if r.random() < 0.8:
            self.lines.append('#[inline(never)]')
        self.lines += ['fn f%d(%s) -> %s {' % (index, listed, self.result), '    let mut acc: u64 = 1;']
        if r.random() < 0.4:
            for _ in range(r.choice([10, 20, 40])):
                ty = self.any_type()
                self.new(ty, self.value(ty, 1), True)
        if r.random() < 0.12:
            name, count = self.name(), r.choice([200, 600, 1500, 5000])
            self.put('let mut %s: [u64; %d] = [7; %d];' % (name, count, count))
            self.put('hide(&mut %s);' % name)
            self.arrays.append((name, 'u64', count))
        for _ in range(r.choice([3, 8, 15, 30])):
            self.statement(3)
        for name, ty, _ in self.scope:
            if r.random() < 0.7:
                self.add(name, ty)
        for name, ty, count in self.arrays:
            self.put('for at in 0..%d { acc = (acc ^ mix(%s)).wrapping_mul(0x9E3779B97F4A7C15); }' % (count, as_word(name + '[at]', ty)))
        self.put('note(%d, acc);' % index)
        self.put(self.value(self.result, 2))
        self.lines += ['}', '']
        self.functions.append(('f%d' % index, parameters, self.result))

    def text(self):
        for index in range(self.r.choice([4, 7, 10])):
            self.function(index)
        self.lines.append('fn main() -> u8 {')
        for name, parameters, result in self.functions:
            for _ in range(5):
                values = ', '.join('black_box(%s)' % self.constant(ty) for ty in parameters)
                self.put('{ let it = %s(%s); println!("%s {:x} {:x}", mix(%s), take()); }' % (name, values, name, as_word('it', result)))
        return START + '\n'.join(self.lines + ['    0', '}', ''])

def program(seed):
    return Program(seed).text()
