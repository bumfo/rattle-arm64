#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# large.py [--level baseline|dev|o3] [CASE ..]: programs whose code, frames, statics or imports are so large that a short form of an A64
# instruction doesn't reach, and one with many threads. Each program prints what it computed, and this script
# computes the same. Run it on a Mac with the GNU tools first on PATH. ../build-program.sh builds the programs, by default
# at the baseline, with the compiler RATTLE and the library's files in LIBRARY. At dev and O3 each line has the numbers of functions
# that the generator compiled and declined, and it names the program's own that it declined.

import collections, os, random, re, subprocess, sys, tempfile, time

sys.dont_write_bytecode = True
import counts

here = os.path.dirname(os.path.realpath(__file__))
rng = random.Random(7)
MASK = (1 << 64) - 1
level, words = 'baseline', sys.argv[1:]
if words[:1] == ['--level']:
    level, words = words[1], words[2:]

# COUNT statements that change `x`, and the function that does the same to a number.
def steps(count):
    each = [(rng.getrandbits(63) | 1, rng.getrandbits(64)) for _ in range(count)]
    def run(x):
        for times, other in each:
            x = (x * times & MASK) ^ other
        return x
    return ''.join('        x = x.wrapping_mul(%d) ^ %d;\n' % it for it in each), run

# Conditional branches and a loop's branch over 2 MiB of code and more.
def branches():
    text, run = steps(40000)
    other, run_other = steps(300)
    x, lines = 1, []
    for i in range(4):
        x = run(x) if x % 3 != i % 3 else run_other(x)
        lines.append('%d %d' % (i, x))
    return '''fn main() {
    let mut x = 1u64;
    let mut i = 0u64;
    while i < 4 {
        if x %% 3 != i %% 3 {
%s        } else {
%s        }
        println!("{i} {x}");
        i += 1;
    }
}
''' % (text, other), lines, ''

# Whether a loop that does this while the bit of 8 is set ends from here. The lowest four bits don't depend on the others.
def ends(run, x):
    for _ in range(16):
        if not x & 8: return True
        x = run(x) & 15
    return False

# Tests of one bit over code of about 20 KiB to 1 MiB and more, forward and back: the jump of such a test reaches 32 KiB only.
def bits():
    code, lines, calls = '', [], ''
    for i, count in enumerate([600, 1500, 3500, 40000]):
        text, run = steps(count)
        while not all(ends(run, x) for x in range(16)): text, run = steps(count)
        code += '''#[inline(never)]
fn over%d(mut x: u64) -> u64 {
    if x & 16 != 0 {
%s    }
    x ^ 1
}
#[inline(never)]
fn sign%d(mut x: u64) -> u64 {
    if (x as i64) < 0 {
%s    }
    x ^ 2
}
#[inline(never)]
fn back%d(mut x: u64, most: u64) -> u64 {
    let mut n = 0;
    while n < most {
        n += 1;
        loop {
%s            if x & 8 == 0 { break; }
        }
    }
    x ^ n
}
''' % (i, text, i, text, i, text)
        for x in [rng.getrandbits(64) for _ in range(8)]:
            over = (run(x) if x & 16 else x) ^ 1
            sign = (run(x) if x >> 63 else x) ^ 2
            back = x
            for _ in range(3):
                back = run(back)
                while back & 8:
                    back = run(back)
            lines.append('%d %d %d' % (over, sign, back ^ 3))
            calls += '    println!("{} {} {}", over%d(%d), sign%d(%d), back%d(%d, 3));\n' % (i, x, i, x, i, x)
    return code + 'fn main() {\n%s}\n' % calls, lines, ''

# A match with many arms, far from each other.
def arms():
    numbers = [rng.getrandbits(64) for _ in range(6000)]
    asked = [0, 1, 2999, 5998, 5999, 6000, 70000]
    code = ''.join('        %d => x.wrapping_mul(%d) ^ (x >> %d),\n' % (i, n, i % 63 + 1) for i, n in enumerate(numbers))
    lines = [str((i * numbers[i] & MASK) ^ (i >> i % 63 + 1)) if i < 6000 else '7' for i in asked]
    return '''fn pick(x: u64) -> u64 {
    match x {
%s        _ => 7,
    }
}
fn main() {
    for x in [%s] {
        println!("{}", pick(x));
    }
}
''' % (code, ', '.join('%du64' % i for i in asked)), lines, ''

