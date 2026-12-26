# Benchmarks on Apple Silicon

How fast programs run on a Mac when this fork's compiler builds them, compared with LLVM. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md) is about the port itself. No theorem covers any program here: all of them were built without their proofs.

**Goal:** Rattle's O3 is as fast as LLVM `-O3` on each of upstream's three show cases (zlib, the ray tracer, `exprc`), for the same source on the same machine. In every table, a ratio is Rattle's time divided by LLVM's, so 1.0 or less meets the goal.

## What the comparison claims

**It compares two compilers on the same source.** A ratio of 1.0 says that Rattle's code for that source, on this Mac, is as fast as LLVM's. It doesn't say:

- **that the program is as fast as it could be.** Both compilers could make slow code of a source that suits neither.
- **that a demo is as fast as upstream's on x86-64 Linux.** Upstream's proved ray tracer sends the scattered rays of large scenes through [a kernel written by hand in AVX2](rattle/examples/ray_tracer/avx2/machine/src/lib.rt). A Mac can't run it, and an unproved build takes the plain Rattle version of the same function anyway. So on both sides we compile the plain version. Nobody has measured how much slower it is ([follow-up 1](#follow-ups)).
- **anything about zlib's `assembly` variant,** which has AVX-512 code. We measure `faster` and `lean-zip`, which run no hand-written code on x86-64 Linux either.
- **that any of this code is verified.** Only tests stand behind it.

## Where we are

Latest version: **O3 3** (2026-12-27). It isn't at the goal yet: zlib is, and `exprc` and the ray tracer aren't.

| Show case | O3's time / LLVM's | Goal reached? |
|---|---|---|
| zlib, 8 tests | 0.64 to 0.97 | Yes |
| Ray tracer `plain` | 1.00 | Within the spread of the runs |
| `exprc` | 1.04 | No |
| Ray tracer `fast`, town | 1.08 | No |
| Ray tracer `fast`, stairs | 1.11 | No |
| Ray tracer `fast`, desk | 1.27 | No |

The two programs that we never tune on are at 0.64 to 0.94. Dev, the default, is meant to compile fast: its programs take 1.0 to 3.8 times LLVM's time on the show cases. The baseline's take 24 to 215 times. That matters for [proved programs](ARM64-PROOF.md), which the baseline builds.

## The machine

**Every number in this document is from one computer,** so numbers of different versions can be compared directly. Numbers from any other machine don't go into these tables.

| | |
|---|---|
| Name here | M5 Max 1 |
| Model | `Mac17,14`, Apple M5 Max, 128 GiB |
| Cores | 18: 6 that macOS calls "Super" (16 MiB of L2 cache) and 12 that it calls "Performance" (8 MiB) |
| System | macOS 27.3.1 (26C91) since 2026-12-26, and 27.2.1 (26B131) before. On mains power, low power mode off |

If its system changes, the version table says so, and the latest version and LLVM are measured again before and after the change where that is possible.

## Versions

A version gets a row here, and a row in each table below, when it is pushed to `dev` and changes the speed of compiled programs. Rows are never changed or removed later, also when a version is slower. If the way of measuring changes, a new table starts and the old one stays.

**The tables have raw numbers:** times and speeds as measured, and never only a ratio. [raw.csv](rattle/bootstrap/darwin/bench/raw.csv) has them with the number of runs, the minimum, the maximum and each run's own time. For the entries of 2026-12-24 with 10 runs, only the median, minimum and maximum were kept. LLVM's builds are timed again with each new version, in turns with ours, so that a change of the machine shows.

