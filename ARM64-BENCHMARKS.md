# Benchmarks on Apple Silicon

How fast programs run on a Mac when this fork's compiler builds them, compared with LLVM. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md) is about the port itself. No theorem covers any program here: all builds for macOS are unproved.

**Goal:** Rattle's O3 is as fast as LLVM `-O3` on each of upstream's three show cases (zlib, the ray tracer, `exprc`), for the same source on the same machine. In every table, a ratio is Rattle's time divided by LLVM's, so 1.0 or less meets the goal.

## Where we are

Latest version: **baseline** (2026-12-24). The dev and O3 generators don't write code for macOS yet.

| Program | Rattle / LLVM |
|---|---|
| zlib | no LLVM build yet |
| Ray tracer | no LLVM build yet |
| `exprc` | not measured |
| `bench_kernel`, large (held out) | 32.0 |
| Policy gate (held out) | 14.4 |

## Versions

A version gets a row here, and a row in each table below, when it is pushed to `dev` and changes the speed of compiled programs. Rows are never changed or removed later, also when a version is slower. If the way of measuring changes, a new table starts and the old one stays.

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

- **Machine:** Apple M5 Max (18 cores, 128 GiB), macOS 27.2.1.
- **LLVM:** `rustc -C opt-level=3 -C target-cpu=native -C codegen-units=1 -C lto=fat -C panic=abort`.
- **Same source on both sides,** with the same input and number of threads, and equal output. If the outputs may differ, the table says why.
- **Improvements have to be general.** None may recognize a benchmark or be fitted to the source of one program.
- **All numbers of 2026-12-24 are preliminary.** Light work by other programs was running (load average 1.3 to 2.0), and the tools that will repeat all measurements in one command aren't finished.

`rattle/bootstrap/darwin/build-target.py` builds a show case, such as `build-target.py --level baseline --define variant=faster //examples/zlib/benchmark/drivers/rattle:driver OUTPUT`.
