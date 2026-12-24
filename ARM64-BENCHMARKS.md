# Benchmarks on Apple Silicon

How fast programs run on a Mac when this fork's compiler builds them, compared with LLVM. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md) is about the port itself. No theorem covers any program here: all builds for macOS are unproved.

**Goal:** Rattle's O3 is as fast as LLVM `-O3` on each of upstream's three show cases (zlib, the ray tracer, `exprc`), for the same source on the same machine. In every table, a ratio is Rattle's time divided by LLVM's, so 1.0 or less meets the goal.

## What the comparison claims

**It compares two compilers on the same source.** A ratio of 1.0 says that Rattle's code for that source, on this Mac, is as fast as LLVM's. It doesn't say:

- **that the program is as fast as it could be.** Both compilers could make slow code of a source that suits neither.
- **that a demo is as fast as upstream's on x86-64 Linux.** Upstream's proved ray tracer sends the scattered rays of large scenes through [a kernel written by hand in AVX2](rattle/examples/ray_tracer/avx2/machine/src/lib.rt). A Mac can't run it, and an unproved build takes the plain Rattle version of the same function anyway. So on both sides we compile the plain version. Nobody has measured how much slower it is ([follow-up 1](#follow-ups)).
- **anything about zlib's `assembly` variant,** which has AVX-512 code. We measure `faster` and `lean-zip`, which run no hand-written code on x86-64 Linux either.
- **that any of this code is verified.** Only tests stand behind it.

## Where we are

Latest version: **baseline** (2026-12-24). The dev and O3 generators don't write code for macOS yet.

| Program | LLVM | Rattle | Rattle / LLVM |
|---|---|---|---|
| zlib `faster`, program file, level 6 | no build yet | 1.29 MB/s | |
| zlib `faster`, program file, decoding | no build yet | 13.2 MB/s | |
| Ray tracer `fast`, `stairs` at 160×90, 18 threads | no build yet | 3.05 s | |
| `exprc` | no build yet | not measured | |
| `bench_kernel`, large (held out) | 223.75 ms | 7,154.45 ms | 32.0 |
| Policy gate (held out) | 17.74 ms | 254.99 ms | 14.4 |

## The machine

**Every number in this document is from one computer,** so numbers of different versions can be compared directly. Numbers from any other machine don't go into these tables.

| | |
|---|---|
| Name here | M5 Max 1 |
| Model | `Mac17,14`, Apple M5 Max, 128 GiB |
| Cores | 18: 6 that macOS calls "Super" (16 MiB of L2 cache) and 12 that it calls "Performance" (8 MiB) |
| System | macOS 27.2.1 (26B131), on mains power, low power mode off |

If its system changes, the version table says so, and the latest version and LLVM are measured again before and after the change where that is possible.

## Versions

A version gets a row here, and a row in each table below, when it is pushed to `dev` and changes the speed of compiled programs. Rows are never changed or removed later, also when a version is slower. If the way of measuring changes, a new table starts and the old one stays.

**The tables have raw numbers:** times and speeds as measured, and never only a ratio. [raw.csv](rattle/bootstrap/darwin/bench/raw.csv) has them with the number of runs, the minimum, the maximum and each run's own time. For the entries of 2026-12-24 with 10 runs, only the median, minimum and maximum were kept. LLVM's builds are timed again with each new version, in turns with ours, so that a change of the machine shows.

| Version | Date | Compiler's commit | Level | What is new |
|---|---|---|---|---|
| LLVM | 2026-12-24 | `rustc` 1.99.0-nightly (`d453bdd8f`), LLVM 23.1.0 | `-O3` | The reference |
| baseline | 2026-12-24 | `552c6f4de` | baseline | Where the work on the optimizers starts |

## Results

### zlib, first samples

MB/s of the input or output that isn't compressed, so **higher is better**. One thread. Medians of 3 runs for `faster`, and one run for `lean-zip`.

