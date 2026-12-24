#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# files.py [CASE ..]: checks the executables that the linker writes for macOS (compiler/backend/link/macho) and their
# runtime (compiler/backend/runtime/src/macos.rt): the form of a file and its signature, that the same program gives the
# same file, that macOS refuses a changed one, and what a program does when a function of libSystem fails. For the last,
# the test puts a library of its own between the program and libSystem, which makes chosen calls fail, so it uses up
# nothing of the system. Run it on a Mac with the GNU tools first on PATH. RATTLE is the compiler, and LIBRARY the folder
# with the library's files, as for ../build-program.sh. It needs clang and codesign, and the programs don't.

import collections, hashlib, os, re, signal, struct, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
PAGE = 16384
folder = tempfile.mkdtemp()
wrong = []

def check(is_right, what):
    if not is_right:
        wrong.append(what)
        print('WRONG: ' + what)

# A folder without clang, ld and codesign, so that a build that calls one fails.
def bare_path():
    path = os.path.join(folder, 'bin')
    if not os.path.exists(path):
        os.makedirs(path)
        for name in ('clang', 'cc', 'ld', 'codesign', 'as', 'xcrun'):
            with open(os.path.join(path, name), 'w') as f:
                f.write('#!/bin/sh\necho "a build called %s" >&2\nexit 1\n' % name)
            os.chmod(os.path.join(path, name), 0o755)
    return path + ':' + os.environ['PATH']

def build(name, code, level='baseline'):
    source, program = os.path.join(folder, name + '.rt'), os.path.join(folder, '%s-%s' % (name, level))
    with open(source, 'w') as f:
        f.write('#![dialect(Rust)]\n#![allow(warnings)]\n' + code)
    ran = subprocess.run([here + '/../build-program.sh', '--level', level, source, program], capture_output=True, text=True,
                         env=dict(os.environ, PATH=bare_path()))
    if ran.returncode:
        sys.exit('%s is not built: %s' % (name, ran.stderr))
    return program

def run(program, *arguments, **settings):
    ran = subprocess.run([program, *arguments], capture_output=True, text=True, timeout=120, env=dict(os.environ, **settings))
    return (ran.returncode, ran.stdout, ran.stderr)

HELLO = '''use std::sync::{Arc, Condvar, Mutex, atomic::{AtomicU64, Ordering}};
use std::time::Duration;
static TABLE: [u32; 5000] = [7; 5000];
static NAMES: [&str; 3] = ["one", "two", "three"];
static COUNT: AtomicU64 = AtomicU64::new(3);
thread_local! { static OWN: std::cell::Cell<u64> = const { std::cell::Cell::new(4) }; }
fn main() {
    let all: Vec<_> = (0..6u64).map(|i| std::thread::spawn(move || {
        OWN.with(|it| it.set(it.get() + i));
        COUNT.fetch_add(OWN.with(|it| it.get()), Ordering::SeqCst)
    })).collect();
    for it in all { it.join().unwrap(); }
    println!("{} {} {}", COUNT.load(Ordering::SeqCst), TABLE[4999], NAMES[2]);
}
'''
HELLO_SAYS = (0, '42 7 three\n', '')
EMPTY = 'fn main() {}\n'

# ---- The form of a file

# `File.Plain` of the model of macOS (a64-model/macos) says which files are plain. `encode` here gives the same bytes for
# the same fields, but SHA-256 is Python's.
Plain = collections.namedtuple('Plain', 'head segments zero_pages imports slots_in entry stack uuid identifier hash_bits')
Segment = collections.namedtuple('Segment', 'name rights content')

BASE = 1 << 32
# Read, write and execute.
R, W, X = 1, 2, 4

def filled(data, unit):
    return data + bytes(-len(data) % unit)

