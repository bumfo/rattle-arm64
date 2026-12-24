# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Slices of all numbers at every kind of index, structs of up to 25 fields that are parameters, results and elements,
# and forms on words that A64 has one instruction for. The functions call each other, function pointers from a table,
# methods of `dyn` objects, and a recursion.

import random

INTEGERS, FLOATS = ['i8', 'u8', 'i16', 'u16', 'i32', 'u32', 'i64', 'u64', 'usize', 'u128', 'i128'], ['f32', 'f64']
SMALL = ['i8', 'u8', 'i16', 'u16', 'i32', 'u32']
COMPARISONS = ['<', '<=', '>', '>=', '==', '!=']

# Which NaN an operation gives isn't specified, so all count as one.
START = '''#![dialect(Rust)]
#![allow(warnings)]
use std::hint::black_box;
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

fn bits(x: f64) -> u64 {
    if x.is_nan() { 0x7ff8000000000000 } else { x.to_bits() }
}

fn bits32(x: f32) -> u64 {
    if x.is_nan() { 0x7fc00000 } else { x.to_bits() as u64 }
}

trait Shape {
    fn size(&self, by: u64) -> u64;
}

struct Square(u64);

struct Line {
    from: u64,
    to: u64,
}

impl Shape for Square {
    fn size(&self, by: u64) -> u64 {
        self.0.wrapping_mul(self.0) ^ by
    }
}

impl Shape for Line {
    #[inline(never)]
    fn size(&self, by: u64) -> u64 {
        self.to.wrapping_sub(self.from).rotate_left(by as u32 & 63)
    }
}

fn sum(a: u64, b: u64) -> u64 { a.wrapping_add(b) }
fn difference(a: u64, b: u64) -> u64 { b.wrapping_sub(a) }
fn either(a: u64, b: u64) -> u64 { if a < b { sum(b, a) } else { difference(b, a) } }
fn through_table(a: u64, b: u64) -> u64 { TABLE[(a & 1) as usize](b, a) }

static TABLE: [fn(u64, u64) -> u64; 4] = [sum, difference, either, through_table];

#[inline(never)]
fn down(n: u64, a: u64, b: u64) -> u64 {
    if n == 0 { a } else if n & 3 == 1 { down(n - 1, b, a).wrapping_mul(3) } else { down(n - 1, b ^ n, a.wrapping_add(b)) }
}

'''

MAKE = '''fn make_{t}() -> [{t}; 64] {{
    let mut it = [0 as {t}; 64];
    let mut x = 99u64;
    for i in 0..64 {{ x = x.wrapping_mul(0x5851F42D4C957F2D).wrapping_add(1); it[i] = (x >> 31) as {t}; }}
    it
}}

'''

# On words: `{}` is another one, and `#` a number of bits.
FORMS = [
    '{}.wrapping_add({})', '{}.wrapping_sub({})', '{}.wrapping_add({}.wrapping_mul({}))', '{}.wrapping_sub({}.wrapping_mul({}))',
    '{}.wrapping_add({} << #)', '({} ^ ({} >> #))', '({} & !{})', '({} | !{})', '({} ^ !{})', '(({} >> 1) + ({} >> 1))',
    '((({} as i64) >> #) as u64)', '((({} as i32) >> (# & 31)) as i64 as u64)', '((({} as u32).rotate_right(#)) as u64)',
    '((({} as u32).wrapping_mul({} as u32)) as u64)', '(({} as u32 as u64).wrapping_mul({} as u32 as u64))',
    '(({} as i32 as i64).wrapping_mul({} as i32 as i64) as u64)', '((({} as u128 * {} as u128) >> 64) as u64)',
    '({} / ({} | 1))', '({} % 3)', '({} % 10)', '({} % 24)', '({} % 12345)', '((({} as i32) / 7) as u64)', '((({} as i32) / -5) as u64)', '((({} as i32) / 16) as u64)',
    '{}.rotate_left(({} & 63) as u32)', '({}.leading_zeros() as u64)', '(({} as i16 as i64).wrapping_abs() as u64)',
    '{}.min({})', '(({} as i64).max({} as i64) as u64)', '(({} as u8 as u64) | ({} as u8 as u64) << 8)', '(({} & 0xFFFF) | ({} << 16))',
    '({} as f64 as u64)', 'bits(({} as i64 as f64) * -1.5)', 'bits(({} as i64 as f64) * 1e-9)', 'bits32({} as u32 as f32)', '(({} as u8 as char) as u64)',
]

