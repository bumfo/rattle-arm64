# Rattle on Apple Silicon: a minimum runnable bootstrap

Design and cost estimate, December 2026. Fork: `bumfo/rattle-arm64`, branch `dev`. Upstream: `anthropics/rattle` at `3237c14`.

## Goal

A native `rattle` compiler on the M5 Max, built from source by a chain that runs on that machine. The chain is done when:

1. AnTT builds and runs natively on macOS arm64.
2. AnTT compiles the compiler from source into an arm64 Mach-O executable (stage 1). No x86 binary takes part.
3. That compiler builds itself, and two consecutive self-builds are identical byte for byte.
4. The final compiler builds and runs unproved programs (`rattle build --unproved`) and passes the unproved test programs that do not need the features left out below.

The target is named `aarch64-darwin`, after the existing `x86_64-linux`. Rust calls it `aarch64-apple-darwin`.

### Not included

- **Theorems.** There is no formal AArch64 or macOS model, so no arm64 executable gets a theorem. `--unproved` is required, and a proved build for this target is refused.
- **The dev and O3 code generators** (`codegen/quick`, `codegen/optimizing`). Only the baseline generator is ported, so the compiler is correct but slow. See [Later phases](#later-phases).
- **Vector operations, 16-byte atomics and the other operations that upstream's bootstrap backend already leaves out.** A function that uses one traps when called, as upstream does.
- Bazel, Linux on arm64, iOS, and the `zlib` and ray-tracer demos.

## Machines

| Machine | Facts (checked) | Role |
|---|---|---|
| M5 Max, `xor@10.100.0.125` | 18 cores (6 performance, 12 efficiency), 128 GiB, 16 KiB pages, macOS 27.2.1, Command Line Tools with clang 21, `ld`, `codesign`, `lldb`. Has FEAT_LSE, LSE2, PAuth, BTI, SME2, MTE; no SVE. Rosetta for Linux is installed. No Rust, no Homebrew. Bash is 3.2. `sudo` needs a password. 273 GB free. | Target and build machine |
| M1 Max, this Mac | 10 cores, 64 GB, Rust stable, Homebrew, Lima, QEMU | Editing; small tests |
| `silicon` | x86-64 Ubuntu 22.04, 1 CPU, 957 MB RAM | Too small to run the upstream bootstrap |

Code generation targets the features every M-series chip has (ARMv8.5-A with LSE), so binaries also run on the M1 Max. M5-specific features (SME2, MTE) are not used.

## How upstream bootstraps, and what is tied to x86-64 Linux

`rattle/bootstrap.sh` runs five stages:

| Stage | Built by | Code generator | Notes |
|---|---|---|---|
| 0 | Cargo | — | AnTT, for `x86_64-unknown-linux-musl` |
| 1 | AnTT, via `reference/stage0/stage0.sh` and `bootstrap/backend` | the AnTT backend (proved, emits x86-64 ELF directly) | About 2 h on 12 cores. Resolving `std` takes 17 GB. |
| 2 | stage 1 | baseline | Full compiler, linked into the AnTT "image" built by Cargo |
| 3 | stage 2 | dev (`quick`) | |
| 4, 5 | stage 3, 4 | O3 | Stages 4 and 5 must match byte for byte |

Stage 1's source includes the Rattle-side backend, so the backend that stage 2 onward uses has to exist before stage 1 is built.

Code that names x86-64 or Linux (executable code is `.rt`; specs and proofs are `.antt`):

| Part | `.rt` lines | `.antt` lines | Change needed |
|---|---|---|---|
| `compiler/backend/codegen/baseline` | 20,257 | 108,161 | Emits x86 instructions directly in 41 of 73 files. Needs an A64 version. |
| `compiler/backend/x86` (assembler) | 4,279 | 24,901 | Needs an A64 counterpart. |
| `compiler/backend/abi` | 17,949 | 72,574 | Layouts mostly carry over; foreign calls follow System V. |
| `compiler/backend/link` | 5,615 | 8,111 | Writes ELF. |
| `compiler/backend/object` | 3,275 | 4,631 | Rattle's own object format, mostly target-neutral. |
| `compiler/backend/runtime` | 2,590 | 19,437 | Hand-written x86 code: entry, `clone`, futex, vDSO, signals. |
| `bootstrap/backend` (AnTT) | — | 4,713 | `X64.antt`, ELF linker, runtime. The proof (`bootstrap/proof`, 40,446) is dropped. |
| `codegen/quick`, `codegen/optimizing` | 44,593 + 212,065 | 345,889 + 661,243 | Not ported in this phase. |
| `library/std` system calls | — | — | 302 Linux system calls as `#[system_call = "…"]` intrinsics, with Linux numbers, flags and structs |
| Target plumbing | 7 uses of `BuildTarget::X64Linux` | `RattleLanguage.Target` already describes endianness and word size as parameters | 244 crate roots say `#![targets("x86_64-linux")]` |
| `bootstrap/steps.sh` | — | — | Uses `/proc/meminfo`, GNU tools, musl, `--build-id` |
| AnTT (Rust, about 1.2M lines with tests) | — | — | Reads `/proc/self/{status,limits,statm,exe}`. Its cache needs `/proc/self/exe` and an ELF build ID. Its "proved" kernel is Linux-only. Upstream tests a non-Linux Unix path (`tools/cfg/any-unix.toml`). |

## Design

### D1. The minimal stage chain

| Stage | Built by | Output |
|---|---|---|
| 0 | Cargo, `aarch64-apple-darwin` | `antt` |
| 1 | AnTT running `stage0.sh` with a new A64 bootstrap backend | `build/stage1/bootstrap` (Mach-O) |
| 2 | stage 1, baseline A64 | `build/stage2/rattle`, linked with the AnTT image |
| 3 | stage 2, baseline | `build/stage3/rattle` |
| 4 | stage 3, baseline | `build/stage4/rattle`; must equal stage 3 byte for byte |

The dev and O3 stages are skipped, and stage 3 is built with `--baseline`. The script is `rattle/bootstrap-darwin.sh`. It reuses `bootstrap/steps.sh` through a host layer (D10). Like upstream, `./bootstrap-darwin.sh build/rattle` starts from an existing compiler and skips the AnTT stage.

### D2. Keep Linux semantics in MIR; translate system calls at the edge

`std`, the logic and the MIR stay as they are: programs still make Linux system calls, with Linux numbers, flags, structures and error codes. Generated code does not use `svc`. It calls `rattle_linux_syscall(nr, a0…a5)` in a new C library, `bootstrap/darwin/sys.c`. That library calls libSystem, converts arguments and results, and returns `-ENOSYS` for anything it doesn't handle.

Why: macOS has no stable system-call interface below libSystem. Raw numbers and arguments change between releases, and Go moved to libSystem for this reason. Translating at the edge leaves the 302 intrinsics and the `std` code unchanged, and only the calls the compiler makes need handling. Those are file I/O, metadata, directories, time, memory, threads, futexes, random bytes, exit, and a few process queries. That is about 40 calls, plus conversions:

| Linux | macOS |
|---|---|
| `open`/`openat` flags (`O_CREAT` 0x40, …) | Darwin values (`O_CREAT` 0x200, …) |
| `fstat`, `newfstatat`, `statx` | `fstat`/`fstatat`, converting `struct stat` |
| `getdents64` | `getdirentries64`, or `fdopendir`/`readdir`, writing Linux `dirent64` records |
| `mmap` flags (`MAP_ANONYMOUS` 0x20), `mremap` | Darwin flags (`MAP_ANON` 0x1000); `mremap` becomes map, copy, unmap |
| `futex` wait and wake | `os_sync_wait_on_address`, `os_sync_wake_by_address_any`/`_all` (macOS 14.4+; header checked on the M5 Max) |
| `clone` (threads) | `pthread_create` with an explicit stack size |
| `gettid`, `getrandom`, `sched_getaffinity` | `pthread_threadid_np`, `getentropy` (in 256-byte chunks), `sysctl hw.ncpu` |
| `clock_gettime` clock IDs, `prlimit64` resource numbers | Darwin IDs and numbers |
| `exit_group` | `_exit` |
| error numbers (`EAGAIN` 11, …) | converted from Darwin's (`EAGAIN` 35, …) by a table |

The same object is linked into stage 1 and into every later compiler, so both stages behave the same way.

### D3. Link with Apple's `ld`

Our writers produce only relocatable `MH_OBJECT` files: sections, symbols, and the ARM64 relocations `BRANCH26`, `PAGE21`, `PAGEOFF12` and `UNSIGNED`. The Command Line Tools `ld` links them with libSystem. It handles dyld, imports, `LC_MAIN`, the build version, and the ad-hoc code signature that arm64 macOS requires for every executable.

Why: macOS does not support static executables. A complete executable writer would need chained fixups, dyld load commands and a code signature. `ld` is already installed, and it becomes part of the trusted base, as AnTT's Rust toolchain already is.

The stage-2 "image" (AnTT, its facade and the allocator) is built by Cargo for `aarch64-apple-darwin`. The compiler's objects and `rattle.imports` go into a static archive that Cargo links into the image binary. `main.rs` already links `rattle.imports` this way. `ld` is run with `-no_uuid`, or the UUID is checked to depend only on content, so the stage-3 and stage-4 outputs can be compared.

### D4. Registers and calling convention

- `x18` is never used. Apple reserves it.
- `x29` always points to a valid frame record, as Apple requires. `x30` is the link register.
- `x28` holds Rattle's thread pointer, which `fs` holds on x86-64. It is callee-saved under AAPCS64, so C and Rust code that Rattle calls preserves it. The thread-start trampoline sets it.
- Upstream's bootstrap backend keeps temporaries below `rsp`. The A64 version gives them space in the frame instead of relying on a red zone, which a signal handler could overwrite.
- `sp` stays 16-byte aligned. Foreign calls follow Apple's AAPCS64 variant: variadic arguments go on the stack, and arguments narrower than 32 bits are extended by the caller.
- Large immediates use `movz`/`movk`. Addresses use `adrp`+`add`. Calls use `bl` with a 26-bit offset; `ld` adds branch islands if needed.

### D5. Memory ordering

x86-64 code gets ordering for free from TSO. On A64, every atomic load becomes `LDAR`, every atomic store `STLR`, and every read-modify-write an LSE instruction with acquire and release (`CASAL`, `SWPAL`, `LDADDAL`, `LDSETAL`, `LDCLRAL`, `LDEORAL`). Fences become `DMB ISH`. Plain loads and stores stay plain. This gives atomics at least the ordering they had on x86-64. It assumes MIR gives data races on plain accesses no meaning. That assumption has to be checked against `logic/semantics` before relying on it. Apple's hardware TSO mode is available only to Rosetta, so it is not an option.

### D6. Pages and memory

Pages are 16 KiB. `runtime`, `heap` and `std` have 44 matches for `4096`, `0x1000` or a page-size name, and each one is audited. Guard pages, `map_pages` and `remap_pages` round to 16 KiB. Stage 1 compiled code and the allocator must not assume 4 KiB alignment.

### D7. The A64 bootstrap backend (AnTT)

`bootstrap/backend-a64` is a copy of `bootstrap/backend`. The design first planned a new instruction set and a lowering of the words language to A64; what was built in M1 is simpler, and changes far less of upstream's text:

- `A64.antt` translates each x86-64 instruction that the backend writes to a fixed list of A64 instructions, as `Code.emit` encodes it. All the rest of the backend (words, frames, statements, control flow, data, the linker's layout) is upstream's and still writes x86-64 instructions. Each x86-64 register has an A64 register; `rsp` is x27, a stack of its own, so the hardware `sp` stays C's. Calls push the return address on x27's stack as x86-64 does. The carry flag is kept inverted, as A64's subtractions leave it, so each x86-64 condition has one A64 condition. A test compares the translation of about 100 instructions with what clang assembles.
- Jumps are 4 bytes and conditional jumps 8. The overflow branch, stubs and the image's own address use sequences that reach anywhere in the image.
- `Runtime.antt` is new: A64 routines that call C functions in `bootstrap/darwin/start.c` (pages, threads, futex waits) and one that hands Linux system calls to `bootstrap/darwin/sys.c`. They find those functions in `Settings`, which `start.c` fills in.
- The image's first page is a descriptor that `start.c` reads, in place of an ELF header, and pages are 16 KiB.
- `bootstrap/darwin/link-image.sh` makes a Mach-O program of the image with Apple's linker: the image's three parts become segments at fixed distances from each other, which macOS moves together.
- With `BOOTSTRAP_TARGET=a64`, `stage0.sh` and `assemble.sh` use this backend and check no theorem. The MIR's target stays `x86_64`, so layouts and the library's code paths are those of x86-64 Linux (D2).
- The layout is computed from sizes that the survey finds with every item at offset 0, so no code may change size with where things are: an item's address takes a fixed three-instruction sequence.
- A function that stage 0 gives no MIR is a stub that overflows when called, as one whose MIR can't be compiled is, where upstream's backend refuses the program. Stage 0 gives none to a function that it refuses, and to a system call that the reference doesn't know: it knows only `read`, `write`, `open`, `openat`, `exit_group`, `close`, `fstat`, `newfstatat`, `pwrite64`, `renameat2`, `unlinkat`, `getdents64`, `lseek`, `pread64`, `statx` and `report` (`reference/src/Encoding/Lang.antt`), which is what the compiler needs. So `thread::sleep`, clocks and pipes stop a program that stage 0 built, on either target.

### D8. The Rattle-side A64 backend

- `compiler/backend/aarch64`: the assembler and encoder, the counterpart of `compiler/backend/x86`, with the same instruction set as D7.
- `compiler/backend/codegen/baseline`: per-target code behind a small interface for prologues and epilogues, moves, arithmetic, calls, atomics and floats. Code that doesn't depend on the target (frames, scopes, generics, statics, signatures) is shared. The A64 half is new.
- `compiler/backend/abi`: AAPCS64 foreign calls. Layouts are kept, since x86-64 and AArch64 agree on the sizes and alignments of Rattle's types; a check confirms it.
- `compiler/backend/link`: a Mach-O object writer next to `elf/`. `rattle link` runs `ld`.
- `compiler/backend/runtime/darwin`: the entry point (called from libSystem's `main`), thread trampoline, thread pointer, traps (`BRK`) and report. System calls go through `sys.c`. The vDSO module is not used.
- Target plumbing: `BuildTarget::Arm64Darwin` in `compiler/resolve`, an `aarch64_darwin` value in `RattleLanguage.Target`, and the target added to the 244 `#![targets(…)]` attributes by script.

### D9. A development harness outside the trust chain

The Rattle-side backend is part of stage 1's source. Without a harness, every change to it needs a new AnTT stage 1, which upstream says takes about 2 h, and `stage0.sh` reuses nothing once the source changes. That turnaround is too slow for debugging a code generator.

The harness is upstream's unmodified x86-64 toolchain, running in a Lima VM on the M5 Max under Rosetta for Linux (arm64 Ubuntu, Apple's virtualization, about 14 CPUs and 64 GiB). It is built once with `./bootstrap.sh`. It compiles the modified compiler as an x86-64 binary, which then cross-compiles test programs to arm64 Mach-O objects. Those are linked and run natively on macOS through the shared folder. Rebuilding one backend crate and relinking takes minutes, not hours. The same setup gives differential tests: one program built for both targets must give the same output.

The harness only speeds up development. No harness output enters the D1 chain. Once a native stage 2 exists, `./bootstrap-darwin.sh build/rattle` takes over and the VM can be deleted. Lima comes from its release tarball, since there is no Homebrew. Apple has said Rosetta will be reduced after macOS 27; this affects only the harness.

### D10. Host tools on the M5 Max

`bootstrap.sh` needs Bash 4.4 or later, GNU coreutils 8.31 or later, findutils and sed. macOS has Bash 3.2 and BSD tools. Either they are built from source into `~/opt/gnu` (no `sudo`), or you install Homebrew, which needs your password. Rust `nightly-2026-08-15` is installed with rustup in the home directory. `steps.sh` gets a host layer: `sysctl hw.memsize` instead of `/proc/meminfo`, `shasum -a 256` where `sha256sum` is missing, the Cargo target, and linker flags.

AnTT changes: memory figures come from `task_info` and `getrlimit` instead of `/proc`. Its cache finds its own executable with `_NSGetExecutablePath` and uses the Mach-O `LC_UUID` instead of the ELF build ID. AnTT runs with `--kernel new` wherever the Linux-only proved kernel would be chosen. `antt-appendvec` detects x86 SHA instructions at run time; on arm64 it has to take its portable path, which needs checking.

## Work packages

Lines are new or changed code (`.rt`, `.antt`, C, shell). Turns are agent tool-call rounds, including reading, building and debugging.

| # | Package | Lines | Turns (low–high) |
|---|---|---|---|
| WP0 | M5 Max toolchain: GNU tools, rustup, Lima and the Rosetta VM | ~200 | 60–150 |
| WP1 | AnTT native on macOS: build, `/proc` replacements, cache, kernel choice, its test suite | 500–1,000 | 150–400 |
| WP2 | `sys.c` system-call translation, with unit tests | 1,500–2,500 | 200–450 |
| WP3 | Target plumbing (D8) and refusing proved builds | 300–600 + scripted edits | 80–200 |
| WP4 | A64 bootstrap backend in AnTT (D7) | 2,500–4,000 | 600–1,500 |
| WP5 | Rattle A64 assembler and encoder | 3,000–4,000 | 200–450 |
| WP6 | Baseline code generator for A64 | 15,000–22,000 | 1,500–3,500 |
| WP7 | AAPCS64 foreign calls; layout check | 2,000–4,000 | 200–500 |
| WP8 | Mach-O objects, `rattle link` with `ld`, imports, image via Cargo | 3,000–5,000 | 300–700 |
| WP9 | Darwin runtime: entry, threads, thread pointer, traps, 16 KiB pages | 1,000–2,000 | 200–500 |
| WP10 | `bootstrap-darwin.sh`, `steps.sh` host layer, reproducible output, the fixpoint | 300–600 | 150–400 |
| WP11 | Harness: cross builds, differential test runner | 300–600 | 100–250 |
| WP12 | Integration: test programs, full bootstrap runs, debugging miscompiles | — | 1,000–3,000 |
| | **Total** | **~30,000–47,000** | **4,740–12,000** |

## Milestones

| | Done when | Packages |
|---|---|---|
| M0 | AnTT builds natively on the M5 Max and passes its tests; the VM harness runs upstream `./bootstrap.sh` | WP0, WP1, start of WP11 |
| M1 | `stage0.sh` compiles a `core`-only program to arm64, and it runs and exits with the right status | WP2, WP3, WP4 |
| M2 | `stage0.sh` compiles `std` test programs (files, threads, locks) that run correctly | WP4, WP2 |
| M3 | The harness's cross compiler builds the baseline test programs for arm64, and their output matches x86-64 | WP5–WP9, WP11 |
| M4 | A native stage 1 is built and runs; it builds stage 2, and stage 2 compiles programs that run | WP10, WP12 |
| M5 | Stages 3 and 4 are identical; the unproved test programs pass; `bootstrap-darwin.sh` runs start to finish on the M5 Max | WP10, WP12 |

Expected order: M0 → M1 → M2. M3 can be worked on in parallel from M0 onward, because it uses the harness. M4 needs M2 and M3.

## Progress

**M0, 2026-12-20** (on the M5 Max unless noted):

- `bootstrap/darwin/setup-host.sh` installed GNU Bash 5.3, coreutils 9.12, findutils, sed, gawk, grep and diffutils under `~/opt/gnu`, and Rust `nightly-2026-08-15`, without `sudo`, in 8 minutes.
- AnTT builds natively for `aarch64-apple-darwin` in 6.5 minutes (10.7 on the M1 Max). Changes: the cache identifies the build by Mach-O `LC_UUID`; the memory meter asks Mach for the footprint, the machine's memory and what is available; the proved kernel maps memory with Darwin's numbers and gets zeroed pages back by a fixed mapping.
- AnTT's whole test suite passes: 9,712 passed, 0 failed, 59 ignored by upstream. Tests that need `ulimit -v`, `/dev/full`, a non-UTF-8 file name or a case-sensitive file system are skipped on macOS: 7 are compiled out, 2 return early when names differ only by case, 3 skip their `/dev/full` parts, 1 skips its non-UTF-8 part, and 1 writes to a pipe with no reader in place of `/dev/full`.
- `./bootstrap-darwin.sh --stage0-only` passes: AnTT, the generated sources and the mounts. The bootstrap's scripts now find Bash through `env`, since macOS's `/bin/bash` is 3.2.
- Upstream's `stage0.sh`, run by the native AnTT, compiles a `core`-only program in 4 min 56 s (6 jobs, with the harness VM busy alongside). The x86-64 executable it writes exits with the expected status when run in the harness VM under Rosetta.
- The harness VM (Ubuntu 24.04 arm64, 14 CPUs, 64 GiB, Rosetta) is set up. The Mac's proxy is on the local network, which the VM cannot reach, so the VM does not inherit it.
- Upstream's `./bootstrap.sh` got through stages 0 to 2 in the VM in 105 minutes (stages 0 and 1 about 72, stage 2 about 32, by the files' times). Stage 2's compiler then crashed with SIGSEGV at once under Rosetta, even for `--version`, though AnTT and the stage-1 compiler ran there. Under `qemu-x86_64` (user mode) it runs. The likely cause is the Rattle runtime's start-up: it finds the top of the stack and probes a large range below it with system calls that Rosetta handles itself, but this is not confirmed. The harness therefore runs Rattle-built compilers under QEMU (`harness.sh stage3`), which is slower than Rosetta.
- `harness.sh stage3` built upstream's stage 3 (the dev build of the compiler) from stage 2 under QEMU in 63 minutes. It runs under QEMU and, like stage 2, crashes under Rosetta. The O3 stages 4 and 5 were not built; the harness doesn't need them.

**M1, 2026-12-21:**

- `bootstrap/backend-a64` (D7) checks in AnTT with no hole and no error. `A64.antt` translates 103 test instructions to the same words as clang, but for three zero extensions that it writes in an equivalent 64-bit form.
- `BOOTSTRAP_TARGET=a64 reference/stage0/stage0.sh` compiled the `core`-only program `fn main() -> u8 { 42 }` on the M5 Max in 3 min 53 s (6 jobs, with AnTT's cache from M0). `bootstrap/darwin/link-image.sh` made a 203 KB Mach-O program of the 160 KB image, and it exits with status 42.

**M2, 2026-12-21:**

- `reference/tests/run.sh` with `BOOTSTRAP_TARGET=a64` builds its 105 programs, which use `std`, as one 3.1 MB arm64 program, and all of them print and return what they should on the M5 Max; its 147 verdicts pass too. The build takes 8 minutes, or 2 when stage 0's steps are kept.
- `bootstrap/darwin/tests/m2.rt` writes, reads, renames, measures (`statx`) and removes files, seeks and reads at offsets, and runs 8 threads that take a mutex and add atomically 8,000 times, and threads that return results. It passes.
- `bootstrap/darwin/tests/programs.py` builds tests from `tests/` in the same way. Of the 17 that it lists, 7 thread tests pass (atomics, handles, locks, parking, lazy, orphans, timeouts). Each of the other 10 uses a function that stage 0 refused, a system call that it doesn't know (`nanosleep`, `clock_gettime`, `pipe2`, `fcntl`), or a `main` whose result stage 0 can't report, and stops with SIGTRAP where it reaches that stub. Their output up to there matches, but for `io:standard`, whose order depends on buffering (see the last point).
- Fixes found on the way: an item's address had code whose size depended on the address, which made the linker refuse the program; a panic stops the program with SIGILL, as `ud2` does on x86-64; `sys.c` carries out `statx`; and stage 0's file `Uncompiled` was the same file as its `uncompiled` on macOS's file system, which ignores case, so its list of uncompiled functions could come out empty.
- Programs that stage 0 builds don't buffer standard output, on either target: the compiler calls `std::rt::enter_main` before `main`, and stage 0 doesn't.

**Stage 1 on the Mac, 2026-12-21:**

- `./bootstrap-darwin.sh --stage1-only` built the bootstrap compiler with the A64 backend in 40 minutes on the M5 Max: a 120 MB arm64 program. It leaves 10 functions uncompiled (float rounding, `sqrt`, `mul_add`, `to_u128` and two of the interpreter's float functions), all of which `bootstrap/uncompiled` allows, as for x86-64.
- That compiler still writes x86-64 code, so its output can be checked against upstream's. Run natively, it compiled the whole `rattle` compiler, as upstream's stage 2 does, in 16 min 45 s (crates in upstream's order and parallelism, without the link). All 628 files it wrote (objects, interfaces, codegen interfaces and shims) are identical, byte for byte, to those of the stage 2 that upstream's x86-64 stage 1 wrote in the harness VM from the same sources.

## Cost estimate (Claude Opus 5.5)

### Prices

From the Opus 5.5 model page on platform.claude.com, checked December 2026, per million tokens:

| Input | Output | Cache write, 5 min | Cache write, 1 h | Cache read |
|---|---|---|---|---|
| $4 | $20 | $5 | $8 | $0.20 |

### Model of one turn

Claude Code resends the conversation each turn, and almost all of it is read from the prompt cache. For long sessions with compaction, an average turn is assumed to be:

| | Tokens | Price | Cost |
|---|---|---|---|
| Context read from cache | 150,000 | $0.20 / M | $0.030 |
| New input (tool output, files), written to the 1-hour cache | 5,000 | $8 / M | $0.040 |
| Output, including thinking and code | 2,500 | $20 / M | $0.050 |
| **Per turn** | | | **$0.12** |

Waiting on long builds costs little: a check-in is about $0.03. Without the prompt cache, the same turn would cost about $0.67, so keeping the cache warm matters.

### Totals

| | Low (4,740 turns) | High (12,000 turns) |
|---|---|---|
| Cache reads | 711 M tokens: $142 | 1,800 M tokens: $360 |
| Cache writes | 24 M tokens: $190 | 60 M tokens: $480 |
| Output | 12 M tokens: $237 | 30 M tokens: $600 |
| **Subtotal** | **$569** | **$1,440** |
| With 30% for rework and dead ends | **$740** | **$1,870** |

**Expected: about $1,200 for Opus 5.5 alone. Range: $570–$1,900.**

| Package | Share of turns | Low | High |
|---|---|---|---|
| WP6 baseline code generator | 29–32% | $180 | $420 |
| WP12 integration and debugging | 21–25% | $120 | $360 |
| WP4 AnTT bootstrap backend | 12–13% | $72 | $180 |
| All other packages | 33–35% | $197 | $480 |

Running the mechanical packages (WP0, WP2, WP3, WP10, WP11, about 12% of turns) on Claude Sonnet 5.5 ($2 input, $10 output, cache reads at 5% of input) would cost about half as much for those packages. It saves roughly $35–$90.

### Machine and calendar time

- One full minimal bootstrap on the M5 Max is estimated at 5–11 hours: stage 1 by AnTT 2–4 h, stage 2 by the slow stage-1 compiler 1–3 h, stages 3 and 4 by baseline-only compilers 1–2 h each. Expect 10–20 full runs and many partial ones.
- The harness's one-time x86 bootstrap under Rosetta: 4–8 hours.
- Agent time at about 30 s per turn is 40–100 hours. Including builds and checkpoints with you, the calendar time is about 2–5 weeks.

## Risks and unknowns

1. **AnTT's speed and memory on macOS.** Stage 1 is the longest step. It may run slower without the Linux-only kernel or without huge pages, and the cache has to work (D10).
2. **x86 assumptions outside the backend.** For example: layout corner cases, stack probing, `bootstrap/skipped` and `bootstrap/uncompiled` lists made for x86, and the 16 KiB pages.
3. **Debugging without proofs.** Upstream's backends are proved; the ported ones are not. A miscompile shows up as a crash deep in a multi-hour build. The harness's differential tests (D9) and running stage 2 on small crates before a full self-build are the defenses.
4. **Plain accesses and ordering (D5).** If MIR's semantics give meaning to some races on plain accesses, those accesses need barriers on A64.
5. **Reproducible linking.** The fixpoint needs `ld`'s output (UUID, signature, load-command order) to depend only on its inputs.
6. **Rosetta.** Rattle-built x86-64 compilers crash under it (see Progress), so the harness runs them under QEMU, which is slower. Rosetta's future after macOS 27 affects only the harness.
7. **The estimate itself.** It is based on line counts and on how many turns porting work of this kind usually takes, not on measured progress. After M1 the estimate should be redone from real numbers.

## Later phases

These are not part of this estimate, and the figures are rough.

| Phase | Work | Opus 5.5 cost |
|---|---|---|
| Dev code generator (`codegen/quick`, 44,593 `.rt` lines) | Port to A64; makes the compiler and its output fast enough for daily use | $500–$1,300 |
| O3 (`codegen/optimizing`, 212,065 `.rt` lines) | Port to A64 | several thousand dollars |
| Theorems | A formal AArch64 and macOS model the size of `x86-model` (227k lines), plus reproving the backends | Research-scale work; not estimated |

## Licensing

Rattle is under the Apache License 2.0, and the fork follows its section 4:

- A file the fork adds starts with `Copyright 2026 The rattle-arm64 authors` and `SPDX-License-Identifier: Apache-2.0`, in the file's comment syntax. It does not say Anthropic.
- A file the fork changes keeps every notice it had and gets one more line below them: `Modified by the rattle-arm64 authors, YYYY-MM-DD`, the date of the first change. Upstream marks its own changes to others' files the same way.
- `NOTICE` keeps Anthropic's notices and says what the fork changed. `LICENSE` stays as it is.
- Generated files without a header, such as `Cargo.lock`, get no line.

## Where the code goes

```
ARM64-BOOTSTRAP.md                         this document
rattle/bootstrap-darwin.sh                 D1
rattle/bootstrap/darwin/sys.c              D2 (Linux system calls on macOS)
rattle/bootstrap/darwin/start.c            D7 (runs an image; pages, threads, futexes)
rattle/bootstrap/darwin/link-image.sh      D7 (makes a Mach-O program of an image)
rattle/bootstrap/darwin/host.sh            D10 (sourced by steps.sh)
rattle/bootstrap/darwin/setup-host.sh      D10 (GNU tools and Rust, without sudo)
rattle/bootstrap/backend-a64/              D7
rattle/compiler/backend/aarch64/           D8 assembler
rattle/compiler/backend/codegen/baseline/src/target/{x86,a64}/
rattle/compiler/backend/link/src/macho/
rattle/compiler/backend/runtime/src/darwin/
antt/crates/*                              D10 changes, behind cfg(target_os = "macos")
rattle/bootstrap/darwin/harness/          D9 (lima.yaml, harness.sh)
```
