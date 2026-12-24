#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# foreign-calls.py [SEED [COUNT]]: checks that Rattle calls C functions as Apple's clang expects. It writes
# COUNT random signatures, of numbers, floats, enums and structs, as C functions and as Rattle imports. Each side
# checks every value that the other passes. Run it on a Mac with the GNU tools first on PATH, RATTLE set to
# the compiler, and LIBRARY to a folder with the library's files, as programs.py leaves in SCRATCH/rattle.

import os, random, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
count = int(sys.argv[2]) if len(sys.argv) > 2 else 400
rng = random.Random(seed)

C = {'i8': 'int8_t', 'u8': 'uint8_t', 'i16': 'int16_t', 'u16': 'uint16_t', 'i32': 'int32_t', 'u32': 'uint32_t',
     'i64': 'int64_t', 'u64': 'uint64_t', 'i128': '__int128', 'u128': 'unsigned __int128', 'f32': 'float',
     'f64': 'double', 'bool': 'bool', 'usize': 'size_t', '*const u8': 'const uint8_t *', 'char': 'uint32_t',
     'Signed': 'int8_t', 'Unsigned': 'uint16_t'}
# Enums with an integer `repr`, which C passes as that integer.
enums = {'Signed': ('i8', {'A': -128, 'B': -3, 'C': 100}), 'Unsigned': ('u16', {'A': 0, 'B': 40000, 'C': 65535})}
scalars = list(C)
common = ['i32', 'u64', 'f32', 'f64', 'i8', 'u16', 'bool']

# A type is a scalar's name, ('array', type, length) or ('struct', name, [types]).
structs = []

def make_struct():
    style = rng.random()
    if style < 0.35:
        fields = [rng.choice(['f32', 'f64'])] * rng.randint(1, 5)
    elif style < 0.45:
        fields = [('array', rng.choice(['f32', 'f64', 'u8', 'i16']), rng.randint(1, 5))]
    elif style < 0.55 and structs:
        fields = [rng.choice(structs), rng.choice(scalars)][:rng.randint(1, 2)]
    else:
        fields = [rng.choice(scalars) for _ in range(rng.choice([1, 1, 2, 2, 3, 4, 6, 9]))]
    it = ('struct', 'S%d' % len(structs), fields)
    structs.append(it)
    return it

# One that makes frames larger than an instruction's 12-bit distance.
structs.append(('struct', 'S0', [('array', 'u64', 600)]))
for _ in range(60):
    make_struct()

def rattle(ty):
    if isinstance(ty, str): return ty
    return ty[1] if ty[0] == 'struct' else '[%s; %d]' % (rattle(ty[1]), ty[2])

def declare(ty, name):
    if isinstance(ty, str): return '%s %s' % (C[ty], name)
    return '%s %s' % (ty[1], name) if ty[0] == 'struct' else '%s[%d]' % (declare(ty[1], name), ty[2])

def value(ty):
    if isinstance(ty, str):
        if ty[0] == 'f': return rng.randint(-4000, 4000) / 8
        if ty == 'bool': return rng.random() < 0.5
        if ty == 'char': return rng.choice([0x41, 0xE9, 0x4E2D, 0x10FFFF])
        if ty in enums: return rng.choice(list(enums[ty][1].values()))
        if ty in ('usize', '*const u8'): return rng.getrandbits(48)
        bits = int(ty[1:])
        return rng.getrandbits(bits) - (1 << bits - 1 if ty[0] == 'i' else 0)
    if ty[0] == 'array': return [value(ty[1]) for _ in range(ty[2])]
    return [value(field) for field in ty[2]]

def in_rattle(ty, it):
    if isinstance(ty, str):
        if ty[0] == 'f': return '%r%s' % (float(it), ty) if it >= 0 else '(%r%s)' % (float(it), ty)
        if ty == 'bool': return str(it).lower()
        if ty == '*const u8': return '%d as *const u8' % it
        if ty == 'char': return "'\\u{%x}'" % it
        if ty in enums: return '%s::%s' % (ty, next(name for name, n in enums[ty][1].items() if n == it))
        if it == -(1 << int(ty[1:]) - 1 if ty[1:].isdigit() else 0) and it < 0: return '%s::MIN' % ty
        return '%d%s' % (it, ty)
    if ty[0] == 'array': return '[%s]' % ', '.join(in_rattle(ty[1], each) for each in it)
    return '%s { %s }' % (ty[1], ', '.join('f%d: %s' % (i, in_rattle(*pair)) for i, pair in enumerate(zip(ty[2], it))))

def in_c(ty, it):
    if isinstance(ty, str):
        if ty[0] == 'f': return '%r%s' % (float(it), 'f' if ty == 'f32' else '')
        if ty == 'bool': return str(it).lower()
        bits = it % (1 << 128)
        wide = '((unsigned __int128)%dULL << 64 | %dULL)' % (bits >> 64, bits % (1 << 64))
        return '(%s)%s' % (C[ty], wide)
    fields = zip([ty[1]] * ty[2] if ty[0] == 'array' else ty[2], it)
    return '{ %s }' % ', '.join(in_c(*pair) for pair in fields)