def as_word(value, ty):
    return {'f64': 'bits(%s)', 'f32': 'bits32(%s)'}.get(ty, '(%s as u64)') % value

class Program:
    def __init__(self, seed):
        self.r, self.names, self.lines, self.structs, self.functions = random.Random(seed), 0, [], [], []

    def name(self, start='v'):
        self.names += 1
        return '%s%d' % (start, self.names)

    # Gives a struct's fields: a name and a type for each.
    def struct(self):
        r, index = self.r, len(self.structs)
        types = r.choice([INTEGERS + FLOATS, ['u8', 'i8', 'u16'], ['u64', 'i64', 'f64'], ['f64', 'f32'], ['u32', 'i32', 'f32'], ['u64']])
        fields = [('a%d' % i, r.choice(types)) for i in range(r.choice([1, 2, 2, 3, 3, 4, 5, 8, 13, 25]))]
        self.structs.append(fields)
        made = ('%s: (x.wrapping_mul(%d) >> %d) as %s' % (name, r.getrandbits(20 if ty in FLOATS else 50) | 1, r.randrange(40), ty) for name, ty in fields)
        self.lines += [
            '#[derive(Clone, Copy)]', 'struct S%d { %s }' % (index, ', '.join('%s: %s' % it for it in fields)), '',
            'fn new_%d(x: u64) -> S%d {' % (index, index), '    S%d { %s }' % (index, ', '.join(made)), '}', '',
            'fn sum_%d(it: &S%d) -> u64 {' % (index, index), '    let mut acc = 1u64;']
        self.lines += ['    acc = (acc.rotate_left(11) ^ %s).wrapping_mul(0x9E3779B97F4A7C15);' % as_word('it.' + name, ty) for name, ty in fields]
        self.lines += ['    acc', '}', '']

    # A place in a record: a struct, or an array of six.
    def field(self, depth):
        name, fields, is_array = self.r.choice(self.records)
        own, ty = self.r.choice(fields)
        return '%s%s.%s' % (name, '[(%s %% 6) as usize]' % self.word(depth) if is_array else '', own), ty

    def word(self, depth=2):
        r, kind = self.r, self.r.random()
        if depth <= 0 or kind < 0.15:
            if r.random() < 0.85:
                return r.choice(self.words)
            return '%d_u64' % r.choice([0, 1, 2, 7, 8, 255, 256, 4095, 4096, 65535, 65536, 2 ** 32 - 1, 2 ** 32, 2 ** 64 - 1, r.getrandbits(12), r.getrandbits(64)])
        if kind < 0.30:
            name, ty = r.choice(self.slices)
            element = '%s[%s]' % (name, self.index(depth - 1))
            return '(%s as %s as u64)' % (element, r.choice(SMALL + ['i64'])) if ty in SMALL and r.random() < 0.5 else as_word(element, ty)
        if kind < 0.40 and self.records:
            return as_word(*self.field(depth - 1))
        if kind < 0.45:
            return '((%s >> %d) & %d)' % (self.word(depth - 1), r.randrange(60), 2 ** r.randrange(1, 40) - 1)
        if kind < 0.48:
            return '((%s & %d) << %d)' % (self.word(depth - 1), 2 ** r.randrange(1, 40) - 1, r.randrange(30))
        if kind < 0.52:
            return '(if %s { %s } else { %s })' % (self.condition(depth - 1), self.word(depth - 1), self.word(depth - 1))
        if kind < 0.55:
            word = r.choice(self.words)
            return '(if %s { %s.wrapping_add(1) } else { %s })' % (self.condition(depth - 1), word, word)
        if kind < 0.58:
            return '(%s as u64)' % self.condition(depth - 1)
        form = r.choice(FORMS)
        return form.replace('#', str(r.randrange(64))).format(*(self.word(depth - 1) for _ in range(form.count('{}'))))

    # Below 64.
    def index(self, depth):
        r, word = self.r, '(%s as usize)' % self.word(depth)
        simple = r.choice(self.words)
        return r.choice(['%s & 63' % word, '%s %% 64' % word, '(%s & 31) + %d' % (word, r.randrange(33)), '(%s & 15) * %d + %d' % (word, r.randint(1, 4), r.randrange(4)),
                         str(r.randrange(64)), '(%s as u8 & 63) as usize' % simple, '(%s as u32 & 63) as usize' % simple, '63 - (%s & 63)' % word])

    def condition(self, depth=1):
        r, kind = self.r, self.r.random()
        ty, one, compare = r.choice(SMALL + ['i64', 'u64']), self.word(depth - 1), r.choice(COMPARISONS)
        if kind < 0.35:
            return '((%s as %s) %s (%s as %s))' % (one, ty, compare, self.word(depth - 1), ty)
        if kind < 0.55:
            high = 2 ** (int(ty[1:]) - (ty[0] == 'i')) - 1
            return '((%s as %s) %s %d)' % (one, ty, compare, r.choice([0, 1, -1 if ty[0] == 'i' else 2, 5, 100, high, r.randint(0, high)]))
        if kind < 0.70:
            return '((%s & %s) %s 0)' % (one, r.choice([str(1 << r.randrange(64)), str(r.getrandbits(8)), self.word(depth - 1)]), r.choice(['==', '!=']))
        if kind < 0.80 and depth > 0:
            return '(%s %s %s)' % (self.condition(depth - 1), r.choice(['&&', '||', '^', '&', '|']), self.condition(depth - 1))
        if kind < 0.88:
            return '((%s as i64).wrapping_%s(%s as i64) %s 0)' % (one, r.choice(['add', 'sub']), self.word(depth - 1), compare)
        if kind < 0.94:
            return '((%s as f64) %s (%s as i64 as f64))' % (one, compare, self.word(depth - 1))
        return '%s.overflowing_%s(%s).1' % (one, r.choice(['add', 'sub', 'mul']), self.word(depth - 1))

    def call(self, function):
        name, _, parameters, slices = function
        values = [self.word(1) if index is None else 'new_%d(%s)' % (index, self.word(1)) for index in parameters]
        return '%s(%s)' % (name, ', '.join(values + ['&mut make_%s()' % ty for ty in slices]))

    def block(self, count, depth):
        sizes = len(self.words), len(self.records), len(self.variables)
        for _ in range(count):
            self.statement(depth)
        del self.words[sizes[0]:], self.records[sizes[1]:], self.variables[sizes[2]:]

    def statement(self, depth):
        r, kind = self.r, self.r.random()
        put = lambda text: self.lines.append('    ' * depth + text)
        if kind < 0.16:
            name = self.name()
            put('let mut %s = %s;' % (name, self.word(3)))
            self.words.append(name)
            self.variables.append(name)
        elif kind < 0.36:
            put('%s = %s;' % (r.choice(self.variables), self.word(3)))
        elif kind < 0.56:
            name, ty = r.choice(self.slices)
            operator = r.choice('^|&') if ty not in FLOATS and r.random() < 0.3 else ''
            put('{ let v = %s; %s[%s] %s= v as %s; }' % (self.word(2), name, self.index(1), operator, ty))
        elif kind < 0.64 and self.records:
            place, ty = self.field(1)
            put('{ let v = %s; %s = v as %s; }' % (self.word(2), place, ty))
        elif kind < 0.68 and any(it[2] for it in self.records):
            name = r.choice([it[0] for it in self.records if it[2]])
            put('{ let v = %s[(%s %% 6) as usize]; %s[(%s %% 6) as usize] = v; }' % (name, self.word(1), name, self.word(1)))
        elif kind < 0.74 and self.functions:
            function, name = r.choice(self.functions), self.name('r')
            put('let mut %s = %s;' % (name, self.call(function)))
            self.records.append((name, self.structs[function[1]], False))
        elif kind < 0.78:
            put('note(%s);' % self.word(2))
        elif kind < 0.81:
            put('{ let one = Square(%s); let two = Line { from: %s, to: %s }; let it: &dyn Shape = if %s { &one } else { &two }; acc = acc.rotate_left(3) ^ it.size(%s); }'
                % (self.word(1), self.word(1), self.word(1), self.condition(), self.word(1)))
        elif kind < 0.83:
            put('acc ^= TABLE[(%s & 3) as usize](%s, %s);' % (self.word(1), self.word(1), self.word(1)))
        elif kind < 0.85:
            put('acc = acc.wrapping_add(down(%s %% 50, %s, acc));' % (self.word(1), self.word(1)))
        elif kind < 0.93 and depth < 4:
            if r.random() < 0.45:
                name = self.name('i')
                put('for %s in 0..%d_u64 {' % (name, r.randint(1, 9)))
                self.words.append(name)
                self.block(r.randint(1, 4), depth + 1)
                self.words.pop()
            else:
                put('if %s {' % self.condition(2))
                self.block(r.randint(1, 4), depth + 1)
                if r.random() < 0.5:
                    put('} else {')
                    self.block(r.randint(1, 4), depth + 1)
            put('}')
        else:
            put('acc = (acc ^ %s).wrapping_mul(0x9E3779B97F4A7C15);' % self.word(2))

    def function(self, index):
        r = self.r
        self.words, self.variables, self.slices, self.records = ['acc'], ['acc'], [], []
        parameters, listed = [], []
        for _ in range(r.choice([1, 2, 4, 6, 9, 14])):
            name = self.name()
            if r.random() < 0.3:
                own = r.randrange(len(self.structs))
                self.records.append((name, self.structs[own], False))
            else:
                own = None
                self.words.append(name)
                self.variables.append(name)
            parameters.append(own)
            listed.append('mut %s: %s' % (name, 'u64' if own is None else 'S%d' % own))
        for _ in range(r.choice([1, 1, 2, 3, 5, 9])):
            name, ty = self.name('s'), r.choice(INTEGERS + FLOATS)
            self.slices.append((name, ty))
            listed.append('%s: &mut %s' % (name, r.choice(['[%s]', '[%s; 64]']) % ty))
        result = r.randrange(len(self.structs))
        self.lines += ['#[inline(never)]', 'fn f%d(%s) -> S%d {' % (index, ', '.join(listed), result), '    let mut acc = 5u64;']
        if r.random() < 0.6:
            name, own = self.name('a'), r.randrange(len(self.structs))
            self.lines += ['    let mut %s = [new_%d(1); 6];' % (name, own), '    for i in 0..6 { %s[i] = new_%d(i as u64 * 77 + acc); }' % (name, own)]
            if r.random() < 0.5:
                self.lines.append('    hide(&mut %s);' % name)
            self.records.append((name, self.structs[own], True))
        # What it declares is used up to its end.
        for _ in range(r.choice([5, 12, 25, 45])):
            self.statement(1)
        self.lines += ['    for i in 0..64 { acc = (acc.rotate_left(5) ^ %s).wrapping_mul(0x9E3779B97F4A7C15); }' % as_word(name + '[i]', ty) for name, ty in self.slices]
        self.lines += ['    note(acc%s);' % ''.join(' ^ %s.rotate_left(%d)' % (word, i % 64) for i, word in enumerate(self.words[1:])), '    new_%d(acc)' % result, '}', '']
        self.functions.append(('f%d' % index, result, parameters, [ty for _, ty in self.slices]))

    def text(self):
        for _ in range(self.r.choice([2, 4])):
            self.struct()
        for index in range(6):
            self.function(index)
        self.lines.append('fn main() -> u8 {')
        self.words, self.slices, self.records = ['black_box(%s_u64)' % it for it in ('3', '0', '0xFFFF_FFFF_FFFF_FF80', '0x8000_0000_7FFF_8001')], [('black_box([7u8; 64])', 'u8')], []
        for function in self.functions:
            for _ in range(4):
                self.lines.append('    { let it = %s; println!("%s {:x} {:x}", sum_%d(&it), take()); }' % (self.call(function), function[0], function[1]))
        return START + ''.join(MAKE.format(t=ty) for ty in INTEGERS + FLOATS) + '\n'.join(self.lines + ['    0', '}', ''])

def program(seed):
    return Program(seed).text()
