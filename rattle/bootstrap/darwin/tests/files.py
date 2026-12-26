#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# files.py [CASE ..]: checks the executables that the linker writes for macOS (compiler/backend/link/macho) and their
# runtime (compiler/backend/runtime/src/macos.rt): the form of a file and its signature, also by the definition of the
# model of macOS, that the same program gives the same file, that Apple's headers have the same constants, that macOS
# refuses a changed file and runs a copied one, what a full stack does, and what a program does when a function of
# libSystem fails. For the last, the test puts a library of its own between the program and libSystem, which makes chosen
# calls fail, so it uses up nothing of the system. Run it on a Mac with the GNU tools first on PATH. RATTLE is the
# compiler, LIBRARY the folder with the library's files, as for ../build-program.sh, and ANTT names another antt than
# ../../../../antt/target/release/antt. It needs clang and codesign, and the programs don't.

import collections, hashlib, json, os, re, signal, struct, subprocess, sys, tempfile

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

# `is_valid` there. `length` is the file's.
def is_valid(it, length):
    parts = [it.head, *it.segments]
    starts = [sum(len(own.content) for own in parts[:i]) for i in range(len(parts))]
    is_name = lambda name: 0 < len(name) <= 16 and b'\0' not in name
    return (all(is_name(own.name) and own.rights & R and own.rights & (W | X) != W | X and own.content and len(own.content) % PAGE == 0 for own in parts)
            and it.head[:2] == (b'__TEXT', R | X) and not {b'__TEXT', b'__PAGEZERO', b'__LINKEDIT'} & {own.name for own in it.segments}
            and (it.zero_pages == 0 or not it.segments[-1].rights & X)
            and 0 < len(it.imports) <= PAGE // 8 and it.segments[it.slots_in].rights & W and it.entry % 4 == 0
            and any(own.rights & X and start <= it.entry < start + len(own.content) for start, own in zip(starts, parts))
            and it.stack % PAGE == 0 and (it.stack == 0 or 1 << 21 <= it.stack <= 1 << 28)
            and len(it.uuid) == 16 and it.identifier and it.hash_bits in (12, 14) and length + it.zero_pages * PAGE < 1 << 32)

def check_form(path):
    data, name = open(path, 'rb').read(), os.path.basename(path)
    it = read(data)
    check(encode(it) == data and is_valid(it, len(data)), name + ' is no plain file')
    check([(own.name, own.rights) for own in [it.head, *it.segments]] ==
          [(b'__TEXT', R | X), (b'__DATA_CONST', R | W), (b'__CONST', R), (b'__CODE', R | X), (b'__DATA', R | W)], name + ': the segments')
    code = sum(len(own.content) for own in [it.head, *it.segments[:2]])
    check(it.stack == 8 << 20, name + ': the stack')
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
    # The folder makes no difference. The file has the source's path only as the compiler got it, for the messages of panics.
    made = []
    for name in ('one', 'another'):
        place = os.path.join(folder, name)
        os.makedirs(place)
        with open(place + '/hello.rt', 'w') as f:
            f.write('#![dialect(Rust)]\n#![allow(warnings)]\n' + HELLO)
        subprocess.run([here + '/../build-program.sh', 'hello.rt', 'hello'], cwd=place, check=True, capture_output=True,
                       env=dict(os.environ, PATH=bare_path(), RATTLE=os.path.realpath(os.environ.get('RATTLE') or here + '/../../../build/rattle')))
        with open(place + '/hello', 'rb') as f:
            made.append(f.read())
    check(made[0] == made[1] and folder.encode() not in made[0], 'another folder gives another file')
    # Two programs that differ in a few constants have different UUIDs.
    one, other = (read(open(build(name, HELLO.replace('three', name)), 'rb').read()) for name in ('seven', 'eight'))
    check(one.entry == other.entry and one.uuid != other.uuid and one.uuid[6] >> 4 == 5 and one.uuid[8] >> 6 == 2, 'the UUIDs of two programs')

# ---- By the model of macOS

MODEL = here + '/../../../../a64-model/macos/antt'

QUESTION = '''from MacOS.Bytes use are_same, bytes_of, repeat, text
from MacOS.File.Plain use Plain, encode, hashes, is_valid
use MacOS.File.Sha256
from MacOS.Function use %s
from Prim.Native.Nat use ℕ
from std.Bool use Bool, false, true
from std.List use List, [], ◌++◌, ◌∷◌
from std.Sum use ◌×◌

abbrev plain : Plain
unfolding text
plain = record {
  constants_at = %d; constants = []; segments = [ %s ]; zero_pages = %d; imports = [ %s ]; slots_in = %d;
  entry = %d; stack_bytes = %d; uuid = %s; identifier = text "%s"; hash_bits = %d;
}

abbrev file : List ℕ
file = %s

abbrev answer : Bool × Bool
unfolding text hashes Sha256.hash_from Sha256.rounds Sha256.add_words
answer = (is_valid plain, are_same (encode plain) file)
'''