# The leaves of a value: a path and its scalar.
def leaves(ty, it, path):
    if isinstance(ty, str): return [(path, ty, it)]
    if ty[0] == 'array': return [leaf for i, each in enumerate(it) for leaf in leaves(ty[1], each, '%s[%d]' % (path, i))]
    return [leaf for i, pair in enumerate(zip(ty[2], it)) for leaf in leaves(*pair, '%s.f%d' % (path, i))]

c = ['#include <stdbool.h>', '#include <stddef.h>', '#include <stdint.h>', '#include <stdio.h>', 'static int wrong;',
     'int wrong_arguments(void) { return wrong; }',
     'static void is_wrong(int function, const char *what) { wrong++; printf("function %d gets another %s\\n", function, what); fflush(stdout); }']
r = ['#![dialect(Rust)]', '#![allow(warnings)]']
for name, (number, variants) in enums.items():
    r.append('#[repr(%s)]\n#[derive(Clone, Copy, PartialEq)]\nenum %s { %s }' % (number, name, ', '.join('%s = %d' % it for it in variants.items())))
for _, name, fields in structs:
    c.append('typedef struct { %s } %s;' % (' '.join(declare(ty, 'f%d' % i) + ';' for i, ty in enumerate(fields)), name))
    r.append('#[repr(C)]\n#[derive(Clone, Copy)]\nstruct %s { %s }' % (name, ', '.join('f%d: %s' % (i, rattle(ty)) for i, ty in enumerate(fields))))

def any_type():
    x = rng.random()
    return rng.choice(common) if x < 0.4 else rng.choice(scalars) if x < 0.55 else rng.choice(structs)

imports, calls = [], []
for n in range(count):
    parameters = [any_type() for _ in range(rng.choice([0, 1, 2, 3, 4, 6, 8, 10, 13]))]
    values = [value(ty) for ty in parameters]
    result = any_type()
    given = value(result)
    c.append('%s(%s) {' % (declare(result, 'function%d' % n), ', '.join(declare(ty, 'a%d' % i) for i, ty in enumerate(parameters)) or 'void'))
    for i, (ty, it) in enumerate(zip(parameters, values)):
        for path, scalar, leaf in leaves(ty, it, 'a%d' % i):
            c.append('    if (%s != %s) is_wrong(%d, "%s");' % (path, in_c(scalar, leaf), n, path))
    c.append('    %s = %s;\n    return result;\n}' % (declare(result, 'result'), in_c(result, given)))
    imports.append('    fn function%d(%s) -> %s;' % (n, ', '.join('a%d: %s' % (i, rattle(ty)) for i, ty in enumerate(parameters)), rattle(result)))
    # Every third call goes through a pointer.
    callee = 'pointer' if n % 3 == 0 else 'function%d' % n
    pointer = '    let pointer: unsafe extern "C" fn(%s) -> %s = function%d;\n' % (', '.join(rattle(ty) for ty in parameters), rattle(result), n) if n % 3 == 0 else ''
    checks = ' && '.join('%s == %s' % (path, in_rattle(scalar, leaf)) for path, scalar, leaf in leaves(result, given, 'result'))
    calls.append('fn call%d() -> bool {\n%s    let result = unsafe { %s(%s) };\n    %s\n}' % (
        n, pointer, callee, ', '.join(in_rattle(*pair) for pair in zip(parameters, values)), checks))

r += ['unsafe extern "C" {', '    fn wrong_arguments() -> i32;', *imports, '}', *calls, 'fn main() {', '    let mut wrong = 0;']
r += ['    if !call%d() { wrong += 1; println!("function %d gives another result"); }' % (n, n) for n in range(count)]
r += ['    println!("%d functions: {} arguments and {wrong} results are wrong", unsafe { wrong_arguments() });' % count, '}']

work = tempfile.mkdtemp()
with open(work + '/calls.c', 'w') as f: f.write('\n'.join(c) + '\n')
with open(work + '/main.rt', 'w') as f: f.write('\n'.join(r) + '\n')

library = ['core', 'os', 'access', 'heap', 'global', 'alloc', 'std']
options = ['--target', 'aarch64-darwin', '--library-crates', ','.join(library), '--crate-name', 'calls']
uses = [word for crate in library for step in ['interface', 'codegen-interface']
        for word in ['--' + step, '%s/%s.%s' % (os.environ['LIBRARY'], crate, step)]]
compiler = os.environ['RATTLE']
subprocess.run(['clang', '-O2', '-w', '-mmacosx-version-min=14.4', '-c', work + '/calls.c', '-o', work + '/calls.o'], check=True)
subprocess.run([compiler, 'object', '--baseline', *options, '--output', work + '/calls.object', *uses, work + '/main.rt'], check=True)
subprocess.run([compiler, 'link', '--unproved', *options, '--output', work + '/image',
                *['%s/%s.object' % (os.environ['LIBRARY'], crate) for crate in library], work + '/calls.object'], check=True)
subprocess.run([os.path.join(here, '..', 'link-image.sh'), work + '/image', work + '/calls', work + '/calls.o'], check=True)
ran = subprocess.run([work + '/calls'], capture_output=True, text=True)
print(ran.stdout + ran.stderr, end='')
fine = ran.returncode == 0 and '%d functions: 0 arguments and 0 results are wrong' % count in ran.stdout
print('seed %d: %s, in %s' % (seed, 'ok' if fine else 'FAILED (status %d)' % ran.returncode, work))
sys.exit(0 if fine else 1)
