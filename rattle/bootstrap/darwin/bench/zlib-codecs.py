#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Compares builds of the zlib show case's driver, each given as NAME=PATH.
#
#   zlib-codecs.py check DATA NAME=PATH..            the first build's output is what the others have to give
#   zlib-codecs.py measure DATA RESULTS NAME=PATH..  speeds, as a table; RESULTS gets each file's times as JSON
#
# Options: --levels 1,3,6,9   --rounds 5   --files a,b,c (of DATA; else the lists below)   --no-same NAME (`measure`
# doesn't expect that build's compressed output to be as long as the first one's)   --once NAME (`measure` runs that
# build in the first round only, for one that is very slow)
#
# `check` compresses each file at each level with each build, and compares the bytes. Then each build decompresses the
# output of each other one, and Python's zlib does as well, and the result has to be the file.
#
# `measure` runs one process at a time. The driver times each call itself, without reading or writing. A process gets
# the first file 3 times to warm up, then each file once. In a round, each build runs each task once, in an order that
# changes from round to round, and a file's time is its least in all rounds. A speed is the sum of the files' sizes
# over the sum of their times. Every build decompresses the same streams, which the first build makes at level 6.

import json, os, random, subprocess, sys, tempfile, zlib

CHECKED = ['canterbury/' + it for it in (
    'alice29.txt', 'asyoulik.txt', 'cp.html', 'fields.c', 'grammar.lsp', 'kennedy.xls', 'lcet10.txt', 'plrabn12.txt',
    'ptt5', 'sum', 'xargs.1')] + [
    'silesia/dickens', 'silesia/mr', 'silesia/ooffice', 'silesia/osdb', 'silesia/reymont', 'silesia/sao', 'silesia/xml',
    'silesia/x-ray', 'silesia/nci', 'silesia/samba', 'packed/reymont.zip', 'held-out/web-vue.js',
    'held-out/web-onnxruntime.wasm']
MEASURED = [
    'canterbury/alice29.txt', 'canterbury/kennedy.xls', 'canterbury/ptt5', 'silesia/dickens', 'silesia/mr',
    'silesia/ooffice', 'silesia/osdb', 'silesia/reymont', 'silesia/sao', 'silesia/xml', 'silesia/x-ray',
    'packed/reymont.zip', 'held-out/web-plotly.js', 'held-out/web-onnxruntime.wasm']

def run(program, task, level, files, keep=True):
    command = [program, task, str(level)]
    for file in files:
        command += [str(os.path.getsize(file)), file]
    if keep:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    else:
        done = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if done.returncode:
        raise SystemExit('error: %s gave %d: %s' % (' '.join(command[:5]), done.returncode, done.stderr.decode()[-500:]))
    calls = [tuple(map(int, line.split())) for line in done.stderr.decode().splitlines()]
    if len(calls) != len(files):
        raise SystemExit('error: %s timed %d of %d files' % (program, len(calls), len(files)))
    return calls, done.stdout

def made_files(folder):
    chosen = random.Random(1)
    made = {
        'empty': b'', 'one-byte': b'a', 'zeros': bytes(3 << 20), 'random-64k': chosen.getrandbits(8 << 16).to_bytes(1 << 16, 'little'),
        'random-2m': chosen.getrandbits(8 << 21).to_bytes(1 << 21, 'little'),
        'few-symbols': bytes(chosen.choice(b'abcd') for _ in range(1500000)),
    }
    for name, data in made.items():
        with open(os.path.join(folder, name), 'wb') as out:
            out.write(data)
    return [os.path.join(folder, name) for name in made]

