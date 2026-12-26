#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# run.py [OPTION..]: builds the benchmarks with Rattle and with rustc (LLVM -O3) from one source, checks that both give
# the same output, runs them in turns, and prints Rattle's time over LLVM's. 1.0 or less meets the goal.
#
# LLVM doesn't test integers for overflow, as rustc -O3 doesn't. Rattle does in crates of the Rust dialect. A program
# that has such crates is measured a second time with rustc's tests in the same crates (LLVM with checks).
#
#   --level LEVEL     baseline (the default), dev or o3, for build-target.py
#   --rattle PATH     the compiler: by default RATTLE from the environment, or the tree's build/rattle
#   --library DIR     the library's files, by default the tree's build/stage2
#   --side NAME=LEVEL[,RATTLE[,LIBRARY[,TREE]]]   a Rattle build to compare, in place of the three options above. It can
#                     be given many times, as for an old and a new compiler. The ratios are always over LLVM's. With TREE,
#                     another folder `rattle`, its sources and scripts make the program, as an old compiler may need its
#                     own. The small programs of bench/programs are this script's on each side, and the held-out ones
#                     need TREE's build/held-out
#   --only NAMES      benchmarks or groups, with commas between them. A name also takes in those that start with it
#   --quick           smaller inputs and fewer runs: under a minute, once all is built
#   --runs N          runs of each side, by default 10 (5 with --quick). A slow side stops earlier, see --seconds
#   --seconds S       once a side has run this long on one row, and 3 times (once with --quick), it stops (8 and 1)
#   --csv FILE        adds the results to FILE, with the columns of raw.csv; WORK/results.csv by default
#   --work DIR        keeps the builds, inputs and results, by default the tree's build/bench. Builds of an unchanged
#                     compiler and source are used again
#   --data DIR        the public files of fetch-data.py, by default WORK/data. zlib needs them
#   --tree DIR        the folder `rattle` of a repository, by default the one that this script is in
#   --checks WHICH    `rattle` (the default) or `rust`, see to-rust.py
#   --heap WHICH      LLVM's programs allocate with Rattle's own heap, compiled by rustc too (`rattle`, the default), or
#                     with macOS's malloc (`system`). With malloc, LLVM's exprc takes about 1.35 times as long
#   --slow            at baseline too, runs the rows that are for dev and O3. One run of the largest then takes half an hour
#   --wait S          before a row, waits until a third or less of the fast cores is busy, up to this long in all, by
#                     default 300 (5 with --quick). After that it runs anyway, and marks the rows
#   --version TEXT    what the CSV calls the Rattle build, by default the side's name;  --machine TEXT
#   --list, --build   only lists the benchmarks, or only builds them
#
# RUSTC is rustc, a nightly one, such as "rustc +nightly-2026-08-15". Put the GNU tools first on PATH.
#
# A time is the processor time (user and system) of the whole process, so another program that takes the core away
# doesn't count. Every benchmark has one thread, or is held to one at a time (few-threads.c). macOS can't tie a process
# to a core. So for each run it also reads what share of the cycles was on the fast cores ("Super" on an M5), and
# repeats runs that were mostly elsewhere. Cycles and instructions are macOS's own counts for the process. Starting a
# process is part of each time, and takes 1.2 ms on an M5 Max. zlib's driver also fills 64 MiB before its first file, so
# there, a run with only empty files is subtracted. With --quick, LLVM's times are as short as 10 ms, so use full runs for
# a claim.

import argparse, csv, ctypes, hashlib, json, math, os, random, re, shutil, statistics, subprocess, sys, tempfile, threading, time

here = os.path.dirname(os.path.realpath(__file__))
PROGRAMS = '//' + os.path.join(here, 'programs')

# ---- The benchmarks. A row has the program's arguments, for a full and for a quick run.

ZLIB_FILES = ['canterbury/alice29.txt', 'canterbury/kennedy.xls', 'canterbury/ptt5', 'silesia/xml']

def zlib(task, level, repeats=1):
    def arguments(run, is_quick):
        files = [os.path.join(run.data, it) for it in (ZLIB_FILES[:3] if is_quick else ZLIB_FILES)]
        for file in files:
            if not os.path.exists(file):
                sys.exit('error: there is no %s. Get it with fetch-data.py, or name its folder with --data' % file)
        if task == 'decompress-zlib':
            files = [run.made('%s.%s.z' % (os.path.basename(it), run.benchmark.name), lambda out, it=it: subprocess.run(
                [run.programs['LLVM'], 'compress-zlib', '6', str(os.path.getsize(it)), it], stdout=out, stderr=subprocess.DEVNULL, check=True))
                for it in files]
        return [task, str(level)] + [word for it in files * repeats for word in (str(os.path.getsize(it)), it)]
    return arguments