# Starts antt, which computes `is_valid` of the file's fields, and whether `encode` of them is the file, all with the
# definitions that the proofs are about.
def ask_model(name, data):
    it, names = read(data), {}
    with open(MODEL + '/../table/src/Function.antt') as f:
        for own, symbol in re.findall(r'^symbol (\w+) = "(\w+)"', f.read(), re.M):
            names[symbol.encode()] = own
    imports = [names[symbol] for symbol in it.imports]
    # A page is one number.
    def content(data):
        pages = [data[at:at + PAGE] for at in range(0, len(data), PAGE)]
        return ' ++ '.join('repeat %d 0' % len(own) if not any(own) else 'bytes_of %d 0x%x' % (len(own), int.from_bytes(own, 'little')) for own in pages)
    def rights(which):
        return 'record { readable = %s; writable = %s; executable = %s }' % tuple('true' if which & one else 'false' for one in (R, W, X))
    segments = ['record { name = text "%s"; rights = %s; content = %s }' % (own.name.decode(), rights(own.rights), content(own.content))
                for own in it.segments]
    project = os.path.join(folder, 'model-' + name)
    os.makedirs(project + '/src')
    with open(project + '/src/File.antt', 'w') as f:
        f.write(QUESTION % (', '.join(sorted(set(imports))), len(it.head.content), ', '.join(segments), it.zero_pages, ', '.join(imports),
                            it.slots_in, it.entry, it.stack, content(it.uuid), it.identifier.decode(), it.hash_bits, content(data)))
    with open(project + '/src/Lib.antt', 'w') as f:
        f.write('mod File\n')
    library = here + '/../../../../antt/lib'
    mounts = {'MacOS': MODEL, 'A64': here + '/../../../../a64-model/a64/antt', 'std': library, 'native': library + '/native'}
    with open(project + '/antt-project.json', 'w') as f:
        json.dump({'name': 'Written', 'src': 'src', 'mounts': {name: os.path.realpath(path) for name, path in mounts.items()},
                   'native-extensions': ['nat', 'char', 'string']}, f)
    antt = os.path.realpath(os.environ.get('ANTT') or here + '/../../../../antt/target/release/antt')
    return subprocess.Popen([antt, 'nf', '--step-limit', '100000000000', 'src/File.antt', 'answer'], cwd=project, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env=dict(os.environ, ANTT_CACHE_DIR=project + '/cache'))

# The smallest programs, since antt takes about 7 s and 3 GB for one of 9 pages. `form` compares larger ones with `encode`
# here. The last is a control, with another byte in the code.
def model():
    asked = {}
    for level in ('baseline', 'dev', 'o3'):
        with open(build('empty', EMPTY, level), 'rb') as f:
            asked[level] = f.read()
    changed = bytearray(asked['dev'])
    changed[read(changed).entry + 5] ^= 1
    wanted = {**{level: '(true, true)' for level in asked}, 'changed': '(true, false)'}
    asked['changed'] = bytes(changed)
    names = list(asked)
    for some in (names[:2], names[2:]):
        running = {name: ask_model(name, asked[name]) for name in some}
        for name, it in running.items():
            said = it.communicate()[0]
            # A note on what the answer rests on comes first.
            check(it.returncode == 0 and said.split('\n')[-2] == wanted[name], 'the model of macOS, %s: %s' % (name, said[:2000]))
    print('model: %d files' % len(names))