def check(data, builds, levels, names):
    first, failures, compared, decoded = next(iter(builds)), 0, 0, 0
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
        files = [os.path.join(data, it) for it in names] + made_files(folder)
        for file in files:
            original = open(file, 'rb').read()
            sizes = []
            for level in levels:
                streams = {name: run(path, 'compress-zlib', level, [file])[1] for name, path in builds.items()}
                sizes.append(len(streams[first]))
                for name, stream in streams.items():
                    if name != first:
                        compared += 1
                        if stream != streams[first]:
                            failures += 1
                            print('DIFFERENT %s level %d: %s gave %d bytes, %s %d' % (file, level, first, len(streams[first]), name, len(stream)))
                    if zlib.decompress(stream) != original:
                        failures += 1
                        print("WRONG for Python's zlib: %s level %d by %s" % (file, level, name))
                    packed = os.path.join(folder, 'packed')
                    with open(packed, 'wb') as out:
                        out.write(stream)
                    for reader, path in builds.items():
                        decoded += 1
                        if run(path, 'decompress-zlib', 0, [packed])[1] != original:
                            failures += 1
                            print('WRONG for %s: %s level %d by %s' % (reader, file, level, name))
            name = os.path.basename(file) if file.startswith(folder) else os.path.relpath(file, data)
            print('%-34s %9d ->%s' % (name, len(original), ''.join(' %9d' % it for it in sizes)), flush=True)
    print('%d files, levels %s: %d outputs compared with those of %s, %d decompressed and compared, %d failures' % (
        len(files), levels, compared, first, decoded, failures))
    return failures

def measure(data, results, builds, levels, names, rounds, other, once):
    first, files = next(iter(builds)), [os.path.join(data, it) for it in names]
    warm = [files[0]] * 3
    best, written, order = {}, {}, random.Random(2)
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
        streams = []
        for number, file in enumerate(files):
            streams.append(os.path.join(folder, str(number)))
            with open(streams[-1], 'wb') as out:
                out.write(run(builds[first], 'compress-zlib', 6, [file])[1])
        tasks = [('compress-zlib', level, files) for level in levels] + [('decompress-zlib', 0, streams)]
        for turn in range(rounds):
            todo = [(name, task) for name in builds for task in tasks if turn == 0 or name not in once]
            order.shuffle(todo)
            for name, (task, level, inputs) in todo:
                calls, _ = run(builds[name], task, level, [inputs[0]] * len(warm) + inputs, keep=False)
                calls = calls[len(warm):]
                key = '%s %s %d' % (name, task, level)
                times = best.setdefault(key, [time for time, _ in calls])
                best[key] = [min(pair) for pair in zip(times, (time for time, _ in calls))]
                written[key] = [length for _, length in calls]
                same = written.get('%s %s %d' % (first, task, level))
                if same and name not in other and written[key] != same:
                    raise SystemExit('error: %s wrote other lengths than %s: %s %d' % (name, first, task, level))
            print('round %d of %d is done' % (turn + 1, rounds), file=sys.stderr, flush=True)
    sizes = [os.path.getsize(file) for file in files]
    with open(results, 'w') as out:
        json.dump({'files': names, 'sizes': sizes, 'nanoseconds': best, 'written': written}, out, indent=1)
    print('%d files, %d bytes. Speeds in MB/s of the uncompressed data, by total time' % (len(files), sum(sizes)))
    print('%-20s' % '' + ''.join('%22s' % name for name in builds))
    for task, level, _ in tasks:
        line = '%-20s' % (task.split('-')[0] + (' level %d' % level if task.startswith('compress') else ''))
        for name in builds:
            line += '%22.1f' % (sum(sizes) * 1000 / sum(best['%s %s %d' % (name, task, level)]))
        print(line)

def main():
    words, options, named = sys.argv[1:], {'--levels': '1,3,6,9', '--rounds': '5', '--files': '', '--no-same': '', '--once': ''}, []
    while words:
        word = words.pop(0)
        if word in options and words:
            options[word] = words.pop(0)
        else:
            named.append(word)
    task = named.pop(0) if named else ''
    if (task, len(named) >= 2) not in (('check', True), ('measure', True)):
        sys.exit('usage: zlib-codecs.py check DATA NAME=PATH.. | measure DATA RESULTS NAME=PATH..')
    data, results = named.pop(0), named.pop(0) if task == 'measure' else ''
    builds = dict(word.split('=', 1) for word in named)
    levels, chosen = [int(it) for it in options['--levels'].split(',')], [it for it in options['--files'].split(',') if it]
    if task == 'check':
        sys.exit(1 if check(data, builds, levels, chosen or CHECKED) else 0)
    measure(data, results, builds, levels, chosen or MEASURED, int(options['--rounds']), options['--no-same'].split(','), options['--once'].split(','))

main()