def expression(words):
    def make(out):
        chosen, all_words, depth = random.Random(1), [], 0
        while len(all_words) + depth < words:
            kind = chosen.random()
            if depth >= 2 and kind < 0.42:
                all_words.append(chosen.choice(('add', 'sub', 'mul', 'and', 'or', 'xor')))
                depth -= 1
            elif depth >= 1 and kind < 0.5:
                all_words.append(chosen.choice(('neg', 'not')))
            else:
                all_words.append(str(chosen.choice((1, -1)) * chosen.getrandbits(chosen.choice((4, 8, 31, 63)))))
                depth += 1
        out.write(' '.join(all_words + ['add'] * (depth - 1)).encode() + b'\n')
    return make

# rattle_format rewrites its files, so each run gets new copies. Their lines have lost their indentation.
def sources(folders):
    def arguments(run, is_quick):
        folder, files = os.path.join(run.scratch, 'formatted'), []
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        for source in folders[:1] if is_quick else folders:
            for name in sorted(os.listdir(os.path.join(run.tree, source))):
                if name.endswith('.rt'):
                    with open(os.path.join(run.tree, source, name), encoding='utf-8') as file:
                        text = re.sub(r'(?m)^[ \t]+', '', file.read())
                    files.append(os.path.join(folder, '%s-%s' % (source.replace('/', '-'), name)))
                    with open(files[-1], 'w', encoding='utf-8') as file:
                        file.write(text)
        return files
    return arguments

def requests(run, is_quick):
    return ['bench', os.path.join(run.tree, 'build/held-out/gate/workload.txt'), '20' if is_quick else '400']

# The same call with two empty files, for what zlib's driver does before the first one
def zlib_start(task, level):
    def arguments(run, is_quick):
        empty = run.made('empty', lambda out: None)
        if task == 'decompress-zlib':
            empty = run.made('empty.%s.z' % run.benchmark.name, lambda out: subprocess.run(
                [run.programs['LLVM'], 'compress-zlib', '6', '1', empty], stdout=out, stderr=subprocess.DEVNULL, check=True))
        return [task, str(level), '1', empty, '1', empty]
    return arguments

# `start` has the arguments of a run that only starts up, whose time is subtracted. With `only` at 'baseline', a row is
# for that level, and with 'optimized' for the others, for which an input that baseline can bear is too short.
class Row:
    def __init__(self, name, full, quick, stdin=None, writes=False, start=None, only=None):
        self.name, self.full, self.quick, self.stdin, self.writes = name, full, quick, stdin, writes
        self.start, self.only = start, only

    def is_for(self, sides, options):
        if options.quick and self.quick is None:
            return False
        has_baseline = any(side.level == 'baseline' for side in sides)
        return self.only is None or (self.only == 'baseline') == (has_baseline and not options.slow)

class Benchmark:
    def __init__(self, name, group, label, rows, about, defines=(), one_thread=False):
        self.name, self.group, self.label, self.rows, self.about, self.defines = name, group, label, rows, about, defines
        self.one_thread = one_thread

ZLIB = '//examples/zlib/benchmark/drivers/rattle:driver'
ZLIB_ROWS = lambda: [Row(name, zlib(task, level, full), zlib(task, level, quick), start=zlib_start(task, level))
                     for name, task, level, full, quick in [('compress, level 1', 'compress-zlib', 1, 4, 3),
                                                            ('compress, level 6', 'compress-zlib', 6, 2, 2),
                                                            ('compress, level 9', 'compress-zlib', 9, 1, 1),
                                                            ('decompress', 'decompress-zlib', 0, 20, 12)]]
TRACER = '//examples/ray_tracer/demo'

def small(name, about, full, quick):
    return Benchmark(name, 'others', '%s:bench_%s' % (PROGRAMS, name), [Row('', [str(full)], [str(quick)])], about)

