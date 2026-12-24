#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Compares builds of the ray tracer's //examples/ray_tracer/demo on macOS, each given as NAME=PATH.
#
#   tracer-scenes.py check FOLDER NAME=PATH..     the first build's output is what the others have to give
#   tracer-scenes.py measure RESULTS NAME=PATH..  times, as a table; RESULTS gets every run as JSON
#
# A task is PART/SCENE/WIDTHxHEIGHT/THREADS. PART is `fast` or `plain`, the two renderers, or `save`, which makes a scene,
# checks it and writes it as a file, as `fast` and `plain` do before they render. THREADS is how many may run at a
# time (few-threads.c), or `all`: `fast` has 256 threads and the system shares its cores out among them.
#
# Options: --tasks A,B,..   (else the lists below)
#          --rounds 5       `measure` runs each task this often with each build, in an order that changes
#          --once NAME      `measure` runs that build in the first round only, for one that is very slow
#          --load 4         `measure` waits before each run until the load average is below this,
#          --wait 0         but no longer than this many seconds
#
# `check` keeps each output in FOLDER, with its time, and doesn't make it again unless the program is newer.
# `measure` runs one process at a time, and also compares the pictures. For each run it records the time, the
# processor time of all threads, and the instructions and cycles that macOS counted for the process.

import ctypes, json, os, random, subprocess, sys, tempfile, time

SCENES = ['stairs', 'town', 'desk', 'room', 'hall']
CHECKED = ['%s/%s/160x90/6' % (part, scene) for scene in SCENES for part in ('save', 'fast')] + [
    'plain/stairs/160x90/1', 'plain/town/16x9/1']
MEASURED = ['fast/%s/160x90/all' % it for it in SCENES] + ['%s/%s/160x90/1' % (part, it) for it in SCENES for part in ('save', 'fast')] + [
    'plain/stairs/64x36/1']

here = os.path.dirname(os.path.realpath(__file__))
system = ctypes.CDLL(None)

# The counters of a process that has ended, which are gone once it is reaped. See <sys/resource.h>, rusage_info_v6.
# "Fast" cores are those of `sysctl hw.perflevel0`, which an M5 calls Super.
def counters(process):
    P_PID, WEXITED, WNOWAIT, RUSAGE_INFO_V6 = 1, 4, 0x20, 6
    if system.waitid(P_PID, process, (ctypes.c_uint64 * 32)(), WEXITED | WNOWAIT):
        raise SystemExit('error: waitid failed')
    words = (ctypes.c_uint64 * 128)()
    if system.proc_pid_rusage(process, RUSAGE_INFO_V6, words):
        raise SystemExit('error: proc_pid_rusage failed')
    return {'instructions': words[31], 'cycles': words[32], 'fast_cycles': words[41]}

# Waits until the load of the last minute is below the limit, or for this many seconds. Says how high it is.
def wait_for_quiet(limit, seconds):
    end = time.monotonic() + seconds
    while os.getloadavg()[0] > limit and time.monotonic() < end:
        time.sleep(5)

def run(library, program, task, output):
    part, scene, size, threads = task.split('/')
    environment = dict(os.environ)
    if threads != 'all':
        environment.update({'THREADS_AT_ONCE': threads, 'DYLD_INSERT_LIBRARIES': library})
    load, begun = os.getloadavg()[0], time.monotonic()
    with open(output, 'wb') as out:
        process = subprocess.Popen([program, part, scene] + size.split('x'), stdout=out, env=environment)
        result = counters(process.pid)
        result['seconds'] = time.monotonic() - begun
        _, status, usage = os.wait4(process.pid, 0)
    process.returncode = status
    if status:
        raise SystemExit('error: %s %s ended with status %d' % (program, task, status))
    result.update({'processor_seconds': usage.ru_utime + usage.ru_stime, 'load_before': load})
    return result

def compare(expected, found):
    if len(expected) != len(found):
        return '%d and %d bytes' % (len(expected), len(found))
    if expected == found:
        return ''
    gaps = [abs(a - b) for a, b in zip(expected, found) if a != b]
    return '%d of %d bytes differ, by up to %d' % (len(gaps), len(expected), max(gaps))

def contents(path):
    with open(path, 'rb') as file:
        return file.read()