| Version | Variant | Text, level 1 | Text, level 6 | Text, decoding | Program, level 1 | Program, level 6 | Program, decoding |
|---|---|---|---|---|---|---|---|
| baseline | `faster` | 7.52 | 1.51 | 29.3 | 6.41 | 1.29 | 13.2 |
| baseline | `lean-zip` | 9.22 | 4.25 | 26.7 | 5.33 | 3.32 | 13.5 |

- The two inputs are stand-ins until the Silesia and Canterbury files are used: 1.2 MB of this repository's source, and the first 8 MB of the compiler's executable. Decoding is of the `faster` variant's output at level 6.
- The driver's own times are used, which leave out reading and writing.
- Every output decoded to the input.

### Ray tracer, first samples

Seconds, so **lower is better**. One run each. The scene is `stairs`, at 160×90.

| Version | `fast`, all 18 cores | `plain`, one thread |
|---|---|---|
| baseline | 3.05 | 70.1 |

The two pictures differ by 1.5 of 255 per color value on average. They come from two different algorithms, so they aren't expected to be equal.

### Held-out programs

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
- **All numbers of 2026-12-24 are preliminary.** Light work by other programs was running (load average 1.3 to 2.0), and they were taken before the tools below existed.

### One command for all

[`run.py`](rattle/bootstrap/darwin/bench/run.py) builds each program with both compilers, compares the outputs, runs both sides in turns and prints the ratios. Its first lines explain the options. In `rattle/bootstrap/darwin/bench`:

```sh
python3 -I fetch-data.py DATA      # the public files that zlib is measured on
RUSTC="rustc +nightly-2026-08-15" python3 -I run.py --level o3 --data DATA --csv raw.csv --machine 'M5 Max 1'
```

It counts the processor time of the whole process, so that the renderer's threads don't matter, and also cycles and instructions. It waits for idle cores, and notes how much of a run was on the fast ones. It has upstream's three show cases, two of upstream's tools, and seven small programs with functions of upstream's tests and a `main` of ours that gives them more work. The two held-out programs are in it too, once `fetch-held-out.py` has downloaded them.

### What makes the two sides equal

[`to-rust.py`](rattle/bootstrap/darwin/bench/to-rust.py) turns Rattle's source into Rust, so LLVM compiles the same functions. Each program that it makes has a list of what was changed.

- **Index checks** are off on both sides in plain Rattle modules, since Rattle has none there. With Rust's checks, LLVM's zlib takes up to a third more cycles, so this is the harder target.
- **The heap** is Rattle's own on both sides, compiled by each compiler. With macOS's, LLVM's `exprc` takes 1.4 times as many cycles, which says nothing about our compiler.
- **Sine, logarithm and so on** are those of Rattle's library on both sides. With macOS's, two of the ray tracer's scenes come out different.
- **zlib's rows** leave out the time that its driver takes to start (about 6 ms).

What still differs:

- Rattle's O3 may assume that a plain `+` doesn't overflow and that an index is in bounds. LLVM isn't told.
- `sorts` and `words` use each library's own sort and hash map, so they compare the libraries more than the compilers.
- The ray tracer's few modules in the Rust dialect are tested for overflow in Rattle only. With those tests LLVM ran at most 0.15% more instructions.

## Follow-ups

None of these is needed for the goal.

1. **Measure what the ray tracer loses without its hand-written kernel.** On an x86-64 machine with AVX2, time upstream's `demo fast` on the large scenes twice: the proved build, which runs the AVX2 kernel, and the same program with the plain version, both at O3. The five scenes on the Mac should be reported one by one, since only the large ones use the kernel.
2. **Write that kernel for the Mac by hand (NEON),** if the first follow-up shows a large gap. It would be a crate beside `avx2/machine` and `avx512/machine`, and it would make the demo faster, not the compiler. Its numbers would go in a table of their own, not in the comparison with LLVM. It would have no proof that it agrees with the plain version, as upstream's kernels do, so it would need tests against it.
3. **The same question for zlib's `assembly` variant,** whose AVX-512 code has no counterpart for the Mac.
4. **Compare with other programs, not only other compilers:** libdeflate and zlib-ng for zlib, and Embree for the ray tracer, as upstream does. That shows whether the demos are fast in their own right on a Mac.