BENCHMARKS = [
    Benchmark('zlib-faster', 'show', ZLIB, ZLIB_ROWS(), 'the zlib show case, variant faster', ['variant=faster']),
    Benchmark('zlib-lean-zip', 'show', ZLIB, ZLIB_ROWS(), 'the zlib show case, variant lean-zip', ['variant=lean-zip']),
    Benchmark('tracer-fast', 'show', TRACER, [
        # Starting 256 threads takes the system 10 ms, which is a quarter of LLVM's time for a picture of 64x36.
        Row('small stairs', ['fast', 'stairs', '64', '36'], ['fast', 'stairs', '32', '18'], only='baseline'),
        Row('small town', ['fast', 'town', '64', '36'], ['fast', 'town', '32', '18'], only='baseline'),
        Row('stairs', ['fast', 'stairs', '320', '180'], ['fast', 'stairs', '160', '90'], only='optimized'),
        Row('town', ['fast', 'town', '320', '180'], ['fast', 'town', '96', '54'], only='optimized'),
        # Those two scenes never reach the kernel, which only runs with 300,000 things or more (crowd.rt).
        Row('desk', ['fast', 'desk', '160', '90'], None, only='optimized')],
        "the ray tracer's fast renderer. Its kernel and lanes only run in desk", one_thread=True),
    Benchmark('tracer-plain', 'show', TRACER, [
        Row('stairs', ['plain', 'stairs', '32', '18'], ['plain', 'stairs', '16', '9'])], "the ray tracer's plain renderer", one_thread=True),
    Benchmark('exprc', 'show', '//examples/exprc/cli', [Row('', [], [], stdin=(expression, 5000000, 300000))],
              'the exprc show case: reads a long expression into a tree of boxes, and writes a program'),
    Benchmark('format', 'others', '//tools/format/cli:rattle_format', [Row('', sources([
        'compiler/elaborate/src/walk', 'compiler/typeck/src', 'compiler/syntax/src', 'compiler/resolve/src', 'library/std/src']),
        sources(['compiler/elaborate/src/walk']), writes=True)],
              "upstream's formatter, 8 crates: tokens, syntax trees, strings, vectors and hash maps"),
    Benchmark('constants', 'others', '//tools/float-constants:float_constants', [Row('', [], None)],
              "upstream's fits of core's float constants: 576-bit numbers, closures, generics, floats"),
    small('tree', 'boxes, recursion, comparisons and strings', 300000, 50000),
    small('matrix', 'generic matrices as vectors of vectors, integers and floats', 250, 130),
    small('life', 'arrays of arrays, small integers and casts', 8000, 1200),
    small('primes', 'integer division, a sieve and iterators', 14000, 7000),
    small('shapes', 'calls through trait objects, floats and a sort', 200000, 30000),
    small('sorts', "the standard library's sorts (*)", 400000, 100000),
    small('words', "strings, characters and the standard library's hash map (*)", 1000000, 200000),
    Benchmark('kernel', 'held-out', '//build/held-out/kernel', [
        Row('medium', ['medium'], ['medium']), Row('large', ['large'], None)],
        'never tuned on: compression, trees, graphs, 128-bit arithmetic and an interpreter (fetch-held-out.py)'),
    Benchmark('gate', 'held-out', '//build/held-out/gate/cli:gate', [Row('', requests, requests)],
              'never tuned on: rules matched against requests (fetch-held-out.py)'),
]
NOTE = '(*) mostly measures the two standard libraries, whose sorts and hash maps are different algorithms'

# ---- What macOS counts for a process, and how busy its cores are

system = ctypes.CDLL(None)
system.mach_host_self.restype = ctypes.c_uint32
WORDS = {'start': 10, 'exit': 11, 'instructions': 31, 'cycles': 32, 'fast_cycles': 41} # rusage_info_v6, <sys/resource.h>

class Counts:
    pass

# Runs one process to its end. Its counters are gone once it is reaped, so they are read before that.
def run_process(command, stdin, stdout, environment, limit=3600):
    result, done = Counts(), threading.Event()
    actions = [(os.POSIX_SPAWN_OPEN, 0, stdin or os.devnull, os.O_RDONLY, 0),
               (os.POSIX_SPAWN_OPEN, 1, stdout, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644),
               (os.POSIX_SPAWN_OPEN, 2, os.devnull, os.O_WRONLY, 0)]
    ticks, begun = core_ticks(), time.perf_counter()
    process = os.posix_spawn(command[0], command, environment, file_actions=actions)
    def stop():
        if not done.wait(limit):
            os.kill(process, 9)
    threading.Thread(target=stop, daemon=True).start()
    P_PID, WEXITED, WNOWAIT = 1, 4, 0x20
    while system.waitid(P_PID, process, (ctypes.c_uint64 * 32)(), WEXITED | WNOWAIT):
        pass
    done.set()
    result.wall = time.perf_counter() - begun
    after, words = core_ticks(), (ctypes.c_uint64 * 128)()
    if system.proc_pid_rusage(process, 6, words):
        sys.exit('error: proc_pid_rusage failed')
    _, status, usage = os.wait4(process, 0)
    if status:
        raise RuntimeError('%s ended with %s %d' % (
            ' '.join(command)[:200], 'signal' if status & 127 else 'status', status & 127 or status >> 8))
    result.cpu = usage.ru_utime + usage.ru_stime
    result.instructions, result.cycles = words[WORDS['instructions']], words[WORDS['cycles']]
    result.on_fast = words[WORDS['fast_cycles']] / result.cycles if result.cycles else 1
    busy = sum(new[0] - old[0] for old, new in zip(ticks, after) if new[2])
    whole = sum(new[1] - old[1] for old, new in zip(ticks, after) if new[2])
    # The share of the fast cores' time that other processes took
    result.others = max(0, busy / whole - result.cpu * result.on_fast / result.wall / max(1, len(FAST))) if whole else 0
    return result