# Locals more than 4 KiB, 32 KiB, 16 MiB and 32 MiB from the frame's end, of each width.
def frames():
    code, lines = '', []
    for i, size in enumerate([500, 5000, 40000, 70000, 5000000, 20000000, 40000000]):
        a, b = rng.getrandbits(32), rng.getrandbits(8)
        code += '''#[inline(never)]
fn frame%d(n: usize, a: u32, b: u8) -> u64 {
    let first = a.wrapping_mul(3);
    let mut bytes = [b; %d];
    let last = (a as u16, b as i8, a as f64);
    bytes[n] = bytes[n].wrapping_add(1);
    bytes[%d] = 9;
    first as u64 + bytes[0] as u64 + bytes[n] as u64 + bytes[%d] as u64 + last.0 as u64 + last.2 as u64 + (last.1 as i64 as u64 & 0xFF)
}
''' % (i, size, size - 1, size - 1)
        n = size // 2
        lines.append(str((a * 3 & 0xFFFFFFFF) + b + (b + 1 & 0xFF) + 9 + (a & 0xFFFF) + a + b))
        code += 'fn run%d() { println!("{}", frame%d(%d, %d, %d)); }\n' % (i, i, n, a, b)
    calls = ''.join('        run%d();\n' % i for i in range(7))
    return code + '''fn main() {
    let thread = std::thread::Builder::new().stack_size(256 << 20).spawn(|| {
%s    });
    thread.unwrap().join().unwrap();
}
''' % calls, lines, ''

# Many arguments, some of them structs on the stack, and a call that is deep in a frame.
def arguments():
    names = ['a%d' % i for i in range(300)]
    kinds = [rng.choice(['u8', 'i16', 'u32', 'u64', 'f64', 'Three', 'u128']) for _ in names]
    values = [rng.getrandbits(7) for _ in names]
    def given(kind, v):
        return 'Three { a: %d, b: %d, c: %d }' % (v, v + 1, v + 2) if kind == 'Three' else '%d%s' % (v, '.0' if kind == 'f64' else kind)
    total, terms = 0, []
    for i, (name, kind, v) in enumerate(zip(names, kinds, values)):
        if kind == 'Three':
            terms.append('(%s.a as u64 + %s.b as u64 * 2 + %s.c * 3)' % (name, name, name))
            v = v + (v + 1) * 2 + (v + 2) * 3
        else:
            terms.append('%s as u64' % name)
        total = (total * 31 + v) & MASK
    body = ''.join('    t = t.wrapping_mul(31).wrapping_add(%s);\n' % it for it in terms)
    return '''#[derive(Clone, Copy)]
struct Three { a: u8, b: u16, c: u64 }
#[inline(never)]
fn many(depth: u32, %s) -> u64 {
    if depth > 0 {
        return many(depth - 1, %s);
    }
    let mut t = 0u64;
%s    t
}
fn main() {
    println!("{}", many(3, %s));
}
''' % (', '.join('%s: %s' % it for it in zip(names, kinds)), ', '.join(names), body,
       ', '.join(given(*it) for it in zip(kinds, values))), [str(total)], ''

# Statics of many bytes: zeros, constants, and a thread's own.
def statics():
    return '''use std::cell::Cell;
use std::sync::atomic::{AtomicU64, Ordering};
static ZEROS: [AtomicU64; 90_000_000] = [const { AtomicU64::new(0) }; 90_000_000];
static AFTER: AtomicU64 = AtomicU64::new(5);
static NUMBERS: [u32; 3_000_000] = [77; 3_000_000];
static LAST: u32 = 12;
thread_local! {
    static OWN: Cell<[u64; 20_000]> = const { Cell::new([3; 20_000]) };
    static SMALL: Cell<u32> = const { Cell::new(8) };
}
fn main() {
    ZEROS[89_999_999].store(4, Ordering::Relaxed);
    ZEROS[1].fetch_add(6, Ordering::Relaxed);
    AFTER.fetch_add(1, Ordering::Relaxed);
    let sum: u64 = [0, 1, 2, 45_000_000, 89_999_999].iter().map(|&i: &usize| ZEROS[i].load(Ordering::Relaxed)).sum();
    println!("{sum} {} {} {LAST}", AFTER.load(Ordering::Relaxed), NUMBERS[2_999_999] + NUMBERS[0]);
    let other = std::thread::spawn(|| {
        SMALL.with(|it| it.set(it.get() + 1));
        OWN.with(|it| { let mut all = it.get(); all[19_999] += 1; it.set(all); });
        OWN.with(|it| it.get()[19_999]) + SMALL.with(|it| it.get()) as u64
    });
    println!("{} {} {}", other.join().unwrap(), OWN.with(|it| it.get()[19_999]), SMALL.with(|it| it.get()));
}
''', ['10 6 154 12', '13 3 8'], ''