def check(library, folder, builds, tasks):
    os.makedirs(folder, exist_ok=True)
    first, failures = next(iter(builds)), 0
    for task in tasks:
        outputs = []
        for name, path in builds.items():
            # The number of threads isn't part of the name, since the output may not depend on it.
            stem = os.path.join(folder, '-'.join(task.split('/')[:3] + [name]))
            if not os.path.exists(stem + '.json') or os.path.getmtime(stem + '.json') < os.path.getmtime(path):
                result = run(library, path, task, stem)
                with open(stem + '.json', 'w') as out:
                    json.dump(dict(result, threads=task.split('/')[3]), out)
            outputs.append(stem)
        for name, output in list(zip(builds, outputs))[1:]:
            difference = compare(contents(outputs[0]), contents(output))
            failures += difference != ''
            print('%-24s %s: %s' % (task.rpartition('/')[0], name, difference or 'the same as ' + first), flush=True)
    print('%d differences' % failures)
    return failures

def measure(library, results, builds, tasks, rounds, once, limit, seconds):
    runs, pictures, order = {task: {name: [] for name in builds} for task in tasks}, {}, random.Random(2)
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
        for turn in range(rounds):
            todo = [(name, task) for name in builds for task in tasks if turn == 0 or name not in once]
            order.shuffle(todo)
            for name, task in todo:
                wait_for_quiet(limit, seconds)
                output = os.devnull if task.startswith('save/') else os.path.join(folder, 'picture')
                runs[task][name].append(run(library, builds[name], task, output))
                if output != os.devnull:
                    picture = contents(output)
                    difference = compare(pictures.setdefault(task.rpartition('/')[0], picture), picture)
                    if difference:
                        print('DIFFERENT %s %s: %s' % (name, task, difference), flush=True)
                with open(results, 'w') as out:
                    json.dump(runs, out, indent=1)
            print('round %d of %d is done' % (turn + 1, rounds), file=sys.stderr, flush=True)
    show(runs)

def show(runs):
    print('%-26s %-20s %5s %10s %10s %10s %12s %10s %6s %6s' % (
        'task', 'build', 'runs', 'least s', 'median s', 'CPU s', 'G instr.', 'G cycles', 'fast %', 'load'))
    for task, of_builds in runs.items():
        for name, of_build in of_builds.items():
            column = lambda key: sorted(it[key] for it in of_build)
            print('%-26s %-20s %5d %10.3f %10.3f %10.3f %12.2f %10.2f %6.0f %6.1f' % (
                task, name, len(of_build), column('seconds')[0], column('seconds')[len(of_build) // 2],
                column('processor_seconds')[0], column('instructions')[0] / 1e9, column('cycles')[0] / 1e9,
                100 * sum(column('fast_cycles')) / sum(column('cycles')), column('load_before')[-1]))

def main():
    words, options, named = sys.argv[1:], {'--tasks': '', '--rounds': '5', '--once': '', '--load': '4', '--wait': '0'}, []
    while words:
        word = words.pop(0)
        if word in options and words:
            options[word] = words.pop(0)
        else:
            named.append(word)
    if len(named) == 2 and named[0] == 'show':
        with open(named[1]) as file:
            return show(json.load(file))
    if len(named) < 3 or named[0] not in ('check', 'measure') or not all('=' in it for it in named[2:]):
        sys.exit('usage: tracer-scenes.py check FOLDER NAME=PATH.. | measure RESULTS NAME=PATH.. | show RESULTS')
    builds = {name: os.path.realpath(path) for name, _, path in (it.partition('=') for it in named[2:])}
    tasks = [it for it in options['--tasks'].split(',') if it]
    with tempfile.TemporaryDirectory() as work:
        library = os.path.join(work, 'few-threads.dylib')
        subprocess.run(['clang', '-O2', '-dynamiclib', os.path.join(here, 'few-threads.c'), '-o', library], check=True)
        if named[0] == 'check':
            sys.exit(1 if check(library, named[1], builds, tasks or CHECKED) else 0)
        measure(library, named[1], builds, tasks or MEASURED, int(options['--rounds']), options['--once'].split(','),
                float(options['--load']), float(options['--wait']))

main()