# For each core, its busy and all ticks (of 10 ms) since the start, and whether it is a fast one
def core_ticks():
    count, words, size = ctypes.c_uint32(), ctypes.POINTER(ctypes.c_uint32)(), ctypes.c_uint32()
    if system.host_processor_info(HOST, 2, ctypes.byref(count), ctypes.byref(words), ctypes.byref(size)):
        return []
    found = []
    for core in range(count.value):
        user, kernel, idle, nice = words[4 * core:4 * core + 4]
        found.append((user + kernel + nice, user + kernel + nice + idle, core in FAST))
    system.vm_deallocate(ctypes.c_uint32.in_dll(system, 'mach_task_self_'), ctypes.cast(words, ctypes.c_void_p), ctypes.c_size_t(4 * size.value))
    return found

def fast_cores():
    text = subprocess.run(['ioreg', '-p', 'IODeviceTree', '-r', '-n', 'cpus', '-d', '2', '-l'], capture_output=True, text=True).stdout
    cores = {}
    for part in text.split('+-o cpu')[1:]:
        number, kind = re.search(r'"logical-cpu-id" = (\d+)', part), re.search(r'"cluster-type" = <"(\w)">', part)
        if number and kind:
            cores[int(number.group(1))] = kind.group(1)
    # "P" is the fastest kind, both beside "E" and, on an M5 Max, beside "M".
    return {core for core, kind in cores.items() if kind == 'P'}

HOST, FAST = system.mach_host_self(), fast_cores()

def busy_share(seconds=0.4):
    before = core_ticks()
    time.sleep(seconds)
    after = core_ticks()
    whole = sum(new[1] - old[1] for old, new in zip(before, after) if new[2])
    return sum(new[0] - old[0] for old, new in zip(before, after) if new[2]) / whole if whole else 0

# Returns how long it waited.
def wait_for_idle(limit):
    begun = time.time()
    while busy_share() > 0.34 and time.time() - begun < limit:
        time.sleep(1)
    return time.time() - begun

# ---- Builds

def digest(*parts):
    total = hashlib.sha256()
    for part in parts:
        total.update(part if isinstance(part, bytes) else str(part).encode())
        total.update(b'\0')
    return total.hexdigest()[:20]

def file_digest(path):
    total = hashlib.sha256()
    with open(path, 'rb') as file:
        while True:
            part = file.read(1 << 20)
            if not part:
                return total.hexdigest()[:20]
            total.update(part)

CHECKED = 'LLVM with checks'

class Side:
    def __init__(self, name, level, rattle, library, tree):
        self.name, self.level, self.rattle, self.library = name, level, os.path.realpath(rattle), os.path.realpath(library)
        darwin = os.path.join(os.path.realpath(tree), 'bootstrap/darwin')
        self.tree, self.target_script = os.path.realpath(tree), os.path.join(darwin, 'build-target.py')
        if not os.path.exists(self.target_script):
            sys.exit('error: %s is no folder `rattle` of a repository' % tree)
        parts = [self.target_script] + [os.path.join(darwin, it) for it in ('link-image.sh', 'start.c', 'sys.c')]
        self.link_digest = digest(*map(file_digest, parts))
        if level not in ('baseline', 'dev', 'o3'):
            sys.exit('error: a level is baseline, dev or o3, and not ' + level)
        for path in (self.rattle, os.path.join(self.library, 'std.object')):
            if not os.path.exists(path):
                sys.exit('error: there is no ' + path)
        files = sorted(it for it in os.listdir(self.library) if it.rpartition('.')[2] in (
            'interface', 'codegen-interface', 'object', 'export', 'specialized', 'bodies'))
        self.digest = digest(file_digest(self.rattle), level, *[
            (it, os.stat(os.path.join(self.library, it)).st_size, os.stat(os.path.join(self.library, it)).st_mtime_ns)
            for it in files if it.partition('.')[0] in ('core', 'os', 'access', 'heap', 'global', 'alloc', 'std')])