# Zeros of 3 GiB, which an `adrp` reaches, with a static on either side.
def zeros(count=3 << 27):
    return '''use std::sync::atomic::{AtomicU64, Ordering};
static BEFORE: AtomicU64 = AtomicU64::new(0);
static ZEROS: [AtomicU64; %d] = [const { AtomicU64::new(0) }; %d];
static AFTER: AtomicU64 = AtomicU64::new(0);
fn main() {
    BEFORE.store(3, Ordering::Relaxed);
    AFTER.store(5, Ordering::Relaxed);
    ZEROS[%d].store(7, Ordering::Relaxed);
    println!("{} {} {}", ZEROS[0].load(Ordering::Relaxed), ZEROS[%d].load(Ordering::Relaxed), BEFORE.load(Ordering::Relaxed) + AFTER.load(Ordering::Relaxed));
}
''' % (count, count, count - 1, count - 1), ['0 7 8'], ''

# Of 5 GiB, which it doesn't.
def more_zeros():
    return zeros(5 << 27)[0], None, ''

# So many imported C functions that their slots need more than an instruction's 12-bit distance.
def imports():
    count = 9000
    c = '#include <stdint.h>\n' + ''.join('uint64_t import%d(uint64_t x) { return x * %d + %d; }\n' % (i, i + 3, i) for i in range(count))
    asked = [0, 1, 4095, 4096, 4097, 5000, 8191, 8192, count - 1]
    code = 'unsafe extern "C" {\n' + ''.join('    fn import%d(x: u64) -> u64;\n' % i for i in range(count)) + '}\n'
    # All of them are used, so all are imported.
    code += 'fn all() -> u64 {\n    let mut t = 0u64;\n' + ''.join('    t = t.wrapping_add(unsafe { import%d(%d) });\n' % (i, i % 9) for i in range(count)) + '    t\n}\n'
    code += 'fn main() {\n    println!("{}", all());\n' + ''.join('    println!("{}", unsafe { import%d(5) });\n' % i for i in asked) + '}\n'
    return code, [str(sum(i % 9 * (i + 3) + i for i in range(count)))] + [str(5 * (i + 3) + i) for i in asked], c

