#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# damaged-proofs.py WORK COUNT [SEED]: gives antt-core COUNT proofs with one flipped bit each.
#
# WORK is prove.py's work folder, in which `prove.py --caches` has proved library/global. Each flip is in what a checked
# file says of its items, and the file's checksum is repaired, so only the kernels and the reader of the format are left
# to refuse it. A flip can be harmless, so an accepted one is shown and is no failure by itself. Case 0 has no flip and
# has to pass. The same SEED makes the same flips, so the lists of two machines, or of two builds of AnTT, can be
# compared: a line has the case, the file, the byte, the bit, the status and what antt-core says first.
#
# ANTT_CORE is the program, KERNEL which kernels run (new, proved or both), and JOBS how many cases run at once.

import os, random, shutil, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

CRATE = 'library/global/global.theorem.cache'
BELOW = ['bazel/checked_logic.checked', 'library/core/core.contracts.cache', 'library/global/global.contracts.cache']
LIMITS = ('--step-limit 400000000000 --memory-limit 256GiB --arena-nodes 4000000000 --allow-native-ext nat,char,string '
          '--allow-axioms Prim.Axiom.lem,Prim.Axiom.ac').split()

# ---- XXH64, with a seed of 0

MASK = (1 << 64) - 1
P1, P2, P3, P4, P5 = 11400714785074694791, 14029467366897019727, 1609587929392839161, 9650029242287828579, 2870177450012600261

def turn(it, by):
    return (it << by | it >> (64 - by)) & MASK

def mix(sum, word):
    return turn((sum + word * P2) & MASK, 31) * P1 & MASK

def xxh64(data):
    size, at, sum = len(data), 0, P5
    if size >= 32:
        lanes = [(P1 + P2) & MASK, P2, 0, -P1 & MASK]
        for words in struct.iter_unpack('<4Q', data[:size // 32 * 32]):
            lanes = [mix(lane, word) for lane, word in zip(lanes, words)]
        at = size // 32 * 32
        sum = (turn(lanes[0], 1) + turn(lanes[1], 7) + turn(lanes[2], 12) + turn(lanes[3], 18)) & MASK
        for lane in lanes:
            sum = ((sum ^ mix(0, lane)) * P1 + P4) & MASK
    sum = (sum + size) & MASK
    while at + 8 <= size:
        sum = (turn(sum ^ mix(0, struct.unpack_from('<Q', data, at)[0]), 27) * P1 + P4) & MASK
        at += 8
    if at + 4 <= size:
        sum = (turn(sum ^ struct.unpack_from('<I', data, at)[0] * P1 & MASK, 23) * P2 + P3) & MASK
        at += 4
    for byte in data[at:]:
        sum = turn(sum ^ byte * P5 & MASK, 11) * P1 & MASK
    sum = (sum ^ sum >> 33) * P2 & MASK
    sum = (sum ^ sum >> 29) * P3 & MASK
    return sum ^ sum >> 32

# ---- A checked file, as antt/crates/antt-core/src/files.rs reads it

# The lines of its head, with where each begins and ends, and where its items begin and end.
def parts_of(data):
    at, lines = 0, {}
    while 'body' not in lines:
        end = data.index(b'\n', at) + 1
        key, _, value = data[at + 4:end - 1].decode().partition(' ')
        lines.setdefault(key, (value, at, end))
        at = end
    complete = lines['reads'][0].split(' ')
    reads = len(data) - (int(complete[2]) if complete[0] == 'complete' else 0)
    shows = reads - int(lines['shows'][0])
    return lines, at, shows - (0 if 'part' in lines else int(lines['directory'][0])), shows, reads

def checksum_line(data):
    lines, _, _, shows, reads = parts_of(data)
    _, begins, ends = lines['digest']
    return begins, ends, b'--@ digest xxh64:%016x\n' % xxh64(data[:begins] + data[ends:shows] + data[reads:])

def flip(path, at, bit):
    data = bytearray(open(path, 'rb').read())
    data[at] ^= 1 << bit
    begins, ends, line = checksum_line(bytes(data))
    data[begins:ends] = line
    with open(path, 'wb') as f:
        f.write(data)

def run(case):
    number, file, at, bit = case
    cache = os.path.join(top, '%d.cache' % number)
    shutil.copytree(os.path.join(work, CRATE), cache)
    if file:
        flip(os.path.join(cache, file), at, bit)
    done = subprocess.run([core, '--kernel', os.environ.get('KERNEL', 'both'), '-j', '4', *LIMITS, *[os.path.join(work, it) for it in BELOW], cache],
                          capture_output=True, text=True)
    shutil.rmtree(cache)
    lines = [line for line in (done.stderr + done.stdout).replace(top + '/', '').splitlines() if line.strip()]
    said = lines[0] if done.returncode else lines[-1]
    return number, done.returncode, '\t'.join(map(str, [number, file, at, bit, done.returncode, said[:300]]))

work, count = os.path.realpath(sys.argv[1]), int(sys.argv[2])
core = os.path.realpath(os.environ.get('ANTT_CORE') or os.path.join(os.path.dirname(__file__), '../../../build/cargo/release/antt-core'))
chance = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 0)

files = []
for name in sorted(os.listdir(os.path.join(work, CRATE))):
    data = open(os.path.join(work, CRATE, name), 'rb').read() if name.endswith('.oantt') else b''
    if b'\n--@ body ' in data:
        begins, ends, line = checksum_line(data)
        if data[begins:ends] != line:
            sys.exit('error: the checksum of %s is made in some other way' % name)
        files.append((name, *parts_of(data)[1:3]))
cases = [(0, '', 0, 0)]
for number in range(1, count + 1):
    name, begins, ends = chance.choices(files, [ends - begins for _, begins, ends in files])[0]
    cases.append((number, name, chance.randrange(begins, ends), chance.randrange(8)))

top = tempfile.mkdtemp(prefix='damaged-')
refused, is_right = 0, True
try:
    with ThreadPoolExecutor(int(os.environ.get('JOBS', 3))) as pool:
        for number, status, line in pool.map(run, cases):
            print(line, flush=True)
            # 1: a kernel or the reader refuses it. Any other status is a limit or a fault.
            is_right = is_right and status in ([0, 1] if number else [0])
            refused += status == 1
finally:
    shutil.rmtree(top, ignore_errors=True)
print('%d of %d damaged proofs were refused%s' % (refused, count, '' if is_right else ', and a status is WRONG'))
sys.exit(not is_right)