class Builder:
    def __init__(self, options):
        self.tree, self.work, self.checks, self.heap = options.tree, options.work, options.checks, options.heap
        self.rustc = os.environ.get('RUSTC', 'rustc')
        # In a shell, as in the build.sh that to-rust.py writes
        self.rustc_version = subprocess.run(self.rustc + ' --version', shell=True, capture_output=True, text=True).stdout.strip()
        if not self.rustc_version:
            sys.exit('error: there is no ' + self.rustc)
        shim = os.path.join(here, 'shim')
        tools = [os.path.join(here, 'to-rust.py')] + [os.path.join(shim, it) for it in sorted(os.listdir(shim))]
        self.rust_digest = digest(self.rustc_version, self.checks, self.heap, *map(file_digest, tools))

    def folder(self, benchmark):
        return os.path.join(self.work, 'rust', '-'.join([re.sub(r'\W+', '-', benchmark.label.rpartition('/')[2])]
                                                       + [it.partition('=')[2] for it in benchmark.defines] + [self.checks]
                                                       + (['malloc'] if self.heap == 'system' else [])))

    # sources.txt has the files that to-rust.py read in `self.tree`. Another tree's crates may have more.
    def sources_digest(self, benchmark, tree=None):
        with open(os.path.join(self.folder(benchmark), 'sources.txt')) as file:
            paths = [os.path.join(tree or self.tree, it) for it in file.read().split('\n') if it]
        if tree not in (None, self.tree):
            folders = {os.path.dirname(it) for it in paths}
            paths = sorted({*paths, *(os.path.join(at, name) for folder in folders for at, _, names in os.walk(folder)
                                      for name in names if name.endswith(('.rt', '.rs', '.bazel', '.txt')))})
        return digest(*[file_digest(it) if os.path.exists(it) else it for it in paths])

    def finish(self, command, environment, what):
        begun = time.time()
        done = subprocess.run(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if done.returncode:
            print('%s failed:\n%s' % (what, done.stdout[-3000:]), file=sys.stderr)
            return False
        print('built %s in %.1f s' % (what, time.time() - begun), file=sys.stderr, flush=True)
        for line in done.stdout.split('\n'):
            if line.startswith('note: the crate'):
                print('  ' + line, file=sys.stderr, flush=True)
        return True

    # The paths of the program and of the one that tests for overflow, where that is another. None if one can't be built.
    def with_rustc(self, benchmark):
        folder = self.folder(benchmark)
        stamp, program, script = (os.path.join(folder, it) for it in ('stamp', 'program', 'build.sh'))
        def found():
            with open(script) as file:
                return {'LLVM': program} | ({CHECKED: program + '-checked'} if 'OVERFLOW_CHECKS:-' in file.read() else {})
        if os.path.exists(stamp) and all(map(os.path.exists, found().values())):
            with open(stamp) as file:
                if file.read() == digest(self.rust_digest, self.sources_digest(benchmark)):
                    return found()
        words = [sys.executable, os.path.join(here, 'to-rust.py'), '--tree', self.tree, '--checks', self.checks,
                 '--heap', self.heap]
        words += [word for it in benchmark.defines for word in ('--define', it)] + [benchmark.label, folder]
        if not self.finish(words, None, benchmark.name + ' as Rust'):
            return None
        for name, path in found().items():
            environment = dict(os.environ, RUSTC=self.rustc, OVERFLOW_CHECKS='on' if name == CHECKED else 'off')
            if not self.finish([script, path], environment, '%s with rustc%s' % (benchmark.name, ', checked' if name == CHECKED else '')):
                return None
        with open(stamp, 'w') as file:
            file.write(digest(self.rust_digest, self.sources_digest(benchmark)))
        return found()

    # The program's path, or None if it can't be built
    def with_rattle(self, benchmark, side):
        # Benchmarks with the same program share its build.
        key = digest(side.digest, side.link_digest, benchmark.label, *benchmark.defines, self.sources_digest(benchmark, side.tree))
        program = os.path.join(self.work, 'rattle', key)
        if os.path.exists(program):
            return program
        os.makedirs(os.path.dirname(program), exist_ok=True)
        words = [sys.executable, side.target_script, '--level', side.level, '--library', side.library]
        words += [word for it in benchmark.defines for word in ('--define', it)] + [benchmark.label, program + '.new']
        if not self.finish(words, dict(os.environ, RATTLE=side.rattle), '%s with %s' % (benchmark.name, side.name)):
            return None
        os.rename(program + '.new', program)
        return program

# ---- Runs

class Runner:
    def __init__(self, options):
        self.tree, self.work, self.data, self.options = options.tree, options.work, options.data, options
        self.scratch = tempfile.mkdtemp(dir=self.work)
        self.environment = dict(os.environ)
        self.few_threads = None
        self.benchmark, self.programs, self.may_wait = None, {}, options.wait

    # An input that is made once
    def made(self, name, write):
        path = os.path.join(self.work, 'inputs', name)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + '.new', 'wb') as out:
                write(out)
            os.rename(path + '.new', path)
        return path

    def once(self, side, row, output, only_start=False):
        given = row.start if only_start else row.quick if self.options.quick else row.full
        arguments = given(self, self.options.quick) if callable(given) else given
        stdin = None
        if row.stdin:
            make, full, quick = row.stdin
            size = quick if self.options.quick else full
            stdin = self.made('%s-%d' % (make.__name__, size), make(size))
        environment = dict(self.environment)
        if self.benchmark.one_thread:
            if not self.few_threads:
                self.few_threads = os.path.join(self.scratch, 'few-threads.dylib')
                subprocess.run(['clang', '-O2', '-dynamiclib', os.path.join(here, 'few-threads.c'), '-o', self.few_threads], check=True)
            environment.update({'DYLD_INSERT_LIBRARIES': self.few_threads, 'THREADS_AT_ONCE': '1'})
        result = run_process([self.program(side)] + arguments, stdin, output, environment)
        # Threads beside each other would run on the slower cores too, and count as more time.
        if self.benchmark.one_thread and result.cpu > 0.02 and result.wall < 0.8 * result.cpu:
            raise RuntimeError('%s ran more than one thread at a time' % side)
        if row.writes:
            result.files = arguments
        return result

    # The signature of the files that `rattle` writes asks for the hardened runtime, and then dyld doesn't load
    # few-threads.dylib. So a copy gets another signature. Its code is the same.
    def program(self, side):
        path = self.programs[side]
        if not self.benchmark.one_thread:
            return path
        copy = os.path.join(self.scratch, 'signed-%s-%d' % (self.benchmark.name, list(self.programs).index(side)))
        if not os.path.exists(copy):
            shutil.copy(path, copy)
            subprocess.run(['codesign', '--force', '--sign', '-', copy], check=True, stderr=subprocess.DEVNULL)
        return copy

    # The first run of each side warms the caches up, and its output is compared.
    def output_of(self, side, row):
        path = os.path.join(self.scratch, 'output')
        result = self.once(side, row, path)
        found = [file_digest(it) for it in [path] + getattr(result, 'files', [])]
        return digest(*found), result

    def measure(self, benchmark, row, sides):
        options, results = self.options, {}
        outputs = {side: self.output_of(side, row) for side in sides}
        different = [side for side in sides if outputs[side][0] != outputs['LLVM'][0]]
        if different:
            print('DIFFERENT output: %s %s with %s' % (benchmark.name, row.name, ', '.join(different)), flush=True)
        self.may_wait = max(0, self.may_wait - wait_for_idle(self.may_wait))
        runs, set_aside, spent = {side: [] for side in sides}, {side: [] for side in sides}, {side: 0 for side in sides}
        for side in sides if options.quick else []:
            # The first run of a slow side is its only one.
            if outputs[side][1].cpu > options.seconds:
                runs[side].append(outputs[side][1])
                spent[side] = outputs[side][1].cpu
        least = 1 if options.quick else 3
        for turn in range(2 * options.runs):
            for side in sides if turn % 2 == 0 else list(reversed(sides)):
                count = len(runs[side]) + len(set_aside[side])
                if len(runs[side]) >= options.runs or count >= least and spent[side] > options.seconds:
                    continue
                result = self.once(side, row, os.devnull)
                spent[side] += result.cpu
                # A run that was mostly on slower cores counts only if there aren't enough others.
                (runs if result.on_fast >= 0.9 else set_aside)[side].append(result)
        for side in sides:
            wanted = min(options.runs, len(runs[side]) + len(set_aside[side])) - len(runs[side])
            runs[side] += sorted(set_aside[side], key=lambda it: -it.on_fast)[:wanted]
        starts = {side: [] for side in sides}
        for _ in range(5 if row.start else 0):
            for side in sides:
                starts[side].append(self.once(side, row, os.devnull, only_start=True))
        for side in sides:
            results[side] = Result(runs[side], starts[side])
        return results, different