# Values and statics with each alignment up to the largest, 4 KiB.
def alignments():
    code, lines = '', []
    for align in (32, 1024, 4096):
        code += '''#[repr(align(%d))]
struct Aligned%d { x: u64 }
static CONSTANT%d: Aligned%d = Aligned%d { x: %d };
thread_local! { static OWN%d: Aligned%d = const { Aligned%d { x: 1 } }; }
#[inline(never)]
fn show%d() {
    let local = Aligned%d { x: 2 };
    let boxed = Box::new(Aligned%d { x: 3 });
    let places = [&CONSTANT%d as *const Aligned%d as usize, &local as *const Aligned%d as usize,
                  &*boxed as *const Aligned%d as usize, OWN%d.with(|it| it as *const Aligned%d as usize)];
    println!("%d: {:?}", places.map(|it| it %% %d));
}
''' % ((align,) * 5 + (align // 7,) + (align,) * 14)
        lines.append('%d: [0, 0, 0, 0]' % align)
    return code + 'fn main() {\n    show32();\n    show1024();\n    show4096();\n}\n', lines, ''

# Many threads, one after another. Each has to give its stack and its thread locals back when it ends.
def threads():
    c = '''#include <stdint.h>
#include <sys/resource.h>
uint64_t peak(void) { struct rusage it; getrusage(RUSAGE_SELF, &it); return it.ru_maxrss; }
'''
    return '''use std::cell::Cell;
unsafe extern "C" { fn peak() -> u64; }
thread_local! { static OWN: Cell<[u64; 5000]> = const { Cell::new([1; 5000]) }; }
fn main() {
    let mut sum = 0;
    for i in 0..5000u64 {
        sum += std::thread::spawn(move || OWN.with(|it| it.get()[i as usize]) + i).join().unwrap();
    }
    let bytes = unsafe { peak() };
    println!("{sum} {}", if bytes < 100 << 20 { 0 } else { bytes });
}
''', ['%d 0' % (5000 + 5000 * 4999 // 2)], c

# More than 128 MiB of code, which is as far as a branch reaches, so some calls go through a register.
# The better a level's code is, the more functions that takes.
def calls():
    count, each = {'baseline': 330, 'dev': 1500, 'o3': 4500}[level], 4096
    def run(i, x):
        for _ in range(each):
            x = (x * 0x9E3779B97F4A7C15 & MASK) ^ x >> 7
        return (x + i) & MASK
    code = 'macro_rules! s1 { ($x:ident) => { $x = $x.wrapping_mul(0x9E3779B97F4A7C15) ^ ($x >> 7); }; }\n'
    size = 1
    while size < each:
        code += 'macro_rules! s%d { ($x:ident) => { %s }; }\n' % (size * 8, 's%d!($x); ' % size * 8)
        size *= 8
    code += ''.join('#[inline(never)]\nfn far%d(mut x: u64) -> u64 {\n    s%d!(x);\n    x.wrapping_add(%d)\n}\n' % (i, each, i) for i in range(count))
    x = 3
    for i in range(count): x = run(i, x)
    return code + 'fn main() {\n    let mut x = 3u64;\n%s    println!("{x}");\n}\n' % ''.join('    x = far%d(x);\n' % i for i in range(count)), [str(x)], ''

cases = {it.__name__: it for it in [branches, bits, arms, frames, arguments, statics, zeros, more_zeros, imports, alignments, threads, calls]}

functions, declined = collections.Counter(), {}

def build_and_run(name, folder):
    code, wanted, c = cases[name]()
    with open(folder + '/main.rt', 'w') as f: f.write('#![dialect(Rust)]\n#![allow(warnings)]\n' + code)
    objects = []
    if c:
        with open(folder + '/part.c', 'w') as f: f.write(c)
        subprocess.run(['clang', '-w', '-mmacosx-version-min=14.4', '-c', folder + '/part.c', '-o', folder + '/part.o'], check=True)
        objects = [folder + '/part.o']
    ran = subprocess.run([os.path.join(here, '..', 'build-program.sh'), '--level', level, '--notes', folder + '/main.rt', folder + '/program', *objects],
                         capture_output=True, text=True, env=counts.environment())
    said = ran.stdout + ran.stderr
    if level != 'baseline':
        own = counts.of(said)
        functions.update(own)
        names = re.findall(r'`main::(\S*)` is left to the baseline generator', said)
        declined[name] = ', %d functions compiled and %d declined%s' % (own['compiled'], own['declined'], ': ' * bool(names) + ' '.join(names))
    said = counts.without(said)[-600:]
    if wanted is None:
        return None if ran.returncode and "don't fit in" in said else 'status %d, not a refusal: %s' % (ran.returncode, said)
    if ran.returncode != 0:
        return 'not built, status %d: %s' % (ran.returncode, said)
    ran = subprocess.run([folder + '/program'], capture_output=True, text=True)
    if ran.returncode != 0: return 'status %d: %s' % (ran.returncode, (ran.stdout + ran.stderr)[-600:])
    if ran.stdout.split('\n')[:-1] != wanted: return 'printed\n%s\nnot\n%s' % (ran.stdout, '\n'.join(wanted))

failed = 0
for name in words or cases:
    start, folder = time.time(), tempfile.mkdtemp()
    problem = build_and_run(name, folder)
    size = os.path.getsize(folder + '/program') if os.path.exists(folder + '/program') else 0
    print('%-10s %s (%d bytes, %.0f s, in %s%s)' % (name, 'ok' if not problem else 'FAILED: ' + problem, size, time.time() - start, folder, declined.get(name, '')), flush=True)
    failed += bool(problem)
compiles = level == 'baseline' or counts.tell(level, functions)
print('%d of %d cases fail' % (failed, len(words or cases)))
sys.exit(1 if failed or not compiles else 0)
