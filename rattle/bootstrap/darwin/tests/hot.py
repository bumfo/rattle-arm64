#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# hot.py [-f COUNT] PROGRAM [ARG..]: runs a program, and prints which of its functions take the most time, and the instructions
# around the places where the first COUNT of them (by default 6) spend it, with the number of samples at each.
#
# A Rattle program has no symbols. If O3 wrote it, the compiler can leave what this needs to tell its functions apart
# (see a64_back/src/debug.rt). Build it twice, once with RATTLE_A64_DUMP=FOLDER, and once with RATTLE_A64_ONLY=0-0 and the notes on the
# standard error in a file NAMES. Then set DUMPS=FOLDER and NAMES here. Otherwise a function is what lies between two returns.

import bisect, collections, os, re, struct, subprocess, sys, tempfile

HEADER = 0x100000000  # Where the program's header is before it is loaded.
RETURN, ADRP, ADD = 0xd65f03c0, 0x90000000, 0x91000000
AROUND = 12           # So many instructions are printed on each side of a hot one.
KEY = 3               # A function is looked up by this many of its words.

words, count = sys.argv[1:], 6
if words[:1] == ['-f']:
    count, words = int(words[1]), words[2:]
if not words:
    sys.exit('usage: hot.py [-f COUNT] PROGRAM [ARG..]')
here = os.path.dirname(os.path.realpath(__file__))

def output_of(command):
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout

# How often the program was at each address, as the linker counts them.
def samples(work):
    library, found = os.path.join(work, 'hot.dylib'), os.path.join(work, 'samples')
    subprocess.run(['clang', '-O2', '-dynamiclib', os.path.join(here, 'hot.c'), '-o', library], check=True)
    subprocess.run(words, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env=dict(os.environ, DYLD_INSERT_LIBRARIES=library, HOT_SAMPLES=found))
    with open(found, 'rb') as file:
        base, size = struct.unpack('<QQ', file.read(16))
        return collections.Counter(it - base + HEADER for it in struct.unpack('<%dQ' % size, file.read(8 * size)))

class Program:
    def __init__(self, path):
        self.data = open(path, 'rb').read()
        fields = r'segname \S+\n\s+vmaddr (\S+)\n\s+vmsize \S+\n\s+fileoff (\d+)\n\s+filesize (\d+)'
        self.segments = [(int(at, 16), int(offset), int(size)) for at, offset, size in re.findall(fields, output_of(['otool', '-l', path]))]

    # The word at an address, or None.
    def word(self, address):
        for at, offset, size in self.segments:
            if at <= address < at + size:
                return struct.unpack_from('<I', self.data, offset + address - at)[0]

    # The first and last address of what lies between two returns.
    def between_returns(self, address):
        first = last = address
        while self.word(first - 4) not in (None, 0, RETURN):
            first -= 4
        while self.word(last) not in (None, 0, RETURN):
            last += 4
        return first, last

# The functions in DUMPS: their words, and the numbers of those that the linker fills in.
class Dumps:
    def __init__(self, folder, names):
        self.functions, self.index = {}, collections.defaultdict(list)
        self.names = {it: name for name, it in re.findall(r'`([^`]*)` is left to the baseline generator \(.*leaves out (\d+)\)', names)}
        for name in os.listdir(folder) if folder else []:
            data = open(os.path.join(folder, name), 'rb').read()
            own = struct.unpack('<%dI' % (len(data) // 4), data[:len(data) // 4 * 4])
            filled = set()
            for i, word in enumerate(own):
                if word & 0x9f000000 == ADRP:
                    filled |= {i, i + 1}
                    # x16 = the start of a page, and two parts of the distance from there.
                    if i + 2 < len(own) and word & 31 == 16 and own[i + 1] == ADD | 16 << 5 | 16:
                        filled.add(i + 2)
            self.functions[name] = own, filled
            for i in range(len(own) - KEY + 1):
                if not filled & set(range(i, i + KEY)):
                    self.index[own[i:i + KEY]].append((name, i))

    # The longest function that lies at an address: its first and last address and its name.
    def find(self, program, address):
        for near in sorted(range(-40, 40), key=abs):
            at, best = address + 4 * near, None
            for name, i in self.index.get(tuple(program.word(at + 4 * k) for k in range(KEY)), []):
                own, filled = self.functions[name]
                first, last = at - 4 * i, at - 4 * i + 4 * (len(own) - 1)
                if first <= address <= last and (not best or last - first > best[1] - best[0]):
                    if all(k in filled or program.word(first + 4 * k) == word for k, word in enumerate(own)):
                        best = first, last, '%s %s' % (name, self.names.get(name, ''))
            if best:
                return best

def disassembly(program, first, last, work):
    source = os.path.join(work, 'words.s')
    with open(source, 'w') as file:
        file.writelines('.long 0x%x\n' % program.word(at) for at in range(first, last + 4, 4))
    subprocess.run(['clang', '-c', source, '-o', source + '.o'], check=True)
    lines = re.findall(r'^[0-9a-f]{8,16}\s+(.*)$', output_of(['otool', '-tv', source + '.o']), re.M)
    return [line.replace('\t', ' ') for line in lines]

with tempfile.TemporaryDirectory() as work:
    found, program = samples(work), Program(words[0])
    total = sum(found.values())
    own = {at: size for at, size in found.items() if program.word(at) is not None}
    names = os.environ.get('NAMES')
    dumps = Dumps(os.environ.get('DUMPS'), open(names).read() if names else '')
    print('%d samples, %d of them in the program' % (total, sum(own.values())))

    functions, times = [], collections.Counter()
    for at, size in sorted(own.items(), key=lambda it: -it[1]):
        it = next((it for it in functions if it[0] <= at <= it[1]), None)
        if not it:
            it = dumps.find(program, at) or (*program.between_returns(at), '?')
            functions.append(it)
        times[it] += size
    for (first, last, name), size in times.most_common(2 * count):
        print('%5.1f%%  %6d instructions  %s' % (100 * size / total, (last - first) // 4 + 1, name))
    for (first, last, name), size in times.most_common(count):
        print('\n=== %.1f%% %s' % (100 * size / total, name))
        lines = disassembly(program, first, last, work)
        hot = sorted(at for at, size_here in own.items() if first <= at <= last and size_here >= max(1, size * 0.004))
        before = None
        for at in range(first, last + 4, 4):
            i = bisect.bisect_left(hot, at - 4 * AROUND)
            if i == len(hot) or hot[i] > at + 4 * AROUND:
                continue
            if before is not None and before != at - 4:
                print('        ...')
            before = at
            print('%6s %6x  %s' % (own.get(at, ''), at - first, lines[(at - first) // 4]))