class Result:
    def __init__(self, runs, starts):
        median_of = lambda name, of: statistics.median(getattr(it, name) for it in of) if of else 0
        self.start = 1000 * median_of('cpu', starts)
        self.times = [it.cpu * 1000 - self.start for it in runs]
        self.median, self.least, self.most = statistics.median(self.times), min(self.times), max(self.times)
        self.cycles = median_of('cycles', runs) - median_of('cycles', starts)
        self.instructions = median_of('instructions', runs) - median_of('instructions', starts)
        self.on_fast = statistics.median(it.on_fast for it in runs)
        self.others = statistics.median(it.others for it in runs)

    def spread(self):
        return 100 * (self.most - self.least) / self.median

def geometric_mean(numbers):
    return math.exp(sum(map(math.log, numbers)) / len(numbers))

COLUMNS = ['date', 'compiler', 'machine', 'version', 'program', 'input', 'threads', 'unit', 'runs', 'median', 'min', 'max', 'times', 'note']

def write_csv(path, rows):
    is_new = not os.path.exists(path)
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'a', newline='') as file:
        out = csv.writer(file, lineterminator='\n')
        if is_new:
            out.writerow(COLUMNS)
        out.writerows(rows)

def main():
    parser = argparse.ArgumentParser(description='Compares Rattle with LLVM -O3. The first lines of this file explain it.')
    parser.add_argument('--level', default='baseline')
    parser.add_argument('--rattle')
    parser.add_argument('--library')
    parser.add_argument('--side', action='append', default=[])
    parser.add_argument('--only', action='append', default=[])
    parser.add_argument('--quick', action='store_true')
    parser.add_argument('--runs', type=int)
    parser.add_argument('--seconds', type=float)
    parser.add_argument('--csv')
    parser.add_argument('--work')
    parser.add_argument('--data')
    parser.add_argument('--tree', default=os.path.join(here, '..', '..', '..'))
    parser.add_argument('--checks', choices=['rattle', 'rust'], default='rattle')
    parser.add_argument('--heap', choices=['rattle', 'system'], default='rattle')
    parser.add_argument('--slow', action='store_true')
    parser.add_argument('--wait', type=float)
    parser.add_argument('--version')
    parser.add_argument('--machine')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--build', action='store_true')
    options = parser.parse_args()
    options.tree = os.path.realpath(options.tree)
    options.work = os.path.realpath(options.work or os.path.join(options.tree, 'build/bench'))
    options.data = os.path.realpath(options.data or os.path.join(options.work, 'data'))
    options.runs = options.runs or (5 if options.quick else 10)
    options.seconds = options.seconds or (1 if options.quick else 8)
    options.wait = options.wait if options.wait is not None else (5 if options.quick else 300)
    if options.list:
        for it in BENCHMARKS:
            print('%-8s %-14s %s' % (it.group, it.name, it.about))
        return print(NOTE)

    names = [name for words in options.only for name in words.split(',') if name]
    chosen = [it for it in BENCHMARKS if not names or it.group in names or any(it.name.startswith(name) for name in names)]
    if not chosen:
        sys.exit('error: no benchmark has that name. --list shows them')
    if not os.path.exists(os.path.join(options.tree, 'build/held-out')):
        left_out = [it.name for it in chosen if it.group == 'held-out']
        chosen = [it for it in chosen if it.group != 'held-out']
        if left_out:
            print('note: %s are left out: get them with fetch-held-out.py' % ' and '.join(left_out), file=sys.stderr)
    os.makedirs(options.work, exist_ok=True)

    rattle = options.rattle or os.environ.get('RATTLE') or os.path.join(options.tree, 'build/rattle')
    library = options.library or os.path.join(options.tree, 'build/stage2')
    sides = []
    for text in options.side or ['%s=%s' % (options.level, options.level)]:
        name, _, rest = text.partition('=')
        words = rest.split(',')
        sides.append(Side(name, words[0], words[1] if len(words) > 1 else rattle, words[2] if len(words) > 2 else library,
                          words[3] if len(words) > 3 else options.tree))
    if len({side.name for side in sides} | {'LLVM', CHECKED}) != len(sides) + 2:
        sys.exit('error: each side needs a name of its own, other than LLVM')

    builder, programs, failures = Builder(options), {}, []
    for benchmark in chosen:
        found = builder.with_rustc(benchmark) or {'LLVM': None}
        for side in sides if found['LLVM'] else []:
            found[side.name] = builder.with_rattle(benchmark, side)
        failures += ['%s: no build with %s' % (benchmark.name, name) for name, path in found.items() if not path]
        programs[benchmark.name] = {name: path for name, path in found.items() if path}
    if options.build:
        print('\n'.join(failures) or 'all is built')
        sys.exit(1 if failures else 0)

    begun, runner = time.time(), Runner(options)
    sys.stdout.reconfigure(line_buffering=True)
    print('LLVM: %s, opt-level=3, target-cpu=native, checks as in %s, %s. Load average %.1f' % (
        builder.rustc_version, {'rattle': 'Rattle', 'rust': 'Rust'}[options.checks],
        {'rattle': "Rattle's heap", 'system': "macOS's malloc"}[options.heap], os.getloadavg()[0]))
    print('Milliseconds of processor time: medians, and in brackets the spread, (most - least) / median, and the runs.')
    print('Then LLVM with checks / LLVM in cycles, and Rattle / LLVM in time, cycles and instructions.\n')
    print('%-32s%21s%12s' % ('', 'LLVM', 'with checks') + ''.join('%22s%7s%7s%7s' % (side.name, 'time', 'cycles', 'instr.') for side in sides))
    rows, ratios, marks = [], {}, set()
    try:
        for benchmark in chosen:
            runner.benchmark, runner.programs = benchmark, programs[benchmark.name]
            compared = [side.name for side in sides if side.name in runner.programs]
            for row in benchmark.rows if compared else []:
                if not row.is_for(sides, options):
                    continue
                title = benchmark.name + (' ' + row.name if row.name else '')
                try:
                    results, different = runner.measure(
                        benchmark, row, [it for it in ('LLVM', CHECKED) if it in runner.programs] + compared)
                except RuntimeError as error:
                    failures.append('%s: %s' % (title, error))
                    print('%-32s failed' % title, flush=True)
                    continue
                if different:
                    failures.append('%s: other output than LLVM: %s' % (title, ', '.join(different)))
                base = results['LLVM']
                line = '%-32s' % title + '%9.1f (%3.0f%%, %2d)' % (base.median, base.spread(), len(base.times)) + (
                    '%12.2f' % (results[CHECKED].cycles / base.cycles) if CHECKED in results else '%12s' % '-')
                for side in sides:
                    if side.name not in results:
                        line += '%22s%21s' % ('no build', '')
                        continue
                    it = results[side.name]
                    ratio = it.median / base.median, it.cycles / base.cycles, it.instructions / base.instructions
                    line += '%10.1f (%3.0f%%, %2d)%7.2f%7.2f%7.2f' % ((it.median, it.spread(), len(it.times)) + ratio)
                    if side.name not in different:
                        ratios.setdefault(side.name, []).append((benchmark.group, title) + ratio)
                mark = ''
                if min(it.on_fast for it in results.values()) < 0.9:
                    mark += ' s'
                if max(it.others for it in results.values()) > 0.5:
                    mark += ' b'
                marks |= set(mark.split())
                print(line + mark, flush=True)
                for name, it in results.items():
                    compiler = 'rustc ' + builder.rustc_version.split('(')[-1].split(' ')[0] if name in ('LLVM', CHECKED) else 'rattle ' + next(
                        side.digest for side in sides if side.name == name)[:9]
                    version = name if name in ('LLVM', CHECKED) or len(sides) > 1 else options.version or name
                    note = 'run.py%s%s; median cycles %d, instructions %d%s; %d%% on the fast cores, others took %d%% of those%s' % (
                        ' --quick' if options.quick else '', '' if options.heap == 'rattle' else ' --heap system', it.cycles, it.instructions,
                        '; a start of %.2f ms is subtracted' % it.start if row.start else '', 100 * it.on_fast, 100 * it.others,
                        '; OTHER OUTPUT THAN LLVM' if name in different else '')
                    rows.append([time.strftime('%Y-%m-%d'), compiler, options.machine or machine_name(), version, benchmark.name,
                                 (row.name + (' quick' if options.quick else ' full')).strip(), 1, 'ms CPU', len(it.times), '%.2f' % it.median,
                                 '%.2f' % it.least, '%.2f' % it.most, ' '.join('%.2f' % time for time in it.times), note])
    finally:
        shutil.rmtree(runner.scratch, ignore_errors=True)

    print()
    for side in sides:
        found = ratios.get(side.name, [])
        for group, what in [('show', "Upstream's show cases"), ('others', 'Other programs'), ('held-out', 'Held-out programs'), ('', 'All')]:
            part = [it for it in found if it[0].startswith(group)]
            if part:
                worst = max(part, key=lambda it: it[2])
                print('%-22s %s / LLVM, geometric mean of %2d rows: time %.2f, cycles %.2f, instructions %.2f; %d rows at 1.03 or less; worst %.2f (%s)' % (
                    what, side.name, len(part), *(geometric_mean([it[k] for it in part]) for k in (2, 3, 4)),
                    sum(it[2] <= 1.03 for it in part), worst[2], worst[1]))
    if any(it.about.endswith('(*)') for it in chosen):
        print(NOTE.replace('(*)', 'sorts and words:', 1))
    if 's' in marks:
        print('s: at least one side was mostly on slower cores, so compare the cycles')
    if 'b' in marks:
        print('b: other programs took over half of the fast cores, so times may be too long; cycles suffer less')
    path = os.path.realpath(options.csv or os.path.join(options.work, 'results.csv'))
    write_csv(path, rows)
    print('Measured in %.0f s. Added to %s' % (time.time() - begun, path))
    for failure in failures:
        print('FAILED ' + failure)
    sys.exit(1 if failures else 0)

def machine_name():
    return subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip()

if __name__ == '__main__':
    main()