| Version | Date | Compiler's commit | Level | What is new |
|---|---|---|---|---|
| LLVM | 2026-12-24 | `rustc` 1.99.0-nightly (`d453bdd8f`), LLVM 23.1.0 | `-O3` | The reference |
| baseline | 2026-12-24 | `552c6f4de` | baseline | Where the work on the optimizers starts |
| baseline 2 | 2026-12-25 | `88aa5fb6e` | baseline | Measured with `run.py`. Its code is no different by design |
| dev 1 | 2026-12-25 | `88aa5fb6e` | dev | The first version for the Mac |
| O3 1 | 2026-12-25 | `88aa5fb6e` | O3 | The first version for the Mac |
| | 2026-12-26 | | | macOS was updated from 27.2.1 to 27.3.1. LLVM, dev 1, O3 1 and baseline 2 were measured again after it: on average each takes 0.997 to 1.005 times as long as before. These numbers are in `raw.csv` with `again` in the name |
| baseline 3 | 2026-12-26 | `44940a5c4` | baseline | Code and runtime that the [proof for macOS](ARM64-PROOF.md) covers. See [what the proof cost](#what-the-proof-cost) |
| dev 2 | 2026-12-26 | `44940a5c4` | dev | The same runtime |
| O3 2 | 2026-12-26 | `44940a5c4` | O3 | The same runtime |
| dev 3 | 2026-12-27 | `8b594ff03` | dev | Large lists grow where they are again. The baseline's code is that of baseline 3, byte for byte |
| O3 3 | 2026-12-27 | `8b594ff03` | O3 | The same |

## Results

### Since 2026-12-25

Milliseconds of processor time, so **lower is better**. Medians, of 10 runs or of at least 3 where one run takes seconds. [`tables.py`](rattle/bootstrap/darwin/bench/tables.py) makes these tables from `raw.csv`. All builds of a program gave the same output.

- **LLVM** doesn't test integers for overflow, as `rustc -O3` doesn't. The goal is measured against this row.
- **LLVM with checks** has rustc's tests for overflow in the crates of the Rust dialect, where Rattle has them too. A program without such crates has no such row. The ray tracer's few modules of that dialect lie in crates with others, so they are tested in Rattle only.
- **The rows named small** are for the baseline, which would take minutes for the pictures of the others.
- In some programs a few of LLVM's runs took 15 to 35 % longer than the others. We don't know why. The medians of two measurements on the same day differ by 1.4 % or less, but for the policy gate, where they differ by 12 %. `raw.csv` has all runs.

#### zlib

| Version | `faster`, level 1 | `faster`, level 6 | `faster`, level 9 | `faster`, decompress | `lean-zip`, level 1 | `lean-zip`, level 6 | `lean-zip`, level 9 | `lean-zip`, decompress |
|---|---|---|---|---|---|---|---|---|
| LLVM | 25.5 | 44.1 | 40.5 | 40.9 | 30.9 | 43.6 | 346.5 | 96.2 |
| dev 1 | 30.3 | 62.8 | 55.1 | 62.0 | 37.5 | 45.3 | 343.7 | 96.3 |
| *over LLVM* | *1.18* | *1.42* | *1.36* | *1.51* | *1.21* | *1.04* | *0.99* | *1.00* |
| O3 1 | 21.7 | 41.6 | 38.9 | 37.8 | 30.1 | 37.0 | 321.7 | 61.1 |
| *over LLVM* | *0.84* | *0.94* | *0.96* | *0.92* | *0.97* | *0.85* | *0.93* | *0.64* |
| baseline 2 | 2618 | 7114 | 6890 | 3360 | 1982 | 2823 | 23010 | 3454 |
| *over LLVM* | *103* | *162* | *171* | *83* | *64* | *65* | *66* | *36* |
| dev 2 | 29.7 | 63.0 | 54.8 | 62.1 | 37.1 | 45.9 | 350.7 | 95.9 |
| *over LLVM* | *1.17* | *1.42* | *1.35* | *1.52* | *1.18* | *1.04* | *1.01* | *1.00* |
| O3 2 | 21.4 | 41.7 | 39.0 | 37.6 | 30.1 | 37.3 | 324.2 | 61.1 |
| *over LLVM* | *0.84* | *0.94* | *0.96* | *0.92* | *0.96* | *0.85* | *0.94* | *0.64* |
| baseline 3 | 2675 | 7336 | 7103 | 3454 | 2042 | 2859 | 23931 | 3532 |
| *over LLVM* | *105* | *166* | *176* | *85* | *66* | *65* | *69* | *37* |
| dev 3 | 30.2 | 63.1 | 54.7 | 62.3 | 37.2 | 45.3 | 351.5 | 96.0 |
| *over LLVM* | *1.18* | *1.43* | *1.35* | *1.52* | *1.20* | *1.04* | *1.01* | *1.00* |
| O3 3 | 21.4 | 41.6 | 39.0 | 37.9 | 30.1 | 36.6 | 324.3 | 61.2 |
| *over LLVM* | *0.84* | *0.94* | *0.96* | *0.93* | *0.97* | *0.84* | *0.94* | *0.64* |

#### The ray tracer and `exprc`

| Version | `fast`, small stairs | `fast`, small town | `fast`, stairs | `fast`, town | `fast`, desk | `plain`, stairs | `exprc` |
|---|---|---|---|---|---|---|---|
| LLVM | 31.4 | 97.9 | 535.0 | 1478 | 8925 | 67.0 | 185.0 |
| LLVM with checks | 31.5 | 97.8 | 535.7 | 1478 | 9333 | 67.2 | – |
| *over LLVM* | *1.00* | *1.00* | *1.00* | *1.00* | *1.05* | *1.00* | – |
| dev 1 | – | – | 1161 | 2845 | 33818 | 133.3 | 269.5 |
| *over LLVM* | – | – | *2.17* | *1.92* | *3.78* | *1.98* | *1.46* |
| O3 1 | – | – | 592.8 | 1600 | 11410 | 67.9 | 193.5 |
| *over LLVM* | – | – | *1.11* | *1.08* | *1.28* | *1.01* | *1.05* |
| baseline 2 | 6560 | 16677 | – | – | – | 2859 | 4256 |
| *over LLVM* | *206* | *170* | – | – | – | *43* | *23* |
| dev 2 | – | – | 1160 | 2822 | 33886 | 132.6 | 277.2 |
| *over LLVM* | – | – | *2.17* | *1.91* | *3.78* | *1.98* | *1.50* |
| O3 2 | – | – | 591.9 | 1596 | 11406 | 67.2 | 200.1 |
| *over LLVM* | – | – | *1.11* | *1.08* | *1.27* | *1.00* | *1.08* |
| baseline 3 | 6744 | 16935 | – | – | – | 2954 | 4506 |
| *over LLVM* | *215* | *173* | – | – | – | *44* | *24* |
| dev 3 | – | – | 1161 | 2824 | 33875 | 132.9 | 268.8 |
| *over LLVM* | – | – | *2.17* | *1.91* | *3.80* | *1.98* | *1.45* |
| O3 3 | – | – | 592.0 | 1597 | 11351 | 67.3 | 192.8 |
| *over LLVM* | – | – | *1.11* | *1.08* | *1.27* | *1.00* | *1.04* |

#### Other programs

| Version | `format` | `constants` | `tree` | `matrix` | `life` | `primes` | `shapes` | `sorts` | `words` |
|---|---|---|---|---|---|---|---|---|---|
| LLVM | 44.7 | 234.3 | 141.1 | 126.9 | 30.1 | 56.6 | 106.0 | 62.0 | 54.9 |
| LLVM with checks | – | 238.7 | 140.9 | 127.5 | 64.6 | 55.2 | 106.0 | 61.9 | 54.0 |
| *over LLVM* | – | *1.02* | *1.00* | *1.00* | *2.15* | *0.98* | *1.00* | *1.00* | *0.98* |
| dev 1 | 62.0 | 910.0 | 146.7 | 123.0 | 341.2 | 78.6 | 185.4 | 110.1 | 52.7 |
| *over LLVM* | *1.39* | *3.87* | *1.04* | *0.97* | *11* | *1.39* | *1.75* | *1.78* | *0.96* |
| O3 1 | 44.2 | 430.4 | 119.2 | 131.0 | 32.5 | 65.0 | 179.7 | 76.0 | 41.4 |
| *over LLVM* | *0.99* | *1.83* | *0.84* | *1.03* | *1.08* | *1.15* | *1.70* | *1.23* | *0.76* |
| baseline 2 | 1305 | 16654 | 901.6 | 6044 | 11898 | 2854 | 2213 | 3326 | 1816 |
| *over LLVM* | *30* | *71* | *6.38* | *48* | *394* | *50* | *21* | *54* | *33* |
| dev 2 | 61.8 | 914.2 | 146.7 | 123.3 | 340.3 | 78.5 | 183.3 | 110.1 | 54.5 |
| *over LLVM* | *1.39* | *3.90* | *1.04* | *0.97* | *11* | *1.39* | *1.73* | *1.78* | *0.99* |
| O3 2 | 44.1 | 430.4 | 119.3 | 130.3 | 32.4 | 64.8 | 176.0 | 76.3 | 42.4 |
| *over LLVM* | *0.99* | *1.84* | *0.85* | *1.03* | *1.08* | *1.14* | *1.66* | *1.23* | *0.77* |
| baseline 3 | 1326 | 17122 | 930.7 | 6955 | 11317 | 2748 | 2329 | 3550 | 1912 |
| *over LLVM* | *30* | *73* | *6.59* | *55* | *377* | *49* | *22* | *57* | *35* |
| dev 3 | 62.1 | 924.6 | 146.8 | 123.0 | 339.5 | 78.4 | 184.7 | 110.1 | 53.0 |
| *over LLVM* | *1.39* | *3.95* | *1.04* | *0.97* | *11* | *1.39* | *1.74* | *1.78* | *0.97* |
| O3 3 | 44.2 | 431.5 | 119.3 | 130.4 | 32.3 | 64.8 | 175.9 | 75.7 | 41.1 |
| *over LLVM* | *0.99* | *1.84* | *0.85* | *1.03* | *1.08* | *1.15* | *1.66* | *1.22* | *0.75* |

#### Held-out programs

| Version | `bench_kernel`, medium | large | Policy gate |
|---|---|---|---|
| LLVM | 26.7 | 211.6 | 70.5 |
| LLVM with checks | 27.9 | 208.8 | 69.1 |
| *over LLVM* | *1.04* | *0.99* | *0.98* |
| dev 1 | 36.6 | 290.2 | 64.2 |
| *over LLVM* | *1.37* | *1.38* | *0.93* |
| O3 1 | 25.1 | 194.4 | 54.9 |
| *over LLVM* | *0.94* | *0.92* | *0.80* |
| baseline 2 | 871.1 | 6891 | 901.0 |
| *over LLVM* | *32* | *33* | *12* |
| dev 2 | 36.8 | 289.6 | 58.6 |
| *over LLVM* | *1.36* | *1.37* | *0.86* |
| O3 2 | 24.7 | 194.5 | 45.7 |
| *over LLVM* | *0.91* | *0.92* | *0.67* |
| baseline 3 | 945.3 | 7340 | 974.8 |
| *over LLVM* | *35* | *35* | *13* |
| dev 3 | 36.7 | 290.4 | 61.5 |
| *over LLVM* | *1.37* | *1.37* | *0.87* |
| O3 3 | 25.1 | 194.3 | 45.0 |
| *over LLVM* | *0.94* | *0.92* | *0.64* |

### What the proof cost

On 2026-12-26 the [proof for macOS](ARM64-PROOF.md) was finished. For it, the baseline writes some instructions more, such as tests that a read has arrived before the next step, and programs without foreign code have a runtime of their own in place of `start.c`. dev and O3 use that runtime too. The versions of `88aa5fb6e` and `44940a5c4` were timed in turns on 2026-12-27, all on macOS 27.3.1. The averages are geometric means without the policy gate, whose runs differ too much.

| Level | Average time | Most, for one program |
|---|---|---|
| baseline 3 over baseline 2 | +3.4 % | `matrix` +15 %, `bench_kernel` medium +9 %, `sorts` +7 % |
| dev 2 over dev 1 | +0.2 % | `words` and `exprc` +3 % |
| O3 2 over O3 1 | +0.2 % | `exprc` +3.5 %, `words` +2.3 % |

- **Lists that grow:** the proved runtime never extends a mapping, so the heap copied a list of many pages each time it grew. A program that pushes 20 million numbers of 8 bytes into a new list, four times over, took 102 ms at O3 in place of 37. Since dev 3 and O3 3, O3 writes its own code for this, also in the library that dev programs use, and the 37 ms are back, as are the times of `exprc` and `words`. No proof is about that code. The baseline still copies.
- **Barriers:** the runtime has one before and after each call of libSystem, since Arm's order of memory needs them in the proof. A call that reads the clock takes 15 ns in place of 12.
- **What we can't explain:** `lean-zip` at level 9 takes 2 % longer at dev and 1 % at O3, with as many instructions as before.

### First samples, 2026-12-24

#### zlib, first samples

MB/s of the input or output that isn't compressed, so **higher is better**. One thread. Medians of 3 runs for `faster`, and one run for `lean-zip`.

| Version | Variant | Text, level 1 | Text, level 6 | Text, decoding | Program, level 1 | Program, level 6 | Program, decoding |
|---|---|---|---|---|---|---|---|
| baseline | `faster` | 7.52 | 1.51 | 29.3 | 6.41 | 1.29 | 13.2 |
| baseline | `lean-zip` | 9.22 | 4.25 | 26.7 | 5.33 | 3.32 | 13.5 |

- The two inputs are stand-ins until the Silesia and Canterbury files are used: 1.2 MB of this repository's source, and the first 8 MB of the compiler's executable. Decoding is of the `faster` variant's output at level 6.
- The driver's own times are used, which leave out reading and writing.
- Every output decoded to the input.

#### Ray tracer, first samples

Seconds, so **lower is better**. One run each. The scene is `stairs`, at 160×90.

| Version | `fast`, all 18 cores | `plain`, one thread |
|---|---|---|
| baseline | 3.05 | 70.1 |

The two pictures differ by 1.5 of 255 per color value on average. They come from two different algorithms, so they aren't expected to be equal.

#### Held-out programs, first samples

Milliseconds for the whole process, so **lower is better**. One thread. Medians of 10 runs, and of 3 for `large`. All builds gave the same output.

| Version | `bench_kernel` small | medium | large | Policy gate |
|---|---|---|---|---|
| LLVM | 3.96 | 31.07 | 223.75 | 17.74 |
| LLVM with overflow checks | 4.02 | 31.91 | 232.51 | 21.76 |
| baseline | 60.35 | 901.63 | 7154.45 | 254.99 |
| *baseline / LLVM* | *15.2* | *29.0* | *32.0* | *14.4* |

- We measure these programs but never tune on them. If the show cases get faster and these don't, a change was too narrow.
- Both are from [RattleProof](https://gitlab.com/rattleproof/rattleproof) at `64c3047`. `bench_kernel` is unchanged. For the policy gate, both compilers build its Rattle version without the contracts, because its Rust version uses another algorithm.
- Both sources are in the Rust dialect, in which Rattle checks integers for overflow. `rustc -O3` doesn't, so LLVM has a row with those checks too. The goal is measured against LLVM without them, which is the harder target.

## How it is measured

- **Machine:** [the one above](#the-machine), with no other heavy work running.
- **LLVM:** `rustc -C opt-level=3 -C target-cpu=native -C codegen-units=1 -C lto=fat -C panic=abort`.
- **Same source on both sides,** with the same input and number of threads, and equal output. If the outputs may differ, the table says why.
- **Improvements have to be general.** None may recognize a benchmark or be fitted to the source of one program.
- **All numbers of 2026-12-24 are preliminary.** Light work by other programs was running (load average 1.3 to 2.0), and they were taken before the tools below existed. Those of 2026-12-25 were taken with no other work running than macOS's own.

### One command for all

[`run.py`](rattle/bootstrap/darwin/bench/run.py) builds each program with both compilers, compares the outputs, runs both sides in turns and prints the ratios. Its first lines explain the options. In `rattle/bootstrap/darwin/bench`:

```sh
python3 -I fetch-data.py DATA      # the public files that zlib is measured on
RUSTC="rustc +nightly-2026-08-15" python3 -I run.py --side dev=dev --side o3=o3 --data DATA --csv new.csv --machine 'M5 Max 1'
```

It counts the processor time of the whole process, so that the renderer's threads don't matter, and also cycles and instructions. It holds the ray tracer to one thread with a library that dyld loads into it. The files that `rattle` writes since 2026-12-26 are signed so that dyld refuses that, so `run.py` runs a copy of both sides' programs with another signature, and stops if more than one thread ran. It waits for idle cores, and notes how much of a run was on the fast ones. It has upstream's three show cases, two of upstream's tools, and seven small programs with functions of upstream's tests and a `main` of ours that gives them more work. The two held-out programs are in it too, once `fetch-held-out.py` has downloaded them.

### What makes the two sides equal

[`to-rust.py`](rattle/bootstrap/darwin/bench/to-rust.py) turns Rattle's source into Rust, so LLVM compiles the same functions. Each program that it makes has a list of what was changed.

- **Index checks** are off on both sides in plain Rattle modules, since Rattle has none there. With Rust's checks, LLVM's zlib takes up to a third more cycles, so this is the harder target.
- **The heap** is Rattle's own on both sides, compiled by each compiler. With macOS's, LLVM's `exprc` takes 1.4 times as many cycles, which says nothing about our compiler.
- **Sine, logarithm and so on** are those of Rattle's library on both sides. With macOS's, two of the ray tracer's scenes come out different.
- **zlib's rows** leave out the time that its driver takes to start (about 6 ms).

What still differs:

- Rattle's O3 may assume that a plain `+` doesn't overflow and that an index is in bounds. LLVM isn't told.
- `sorts` and `words` use each library's own sort and hash map, so they compare the libraries more than the compilers.
- Rattle tests crates of the Rust dialect for overflow, and the ray tracer's few modules of that dialect. LLVM doesn't, except in the rows with checks.

## Follow-ups

None of these is needed for the goal.

1. **Measure what the ray tracer loses without its hand-written kernel.** On an x86-64 machine with AVX2, time upstream's `demo fast` on the large scenes twice: the proved build, which runs the AVX2 kernel, and the same program with the plain version, both at O3. The five scenes on the Mac should be reported one by one, since only the large ones use the kernel.
2. **Write that kernel for the Mac by hand (NEON),** if the first follow-up shows a large gap. It would be a crate beside `avx2/machine` and `avx512/machine`, and it would make the demo faster, not the compiler. Its numbers would go in a table of their own, not in the comparison with LLVM. It would have no proof that it agrees with the plain version, as upstream's kernels do, so it would need tests against it.
3. **The same question for zlib's `assembly` variant,** whose AVX-512 code has no counterpart for the Mac.
4. **Compare with other programs, not only other compilers:** libdeflate and zlib-ng for zlib, and Embree for the ray tracer, as upstream does. That shows whether the demos are fast in their own right on a Mac.