# Files with random contents, places and names, which macho/tests writes, and requests that the writer has to refuse.
def shapes():
    program, made = os.path.join(folder, 'shapes'), os.path.join(folder, 'made')
    os.makedirs(made)
    library = ['--library', os.environ['LIBRARY']] if 'LIBRARY' in os.environ else []
    ran = subprocess.run([sys.executable, here + '/../build-target.py', *library, '//compiler/backend/link/macho/tests', program],
                         capture_output=True, text=True, env=dict(os.environ, PATH=bare_path()))
    if ran.returncode:
        sys.exit('the test of the writer is not built: ' + ran.stderr)
    count = 200
    status, out, err = run(program, made, str(count))
    check(status == 0, 'the writer: %r' % ((status, err),))
    for i, line in enumerate(out.splitlines()):
        *numbers, names = line.split(' ')
        code, variables, zeros, end, entry, stack = map(int, numbers)
        path = os.path.join(made, str(i))
        with open(path, 'rb') as f:
            data = f.read()
        it = read(data)
        sizes = [len(own.content) for own in it.segments]
        check(encode(it) == data, 'file %d is no plain file' % i)
        check((sizes, it.zero_pages, it.entry, it.stack) == ([PAGE, code - 2 * PAGE, variables - code, zeros - variables], (end - zeros) // PAGE, entry, stack)
              and it.imports == [b'_' + name.encode() for name in names.split(',')], 'file %d has other places or names' % i)
        if i % 10 == 0:
            check(subprocess.run(['codesign', '--verify', '--strict', path], capture_output=True).returncode == 0, 'codesign refuses file %d' % i)
        os.remove(path)
    print('shapes: %d files' % len(out.splitlines()))

# ---- Against Apple's headers

# Reads a file by the structures and constants of Apple's own headers, and prints each condition that doesn't hold.
READER = r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>
#include <arpa/inet.h>
#include <mach/machine.h>
#include <mach/vm_prot.h>
#include <mach-o/loader.h>
#include <mach-o/fixup-chains.h>
#include <kern/cs_blobs.h>
#define WANT(it) do { if (!(it)) printf("%s\n", #it); } while (0)
#define BIG(it) __builtin_bswap64(it)
int main(int count, char **names) {
    FILE *f = fopen(names[1], "rb");
    fseek(f, 0, SEEK_END);
    uint64_t size = ftell(f), page = 16384;
    uint8_t *data = malloc(size);
    rewind(f);
    WANT(fread(data, 1, size, f) == size);
    const struct mach_header_64 *head = (void *)data;
    WANT(head->magic == MH_MAGIC_64 && head->cputype == CPU_TYPE_ARM64 && head->cpusubtype == CPU_SUBTYPE_ARM64_ALL);
    WANT(head->filetype == MH_EXECUTE && head->flags == (MH_NOUNDEFS | MH_DYLDLINK | MH_TWOLEVEL | MH_PIE) && head->reserved == 0);
    const struct segment_command_64 *segments[16], *last = NULL;
    const struct linkedit_data_command *fixups = NULL, *signature = NULL;
    const struct entry_point_command *entry = NULL;
    int segment_count = 0, others = 0;
    const uint8_t *at = data + sizeof *head;
    for (uint32_t i = 0; i < head->ncmds; i++) {
        const struct load_command *it = (void *)at;
        WANT(it->cmdsize % 8 == 0 && it->cmdsize >= sizeof *it);
        switch (it->cmd) {
        case LC_SEGMENT_64: {
            const struct segment_command_64 *own = (void *)at;
            WANT(own->cmdsize == sizeof *own && own->nsects == 0 && own->flags == 0 && own->initprot == own->maxprot);
            WANT((own->initprot & (VM_PROT_WRITE | VM_PROT_EXECUTE)) != (VM_PROT_WRITE | VM_PROT_EXECUTE));
            WANT(own->vmaddr % page == 0 && own->vmsize % page == 0 && own->fileoff % page == 0 && own->filesize <= own->vmsize);
            WANT(own->vmaddr == (last ? last->vmaddr + last->vmsize : 0) && own->fileoff == (last ? last->fileoff + last->filesize : 0));
            segments[segment_count++] = last = own;
            break;
        }
        case LC_DYLD_CHAINED_FIXUPS: fixups = (void *)at; WANT(it->cmdsize == sizeof *fixups); break;
        case LC_CODE_SIGNATURE: signature = (void *)at; WANT(it->cmdsize == sizeof *signature); break;
        case LC_MAIN: entry = (void *)at; WANT(it->cmdsize == sizeof *entry); break;
        case LC_SYMTAB: WANT(it->cmdsize == sizeof(struct symtab_command)); others++; break;
        case LC_DYSYMTAB: WANT(it->cmdsize == sizeof(struct dysymtab_command)); others++; break;
        case LC_UUID: WANT(it->cmdsize == sizeof(struct uuid_command)); others++; break;
        case LC_LOAD_DYLINKER: WANT(!strcmp((char *)at + ((struct dylinker_command *)at)->name.offset, "/usr/lib/dyld")); others++; break;
        case LC_LOAD_DYLIB: WANT(!strcmp((char *)at + ((struct dylib_command *)at)->dylib.name.offset, "/usr/lib/libSystem.B.dylib")); others++; break;
        case LC_BUILD_VERSION: {
            const struct build_version_command *own = (void *)at;
            WANT(own->cmdsize == sizeof *own && own->platform == PLATFORM_MACOS && own->minos == 0xe0400 && own->ntools == 0);
            others++;
            break;
        }
        default: printf("command %#x\n", it->cmd);
        }
        at += it->cmdsize;
    }
    WANT(at == data + sizeof *head + head->sizeofcmds && others == 6 && segment_count == 7 && last->fileoff + last->filesize == size);
    WANT(!strcmp(segments[0]->segname, SEG_PAGEZERO) && !strcmp(segments[1]->segname, SEG_TEXT) && !strcmp(last->segname, SEG_LINKEDIT));
    WANT(fixups->dataoff == last->fileoff && fixups->dataoff + fixups->datasize == signature->dataoff && signature->dataoff + signature->datasize == size);

    const struct dyld_chained_fixups_header *all = (void *)(data + fixups->dataoff);
    WANT(all->fixups_version == 0 && all->imports_format == DYLD_CHAINED_IMPORT && all->symbols_format == 0);
    const struct dyld_chained_starts_in_image *starts = (void *)((uint8_t *)all + all->starts_offset);
    WANT(starts->seg_count == segment_count);
    for (int i = 0; i < segment_count; i++) {
        if (i != 2) { WANT(starts->seg_info_offset[i] == 0); continue; }
        const struct dyld_chained_starts_in_segment *it = (void *)((uint8_t *)starts + starts->seg_info_offset[i]);
        WANT(it->size == sizeof *it && it->page_size == page && it->page_count == 1);
        WANT(it->pointer_format == DYLD_CHAINED_PTR_64_OFFSET && it->max_valid_pointer == 0 && it->page_start[0] == 0);
        WANT(it->segment_offset == segments[i]->vmaddr - segments[1]->vmaddr);
        const struct dyld_chained_import *imports = (void *)((uint8_t *)all + all->imports_offset);
        const uint8_t *slot = data + segments[i]->fileoff;
        for (uint32_t n = 0;; n++) {
            const struct dyld_chained_ptr_64_bind *own = (void *)slot;
            WANT(own->bind == 1 && own->ordinal == n && own->addend == 0 && own->reserved == 0);
            WANT(imports[n].lib_ordinal == 1 && imports[n].weak_import == 0);
            WANT(*((char *)all + all->symbols_offset + imports[n].name_offset) == '_');
            if (own->next == 0) { WANT(n + 1 == all->imports_count); break; }
            WANT(own->next * 4 == 8);
            slot += own->next * 4;
        }
    }

    const CS_SuperBlob *blobs = (void *)(data + signature->dataoff);
    WANT(signature->dataoff % 16 == 0 && ntohl(blobs->magic) == CSMAGIC_EMBEDDED_SIGNATURE);
    WANT(ntohl(blobs->length) <= signature->datasize && ntohl(blobs->count) == 1);
    WANT(ntohl(blobs->index[0].type) == CSSLOT_CODEDIRECTORY && ntohl(blobs->index[0].offset) == sizeof *blobs + sizeof(CS_BlobIndex));
    const CS_CodeDirectory *it = (void *)((uint8_t *)blobs + ntohl(blobs->index[0].offset));
    WANT(ntohl(it->magic) == CSMAGIC_CODEDIRECTORY && ntohl(it->length) + sizeof *blobs + sizeof(CS_BlobIndex) == ntohl(blobs->length));
    WANT(ntohl(it->version) == CS_SUPPORTSEXECSEG && ntohl(it->flags) == (CS_ADHOC | CS_RUNTIME));
    WANT(ntohl(it->identOffset) == offsetof(CS_CodeDirectory, end_withExecSeg));
    WANT(ntohl(it->hashOffset) == ntohl(it->identOffset) + strlen((char *)it + ntohl(it->identOffset)) + 1);
    WANT(ntohl(it->hashOffset) + ntohl(it->nCodeSlots) * it->hashSize == ntohl(it->length));
    WANT(it->nSpecialSlots == 0 && ntohl(it->nCodeSlots) == (signature->dataoff + page - 1) / page && ntohl(it->codeLimit) == signature->dataoff);
    WANT(it->hashSize == CS_SHA256_LEN && it->hashType == CS_HASHTYPE_SHA256 && it->platform == 0 && 1 << it->pageSize == page);
    WANT(!it->spare2 && !it->scatterOffset && !it->teamOffset && !it->spare3 && !it->codeLimit64);
    WANT(BIG(it->execSegBase) == segments[1]->fileoff && BIG(it->execSegLimit) == segments[1]->filesize && BIG(it->execSegFlags) == CS_EXECSEG_MAIN_BINARY);

    const struct segment_command_64 *code = NULL;
    for (int i = 0; i < segment_count; i++)
        if (entry->entryoff >= segments[i]->fileoff && entry->entryoff < segments[i]->fileoff + segments[i]->filesize) code = segments[i];
    WANT(code && code->initprot == (VM_PROT_READ | VM_PROT_EXECUTE) && entry->entryoff % 4 == 0 && entry->stacksize % page == 0);
}
'''

# The numbers that the runtime passes to macOS, with what the headers call them.
NUMBERS = {'macos/start.rt': {'SC_PAGESIZE': '_SC_PAGESIZE', 'SIGPIPE': 'SIGPIPE'},
           'macos/pages.rt': {'PROT_READ_WRITE': 'PROT_READ | PROT_WRITE', 'MAP_PRIVATE_ANONYMOUS': 'MAP_PRIVATE | MAP_ANON', 'MAP_FAILED': '(long)MAP_FAILED'},
           'macos/threads.rt': {'PROT_NONE': 'PROT_NONE', 'PTHREAD_CREATE_DETACHED': 'PTHREAD_CREATE_DETACHED'},
           'macos.rt': {'CLOCK': 'OS_CLOCK_MACH_ABSOLUTE_TIME', 'WORD_BYTES': 'sizeof(uint32_t)'}}

def headers():
    backend = here + '/../../../compiler/backend/'
    def constants(path):
        with open(backend + path) as f:
            return dict(re.findall(r'^(?:pub )?const (\w+): \w+ = ([-\w]+);', f.read(), re.M))
    # Those of a file's records have their names from the headers.
    same = [(name, value, name) for name, value in constants('link/macho/src/format.rt').items() if name not in ('PAGE_BITS', 'MACOS_VERSION')]
    for file, names in NUMBERS.items():
        found = constants('runtime/src/' + file)
        same += [(name, found.get(name, 'missing'), what) for name, what in names.items()]
    code = ''.join('#include <%s>\n' % it for it in ('mach-o/loader.h', 'mach-o/fixup-chains.h', 'mach/machine.h', 'mach/vm_prot.h', 'kern/cs_blobs.h',
                   'os/os_sync_wait_on_address.h', 'os/clock.h', 'pthread.h', 'signal.h', 'stddef.h', 'sys/mman.h', 'unistd.h'))
    code += ''.join('_Static_assert((%s) == (%s), "%s");\n' % (what, value.replace('_', ''), name) for name, value, what in same)
    code += '_Static_assert(sizeof(pthread_attr_t) == 64 && sizeof(pthread_t) == 8, "the attributes of threads");\n'
    code += '_Static_assert(sizeof(struct sigaction) == 16 && offsetof(struct sigaction, sa_handler) == 0, "the action for SIGPIPE");\n'
    sdk = subprocess.run(['xcrun', '--show-sdk-path'], capture_output=True, text=True).stdout.strip()
    def compile(name, text, *more):
        with open(os.path.join(folder, name + '.c'), 'w') as f:
            f.write(text)
        # cs_blobs.h is among the kernel's headers, which come last, since some of the others have the names of a program's.
        ran = subprocess.run(['clang', '-w', '-mmacosx-version-min=14.4', *more, '-idirafter', sdk + '/System/Library/Frameworks/Kernel.framework/Headers',
                              os.path.join(folder, name + '.c'), '-o', os.path.join(folder, name)], capture_output=True, text=True)
        check(ran.returncode == 0, 'the headers have other numbers: ' + ran.stderr[:2000])
        return ran.returncode == 0
    compile('constants', code, '-c')
    if compile('reader', READER):
        for name, source in (('empty', EMPTY), ('hello', HELLO)):
            said = run(os.path.join(folder, 'reader'), build(name, source))
            check(said == (0, '', ''), '%s, read by the headers: %r' % (name, said))
    print('headers: %d numbers' % len(same))

# SHA-256 of messages of each length up to 300 bytes and of some longer ones. A file has only a few of these lengths.
def hashes():
    with open(here + '/../../../compiler/backend/link/sha256/src/lib.rt') as f:
        source = re.sub(r'^(//!|#!\[).*\n', '', f.read(), flags=re.M)
    sizes = [*range(300), 447, 448, 16383, 16384, 100000]
    code = 'mod sha256 {\n%s}\n' % source + '''fn main() {
    for size in [%s] {
        let bytes: Vec<u8> = (0..size).map(|i| ((i * 151 + size * 7 + i / 256) %% 256) as u8).collect();
        let text: Vec<String> = sha256::digest(&bytes).iter().map(|it| format!("{it:02x}")).collect();
        println!("{}", text.concat());
    }
}
''' % ', '.join('%dusize' % it for it in sizes)
    for level in ('baseline', 'o3'):
        status, out, _ = run(build('hashes', code, level))
        wanted = [hashlib.sha256(bytes((i * 151 + size * 7 + i // 256) % 256 for i in range(size))).hexdigest() for size in sizes]
        found = out.split('\n')[:-1]
        check(status == 0 and found == wanted, 'SHA-256 at %s: status %d, wrong for lengths %r' % (level, status, [a for a, b, c in zip(sizes, wanted, found) if b != c]))
    print('hashes: %d lengths' % len(sizes))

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

# ---- Files that are copied and moved

def moved():
    program = build('hello', HELLO)
    place = os.path.join(folder, 'another folder', 'é')
    os.makedirs(place)
    def is_same(path, what, *arguments):
        check(run(path, *arguments) == HELLO_SAYS, '%s: %r' % (what, run(path, *arguments)))
    is_same(program, 'where it was built')
    for command, name in (('cp', 'copy'), ('/bin/cp -c', 'clone'), ('ln', 'hard link'), ('ln -s', 'symbolic link'), ('ditto', 'ditto'), ('cat', 'stream')):
        path = os.path.join(place, name)
        if command == 'cat':
            with open(program, 'rb') as f, open(path, 'wb') as g:
                g.write(f.read())
            os.chmod(path, 0o555)
        else:
            subprocess.run([*command.split(), program, path], check=True)
        is_same(path, name)
    archive = os.path.join(folder, 'archive.tar')
    subprocess.run(['tar', '-cf', archive, '-C', place, 'copy', 'clone'], check=True)
    os.makedirs(place + '/out')
    subprocess.run(['tar', '-xf', archive, '-C', place + '/out'], check=True)
    is_same(place + '/out/clone', 'from an archive')
    os.rename(place, os.path.join(folder, 'renamed'))
    is_same(os.path.join(folder, 'renamed', 'copy'), 'in a renamed folder')
    ran = [subprocess.Popen([os.path.join(folder, 'renamed', name)], stdout=subprocess.PIPE, text=True) for name in ('copy', 'clone', 'ditto') * 8]
    check([it.communicate()[0] for it in ran] == [HELLO_SAYS[1]] * 24, 'copies that run at the same time')

    # The compiler writes another program to a path where one has just run, or still runs.
    source = os.path.join(folder, 'again.rt')
    path = os.path.join(folder, 'again')
    rattle, library = os.environ['RATTLE'], os.environ.get('LIBRARY', here + '/../../../build/stage2')
    crates = 'core os access heap global alloc std'.split()
    common = ['--target', 'aarch64-darwin', '--library-crates', ','.join(crates), '--crate-name', 'again']
    used = [it for name in crates for it in ('--interface', '%s/%s.interface' % (library, name), '--codegen-interface', '%s/%s.codegen-interface' % (library, name))]
    running = []
    for i in range(4):
        with open(source, 'w') as f:
            f.write('fn main() { println!("%d"); let mut line = String::new(); let _ = std::io::stdin().read_line(&mut line); println!("%d {line}"); }\n' % (i, i))
        for command in (['object', '--baseline', *common, *used, '--output', path + '.object', source],
                        ['link', '--unproved', *common, '--output', path, *['%s/%s.object' % (library, name) for name in crates], path + '.object']):
            subprocess.run([rattle, *command], check=True, capture_output=True)
        it = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        check(it.stdout.readline() == '%d\n' % i, 'program %d at the same path' % i)
        running.append(it)
    for i, it in enumerate(running):
        check(it.communicate('x')[0] == '%d x\n' % i, 'program %d after another was written to its path' % i)
    print('moved: done')

# ---- Calls that fail

# FAIL is a list like mmap:3-5=12, which makes calls 3 to 5 of mmap fail with errno 12. A pthread function returns the number.
LIBRARY = '''#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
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
static _Atomic int asked;

PUBLIC void *my_mmap(void *at, size_t size, int rights, int flags, int file, off_t offset) REPLACE(mmap);
PUBLIC int my_munmap(void *at, size_t size) REPLACE(munmap);
PUBLIC long my_mprotect(void *at, size_t size, int rights) REPLACE(mprotect);
PUBLIC long my_sysconf(int name) REPLACE(sysconf);
PUBLIC int my_sigaction(int number, const struct sigaction *it, struct sigaction *old) REPLACE(sigaction);
PUBLIC ssize_t my_write(long file, const void *it, size_t size) REPLACE(write);
PUBLIC long my_openat(int at, const char *path, int flags, ...) REPLACE(openat);
PUBLIC long my_pthread_attr_init(pthread_attr_t *it) REPLACE(pthread_attr_init);
PUBLIC long my_pthread_attr_setdetachstate(pthread_attr_t *it, int state) REPLACE(pthread_attr_setdetachstate);
PUBLIC long my_pthread_create(pthread_t *id, const pthread_attr_t *it, void *(*start)(void *), void *argument) REPLACE(pthread_create);
PUBLIC int my_wait(void *at, uint64_t value, size_t size, uint32_t flags) REPLACE(os_sync_wait_on_address);
PUBLIC int my_wait_for(void *at, uint64_t value, size_t size, uint32_t flags, uint32_t clock, uint64_t limit) REPLACE(os_sync_wait_on_address_with_timeout);
PUBLIC void my_exit(int status) REPLACE(_exit);

// The function of libSystem.
#define REAL(name) (__typeof__(&name))dlsym(RTLD_NEXT, #name)
// A function whose result is an `int` may leave anything in the upper half of x0.
#define INT(it) (7L << 32 | (uint32_t)(it))

void *my_mmap(void *at, size_t size, int rights, int flags, int file, off_t offset) {
    FAILS(mmap);
    atomic_fetch_add(&asked, 1);
    if (error) { errno = error; return MAP_FAILED; }
    const char *largest = getenv("LARGEST");
    // The first is the main thread's stack.
    if (largest && count_mmap > 1 && size > strtoull(largest, NULL, 10)) { errno = ENOMEM; return MAP_FAILED; }
    if (at && getenv("ELSEWHERE")) at = NULL;
    void *it = (REAL(mmap))(at, size, rights, flags, file, offset);
    if (it != MAP_FAILED) atomic_fetch_add(&mapped, (long)((size + 16383) / 16384));
    return it;
}
extern int spoil(void *it, size_t unused);
__asm__(".text\\n.p2align 2\\n_spoil:\\n .irp n,19,20,21,22,23,25,26,27,28\\n mov x\\\\n, #5\\n .endr\\n"
    ".irp n,8,9,10,11,12,13,14,15\\n fmov d\\\\n, #1.0\\n .endr\\n ret\\n");
int my_munmap(void *at, size_t size) {
    FAILS(munmap);
    if (error) { errno = error; return -1; }
    int it = (REAL(munmap))(at, size);
    if (it == 0) atomic_fetch_sub(&mapped, (long)((size + 16383) / 16384));
    // A thread gives back its region from the stack that pthread_create made. The code there needs only x24 after this, so the
    // registers that it has to put back for C can have anything.
    char *here = __builtin_frame_address(0), *top = pthread_get_stackaddr_np(pthread_self());
    if (getenv("COUNTS") && !pthread_main_np() && here < top && here > top - pthread_get_stacksize_np(pthread_self())) {
        __attribute__((musttail)) return spoil((void *)(long)it, 0);
    }
    return it;
}
long my_mprotect(void *at, size_t size, int rights) {
    FAILS(mprotect);
    if (error) { errno = error; return INT(-1); }
    return INT((REAL(mprotect))(at, size, rights));
}
long my_openat(int at, const char *path, int flags, ...) {
    va_list rest;
    va_start(rest, flags);
    int mode = va_arg(rest, int);
    va_end(rest);
    return INT((REAL(openat))(at, path, flags, mode));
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
    // Uses this much of the stack, from the top down.
    long deep = getenv("DEEP") ? atol(getenv("DEEP")) : 0;
    volatile char *room = __builtin_alloca(deep + 1);
    for (long at = deep; at >= 0; at -= 1024) room[at] = 0;
    if (getenv("REPORTS") && (int)file == 2) {
        // Only a few bytes at a time.
        fprintf(stderr, "[%ld]", file >> 32);
        size = size < 5 ? size : 5;
    }
    return (REAL(write))((int)file, it, size);
}
long my_pthread_attr_init(pthread_attr_t *it) {
    FAILS(pthread_attr_init);
    return INT(error ? error : (REAL(pthread_attr_init))(it));
}
long my_pthread_attr_setdetachstate(pthread_attr_t *it, int state) {
    FAILS(pthread_attr_setdetachstate);
    return INT(error ? error : (REAL(pthread_attr_setdetachstate))(it, state));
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
long my_pthread_create(pthread_t *id, const pthread_attr_t *it, void *(*start)(void *), void *argument) {
    FAILS(pthread_create);
    if (error) return INT(error);
    struct call *call = malloc(sizeof *call);
    *call = (struct call){ start, argument };
    return INT((REAL(pthread_create))(id, it, first, call));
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
        fprintf(stderr, "kept %d, lost %d, mapped %ld, asked %d\\n", atomic_load(&kept), atomic_load(&lost), atomic_load(&mapped),
                atomic_load(&asked));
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
    let rounds = std::env::args().nth(2).map_or(1, |it| it.parse::<u64>().unwrap());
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
        "idle" => {
            // Both threads wait for a second, one with a limit.
            let (send, receive) = mpsc::channel::<u8>();
            let start = Instant::now();
            let late = std::thread::spawn(move || receive.recv_timeout(Duration::from_secs(1)).is_err()).join().unwrap();
            let took = start.elapsed();
            println!("{late} {} {}", took >= Duration::from_secs(1), took < Duration::from_secs(60));
        }
        "grows" => for _ in 0..rounds {
            let mut all: Vec<Vec<u64>> = (0..4).map(|_| Vec::new()).collect();
            for i in 0..3_000_000u64 { all[i as usize % 4].push(i); }
            println!("{}", all.iter().map(|it| it.iter().sum::<u64>()).sum::<u64>());
        }
        "one" => {
            // At the baseline even a single list with free memory behind it is copied: `remap` never grows a mapping. dev and
            // O3 have code of their own, which does (a64_back's pages.rt). Each byte of the new pages is written.
            let mut it: Vec<u8> = Vec::with_capacity(5 << 20);
            let (mut last, mut moved, mut sum) = (it.as_ptr() as usize, 0, 0);
            for i in 0..40usize {
                sum += (it.capacity() - it.len()) * i;
                it.resize(it.capacity(), i as u8);
                it.reserve_exact((1 << 20) + 16384 * (i % 7));
                moved += (it.as_ptr() as usize != last) as u64;
                last = it.as_ptr() as usize;
            }
            println!("{} {}", it.iter().map(|it| *it as usize).sum::<usize>() == sum, moved < 20);
        }
        "errors" => {
            let error = std::fs::File::open("/a/folder/that/is/not/there").unwrap_err();
            println!("{:?} {:?} {:?}", error.raw_os_error(), error.kind(), std::fs::read_dir("/dev/null").map(|_| ()).unwrap_err().raw_os_error());
        }
        "places" => {
            // Each has a mapping of its own, which starts with a page, and they start equally far into that.
            let all: Vec<Vec<u8>> = (0..40usize).map(|i| Vec::with_capacity((2 << 20) + i * 77_777)).collect();
            let first = all[0].as_ptr() as usize % 16384;
            println!("{}", all.iter().filter(|it| it.as_ptr() as usize % 16384 != first).count());
        }
        "segments" => {
            // Small lists that fill about 30 segments of 2 MiB.
            let all: Vec<Vec<u8>> = (0..16_000usize).map(|i| vec![i as u8; 3900]).collect();
            println!("{}", all.iter().map(|it| it.iter().map(|x| *x as usize).sum::<usize>()).sum::<usize>());
        }
        "sizes" => {
            // Around a page, a segment and more, and each is given back.
            let mut sum = 0u64;
            for size in [1usize, 16383, 16384, 16385, (2 << 20) - 16385, (2 << 20) - 16384, (2 << 20) - 16383, 2 << 20, (2 << 20) + 1, 9 << 20, 100 << 20] {
                for _ in 0..rounds {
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

def failures_at(level):
    program = with_library(build('work', WORK, level))
    def says(wanted, what, *arguments, **settings):
        found = run(program, *arguments, **settings)
        is_right = wanted(found) if callable(wanted) else found == wanted
        check(is_right, '%s at %s: %r' % (what, level, found))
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
    says((0, '1 2 3 4 \n', ''), 'a guard for the main thread alone', 'spawn', FAIL='mprotect:2' + always + '12')
    says((0, 'refused refused refused refused \n', ''), 'all threads refused', 'spawn', FAIL='pthread_create:1' + always + '35')
    # What was mapped for a thread is given back, whether it ran or was refused.
    counts = [int(re.search(r'mapped (-?\d+)', says(lambda it: it[0] == 0 and 'lost 0' in it[2], 'the count of pages', 'spawn', COUNTS='1', **more)[2]).group(1))
              for more in ({}, {'FAIL': 'pthread_create:1' + always + '35'})]
    check(len(set(counts)) == 1, 'threads leave pages behind at %s: %r' % (level, counts))
    says(lambda it: it[:2] == (0, '2016\n') and 'kept 64, lost 0' in it[2], '64 threads, and the registers that C wants kept', 'many', COUNTS='1')
    # Waiting. An early end is allowed, for no reason or with any error.
    says((0, '400 true true\n', ''), 'waits', 'waits')
    for error in (4, 12, 14):
        says((0, '400 true true\n', ''), 'waits end with error %d' % error, 'waits', FAIL='os_sync_wait_on_address:1%s%d,os_sync_wait_on_address_with_timeout:1-9=%d' % (always, error, error))
    # A thread that waits doesn't run meanwhile.
    it = subprocess.Popen([program, 'idle'], stdout=subprocess.PIPE, text=True)
    out = it.stdout.read()
    _, it.returncode, usage = os.wait4(it.pid, 0)
    check((it.returncode, out) == (0, 'true true true\n'), 'long waits at %s: %r' % (level, (it.returncode, out)))
    check(usage.ru_utime + usage.ru_stime < 0.5, 'waiting for a second took %.2f s of a processor' % (usage.ru_utime + usage.ru_stime))
    # Memory.
    total = sum(range(3000000))
    says((0, '%d\n' % total, ''), 'growing', 'grows')
    says((0, '%d\n' % total, ''), 'growing where the place is taken', 'grows', ELSEWHERE='1')
    says((0, '72\n', ''), 'mappings of many sizes', 'sizes', '3')
    says((0, '72\n', ''), 'unmapping fails', 'sizes', '3', FAIL='munmap:1' + always + '12')
    says((0, '0\n', ''), 'the places of large lists', 'places')
    # A segment that starts at a multiple of its size takes one mapping, and the runtime asks macOS for such places. The heap
    # works without them too, and then asks more often.
    total = 3900 * sum(i % 256 for i in range(16000))
    asked = [int(re.search(r'asked (\d+)', says(lambda it: it[:2] == (0, '%d\n' % total), 'segments', 'segments', COUNTS='1', **more)[2]).group(1))
             for more in ({}, {'ELSEWHERE': '1'})]
    check(30 <= asked[0] <= 45 < asked[1], 'mappings for about 30 segments: %r' % asked)
    print('mappings for about 30 segments at %s: %d, and %d where macOS chooses the places' % (level, *asked))
    says((0, 'true %s\n' % ('false' if level == 'baseline' else 'true'), ''), 'whether a large list grows where it is', 'one')
    says((0, 'Some(2) NotFound Some(20)\n', ''), 'errno', 'errors')
    # More rounds leave no more pages behind. When lists grow, the heap may keep a few.
    for which, few, more in (('sizes', 0, {}), ('grows', 1000, {}), ('grows', 1000, {'ELSEWHERE': '1'})):
        counts = [int(re.search(r'mapped (-?\d+)', says(lambda it: it[0] == 0, 'the count of pages', which, rounds, COUNTS='1', **more)[2]).group(1))
                  for rounds in ('2', '12')]
        check(abs(counts[0] - counts[1]) <= few, '%s with %r leaves pages behind: %r' % (which, more, counts))
    says((0, 'false true\n', ''), 'no memory for a large list', 'reserve', LARGEST=str(64 << 20))
    # The message of a panic in the library's lowest crate goes out in one call with a mark, which no write of the program
    # has. Here macOS takes five bytes of it.
    says(lambda it: it[0] == -signal.SIGILL and 'panicked' in it[2] and it[2].endswith('\n'), 'a report', 'unwrap')
    says((-signal.SIGILL, '', '[1]panic'), 'the form of a report', 'unwrap', REPORTS='1')
    says((-signal.SIGILL, '', ''), 'a report that fails', 'unwrap', FAIL='write:1' + always + '32')
    found = says(lambda it: it[0] == -signal.SIGILL and it[2].startswith('[0]panic[0]'), 'a write of the program', 'panic', REPORTS='1')
    check(found[2].replace('[0]', '').endswith(':\na message of some length\n'), 'a message in parts: %r' % (found,))

# Each level has code of its own that calls libSystem: the baseline and dev have the runtime's routines, and dev and O3 a64_back's.
def failures():
    for level in ('baseline', 'dev', 'o3'):
        failures_at(level)
    print('failures: done')

# ---- Stacks

STACKS = '''use std::mem::MaybeUninit;
// Frames that nothing touches, so that a deep recursion takes no memory.
#[inline(never)]
fn large(n: u64) -> u64 {
    let room = MaybeUninit::<[u8; 40_000_000]>::uninit();
    let place = &room as *const _ as usize as u64;
    let below = large(n + 1);
    below ^ place
}
#[inline(never)]
fn small(n: u64) -> u64 {
    let room = [n; 9];
    // C's functions run below this frame, in the reserve if the limit is near.
    write_nowhere();
    let _ = std::env::current_dir();
    let below = small(n + 1);
    below ^ room[(n % 9) as usize]
}
// Goes down by `frames` large frames, and then by small ones.
#[inline(never)]
fn mixed(frames: u64) -> u64 {
    if frames == 0 { return small(0); }
    let room = MaybeUninit::<[u8; 40_000_000]>::uninit();
    let place = &room as *const _ as usize as u64;
    let below = mixed(frames - 1);
    below ^ place
}
fn write_nowhere() {
    use std::io::Write;
    std::fs::OpenOptions::new().write(true).open("/dev/null").unwrap().write_all(b"x").unwrap();
}
fn main() {
    let which = std::env::args().nth(1).unwrap();
    let size = std::env::args().nth(2).map_or(0, |it| it.parse::<usize>().unwrap());
    let on_a_thread = |work: fn() -> u64| std::thread::Builder::new().stack_size(size).spawn(work).unwrap().join().unwrap();
    let found = match which.as_str() {
        "large" => large(0),
        "mixed" => mixed(size as u64),
        "thread" => on_a_thread(|| small(0)),
        "large thread" => on_a_thread(|| large(0)),
        "one after another" => {
            let mut sum = 0;
            for i in 0..size as u64 { sum += std::thread::spawn(move || i % 7).join().unwrap(); }
            sum
        }
        _ => on_a_thread(|| { write_nowhere(); 5 }),
    };
    println!("{found}");
}
'''

def stacks():
    # A stack that is full ends the program with SIGTRAP, wherever that happens. A fault would give SIGSEGV or SIGBUS.
    for level in ('baseline', 'dev', 'o3'):
        program = build('stacks', STACKS, level)
        for arguments in [('large',), ('mixed', '106'), ('large thread', str(1 << 30))] + [('thread', str(100_000 + 1040 * i)) for i in range(24)]:
            found = run(program, *arguments)
            check(found == (-signal.SIGTRAP, '', ''), 'a full stack at %s, %r: %r' % (level, arguments, found))
    program = build('stacks', STACKS)
    # A size that no address space has is refused.
    for size in (1 << 48, (1 << 64) - 150_000, (1 << 64) - 1):
        found = run(program, 'write', str(size))
        check(found[0] == -signal.SIGILL and 'code: 35' in found[2], 'a stack of %d bytes: %r' % (size, found))
    check(run(program, 'write', '1') == (0, '5\n', ''), 'a small stack')
    # std gives a thread at least 64 KiB, with 128 KiB below that for C's functions.
    # The library's `write` uses most of these.
    found = run(with_library(program), 'write', str(1 << 30), LARGEST=str(1 << 29))
    check(found[0] == -signal.SIGILL and 'code: 35' in found[2], 'no memory for a thread: %r' % (found,))
    found = run(with_library(program), 'write', '1', DEEP='200000')
    check(found == (0, '5\n', ''), 'the reserve below a stack: %r' % (found,))
    # Threads leave nothing behind, neither ours nor of libpthread.
    count = 6000
    it = subprocess.Popen([program, 'one after another', str(count)], stdout=subprocess.PIPE, text=True)
    out = it.stdout.read()
    _, status, usage = os.wait4(it.pid, 0)
    it.returncode = status
    check((status, out) == (0, '%d\n' % sum(i % 7 for i in range(count))), 'threads one after another: %r' % ((status, out),))
    check(usage.ru_maxrss < 30 << 20, '%d threads one after another took %d bytes' % (count, usage.ru_maxrss))
    print('stacks: %d bytes for %d threads' % (usage.ru_maxrss, count))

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

cases = {it.__name__: it for it in [form, model, shapes, headers, hashes, changed, moved, failures, stacks, runs]}
for name in sys.argv[1:] or cases:
    cases[name]()
subprocess.run(['rm', '-r', folder])
print('%d are wrong' % len(wrong))
sys.exit(1 if wrong else 0)
