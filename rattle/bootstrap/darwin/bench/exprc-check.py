#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# exprc-check.py [--random N] PROGRAM PROGRAM..: gives builds of //examples/exprc/cli the same inputs, and compares what
# they write to both outputs, and their status, with those of the first one. The inputs are edge cases, some of which it
# has to refuse, and N random expressions (by default 500), of which a third get a random change. It doesn't run the
# x86-64 Linux programs that they write.

import random, subprocess, sys

EDGES = [
    '', ' ', '\n', '1', '1\n', '-1', '+1', '0', '-0', '007', '1 2 add 7 mul neg', '1 not', 'neg', 'add', '1 add', '1 2', '1 2 add add',
    '9223372036854775807', '9223372036854775808', '-9223372036854775808', '-9223372036854775809', '2147483647', '2147483648',
    '-2147483648', '-2147483649', '4294967295', '4294967296', '1 2 sub', '1 2 mul', '1 2 and', '1 2 or', '1 2 xor', '1 2 ADD', '1\t2\r\nadd',
    '1 2 add\0', '1.5', '0x10', '--1', '-', '+', '1 2 addx', '\u0661', '1 2\u00a0add', ' 1  2   add ', '99999999999999999999999999',
    ' '.join(['1'] + ['neg'] * 5000), ' '.join(['1'] * 5000 + ['add'] * 4999), ' '.join(['1'] + ['2 xor'] * 5000), '7' * 5000, 'x' * 4096, ' ' * 4097 + '5',
]

def expression(chosen, words):
    out, depth = [], 0
    while len(out) + depth < words or depth != 1:
        if depth >= 2 and (len(out) + depth >= words or chosen.random() < 0.4):
            out.append(chosen.choice(('add', 'sub', 'mul', 'and', 'or', 'xor')))
            depth -= 1
        elif depth >= 1 and chosen.random() < 0.3:
            out.append(chosen.choice(('neg', 'not')))
        else:
            out.append(str(chosen.choice((1, -1)) * chosen.getrandbits(chosen.randrange(64))))
            depth += 1
    return chosen.choice((' ', '\n', '  ', '\t')).join(out)

def changed(chosen, text):
    at, end = sorted(chosen.randrange(len(text) + 1) for _ in range(2))
    return text[:at] + chosen.choice(('', ' ', '1', 'add', 'neg ', '-')) + text[min(end, at + 3):]

def main():
    words, count = sys.argv[1:], 500
    if len(words) >= 2 and words[0] == '--random':
        count, words = int(words[1]), words[2:]
    if len(words) < 2:
        sys.exit('usage: exprc-check.py [--random N] PROGRAM PROGRAM..')
    chosen, inputs = random.Random(3), [it.encode() for it in EDGES]
    for index in range(count):
        text = expression(chosen, chosen.choice((1, 3, 10, 100, 1000)))
        inputs.append((changed(chosen, text) if index % 3 == 0 else text).encode())
    failures, statuses, written = 0, {}, 0
    for text in inputs:
        results = []
        for program in words:
            done = subprocess.run([program], input=text, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            results.append((done.returncode, done.stdout, done.stderr))
        statuses[results[0][0]] = statuses.get(results[0][0], 0) + 1
        written += len(results[0][1])
        for program, result in zip(words[1:], results[1:]):
            if result != results[0]:
                failures += 1
                print('DIFFERENT %s for %r: status %d and %d, %d and %d bytes' % (
                    program, text[:80], results[0][0], result[0], len(results[0][1]), len(result[1])))
    print('%d inputs, %d bytes written, how many ended with each status: %s. %d differences' % (len(inputs), written, statuses, failures))
    sys.exit(1 if failures else 0)

main()
