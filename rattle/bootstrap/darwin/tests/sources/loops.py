# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Loops with more floats and words than registers, which are read again soon after they change, in frames of all sizes.

import random

START = '''#![dialect(Rust)]
use std::hint::black_box;

#[inline(never)]
fn hide<T>(it: &mut T) {
    black_box(it);
}

#[inline(never)]
fn note(x: u64) {
    println!("note {:x}", x);
}
'''

STEPS = ['{a} * 0.75 + {b}', '{a} * 0.5 - {b} * 0.5', '{a} * {b} * 0.001 + 1.0', '({a} + {b}) * 0.25', '{a} * 0.5 + {b} * 0.25 - {c} * 0.125']

def function(r, index):
    float_count, word_count = r.randint(18, 44), r.randint(0, 22)
    room = r.choice([0, 1, 30, 33, 500, 515, 1023, 4090, 4097, 8185, 8191, 9001, 20001, 33001])
    order = list(range(float_count))
    r.shuffle(order)
    # This one ends the loop.
    last, rest = order[0], order[1:]
    lines = ['#[inline(never)]', 'fn f%d(from: &[f64; 48], words: &[u64; 24], limit: f64) -> (f64, u64) {' % index, '    let mut count = 0u64;']
    big = ['    let mut big = [%d_u64; %d];' % (index, room), '    hide(&mut big);'] if room else []
    is_first = r.random() < 0.5
    if is_first:
        lines += big
    lines += ['    let mut v%d = from[%d];' % (i, i) for i in range(float_count)]
    lines += ['    let mut w%d = words[%d];' % (i, i) for i in range(word_count)]
    if not is_first:
        lines += big
    lines += ['    v%d = 0.0;' % last, '    while v%d < limit {' % last]
    step = ['        v%d = v%d + 1.0;' % (last, last)]
    is_early = r.random() < 0.5
    if is_early:
        lines += step
    for i in rest:
        lines.append('        v%d = %s;' % (i, r.choice(STEPS).format(a='v%d' % i, b='v%d' % r.choice(rest), c='v%d' % r.choice(rest))))
    for i in range(word_count):
        if r.random() < 0.7:
            lines.append('        w%d = w%d.wrapping_mul(31).wrapping_add(w%d);' % (i, i, r.randrange(word_count)))
    if not is_early:
        lines += step
    if room and r.random() < 0.6:
        lines += ['        big[(count as usize) %% %d] ^= v%d.to_bits();' % (room, r.choice(order)), '        count += 1;']
    lines.append('    }')
    if room:
        lines += ['    let mut all = 0u64;', '    for x in big { all = all.rotate_left(1) ^ x; }', '    note(all);']
    lines.append('    let mut sum = 0.0;')
    lines += ['    sum = sum * 0.99 + v%d;' % i for i in order]
    lines += ['    (sum, count%s)' % ''.join(' ^ w%d.rotate_left(%d)' % (i, i) for i in range(word_count)), '}', '']
    return lines

def program(seed):
    r = random.Random(seed)
    lines, count = [START], 16
    for index in range(count):
        lines += function(r, index)
    lines += ['fn main() -> u8 {', '    let mut from = [0.0f64; 48];', '    let mut words = [0u64; 24];',
              '    for i in 0..48 { from[i] = i as f64 * 1.25 - 7.5; }', '    for i in 0..24 { words[i] = (i as u64 + 3).wrapping_mul(0x9E3779B97F4A7C15); }']
    for index in range(count):
        lines.append('    println!("f%d {:x?}", (|it: (f64, u64)| (it.0.to_bits(), it.1))(f%d(black_box(&from), black_box(&words), black_box(%d.0))));' % (index, index, r.randint(1, 9)))
    return '\n'.join(lines + ['    0', '}', ''])