def encode(it):
    head_size = len(it.head.content)
    places, at = [], head_size
    for segment in it.segments:
        places.append(at)
        at += len(segment.content)
    link = at

    count = 3 + len(it.segments)
    info = -(-(4 + 4 * count) // 8) * 8
    starts = filled(struct.pack('<I', count) + bytes(4 * (2 + it.slots_in)) + struct.pack('<I', info), info)
    starts += struct.pack('<IHHQIHH', 24, PAGE, 6, places[it.slots_in], 0, 1, 0)
    names, entries = b'\0', b''
    for name in it.imports:
        entries += struct.pack('<I', 1 + (len(names) << 9))
        names += name + b'\0'
    at = 32 + len(starts)
    fixups = filled(struct.pack('<8I', 0, 32, at, at + len(entries), len(it.imports), 1, 0, 0) + starts + entries + names, 16)

    signed = link + len(fixups)
    hashes = -(-signed >> it.hash_bits)
    directory = 88 + len(it.identifier) + 1 + 32 * hashes
    signature = -(-(20 + directory) // 16) * 16

    def command(number, body):
        body = filled(body, 8)
        return struct.pack('<II', number, 8 + len(body)) + body
    def segment(name, address, size, at, stored, rights):
        return command(0x19, struct.pack('<16sQQQQIIII', name, address, size, at, stored, rights, rights, 0, 0))
    linked = len(fixups) + signature
    commands = [segment(b'__PAGEZERO', 0, BASE, 0, 0, 0), segment(it.head.name, BASE, head_size, 0, head_size, it.head.rights)]
    for i, own in enumerate(it.segments):
        zeros = it.zero_pages * PAGE if i + 1 == len(it.segments) else 0
        commands.append(segment(own.name, BASE + places[i], len(own.content) + zeros, places[i], len(own.content), own.rights))
    commands += [
        segment(b'__LINKEDIT', BASE + link + it.zero_pages * PAGE, -(-linked // PAGE) * PAGE, link, linked, R),
        command(0x80000034, struct.pack('<II', link, len(fixups))),
        command(0x2, bytes(16)),
        command(0xb, bytes(72)),
        command(0xe, struct.pack('<I', 12) + b'/usr/lib/dyld\0'),
        command(0x1b, it.uuid),
        command(0x32, struct.pack('<IIII', 1, 0x0e0400, 0x0e0400, 0)),
        command(0x80000028, struct.pack('<QQ', it.entry, it.stack)),
        command(0xc, struct.pack('<IIII', 24, 2, 0x05000000, 0x00010000) + b'/usr/lib/libSystem.B.dylib\0'),
        command(0x1d, struct.pack('<II', signed, signature)),
    ]
    body = b''.join(commands)
    header = struct.pack('<8I', 0xfeedfacf, 0x0100000c, 0, 2, len(commands), len(body), 0x200085, 0) + body
    file = header + it.head.content[len(header):]
    for i, own in enumerate(it.segments):
        slots = b''
        if i == it.slots_in:
            last = len(it.imports) - 1
            slots = b''.join(struct.pack('<Q', 1 << 63 | (2 if k < last else 0) << 51 | k) for k in range(last + 1))
        file += slots + own.content[len(slots):]
    file += fixups

    code = [0, head_size]
    out = struct.pack('>5I', 0xfade0cc0, 20 + directory, 1, 0, 20)
    out += struct.pack('>9I4B4I4Q', 0xfade0c02, directory, 0x20400, 0x10002, 88 + len(it.identifier) + 1, 88, 0, hashes, signed,
                       32, 2, 0, it.hash_bits, 0, 0, 0, 0, 0, *code, 1)
    out += it.identifier + b'\0'
    size = 1 << it.hash_bits
    out += b''.join(hashlib.sha256(file[i:i + size]).digest() for i in range(0, signed, size))
    return file + out + bytes(signature - len(out))

# The fields of a file with the seven segments that this linker writes.
def read(data):
    segments = [struct.unpack_from('<16sQQQQII', data, 32 + 72 * i + 8) for i in range(7)]
    own = [Segment(name.rstrip(b'\0'), rights, data[at:at + stored]) for name, _, _, at, stored, rights, _ in segments[1:6]]
    commands, at = {}, 32
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        number, size = struct.unpack_from('<II', data, at)
        commands[number], at = data[at + 8:at + size], at + size
    fixups, = struct.unpack_from('<I', commands[0x80000034])
    _, _, _, names, count = struct.unpack_from('<5I', data, fixups)
    signature, = struct.unpack_from('<I', commands[0x1d])
    entry, stack = struct.unpack('<QQ', commands[0x80000028])
    name = signature + 20 + 88
    return Plain(own[0], own[1:], (segments[5][2] - segments[5][4]) // PAGE, data[fixups + names + 1:].split(b'\0')[:count], 0, entry, stack,
                 commands[0x1b], data[name:data.index(b'\0', name)], data[signature + 20 + 39])

# `is_valid` there, but for the place of the entry: that wants it in the first executable segment, which here is the header's.
def is_valid(it, size):
    parts = [it.head, *it.segments]
    return (all(0 < len(own.name) <= 16 and own.rights & R and own.rights & (W | X) != W | X and own.content and len(own.content) % PAGE == 0
                for own in parts) and not it.head.rights & W
            and 0 < len(it.imports) <= PAGE // 8 and it.segments[it.slots_in].rights & W and it.entry % 4 == 0
            and it.stack % PAGE == 0 and it.stack <= 1 << 28 and len(it.uuid) == 16 and it.identifier and it.hash_bits in (12, 14)
            and size + it.zero_pages * PAGE < 1 << 31)

def check_form(path):
    data, name = open(path, 'rb').read(), os.path.basename(path)
    it = read(data)
    check(encode(it) == data and is_valid(it, len(data)), name + ' is no plain file')
    check([(own.name, own.rights) for own in [it.head, *it.segments]] ==
          [(b'__TEXT', R | X), (b'__DATA_CONST', R | W), (b'__CONST', R), (b'__CODE', R | X), (b'__DATA', R | W)], name + ': the segments')
    code = sum(len(own.content) for own in [it.head, *it.segments[:2]])
    check(code <= it.entry < code + len(it.segments[2].content), name + ': the start is not in the code')
    check(not any(it.head.content[32 + struct.unpack_from('<I', data, 20)[0]:]), name + ': the rest of the first page')
    return it

def form():
    for name, code in (('empty', EMPTY), ('hello', HELLO)):
        for level in ('baseline', 'dev', 'o3'):
            program = build(name, code, level)
            names = check_form(program).imports
            ran = subprocess.run(['codesign', '--verify', '--strict', program], capture_output=True, text=True)
            check(ran.returncode == 0, '%s at %s: codesign says %s' % (name, level, ran.stderr))
            check(run(program) == (HELLO_SAYS if name == 'hello' else (0, '', '')), '%s at %s doesn\'t run: %r' % (name, level, run(program)))
            first = open(program, 'rb').read()
            os.remove(program)
            check(open(build(name, code, level), 'rb').read() == first, '%s at %s: another build gives another file' % (name, level))
            print('%s at %s: %d bytes, %d imports, SHA-256 %s' % (name, level, len(first), len(names), hashlib.sha256(first).hexdigest()[:16]))

# ---- Changed files

def variant(program, change):
    data = bytearray(open(program, 'rb').read())
    change(data)
    path = program + '-changed'
    if os.path.exists(path):
        os.remove(path)
    with open(path, 'wb') as f:
        f.write(data)
    os.chmod(path, 0o755)
    return path

# macOS looks at a page when the program first uses it. This one uses its code, constants and variables from end to end, as
# far as they are its own.
def changed():
    program = build('hello', HELLO)
    it = check_form(program)
    size = os.path.getsize(program)
    constants = PAGE + len(it.segments[0].content)
    variables = constants + len(it.segments[1].content) + len(it.segments[2].content)
    link = variables + len(it.segments[3].content)
    places = {'the header': 40, 'the end of the first page': PAGE - 1, 'a slot': PAGE + 3, 'the page of slots': 2 * PAGE - 1,
              'the pointers': constants, 'the page of the first instruction': it.entry // PAGE * PAGE + 5, 'the variables': variables,
              'the fixups': link + 40, 'the signature': size - 200}
    for what, at in places.items():
        def change(data):
            data[at] ^= 1
        path = variant(program, change)
        ran = subprocess.run(['codesign', '--verify', path], capture_output=True, text=True)
        check(ran.returncode != 0, 'codesign takes a file with another byte in ' + what)
        check(run(path)[0] == -signal.SIGKILL, 'macOS runs a file with another byte in %s: %r' % (what, run(path)))
    # Every page, for codesign.
    for at in range(0, size - 100, PAGE):
        def change(data):
            data[min(at + 4321, size - 200)] ^= 16
        ran = subprocess.run(['codesign', '--verify', variant(program, change)], capture_output=True, text=True)
        check(ran.returncode != 0, 'codesign takes a file with another byte in page %d' % (at // PAGE))
    print('changed: %d places, and %d pages for codesign' % (len(places), size // PAGE))

# ---- Calls that fail

# FAIL is a list like mmap:3-5=12, which makes calls 3 to 5 of mmap fail with errno 12. A pthread function returns the number.
LIBRARY = '''#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <os/os_sync_wait_on_address.h>

// Whether this call fails, and with what.
static int fails(const char *name, _Atomic int *count) {
    int call = atomic_fetch_add(count, 1) + 1;
    const char *all = getenv("FAIL");
    size_t size = strlen(name);
    for (const char *at = all; at && *at; at = strchr(at, ',') ? strchr(at, ',') + 1 : NULL) {
        int first, last, error;
        if (strncmp(at, name, size) == 0 && at[size] == ':' && sscanf(at + size + 1, "%d-%d=%d", &first, &last, &error) == 3 &&
            first <= call && call <= last) {
            return error;
        }
    }
    return 0;
}
#define FAILS(name) static _Atomic int count_##name; int error = fails(#name, &count_##name)
#define PUBLIC __attribute__((visibility("default")))
#define REPLACE(name) __asm__("_" #name) PUBLIC

static _Atomic long mapped;

PUBLIC void *my_mmap(void *at, size_t size, int rights, int flags, int file, off_t offset) REPLACE(mmap);
PUBLIC int my_munmap(void *at, size_t size) REPLACE(munmap);
PUBLIC int my_mprotect(void *at, size_t size, int rights) REPLACE(mprotect);
PUBLIC long my_sysconf(int name) REPLACE(sysconf);
PUBLIC int my_sigaction(int number, const struct sigaction *it, struct sigaction *old) REPLACE(sigaction);
PUBLIC ssize_t my_write(long file, const void *it, size_t size) REPLACE(write);
PUBLIC int my_pthread_attr_init(pthread_attr_t *it) REPLACE(pthread_attr_init);
PUBLIC int my_pthread_attr_setdetachstate(pthread_attr_t *it, int state) REPLACE(pthread_attr_setdetachstate);
PUBLIC int my_pthread_create(pthread_t *id, const pthread_attr_t *it, void *(*start)(void *), void *argument) REPLACE(pthread_create);
PUBLIC int my_wait(void *at, uint64_t value, size_t size, uint32_t flags) REPLACE(os_sync_wait_on_address);
PUBLIC int my_wait_for(void *at, uint64_t value, size_t size, uint32_t flags, uint32_t clock, uint64_t limit) REPLACE(os_sync_wait_on_address_with_timeout);
PUBLIC void my_exit(int status) REPLACE(_exit);

// The function of libSystem.
#define REAL(name) (__typeof__(&name))dlsym(RTLD_NEXT, #name)

void *my_mmap(void *at, size_t size, int rights, int flags, int file, off_t offset) {
    FAILS(mmap);
    if (error) { errno = error; return MAP_FAILED; }
    const char *largest = getenv("LARGEST");
    // The first is the main thread's stack.
    if (largest && count_mmap > 1 && size > strtoull(largest, NULL, 10)) { errno = ENOMEM; return MAP_FAILED; }
    if (at && getenv("ELSEWHERE")) at = NULL;
    void *it = (REAL(mmap))(at, size, rights, flags, file, offset);
    if (it != MAP_FAILED) atomic_fetch_add(&mapped, (long)((size + 16383) / 16384));
    return it;
}
int my_munmap(void *at, size_t size) {
    FAILS(munmap);
    if (error) { errno = error; return -1; }
    int it = (REAL(munmap))(at, size);
    if (it == 0) atomic_fetch_sub(&mapped, (long)((size + 16383) / 16384));
    return it;
}
int my_mprotect(void *at, size_t size, int rights) {
    FAILS(mprotect);
    if (error) { errno = error; return -1; }
    return (REAL(mprotect))(at, size, rights);
}
long my_sysconf(int name) {
    FAILS(sysconf);
    return error ? error : (REAL(sysconf))(name);
}
int my_sigaction(int number, const struct sigaction *it, struct sigaction *old) {
    FAILS(sigaction);
    if (error) { errno = error; return -1; }
    return (REAL(sigaction))(number, it, old);
}
// The upper half of `file` is no part of the descriptor.
ssize_t my_write(long file, const void *it, size_t size) {
    FAILS(write);
    if (error) { errno = error; return -1; }
    if (getenv("REPORTS") && (int)file == 2) {
        // Only a few bytes at a time.
        fprintf(stderr, "[%ld]", file >> 32);
        size = size < 5 ? size : 5;
    }
    return (REAL(write))((int)file, it, size);
}
int my_pthread_attr_init(pthread_attr_t *it) {
    FAILS(pthread_attr_init);
    return error ? error : (REAL(pthread_attr_init))(it);
}
int my_pthread_attr_setdetachstate(pthread_attr_t *it, int state) {
    FAILS(pthread_attr_setdetachstate);
    return error ? error : (REAL(pthread_attr_setdetachstate))(it, state);
}

// Calls the thread's first code with numbers in all registers that a function has to keep, and says how many changed.
struct call { void *(*start)(void *); void *argument; };
extern long keeps(void *(*start)(void *), void *argument);
__asm__(".text\\n.p2align 2\\n_keeps:\\n"
    "stp x29, x30, [sp, #-176]!\\n stp x19, x20, [sp, #16]\\n stp x21, x22, [sp, #32]\\n stp x23, x24, [sp, #48]\\n"
    "stp x25, x26, [sp, #64]\\n stp x27, x28, [sp, #80]\\n stp d8, d9, [sp, #96]\\n stp d10, d11, [sp, #112]\\n"
    "stp d12, d13, [sp, #128]\\n stp d14, d15, [sp, #144]\\n mov x29, sp\\n"
    ".irp n,19,20,21,22,23,24,25,26,27,28\\n mov x\\\\n, #(\\\\n * 257)\\n .endr\\n"
    ".irp n,8,9,10,11,12,13,14,15\\n mov x9, #(\\\\n * 1021)\\n fmov d\\\\n, x9\\n .endr\\n"
    "mov x9, x0\\n mov x0, x1\\n blr x9\\n mov x0, #0\\n mov x10, sp\\n cmp x10, x29\\n cinc x0, x0, ne\\n"
    ".irp n,19,20,21,22,23,24,25,26,27,28\\n mov x9, #(\\\\n * 257)\\n cmp x\\\\n, x9\\n cinc x0, x0, ne\\n .endr\\n"
    ".irp n,8,9,10,11,12,13,14,15\\n mov x9, #(\\\\n * 1021)\\n fmov x10, d\\\\n\\n cmp x10, x9\\n cinc x0, x0, ne\\n .endr\\n"
    "ldp d14, d15, [sp, #144]\\n ldp d12, d13, [sp, #128]\\n ldp d10, d11, [sp, #112]\\n ldp d8, d9, [sp, #96]\\n"
    "ldp x27, x28, [sp, #80]\\n ldp x25, x26, [sp, #64]\\n ldp x23, x24, [sp, #48]\\n ldp x21, x22, [sp, #32]\\n"
    "ldp x19, x20, [sp, #16]\\n ldp x29, x30, [sp], #176\\n ret\\n");
static _Atomic int kept, lost, results;
static void *first(void *it) {
    struct call call = *(struct call *)it;
    free(it);
    long changed = keeps(call.start, call.argument);
    if (changed) atomic_fetch_add(&lost, (int)changed); else atomic_fetch_add(&kept, 1);
    return NULL;
}
int my_pthread_create(pthread_t *id, const pthread_attr_t *it, void *(*start)(void *), void *argument) {
    FAILS(pthread_create);
    if (error) return error;
    struct call *call = malloc(sizeof *call);
    *call = (struct call){ start, argument };
    return (REAL(pthread_create))(id, it, first, call);
}
int my_wait(void *at, uint64_t value, size_t size, uint32_t flags) {
    FAILS(os_sync_wait_on_address);
    if (error) { errno = error; return -1; }
    return (REAL(os_sync_wait_on_address))(at, value, size, flags);
}
int my_wait_for(void *at, uint64_t value, size_t size, uint32_t flags, uint32_t clock, uint64_t limit) {
    FAILS(os_sync_wait_on_address_with_timeout);
    if (error) { errno = error; return -1; }
    return (REAL(os_sync_wait_on_address_with_timeout))(at, value, size, flags, clock, limit);
}
void my_exit(int status) {
    if (getenv("COUNTS")) {
        usleep(100000);
        fprintf(stderr, "kept %d, lost %d, mapped %ld\\n", atomic_load(&kept), atomic_load(&lost), atomic_load(&mapped));
    }
    (REAL(_exit))(status);
}
'''

# The same program with the library in place of libSystem. codesign signs it again, without the hardened runtime, which would refuse it.
def with_library(program):
    library = os.path.join(folder, 'l.dylib')
    if not os.path.exists(library):
        with open(os.path.join(folder, 'l.c'), 'w') as f:
            f.write(LIBRARY)
        subprocess.run(['clang', '-w', '-O1', '-dynamiclib', '-mmacosx-version-min=14.4', '-Wl,-reexport-lSystem', '-install_name', '@loader_path/l.dylib',
                        os.path.join(folder, 'l.c'), '-o', library], check=True)
    old, new = b'/usr/lib/libSystem.B.dylib', b'@loader_path/l.dylib'
    def change(data):
        at = data.index(old)
        data[at:at + len(old)] = new.ljust(len(old), b'\0')
    path = variant(program, change)
    subprocess.run(['codesign', '--force', '--sign', '-', path], check=True, capture_output=True)
    return path

WORK = '''use std::sync::{Arc, Condvar, Mutex, mpsc};
use std::time::{Duration, Instant};
fn main() {
    let which = std::env::args().nth(1).unwrap();
    match which.as_str() {
        "spawn" => {
            let made: Vec<_> = (0..4u64).map(|i| std::thread::Builder::new().spawn(move || i + 1)).collect();
            for it in made {
                match it { Ok(it) => print!("{} ", it.join().unwrap()), Err(error) => print!("refused ") }
            }
            println!();
        }
        "many" => {
            // 64 at once, and each waits for all.
            let gate = Arc::new((Mutex::new(0u64), Condvar::new()));
            let all: Vec<_> = (0..64u64).map(|i| { let gate = gate.clone(); std::thread::spawn(move || {
                let mut count = gate.0.lock().unwrap();
                *count += 1;
                gate.1.notify_all();
                while *count < 64 { count = gate.1.wait(count).unwrap(); }
                i
            }) }).collect();
            println!("{}", all.into_iter().map(|it| it.join().unwrap()).sum::<u64>());
        }
        "waits" => {
            let pair = Arc::new((Mutex::new(0u64), Condvar::new()));
            let other = pair.clone();
            let thread = std::thread::spawn(move || for _ in 0..200 {
                let mut it = other.0.lock().unwrap();
                while *it % 2 == 0 { it = other.1.wait(it).unwrap(); }
                *it += 1;
                other.1.notify_one();
            });
            for _ in 0..200 {
                let mut it = pair.0.lock().unwrap();
                while *it % 2 == 1 { it = pair.1.wait(it).unwrap(); }
                *it += 1;
                pair.1.notify_one();
            }
            thread.join().unwrap();
            let start = Instant::now();
            let (send, receive) = mpsc::channel::<u8>();
            let late = receive.recv_timeout(Duration::from_millis(30)).is_err();
            let took = start.elapsed();
            println!("{} {late} {}", pair.0.lock().unwrap(), took >= Duration::from_millis(30));
        }
        "grows" => {
            let mut all: Vec<Vec<u64>> = (0..4).map(|_| Vec::new()).collect();
            for i in 0..3_000_000u64 { all[i as usize % 4].push(i); }
            println!("{}", all.iter().map(|it| it.iter().sum::<u64>()).sum::<u64>());
        }
        "sizes" => {
            // Around a page, a segment and more, and each is given back.
            let mut sum = 0u64;
            for size in [1usize, 16383, 16384, 16385, (2 << 20) - 16385, (2 << 20) - 16384, (2 << 20) - 16383, 2 << 20, (2 << 20) + 1, 9 << 20, 100 << 20] {
                for _ in 0..3 {
                    let mut it = vec![0u8; size];
                    sum += it.iter().step_by(4096).map(|x| *x as u64).sum::<u64>();
                    it[size - 1] = 1;
                    it[0] += 1;
                    sum += it[size - 1] as u64 + it[0] as u64;
                }
            }
            println!("{sum}");
        }
        "reserve" => println!("{} {}", Vec::<u8>::new().try_reserve_exact(5 << 20).is_err(), Vec::<u8>::new().try_reserve_exact(200 << 20).is_err()),
        "unwrap" => { let it: Option<u64> = std::env::args().nth(9).map(|it| it.len() as u64); println!("{}", it.unwrap()); }
        "panic" => panic!("a message of some length"),
        _ => {}
    }
}
'''

def failures():
    program = with_library(build('work', WORK))
    def says(wanted, what, *arguments, **settings):
        found = run(program, *arguments, **settings)
        is_right = wanted(found) if callable(wanted) else found == wanted
        check(is_right, '%s: %r' % (what, found))
        return found
    trap = lambda it: it[0] == -signal.SIGTRAP
    always = '-1000000='
    says((0, '1 2 3 4 \n', ''), 'nothing fails', 'spawn')
    # At the start.
    says(trap, 'pages of 4 KiB', 'spawn', FAIL='sysconf:1-1=4096')
    says(trap, 'no memory for the main thread', 'spawn', FAIL='mmap:1-1=12')
    says(trap, 'no guard for the main thread', 'spawn', FAIL='mprotect:1-1=12')
    says(trap, 'no attributes', 'spawn', FAIL='pthread_attr_init:1-1=12')
    says(trap, 'no detached state', 'spawn', FAIL='pthread_attr_setdetachstate:1-1=22')
    says((0, '1 2 3 4 \n', ''), 'no action for SIGPIPE', 'spawn', FAIL='sigaction:1-1=22')
    # Threads. The library tries a second time.
    says((0, '1 2 3 4 \n', ''), 'a thread refused once', 'spawn', FAIL='pthread_create:2-2=35')
    says((0, '1 refused refused 4 \n', ''), 'two threads refused', 'spawn', FAIL='pthread_create:2-5=35')
    says((0, '1 refused refused 4 \n', ''), 'two guards refused', 'spawn', FAIL='mprotect:3-6=12')
    says((0, 'refused refused refused refused \n', ''), 'all threads refused', 'spawn', FAIL='pthread_create:1' + always + '35')
    # What was mapped for a thread is given back, whether it ran or was refused.
    counts = [int(re.search(r'mapped (-?\d+)', says(lambda it: it[0] == 0 and 'lost 0' in it[2], 'the count of pages', 'spawn', COUNTS='1', **more)[2]).group(1))
              for more in ({}, {'FAIL': 'pthread_create:1' + always + '35'}, {'FAIL': 'mprotect:2' + always + '35'})]
    check(len(set(counts)) == 1, 'threads leave pages behind: %r' % counts)
    says(lambda it: it[:2] == (0, '2016\n') and 'kept 64, lost 0' in it[2], '64 threads, and the registers that C wants kept', 'many', COUNTS='1')
    # Waiting. An early end is allowed, for no reason or with any error.
    says((0, '400 true true\n', ''), 'waits', 'waits')
    for error in (4, 12, 14):
        says((0, '400 true true\n', ''), 'waits end with error %d' % error, 'waits', FAIL='os_sync_wait_on_address:1%s%d,os_sync_wait_on_address_with_timeout:1-9=%d' % (always, error, error))
    # Memory.
    total = sum(range(3000000))
    says((0, '%d\n' % total, ''), 'growing', 'grows')
    says((0, '%d\n' % total, ''), 'growing where the place is taken', 'grows', ELSEWHERE='1')
    says((0, '72\n', ''), 'mappings of many sizes', 'sizes')
    says((0, '72\n', ''), 'unmapping fails', 'sizes', FAIL='munmap:1' + always + '12')
    says((0, 'false true\n', ''), 'no memory for a large list', 'reserve', LARGEST=str(64 << 20))
    # The message of a panic in the library's lowest crate goes out in one call with a mark, which no write of the program
    # has. Here macOS takes five bytes of it.
    says(lambda it: it[0] == -signal.SIGILL and 'panicked' in it[2] and it[2].endswith('\n'), 'a report', 'unwrap')
    says((-signal.SIGILL, '', '[1]panic'), 'the form of a report', 'unwrap', REPORTS='1')
    says((-signal.SIGILL, '', ''), 'a report that fails', 'unwrap', FAIL='write:1' + always + '32')
    found = says(lambda it: it[0] == -signal.SIGILL and it[2].startswith('[0]panic[0]'), 'a write of the program', 'panic', REPORTS='1')
    check(found[2].replace('[0]', '').endswith(':\na message of some length\n'), 'a message in parts: %r' % (found,))
    print('failures: done')

# ---- What macOS does with the program

def runs():
    program = build('hello', HELLO)
    # The hardened runtime lets nobody insert a library.
    with open(folder + '/insert.c', 'w') as f:
        f.write('#include <unistd.h>\n__attribute__((constructor)) static void it(void) { write(1, "inserted\\n", 9); }\n')
    subprocess.run(['clang', '-dynamiclib', folder + '/insert.c', '-o', folder + '/insert.dylib'], check=True)
    check(run(program, DYLD_INSERT_LIBRARIES=folder + '/insert.dylib') == HELLO_SAYS, 'an inserted library runs')
    # Its constants and code can't be changed.
    code = '''fn main() {
    let which: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    // The header is the first page below the constants that starts with its magic number.
    let table = &TABLE as *const _ as usize;
    let mut header = table / 16384 * 16384;
    while unsafe { *(header as *const u32) } != 0xfeedfacf { header -= 16384; }
    let code = header + unsafe { *((header + 32 + 4 * 72 + 24) as *const usize) } - (1 << 32);
    let place = [table, code, header][which];
    println!("{}", unsafe { *(place as *const u8) } as u32 <= 255);
    unsafe { *(place as *mut u8) = 1; }
    println!("written");
}
static TABLE: [u32; 5000] = [7; 5000];
'''
    program = build('writes', code)
    for i, what in enumerate(('a constant', 'the code', 'the header')):
        status, out, _ = run(program, str(i))
        check(status in (-signal.SIGBUS, -signal.SIGSEGV) and out in ('', 'true\n'), 'a program can change %s: %r' % (what, (status, out)))
    # The main thread's stack: a frame of 400 MiB, and a recursion without end, which stops at the limit.
    code = '''#[inline(never)] fn deep(n: u64) -> u64 { let it = [n; 1 << 20]; if n == 0 { it[5] } else { deep(n - 1) + it[(n % 100) as usize] } }
fn main() { println!("{}", deep(50)); }
'''
    check(run(build('stack', code)) == (0, '1275\n', ''), "the main thread's stack")
    # Arguments and variables: none, empty ones, and many.
    code = '''fn main() {
    let (arguments, variables): (Vec<_>, Vec<_>) = (std::env::args().collect(), std::env::vars().collect());
    println!("{} {} {}", arguments.len(), arguments.iter().map(|it| it.len()).sum::<usize>() - arguments.first().map_or(0, |it| it.len()), variables.len());
}
'''
    program = build('arguments', code)
    for arguments, variables in (([], {}), (['', '', 'x'], {'A': ''}), (['y' * 100] * 5000, {'V%d' % i: 'z' * 50 for i in range(2000)})):
        ran = subprocess.run([program, *arguments], env=variables, capture_output=True, text=True)
        wanted = '%d %d %d\n' % (len(arguments) + 1, sum(map(len, arguments)), len(variables))
        check((ran.returncode, ran.stdout) == (0, wanted), 'arguments: %r, not %r' % ((ran.returncode, ran.stdout, ran.stderr), wanted))
    # A closed pipe is an error and no signal.
    code = 'use std::io::Write;\nfn main() { let mut n = 0u64; while std::io::stdout().write_all(&[b\'x\'; 4096]).is_ok() { n += 1; } eprintln!("{}", n > 0); }\n'
    ran = subprocess.run('"%s" | head -c 5 > /dev/null' % build('pipe', code), shell=True, capture_output=True, text=True)
    check(ran.stderr == 'true\n', 'a closed pipe: %r' % ran.stderr)
    print('runs: done')

cases = {it.__name__: it for it in [form, changed, failures, runs]}
for name in sys.argv[1:] or cases:
    cases[name]()
subprocess.run(['rm', '-r', folder])
print('%d are wrong' % len(wrong))
sys.exit(1 if wrong else 0)
