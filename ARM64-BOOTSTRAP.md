# Rattle on Apple Silicon: a minimum runnable bootstrap

Design and cost estimate, December 2026. Fork: `bumfo/rattle-arm64`, branch `dev`. Upstream: `anthropics/rattle` at `3237c14`.

How fast the compiled programs are, version by version, is in [ARM64-BENCHMARKS.md](ARM64-BENCHMARKS.md). How upstream's optimizers work, which this port builds on, is described in [rattle/docs/optimizers](rattle/docs/optimizers/README.md). What is proved of programs for a Mac is in [ARM64-PROOF.md](ARM64-PROOF.md).

> [!WARNING]
> **`rattle build` checks none of a program's proofs.** Plain Rattle code doesn't test indices or overflow at run time, because its proofs are meant to rule out both. Without them a wrong index can silently read or overwrite other memory, even in safe code. [Prove the program](#checking-a-programs-proofs-on-a-mac) before you rely on it.

## Goal

A native `rattle` compiler on the M5 Max, built from source by a chain that runs on that machine. The chain is done when:

1. AnTT builds and runs natively on macOS arm64.
2. AnTT compiles the compiler from source into an arm64 Mach-O executable (stage 1). No x86 binary takes part.
3. That compiler builds itself, and two consecutive self-builds are identical byte for byte.
4. The final compiler builds and runs unproved programs (`rattle build --unproved`) and passes the unproved test programs that do not need the features left out below.

The target is named `aarch64-darwin`, after the existing `x86_64-linux`. Rust calls it `aarch64-apple-darwin`.

### What the port has

Since 2026-12-24:

- All three code generators write AArch64 code: the baseline, dev and O3. Dev and O3 leave a function that they can't compile to the baseline, as on x86-64.
- `rattle build --unproved --target aarch64-darwin` works at each level: at dev by default, at O3 with `-O3`, and with `--baseline`. Since 2026-12-25 it writes the macOS program itself, with its signature. Only for a program that calls foreign code it writes an image, of which `bootstrap/darwin/link-image.sh` makes the program (D3).
- The compiler that `./bootstrap-darwin.sh` leaves is itself built at O3, as upstream's is.
- `std` for macOS, foreign calls from Rattle to C, and the show cases of `examples/`: zlib, the ray tracer and `exprc`.

[Building a program](#building-a-program) says how to use it, and [Tests](#tests) what stands behind it.

### Not included

- **Theorems for `rattle build`'s files, for foreign code and for the compiler.** Only the file that `rattle verdict --target aarch64-darwin --baseline` writes has a theorem ([ARM64-PROOF.md](ARM64-PROOF.md)). `rattle build` requires `--unproved`.
- **Vector operations, 16-byte atomics and the other operations that upstream's bootstrap backend already leaves out.** A function that uses one traps when called, as upstream does.
- Calls from C to Rattle code (D4), and signals and sockets in `std` (D2).
- `rattle build --incremental`.
- Bazel, Linux on arm64 and iOS.

## Machines

| Machine | Facts (checked) | Role |
|---|---|---|
| M5 Max | 18 cores (6 performance, 12 efficiency), 128 GiB, 16 KiB pages, macOS 27.3.1 (26C91) since 2026-12-25 and 27.2.1 (26B131) before, Command Line Tools with clang 21, `ld`, `codesign`, `lldb`. Has FEAT_LSE, LSE2, PAuth, BTI, SME2, MTE; no SVE. Rosetta for Linux is installed. No Rust, no Homebrew. Bash is 3.2. `sudo` needs a password. 273 GB free. | Target and build machine |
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
| 3 | stage 2, dev | `build/stage3/rattle` |
| 4 | stage 3, O3 | `build/stage4/rattle` |
| 5 | stage 4, O3 | `build/stage5/rattle`; must equal stage 4 byte for byte |

These are upstream's stages, and O3 reads the same profile as there (`compiler/cli/rattle/profile.txt`). Until 2026-12-24 there were only four, all at the baseline, and stages 3 and 4 had to be equal: the entries under [Progress](#progress) up to that day are about those. The script is `rattle/bootstrap-darwin.sh`. It reuses `bootstrap/steps.sh` through a host layer (D10). Like upstream, `./bootstrap-darwin.sh build/rattle` starts from an existing compiler and skips the AnTT stage.

Stages 2 to 5 are the whole compiler, the crate `compiler/cli/rattle` with the prover, and the script installs stage 5 as `build/rattle`. Stage 1 is the compiler without the prover, `compiler/cli/bootstrap`, as upstream's is. For AArch64 code (`--target aarch64-darwin`) the compiler takes `interface`, `codegen-interface`, `mir`, `shims`, `bodies`, `export`, `test-list`, `object`, `build` without `--incremental`, and `link`. The default target stays x86-64 Linux.

At the end the script writes to `build/stage2` what programs at dev and O3 read of the library, beside the library's files at the baseline that stage 1 wrote there. `build/rattle` first has to write those again to the same bytes. So a compiler built at O3 and one built at the baseline agree on the library.

After a change to the compiler, `bootstrap/darwin/rebuild.py` builds it again without the stages, and compiles only the crates that the change reaches.

#### Building a program

Both scripts need what `./bootstrap-darwin.sh` left, and the GNU tools first on `PATH`. Neither checks a proof (see the warning at the top).

| To build | Run in `rattle/` |
|---|---|
| One crate that uses only the standard library | `bootstrap/darwin/build-program.sh [--level LEVEL] [--notes] FILE OUTPUT` |
| A `rattle_binary` or `program_test` of this repository, with the crates that it uses | `bootstrap/darwin/build-target.py [--level LEVEL] //FOLDER:NAME OUTPUT` |

`LEVEL` is `dev`, the default as for `rattle build`, `o3` or `baseline`. `build-program.sh --notes` also names each function that dev or O3 leaves to the baseline. Both end with `link-image.sh`, which only copies a file that is a program already. So clang, `ld` and `codesign` are needed only for a crate that calls C. Such a crate gets the C files' objects as further arguments of `build-program.sh`. At `o3` it is then compiled with `rattle object -O3 --whole-program`, since `rattle build -O3` takes no foreign code, on x86-64 too.

### D2. System calls: libSystem, and a translation layer for stage 1

Programs call macOS through libSystem, never with `svc`, since macOS has no stable interface below that library. There are two ways, and only the first is in what the native compiler builds.

**From stage 2 on (M3s): `std` for macOS.** [`rattle/library/darwin`](rattle/library/darwin/README.md) makes it from upstream's `std` with a patch and four new files. It declares libSystem's functions with `#[system_call = "openat"]` and the like, and uses Darwin's numbers, flags, structures and error codes. The upstream sources stay as they are, with their proofs. It is a patch because `.rt` files can't choose by operating system: they allow only `cfg(test)`, and so does the reference front end.

- `compiler/backend/runtime/src/system_library.rt` lists the 50 functions that can be named, and how each reports an error. For each one that a program uses, `call` there writes a routine that moves the arguments to C's registers (and `openat`'s mode and `fcntl`'s argument to the stack, where Apple's ABI has variable arguments), calls the function through a slot, and gives minus `errno` if it failed.
- The runtime lists the names in a static. Of a program without foreign code, the linker makes them the imports of the executable, and dyld puts the functions' addresses in the slots. An image has the same list. `link-image.sh` writes a table of those symbols, Apple's linker finds them in libSystem, and `start.c` copies their addresses to the slots.
- Signals, sockets and `std::os::linux` are left out. The README lists every difference.

**Stage 1: Linux system calls, translated.** AnTT builds stage 1 with upstream's `std`, for which the logic and the MIR have only Linux's calls. Stage 1 hands them to `rattle_system_call(nr, a0…a5)` in a C library, `bootstrap/darwin/sys.c`. That library calls libSystem, converts arguments and results, and returns `-ENOSYS` for anything it doesn't handle.

Translating at the edge leaves the 302 intrinsics and the `std` code unchanged, and only the calls the compiler makes need handling. Those are file I/O, metadata, directories, time, memory, threads, futexes, random bytes, exit, and a few process queries. That is about 40 calls, plus conversions:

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

`link-image.sh` links `sys.c` only into an image of the bootstrap backend (version 1 of the layout in D3). An image of the native code generator (version 2) has the list of names instead.

### D3. The executable, and the descriptor image

**A program without foreign code**, since 2026-12-25. The linker writes the executable itself, from one list of objects as for Linux (`compiler/backend/link/macho`). No clang, `ld` or `codesign` takes part. In a verdict's file this is part of [what is proved](ARM64-PROOF.md), in others it is tested.

| Segment | Rights | Holds |
|---|---|---|
| `__PAGEZERO` | none | the first 4 GiB of addresses |
| `__TEXT` | read, execute | one page with the header and the load commands |
| `__DATA_CONST` | read, write | one page with a slot for each imported function |
| `__CONST` | read | the list of pointers, and the constants |
| `__CODE` | read, execute | the code |
| `__DATA` | read, write | the variables, and all that starts as zeros |
| `__LINKEDIT` | read | what dyld binds, and the signature |

- Pages have 16 KiB, no segment is writable and executable, and macOS may load the program anywhere. dyld only fills the slots. The program itself adds the load address to the pointers in its statics, as on Linux.
- The ad hoc signature has the SHA-256 of each page (`compiler/backend/link/sha256`), and the flag of the hardened runtime, so dyld inserts no other library. macOS kills a program that uses a page with a changed byte.
- Nothing in the file depends on its name, its folder or the time. Where the code can panic, the file has the source's path as it was given to the compiler, as on Linux. The same program, given with the same path, has the same bytes on each Mac. Its UUID is made from the hashes, and the signature calls each program `rattle`.
- It has no symbols and needs macOS 14.4. The bytes are those that [the model of macOS](a64-model/macos/README.md#the-plain-file) defines, and the file with its zeros has less than 4 GiB.
- The theorems of the two crates say that the writer doesn't panic, that each size and offset fits in its field, and, but for the parts that hash in parallel, that it ends. That the file is one of the model's is proved [beside the claim](rattle/compiler/backend/refinement/darwin/README.md#the-linkers-file). That macOS loads such a file as the model says is assumed, and tested.

**A program that calls foreign code, and the compiler itself**, go through an image. The plan was a writer of relocatable Mach-O objects for Apple's `ld`. What was built is simpler: for AArch64 code (`--target aarch64-darwin`), Rattle's own linker lays the program out as it does an ELF executable, but on 16 KiB pages, and writes the descriptor image that stage 1 already uses (D7, `compiler/backend/link/src/image.rt`). `bootstrap/darwin/link-image.sh` puts the image and `start.c` into a Mach-O program with `clang` and `ld`, which add dyld's load commands, libSystem and the ad-hoc signature. The image's code reaches everything by distances, so macOS may move it as a whole.

On x86-64, a program that calls foreign code is linked twice: the system's linker makes an "image" of the foreign code and libc, and `rattle link --image` adds Rattle's code to it. This target needs no such image (M4). The descriptor names the foreign functions that the program calls, as it names libSystem's, `link-image.sh` takes further files to link with, and Apple's linker finds the functions there or in libSystem. `start.c` then copies their addresses into the image.

So AnTT comes in as a static library. `bootstrap/darwin/image` is a Cargo package with AnTT, upstream's facade over it and the shims that stage 1 writes (`antt.shims`). `build_image` in `host.sh` builds it once, as `libimage.a`, and stages 2 to 5 link with it. Its allocator is mimalloc, as in AnTT's own program:

- Upstream's allocator for the image (`bootstrap/image/allocator.rs`) can't run on macOS as it is. It uses `std::sync::Mutex`, which on macOS allocates when it is first taken, so the allocator calls itself until the stack is full.
- Version 3.3.2 of mimalloc crashes on macOS if a thread's first request is to reallocate a block in place. The facade's threads do that, so the image has version 2, which the same Cargo package offers. Stage 0 has version 3.3.2, as AnTT does; no crash of it has been seen.

### D4. Registers and calling convention

The baseline generator keeps its x86-64 instruction set, and each instruction has fixed native A64 code (D8). Each x86-64 register has an A64 register:

| x86-64 | rax | rcx | rdx | rsi | rdi | r8 | r9 | r10 | r11 | rbx | r12 | r13 | r14 | r15 | rbp | rsp |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A64 | x0 | x1 | x2 | x3 | x4 | x5 | x6 | x7 | x8 | x19 | x20 | x21 | x22 | x23 | x29 | sp |

- r14, the thread pointer, is x22, and r15, the stack's limit, is x23. Both are callee-saved under AAPCS64, so C code that the runtime calls keeps them.
- `x18` is never used; Apple reserves it. x9 to x12, x16 and x17 are scratch within one instruction's code, as are v16 and v28 to v31; v30 and v31 hold the 32-byte vector register. xmm0 to xmm7 are v0 to v7.
- x24 is no register of Rattle code. The runtime keeps C's `sp` there while Rattle code runs on its own stack.
- A call is `bl` or `blr` and leaves its return address in x30. Each function, and each routine of the runtime, first pushes x30, as x86-64's `call` pushes the return address, and then has x86-64's code: the saved x29 is at `[x29]`, the return address at `[x29 + 8]`, and stack arguments start at `[x29 + 16]`. `ret` pops the address into x17 and goes there, and a jump to another function pops it into x30 first. `sp` is then 8 bytes off alignment at times, so an access through `sp` copies its address into x17 before. The baseline keeps every value in the frame.
- Conditions: each x86-64 condition is one A64 condition, whatever set the flags: "below" is `lo`. After an addition A64's carry is the opposite of x86-64's, so the generator reads the carry of an addition only with `adc` and its like, never by a condition. After a comparison of floats it asks for "greater" where x86-64 has "above", since a NaN gives other flags.
- Large immediates use `movz`/`movk`/`movn`. A call or jump to a symbol is `adrp`, `add` and `blr`/`br` through x16, which the linker turns into `nop`, `nop`, `bl`/`b` when the target is within 128 MiB. A symbol's address is `adrp`+`add`, a label's `adr`, and a conditional jump to a label `b.cond` and a `nop`, which becomes an inverted `b.cond` and a `b` beyond 1 MiB.
- Rattle code calls a C function through an adapter that the link writes (`compiler/backend/abi/ffi/adapters/src/a64.rt`), as on x86-64. It moves the arguments from Rattle's registers to those of Apple's variant of AAPCS64: structs of up to four equal floats in float registers, other values of up to 16 bytes in one or two word registers, larger ones by the address of a copy, numbers on the stack at their own size, and narrow integers extended. C code can count on 128 KiB of stack.
- C code can't call Rattle code yet. A program with an `extern "C" fn` of its own is refused; the compiler has none. A C function with variable arguments can't be told from its declaration in Rattle, and Apple's ABI passes those differently, so such a call would pass wrong values.

### D5. Memory ordering

x86-64 code gets ordering for free from TSO. On A64, every atomic load becomes `LDAR`, every atomic store with release ordering `STLR`, and every read-modify-write (and a sequentially consistent store) an LSE instruction with acquire and release (`CASAL`, `SWPAL`, `LDADDAL`). Before a `CASAL` two instructions make its address depend on the compare register, since Arm's text doesn't order its load after the one that gave the compare value. A fence of dev or O3 is `DMB ISH`; the baseline's is an atomic addition to the stack, as on x86-64. The baseline asks for `LDAR` and `STLR` with `Assembler::emit_ordered`, which writes a plain `mov` for x86-64. Plain loads and stores stay plain. This gives atomics at least the ordering they had on x86-64. It assumes MIR gives data races on plain accesses no meaning. That assumption has to be checked against `logic/semantics` before relying on it. Apple's hardware TSO mode is available only to Rosetta, so it is not an option.

The tables that generic code builds at run time (`compiler/backend/abi/tables`) are not MIR's memory, and their threads do share it with plain loads and stores: upstream's proof counts on x86-64's order. So in A64 code `Assembler::keep_order` puts a barrier after each load (`DMB ISHLD`), before each store (`DMB ISHST`) and around each atomic instruction (`DMB ISH`) of the routines that build tables, and a function's entry reads the word that says that its table is ready with `LDAR`. M4's first compilers lacked this (see Progress).

### D6. Pages and memory

Pages are 16 KiB. `runtime`, `heap` and `std` have 44 matches for `4096`, `0x1000` or a page-size name, and each one is audited. Guard pages, `map_pages` and `remap_pages` round to 16 KiB. Stage 1 compiled code and the allocator must not assume 4 KiB alignment.

### D7. The A64 bootstrap backend (AnTT)

`bootstrap/backend-a64` is a copy of `bootstrap/backend`. The design first planned a new instruction set and a lowering of the words language to A64; what was built in M1 is simpler, and changes far less of upstream's text:

- `A64.antt` translates each x86-64 instruction that the backend writes to a fixed list of A64 instructions, as `Code.emit` encodes it. All the rest of the backend (words, frames, statements, control flow, data, the linker's layout) is upstream's and still writes x86-64 instructions. Each x86-64 register has an A64 register; `rsp` is x27, a stack of its own, so the hardware `sp` stays C's. Calls push the return address on x27's stack as x86-64 does. The carry flag is kept inverted, as A64's subtractions leave it, so each x86-64 condition has one A64 condition. A test compares the translation of about 100 instructions with what clang assembles.
- Jumps are 4 bytes and conditional jumps 8. The overflow branch, stubs and the image's own address use sequences that reach anywhere in the image.
- `Runtime.antt` is new: A64 routines that call C functions in `bootstrap/darwin/start.c` (pages, threads, futex waits) and one that hands Linux system calls to `bootstrap/darwin/sys.c`. They find those functions in `Settings`, which `start.c` fills in.
- The image's first page is a descriptor that `start.c` reads, in place of an ELF header, and pages are 16 KiB.
- `bootstrap/darwin/link-image.sh` makes a Mach-O program of the image with Apple's linker: the image's three parts become segments at fixed distances from each other, which macOS moves together. The bootstrap backend always takes this way.
- With `BOOTSTRAP_TARGET=a64`, `stage0.sh` and `assemble.sh` use this backend and check no theorem. The MIR's target stays `x86_64`, so layouts and the library's code paths are those of x86-64 Linux (D2).
- The layout is computed from sizes that the survey finds with every item at offset 0, so no code may change size with where things are: an item's address takes a fixed three-instruction sequence.
- A function that stage 0 gives no MIR is a stub that overflows when called, as one whose MIR can't be compiled is, where upstream's backend refuses the program. Stage 0 gives none to a function that it refuses, and to a system call that the reference doesn't know: it knows only `read`, `write`, `open`, `openat`, `exit_group`, `close`, `fstat`, `newfstatat`, `pwrite64`, `renameat2`, `unlinkat`, `getdents64`, `lseek`, `pread64`, `statx` and `report` (`reference/src/Encoding/Lang.antt`), which is what the compiler needs. So `thread::sleep`, clocks and pipes stop a program that stage 0 built, on either target.

### D8. The native A64 code generator

As built for M3, which keeps upstream's text far more than the per-target split first planned. The last points are about dev and O3, which came on 2026-12-24:

- `compiler/backend/aarch64`: A64 encodings, and the process's choice of target (`aarch64::choose`, which `--target aarch64-darwin` calls). The choice has two versions. In the crate's own `choice.rt`, which the proofs cover, the answer is always x86-64, so a compiler built from it refuses `--target aarch64-darwin`. A build on a Mac takes the file of the same path below `bootstrap/darwin/overlay` in its place, from stage 1 on (`generate_sources_for_mac` in `host.sh`). Other crates have such files too, which write AArch64 code at dev and O3; the files that they replace have functions with `requires { ⊥ }`, for the proofs.
- `compiler/backend/x86/assembler/src/a64.rt`: native A64 code for each instruction of the baseline's x86-64 instruction set, chosen by `Assembler` when the target is AArch64. What only AArch64 code needs has functions of its own there (`push_link`, `pop_link`, `add_borrow`, `lower_atomic`), so the x86-64 instruction set and its specs are upstream's.
- `compiler/backend/codegen/baseline`: branches for AArch64 where x86-64's `call` and `ret` show through (function entry and exit, thunks, `main`'s thunk), where a jump table's entries are 4 bytes, and for atomics.
- `compiler/backend/object`: the relocations of D4 (`Page`, `Call`, `Jump`, `Branch`, `Branch19`, `Adr`).
- `compiler/backend/link`: 16 KiB pages, the executable and the descriptor image (D3).
- `compiler/backend/runtime/src/macos.rt` and `macos/`: the runtime of a program without foreign code, since 2026-12-25. dyld calls `Start` as C's `main`. That checks that pages have 16 KiB, maps a stack of 4 GiB for the main thread, copies the arguments and variables above it, and ends the process with `_exit`. The routines call libSystem: `mmap` for pages, `pthread_create` for a thread, which then runs on a region of our own with a page below it that no one may touch, and `os_sync_wait_on_address` and its like for waits, each after a load of the word. A thread's first code keeps x19 to x28 and d8 to d15 for C. Overflow is `brk`, a panic `udf`. A panic's report is a `write` to standard error with a mark in the upper half of the descriptor's register, which macOS ignores. No routine there grows a mapping: the proof needs one that does no more than answer null, and the heap then makes a new mapping and copies.
- `compiler/backend/runtime/src/darwin.rt`: the runtime of a program with foreign code. `start.c` calls its `Start` on the main stack it made, and its routines call `start.c`'s functions (pages, threads, futex waits, the report) and libSystem's (D2). Only this one has `RATTLE_CRASH_REPORT`.
- `compiler/backend/runtime/src/foreign.rt`: the list of the C functions that a program imports, and a stub for each that goes on to the address that `start.c` filled in.
- `compiler/cli`: `--target aarch64-darwin` (D1). `src/macos.rt` links a program that calls foreign code.
- `cfg` answers for the chosen target: `target_arch = "aarch64"`, `target_os = "macos"`, `target_vendor = "apple"`. So each step of a crate has to be given the same `--target`. No step checks that of its inputs: `link` without the option writes an x86-64 Linux executable that holds AArch64 code.
- `compiler/backend/a64_lower`: the A64 code for each operation that dev and O3 know from x86-64, and what A64's flags mean after it. Its `encode` has a function for each A64 instruction. In `compiler/` this crate and `a64_back` are empty, and their code is in `overlay/`.
- `compiler/backend/codegen/quick` (dev): the steps before machine code are upstream's. `emit/a64.rt` and `encode/a64.rt` in `overlay/` write the A64 code, and make a jump that doesn't reach far enough longer. If the function is so large that a jump could still miss its target, dev declines it.
- `compiler/backend/codegen/optimizing` (O3): the passes up to the allocation of registers are upstream's, with A64's registers (`x86/target`). `a64_back` in `overlay/` then turns the result into A64 code, improves that code, and lays it out. In place of a call of the runtime's routine that grows a mapping it writes code of its own, which asks `mmap` for the pages after the mapping (`pages.rt`). O3 also makes the library for dev builds, so their lists grow like that too. Shared generic code goes to the baseline if it uses a generic type or a witness in a way that O3 has no shared code for.
- No theorem covers dev and O3 here. The baseline's code, the linker and the runtime have proofs in a tree of their own ([ARM64-PROOF.md](ARM64-PROOF.md)). In the tree of the x86-64 compiler each function that only AArch64 code needs has `requires { ⊥ }`, a condition that never holds, so the proofs of the x86-64 compiler show that it is never called there, and say nothing about what it does (see [the follow-up](#follow-up-the-x86-64-proofs)). The A64 code of dev and O3 has only tests: encodings checked against clang (`bootstrap/darwin/tests/aarch64-encodings.py`), and programs whose output is compared with x86-64's.
- That code stops with a panic at a bad index, an overflow or a number that doesn't fit in the field of an instruction. Plain Rattle tests none of these at run time. So the copies that a Mac compiles put each module with such code in the Rust dialect (`checked_modules` in `bootstrap/darwin/host.sh`), and `compiler/backend/aarch64` has a second version of `fields.rt`, like that of `choice.rt`. All modules of `overlay/` are in that dialect themselves, but for those of `compiler/cli/mac`, which `bootstrap/proof-a64` proves as they stand. The encoders of `a64_lower`, dev and O3 test each number against its field with that `fields.rt`. The files that the proofs read don't change. A lossy cast is not caught, and neither is a wrong argument to a function of upstream's whose `requires` nothing checks. `bootstrap/darwin/tests/checked.py` checks that the tests are in.

### D9. A development harness outside the trust chain

The Rattle-side backend is part of stage 1's source. Without a harness, every change to it needs a new AnTT stage 1, which upstream says takes about 2 h, and `stage0.sh` reuses nothing once the source changes. That turnaround is too slow for debugging a code generator.

The harness is upstream's unmodified x86-64 toolchain, running in a Lima VM on the M5 Max under Rosetta for Linux (arm64 Ubuntu, Apple's virtualization, about 14 CPUs and 64 GiB). It is built once with `./bootstrap.sh`. It compiles the modified compiler as an x86-64 binary, which then cross-compiles test programs to arm64 Mach-O objects. Those are linked and run natively on macOS through the shared folder. Rebuilding one backend crate and relinking takes minutes, not hours. The same setup gives differential tests: one program built for both targets must give the same output.

The harness only speeds up development. No harness output enters the D1 chain. Once a native stage 2 exists, `./bootstrap-darwin.sh build/rattle` takes over. The VM has one more use since: [the recheck](#the-recheck-on-a-mac) runs `listing` in it. Lima comes from its release tarball, since there is no Homebrew. Apple has said that Rosetta will be reduced after macOS 27. What that means for programs in a Linux VM is under [Risks](#risks-and-unknowns), point 6.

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

From M3 on, the plan was revised on 2026-12-21: from stage 2 on, the compiler writes native A64 code with Apple's ABI (D4, D8), and later programs call macOS through libSystem with Darwin's semantics, not through `sys.c`.

| | Done when | Packages |
|---|---|---|
| M0 | AnTT builds natively on the M5 Max and passes its tests; the VM harness runs upstream `./bootstrap.sh` | WP0, WP1, start of WP11 |
| M1 | `stage0.sh` compiles a `core`-only program to arm64, and it runs and exits with the right status | WP2, WP3, WP4 |
| M2 | `stage0.sh` compiles `std` test programs (files, threads, locks) that run correctly | WP4, WP2 |
| M3 | The compiler writes native A64 code for `aarch64-darwin` (baseline only). Stage 1, rebuilt from this source, compiles test programs for it on the M5 Max, and their output matches x86-64's. They still make Linux system calls through `sys.c` | WP5–WP9, WP11 |
| M3s | `std` and the runtime call libSystem with Darwin's numbers, flags, structures and error codes; the file, thread and time tests pass so, and no program contains `rattle_system_call`. Signals and sockets are left out | WP2, WP9 |
| M4 | Stage 1 builds a native stage 2, with the Darwin `std` and the AnTT image built by Cargo for `aarch64-apple-darwin`; stage 2 compiles programs that run | WP7, WP8, WP10, WP12 |
| M5 | Stages 3 and 4 are identical; the unproved test programs pass; `bootstrap-darwin.sh` runs start to finish on the M5 Max | WP10, WP12 |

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

**M3, 2026-12-21:**

- The native code generator of D4 and D8 is written. To test it without rebuilding stage 1 each time, the native stage 1 compiles the changed compiler to x86-64 objects, which link into an x86-64 compiler that runs under QEMU in the harness VM. That compiler, with `--target aarch64-darwin`, compiles programs to images, and `link-image.sh` makes macOS programs of them on the M5 Max.
- Its A64 code for 149 test cases is the same as clang's (`bootstrap/darwin/tests/aarch64-encodings.py`).
- `fn main() -> u8 { 42 }` exits with 42; a program that prints and loops prints what it should; `bootstrap/darwin/tests/m2.rt` (files, 8 threads with a mutex and atomics, threads' results) passes; a test of 128-bit arithmetic (comparisons, division, multiplication, parsing, printing) gives the right answers.
- The bootstrap compiler itself, all 77 crates with the library, compiled for `aarch64-darwin` in the VM in 8 minutes, gives a 22 MB macOS program. Run natively, it compiles the same 77 crates for `aarch64-darwin` in 12 seconds (75 s of processor time), and every object is identical, byte for byte, to what the x86-64 compiler wrote under QEMU. Its link gives the same image too. So the A64 compiler reproduces itself; the interfaces it used came from stage 1.
- Bugs found on the way: the tables' routines (D4) found their arguments 8 bytes off, since `bl` pushes nothing; and 128-bit division gave wrong quotients, since x86-64's `div` divides all of rdx:rax, which the first lowering didn't. `link-image.sh` now links under one name, since the linker's UUID depends on the output's name, so the same image always gives the same program.
- Stage 1, rebuilt from this source by `./bootstrap-darwin.sh` in 43 minutes, compiles the 18 programs that `programs.py` lists by default for `aarch64-darwin`, and all of them print and return what they should, as on x86-64.
- The script then builds stages 2, 3 and 4 natively, the compiler without the prover (D1): 8 minutes for stage 2 with the slow stage 1, and under 2 minutes for each of the others. The whole run, from stage 0, took 57 minutes on the M5 Max. Stages 2, 3 and 4 are equal in every file: stage 1 already writes the same code as the native compiler.
- With stage 4's compiler, `programs.py` takes the 882 program tests of `tests/` and `library/*/tests`, builds them natively as one program, and checks each one's output and status against its `program_test`. The compiler refuses 1, whose macro is exported at its crate's root, which it isn't when the programs share a crate. 703 of the 708 others pass. Of the 5 that don't, 2 meet differences of the file system (the device number of `/dev/null`; APFS refuses a name that isn't UTF-8), 2 make Linux system calls of their own (`tee`, `sched_getattr`, `gettid`) through `std::os::linux`, which M3s takes away, and 1 prints its crate's name, which is not its own when the programs share a crate. Passed over: 173 that need another crate, a setting that the script doesn't make (`ulimit`, a stack size, C code), x86-64 assembly, a network or O3.
- Bugs found by the tests: a table routine that jumped to another function on its way out left `sp` 8 bytes low, which macOS stops with SIGBUS at the next access through `sp`; such a jump now takes the return address back first, as x86-64's `jmp` leaves it for the callee's `ret`. A float out of an integer's range converted to that integer's limit, where x86-64's `cvttsd2si` gives 2^63, on which `float_to_u64` relies. A thread with a tiny stack had none above the reserve. The linker refused A64 images of 2 GiB to 4 GiB, which `adrp` reaches without stubs. `sys.c` now carries out `nanosleep`, `clock_nanosleep`, `pipe`, `fcntl`'s `F_DUPFD`, links, modes and owners and their `*at` forms, `utimensat`, and `pwritev2`'s `RWF_APPEND` and `RWF_DSYNC`; it gives 0 for an empty list of buffers, as Linux does, where macOS refuses it. `remap_pages` grows a mapping in place when the pages after it are free, as `mremap` does.
- Left: foreign calls (AAPCS64), which `--image` and so the prover's stage 2 need (M4).

**M3s, 2026-12-22:**

- `std` for macOS calls libSystem with Darwin's semantics (D2). No program that the native compiler builds contains `rattle_system_call` or `sys.c`, and that includes the compiler's own stages from 2 on. Stage 1 still does, since AnTT builds it with upstream's `std`.
- `bootstrap/darwin/tests/m3s.rt` checks what differs from Linux: the fields of `struct stat` and `struct dirent`, folders of 3,000 files, links, times, flags, error numbers and their texts, offsets, pipes, clocks and limits of paths. It passes.
- `programs.py` now has 989 program tests to take, since it covers the packages of `library/std/tests` too: 751 pass and 2 fail, neither because of macOS (one prints its crate's name, one needs a macro at its crate's root; both share a crate with other tests here). It passes over 236: 217 as before, 12 that use sockets, signals or `std::os::linux`, and 7 that expect Linux's numbers or a file name that APFS refuses, for which `m3s.rt` has macOS's version.
- The compiler that uses this `std` builds itself, and two consecutive builds are the same in every byte. A build of all 77 crates takes 51 seconds when each crate waits only for the crates that it uses.
- `./bootstrap-darwin.sh` at `d298b6cec`, from scratch, took 55 minutes with other builds running beside it. AnTT's reference front end accepts the changed compiler, and stages 3 and 4 are equal.

**M4, 2026-12-22:**

- Rattle code calls C functions (D4). `bootstrap/darwin/tests/foreign-calls.py` writes random signatures of numbers, floats and structs as C functions and as Rattle imports, and each side checks every value that it gets, against clang at `-O2`. 12,000 signatures pass, a third of them called through pointers. The test found two mistakes in the adapters: Apple's ABI doesn't start 16-byte integers at an even register, and a struct on the stack is aligned to at least 8 bytes.
- The native compiler builds the whole compiler, 210 crates with the prover, in 64 seconds on the M5 Max when each crate waits only for the crates that it uses, and links it with AnTT in 5. The program is 110 MB. Two consecutive builds are the same in every byte.
- The prover works natively. The compiler checked the logic's libraries in 3 seconds, the contracts of `library/core` in 49, and its theorem, for x86-64 Linux, in 3 minutes, with 6 threads.
- `rattle build --unproved --baseline --target aarch64-darwin` compiles the library and a program from source in 8 seconds.
- `programs.py` builds a test as a crate of its own when it calls C, uses crates beside the library's, or fails in the shared crate. Of 1,038 program tests, 921 pass and none fails. It passes over 117: 49 that set a stack size, a table size or limits, 20 that need a network, a signal, a processor feature or O3, 12 that use sockets, signals or `std::os::linux`, 10 with x86-64 assembly, 9 that expect Linux's numbers, functions or file names, 8 with a function for C to call, 4 that link with Rust crates, 4 that Bazel runs only by name, and 1 whose input Bazel makes.
- `start.c` maps large blocks at multiples of 2 MiB, which the heap's segments need. Before, the heap asked several times for each.
- The native compiler of `c7f72e505` crashed twice, with SIGSEGV at the same address, in about 560 steps of a proof run: a function found its table marked as ready and a slot of it still empty. The table routines had no barriers (D5). They have them now; the compiler still builds itself to the same bytes, in the same time, and the test programs and foreign calls pass. The crash itself could not be repeated: `bootstrap/darwin/tests/races.rt`, which has threads meet in half-filled tables, passes with the old compiler too. So the cause is known from the crash reports and the code, not from a test that failed before and passes now, and the crash may not be gone. The evidence is that compilers with the barriers have run about 2,850 such steps without a crash. If the barriers had changed nothing, both crashes would fall in the first 560 of those 3,400 steps with a chance of about 3%.

**M5, 2026-12-22:**

- `./bootstrap-darwin.sh` at `a696eabf3` ran from start to finish on the M5 Max in 90 minutes, with proof runs and tests beside it for most of that time. Its stages 1 to 4 were built from nothing; Cargo had built AnTT in an earlier run and found nothing to rebuild. Stages 3 and 4 are equal. The compiler, `build/rattle`, is 110,071,240 bytes, with the SHA-256 `6c67b42d538726150ca7666c5df7e62b70b9589556bcbf0c4ae77e58f25ed28d`.
- With that compiler and stage 4's library: of the 1,038 program tests, 921 pass, none fails and 117 are passed over, as in M4. The 20 programs that `programs.py` takes by default pass, but for one that is passed over. 2,000 random signatures of foreign calls pass, and all 153 encodings are right. `build-program.sh` builds a program with a `HashMap`, which runs.
- So the goal at the top is reached. No theorem covers this compiler or what it writes.

**After the repair of the x86-64 proofs, 2026-12-23** (see [the follow-up](#follow-up-the-x86-64-proofs)):

- The repair changed the source of the Mac's compiler too, so all of M5 ran again. `./bootstrap-darwin.sh` took 76 minutes, with proof runs and tests beside it, from the repaired source (`3aff563b7`; the commits after it change only this document and `cli/specs/Allows.antt`, which no build on a Mac reads). Stages 3 and 4 are equal. The compiler is 110,087,752 bytes, with the SHA-256 `68519cfe9df6d6730c815bc4839627041b25b14139fdd248d88173654669d59e`.
- With that compiler and stage 4's library, all the tests of M5 give the same results as before: 921 program tests pass, none fails and 117 are passed over; the default programs pass, but for one that is passed over; 2,000 random signatures of foreign calls and all 153 encodings are right; and `build-program.sh` builds a program that runs.

**Dev and O3, 2026-12-25:**

- `./bootstrap-darwin.sh` at `1d7184360` ran from start to finish on the M5 Max, with stage 1 built by AnTT, stage 3 at dev, and stages 4 and 5 at O3, which are equal. It took 117 minutes with 6 to 8 jobs, 10 of them paused, with proof runs and tests of others beside it. Started from a given compiler instead, which took 17 minutes, it makes the same one, of 91 MB. Only the path of `libimage.a` differs, which Apple's linker records in the program. So the SHA-256 of `build/rattle` depends on the folder that it is built in.
- Of the compiler's own functions, dev declines 1 of 98,444, and O3 470 of 89,250. The compiler built at the baseline, at dev or at O3 writes the same bytes for all 212 crates, at each of the three levels.
- Of the 1,101 program tests in 695 packages, 982 pass at the baseline and at dev and 984 at O3. None fails, and the others are passed over. Dev declined 343 of the tests' 79,779 functions, and O3 357 of 63,511.
- The other [tests](#tests) pass at each level that they have. 8,440 random programs gave no difference in 12,055 comparisons, since some ran at more than one level: 2,400 programs of upstream's, 3,000 of `random-sources.py` and 3,040 of `random-programs.py`, which also made 20 that aren't valid Rattle.
- Both variants of the zlib show case, built at dev and at O3, write the same as rustc's builds of the same source (2,688 outputs, 12,096 decompressed). The ray tracer's 15 pictures and the outputs of `exprc` for 1,051 inputs are the baseline's.
- One mistake was found on the way: a compiler built at dev crashed when it compiled at O3. Dev had put two numbers in the same scratch register, for an access at an index times 32 or more with an offset of 16 MiB or more. `tests/offsets.rt` crashed before the repair and passes now.
- The encoders of `a64_lower`, dev and O3 now panic if a number doesn't fit in its field. That costs 0.08% more instructions at dev and 0.07% at O3 to compile the compiler. No other test here has made one panic.
- The x86-64 code didn't change: for all 212 crates and each of the three generators, this compiler writes the same x86-64 files as the one built from `ad0ae757b`, before dev and O3 were ported.

**A review of that, 2026-12-25,** in a clean copy of `7ea677d71`:

- `./bootstrap-darwin.sh`, started from a given compiler, took 37 minutes with 4 jobs, and stages 4 and 5 are equal. That was at `9e02e5283`, after which only tests, this document and the mode of `prove.py` changed. AnTT didn't build stage 1 again. Nothing that stage 1 is made of has changed since `1d7184360`.
- Dev declines 1 of the compiler's 98,446 functions, and O3 470 of 89,251. The comparisons above were repeated with this compiler: the program tests with the same numbers, the same bytes from the compilers built at each level, the x86-64 code and the show cases. 1,845 new random programs gave no difference in 3,840 comparisons.
- One repair in O3: where two choices between vectors share a mask, a register could be read after it had been overwritten (`selects` in `a64_back/src/fuse.rt`). It was found by reading. No program is known that shows it, and the compiler's 212 crates, the library among them, get the same code with and without the repair.
- Deliberate mistakes were put into the encoders, dev, O3 and the checks, one at a time. Some passed all tests: an encoder without the check of a distance, a wrong limit for O3's jumps on one bit, wrong words from the stack in the wrapper of shared generic code, and a generator that declined every function. `lowering-tests.sh`, `large.py`, `shared.rt` and the counts of functions stop these now. This says nothing about the mistakes that nobody tried.

**Executables without clang, `ld` and `codesign`, 2026-12-25,** at `f6a721951`, on the M5 Max:

- The bootstrap passes with stages 4 and 5 equal (1,178 s). The compiler itself still goes through an image, since it links AnTT.
- `programs.py` passes 983, 983 and 985 program tests at the baseline, dev and O3, passes over 119, 119 and 117, and none fails. In `foreign-calls.py` 9,600 functions at each level are right, and in `large.py`, `checked.py`, `aarch64-encodings.py` and `files.py` nothing fails. The checks of zlib, the ray tracer and exprc at dev and O3 show no difference.
- `files.py` puts failing programs in the place of clang, `ld` and `codesign`, so no build of a program without foreign code uses them.
- Two programs built at three levels have the same bytes from both Macs, and run on both. One with 384 MiB of initialized statics builds in 1 s and runs.
- Starting a process takes 1.0 ms, starting and joining a thread 14 µs, and handing a turn from one thread to another 1.2 µs, all as with `start.c`.
- The proofs for x86-64 still pass with `prove.py`: 301 crates, of which two are new, and the verdict of `//compiler/cli/verified`. The compiler for x86-64 Linux writes the same objects as before with each of the three generators.
- A review ran the bootstrap and all these tests again at `b3a8c1f83`, with the same results: `programs.py` has one test more, `ends.rt`, and passes 984, 984 and 986. It found no mistake in the writer or the runtime. It didn't run the proofs or the comparison for x86-64 again, since no file that they cover has changed. AnTT's own `encode` gives the bytes of three programs, and `is_valid` accepts them. A program with 2.4 GB of statics runs, though the definition doesn't cover it.
- The review also put 54 mistakes into the writer, SHA-256, the runtime and the barriers, one at a time. The tests that were there missed twelve, such as registers of C that a thread doesn't restore, a wrong end of SHA-256's padding, threads that aren't detached, and pages that aren't given back. New cases of `files.py` find them now. `files.py` and `ends.rt` find 47 of the 54, and `aarch64-encodings.py` the two that take out a barrier, which `atomics.rt` ran without noticing. The other five change no result, such as waking every waiter where one is enough.
- `large.py` never ended if it ran all cases: the loops of its new case `bits` didn't end with the numbers that it drew. That is repaired.

## Tests

None of these checks a proof, and a pass isn't one. Run them in `rattle/` after `./bootstrap-darwin.sh`, with the GNU tools first on `PATH`. `RATTLE` names another compiler than `build/rattle`, and `LIBRARY` another folder than `build/stage2`. `T` stands for `bootstrap/darwin/tests`.

| Test | What it compares |
|---|---|
| `RATTLE=build/rattle T/programs.py --level LEVEL [PACKAGE..]` | The status and output of upstream's test programs with what their `program_test` expects. It prints how many functions the generator compiled and declined, and which programs it passes over and why. `RATTLE` has to be set here. With no names it takes a short list, so name each package whose `BUILD.bazel` has a `program_test` to run them all |
| `T/checked.py` | How a program ends that calls functions of the compiler with arguments that don't fit. It also checks that each module for AArch64 or macOS alone is in the Rust dialect, or proved as it stands |
| `T/files.py [CASE..]` | The executables that the linker writes with the encoding that the model of macOS defines, also for 200 random layouts, and two builds of the same program. The constants with Apple's headers, and SHA-256 with Python's. Whether macOS and `codesign` refuse a changed byte, and whether a copied, moved or replaced program runs. That a full stack ends the program with SIGTRAP. What a program does at each level when libSystem's functions fail, whether threads keep C's registers, and whether memory is given back: a library between the program and libSystem makes chosen calls fail and counts, so nothing of the system is used up |
| `T/lowering-tests.sh` | The code of `a64_lower` with clang's words, with recorded results of x86-64's instructions, and with a model in C. Also that a number that doesn't fit in its field makes the encoder panic |
| `T/aarch64-encodings.py` | The assembler of the baseline with clang's words |
| `T/foreign-calls.py --level LEVEL SEED COUNT` | Arguments and results of C functions with random signatures, as clang passes them |
| `T/large.py --level LEVEL` | Programs with code, frames, statics or imports beyond the reach of A64's short forms |
| `T/random-mir.py WAY FIRST COUNT` | Upstream's random programs with the interpreter's answers, at the baseline and at dev |
| `T/random-sources.py --level LEVEL KIND FIRST COUNT`, `T/random-programs.py --level LEVEL KIND FROM TO` | Random programs at dev or O3 with the same at the baseline. They can't find a mistake that both levels make |

Those with programs at dev or O3 print how many functions the generator compiled and declined, and fail if it compiled none: a declined function goes to the baseline, so a program passes without it.

After a change to a generator, run all of these at the levels that it reaches. A change to a crate in `compiler/` also needs [the proofs](#follow-up-the-x86-64-proofs).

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
4. **Plain accesses and ordering (D5).** If MIR's semantics give meaning to some races on plain accesses, those accesses need barriers on A64. One such place was found in M4, in the table routines, and tests hardly show such faults. If the compiler, or a program with threads that it built, crashes at random, save macOS's report from `~/Library/Logs/DiagnosticReports` before running it again: it may not happen a second time.
5. **Reproducible linking.** The fixpoint needs `ld`'s output (UUID, signature, load-command order) to depend only on its inputs.
6. **Rosetta.** Rattle-built x86-64 compilers crash under it (see Progress), so the harness runs them under QEMU, which is slower. The recheck's `listing` runs under it, since AnTT built that. Apple's limit on Rosetta after macOS 27 is about Mac apps. The translator for Linux VMs is a part of macOS itself [since macOS 27](https://developer.apple.com/documentation/virtualization/running-intel-binaries-in-linux-vms), where the M5 is already, and Apple's page names no end for it, but promises nothing for later versions either. If it goes, the recheck stops with an error; it can't pass without this step when `MIR` is set. `EMULATOR=qemu-x86_64` has run-x86.sh use QEMU in its place. So look at that page before the M5 moves to macOS 28 or later, and afterwards run `tests/broken-proofs.py --recheck` with `LISTING` and `RUN_UNDER` before relying on the recheck.
7. **The estimate itself.** It is based on line counts and on how many turns porting work of this kind usually takes, not on measured progress. After M1 the estimate should be redone from real numbers.

## Follow-up: the x86-64 proofs

The port broke some of Rattle's proofs, and they are repaired: since 2026-12-23 the fork's x86-64 Linux compiler passes upstream's own check again (see [the next section](#upstreams-run-on-x86-64-linux)). Upstream's x86-64 Linux compiler comes with machine-checked proofs, and the port changed code that they cover. `./bootstrap-darwin.sh`, `programs.py` and the encoding tests check no proof, so none of them notices when one breaks: after a change to a crate of the compiler, run `prove.py --verdicts --caches` and the recheck too, as in [the recheck on a Mac](#the-recheck-on-a-mac).

What may be called verified is `compiler/cli/verified`, the compiler without its prover, for x86-64 Linux, at `4a1d62aeb` and at later commits that change none of its crates. **The last such commit on `dev` is `8029c1450`.** Those after it change some of them, for dev and O3 on a Mac, and [not every check has been repeated](#upstreams-run-on-x86-64-linux). The Mac's compiler is not verified, and no check here changes that. Nor do these checks say anything about a program for macOS: [ARM64-PROOF.md](ARM64-PROOF.md) says what is proved of the files that `rattle verdict` writes. `rattle` itself is not verified on x86-64 Linux either, as upstream says of its own (see [what a pass covers](#what-a-pass-covers)). Upstream's repository is not affected.

Results of `prove.py` on the M5 Max, 2026-12-22 (its limits are in the next section):

| Source | Crates proved | What failed |
|---|---|---|
| Upstream's `3237c14`, unchanged | 299 of 299 | Nothing, in 997 steps and 37 minutes |
| The fork's `a696eabf3`, before the repair | 166 of 299 | The contracts of `backend/aarch64`, for which 306 steps wait. Behind them, the theorems of the 10 crates of upstream's that the port changed |
| The fork after the repair | 299 of 299 | Nothing, in 999 steps and 37 minutes, with tests and a bootstrap running beside it. Two files changed a little after that, and the 6 steps that this affects passed too |

How the repair works:

- In the source that is proved, `aarch64::is_chosen` always says no, and `ensures { result ≡ false }` tells its callers so. A compiler that is built on a Mac has another version of that file, with no such contract (D8). So these theorems are about the x86-64 compiler, and none holds of the Mac's.
- Each of the 103 functions that only AArch64 code needs has `requires { ⊥ }`, a condition that never holds. Its body needs no proof, and the prover checks at each call that it can't be reached, which follows from `is_chosen`'s contract. None of them exists upstream.
- A function of upstream's that needs AArch64 code leaves early for it, and upstream's text follows unchanged, since upstream's handwritten proofs name the steps of that text.
- The five instructions that only AArch64 code has are a type of their own, `assembler::Native`, so the assembler's instruction set, its specs and `reference/mounts/assembler_types` are upstream's again.
- The crate `backend/aarch64` says that its functions end, don't panic and do no IO (`#![total]`, `specs/Allows.antt`), and that is proved.

No `requires` or `ensures` of upstream's was changed. The model of `Assembler`, which its contracts speak of, leaves out the one field that the port added. Two of its spec and proof files were: `backend/object/specs/Formats/RelocationField.antt` lists the six AArch64 relocations, and `backend/object/proofs/Answers/Relocation.antt` has one more case for them. The specs of what a relocation does (`backend/object/specs/Code.antt`) are upstream's. They take the six for a `Near`, which is wrong for AArch64 code, but no compiler that they cover makes one.

The code that the compiler writes for x86-64 Linux did not change with the repair: the library and a program, compiled before and after it, and with the proved version of the choice, differ only in the 16 bytes that hold the hash of the compiler's source.

Steps:

1. Reproduce upstream's proofs, unchanged, at `3237c14`: `bazel test --define checked=off //...`, then `bazel test //compiler:proved //compiler:verdicts` (`rattle/README.md` gives 90 and 45 minutes on 12 cores, 32 GiB of memory and 100 GB of disk), then `bootstrap/recheck`. This shows that the machine and the commands are right.
2. Run the same on `dev`, and list what fails. Done with `prove.py` in place of these commands.
3. Repair it. Done, as above.
4. Run step 1's commands again on `dev`, and record the result. Done on 2026-12-23 (see the next section). Step 1 wasn't needed: nothing failed because of the port.

Bazel's rules, and the tests that run x86-64 programs, need a machine with x86-64 Linux, AVX2 and that much memory. The harness VM (D9) is no substitute: programs that Rattle built crash there under Rosetta, and QEMU is several times slower.

Checking the proofs doesn't need that machine. The compiler's steps `logic`, `contracts`, `theorem` and `typing` are computations, and since M4 the compiler with the prover runs on the M5 Max, where it has checked the theorem of `library/core` for x86-64 Linux. So steps 1 to 3 went ahead there, with a script in place of Bazel that runs those steps for each crate, as `bazel/proofs.bzl` does. The checker is then AnTT, which Cargo builds from upstream's source with the changes of D10, called by a compiler that has no theorem. That was enough to find what the port broke, and step 4 then showed it on x86-64 Linux as upstream does it.

`rattle/bootstrap/darwin/prove.py` is that script. By default it checks the theorems of all the crates in `//compiler:proved` and what they need, and `--tree` has it take another checkout's crates, such as upstream's at `3237c14`. With `--verdicts` it also gets the verdict of a program, but for one that links foreign code, like `rattle` itself.

## Checking a program's proofs on a Mac

`rattle build` checks no proof, so do that before you rely on a program. It needs no x86-64 machine. Put the program in a folder below `rattle/` with a `BUILD.bazel` ([an example](rattle/tests/programs/quadratic/BUILD.bazel), whose `program_test` is `rattle_binary` of `//bazel:rules.bzl` for a program of your own), and run this in `rattle/` with the GNU tools first on `PATH`:

```sh
bootstrap/darwin/prove.py --target aarch64-darwin --verdicts //FOLDER:NAME
```

The program is then `build/proofs/FOLDER/NAME.verdict`, and [ARM64-PROOF.md](ARM64-PROOF.md#what-may-be-said) says what is proved of this file. Without `--target` the script proves the program for x86-64 Linux, and the result says nothing of a file for a Mac.

It first proves the crates of the standard library that the program uses. That happens once. All of them for x86-64 Linux took 9 minutes on a busy M5 Max. A small program then takes seconds. `prove.py` checks that the source meets its contracts, that every index is in bounds and that no operator overflows, and it names each goal that is left open. Simple goals are proved by the default tactic, if `proofs/Lib.antt` has this line:

```antt
pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic
```

What we saw on the M5 Max on 2026-12-24, with `prove.py` for x86-64 Linux, and programs built at the baseline by `build-program.sh` (today `--level baseline`):

| Program | Plain Rattle, run on macOS | `prove.py` | With `#![dialect(Rust)]`, run on macOS | `prove.py` |
|---|---|---|---|---|
| Adds 200 and 100 as `u8` | Gives 44, with no message | Refuses it | Stops: "attempt to add with overflow" | Passes |
| Writes to index 4 of a slice of 4 | Changes a byte of the slice beside it, with no message | Refuses it, and passes it with `if at < items.len()` around the write | Stops: "index out of bounds" | Passes |

- **The Rust dialect tests both at run time,** in an unproved build too. A `.rs` file is in that dialect, and so is a `.rt` module with `#![dialect(Rust)]`. Code that the module calls in plain modules isn't tested, and neither is `unsafe` code.
- **A pass isn't about the result.** For the Rust dialect it says only that the program is safe, so it may still panic. For plain Rattle it says as much as the contracts do.
- **A pass is about the file that the verdict writes.** It says nothing about one that `rattle build` makes of the same source.

## Follow-up: an independent check of the proofs

A run of `prove.py` that passes on a Mac is weaker evidence than upstream's own run, for two reasons:

- The program that checks the proofs is this fork's native build of Rattle. No theorem covers it, so a fault in it could in principle accept a bad proof. It has had such faults: see the table routines in D5.
- By default the script leaves out verdicts, the last step, which ties the crates' theorems to one finished program.

So such a run is good for finding what the port broke, but it doesn't show that the original result is reproduced. Two checks can:

1. **Upstream's full run, on x86-64 Linux**: step 1 above for upstream's source, and step 4 for the fork's. Its results for `4a1d62aeb` are in the next section.
2. **Upstream's recheck** (`rattle/bootstrap/recheck`), which checks the proofs of `compiler/cli/verified`, the code generators included, with AnTT alone. It trusts neither the compiler that made the proofs nor its caches. Cargo builds AnTT, so on a Mac this fork's code generator has no part in it. Results on the M5 Max are below.

### Upstream's run on x86-64 Linux

Of `4a1d62aeb`, on 2026-12-23, on a machine with 16 cores of an EPYC 9R45, 61 GB of memory and Ubuntu 26.04. The commits on `dev` after `8029c1450` change crates of the compiler, which this run didn't see: early exits for AArch64 code in the dev and O3 generators, and run-time checks in AArch64 code. For `08b5fcbfd`, `prove.py --verdicts --caches //compiler/cli/verified` passes on the M5 Max (768 steps). Each of these changes was also tested on x86-64 code: a compiler with it writes the same as one without it, for every crate of the compiler, with each of the three generators. Not repeated yet are the recheck, which can run on a Mac, and upstream's own run, which needs x86-64 Linux. More such changes are coming, so both have to be repeated after the last one. Until they pass, nothing after `8029c1450` may be called verified.

| Step | Result |
|---|---|
| `./bootstrap.sh` | Passes in 1 h 41 min. Stages 4 and 5 are equal |
| `bazel test //compiler:proved //compiler:verdicts` | All 307 tests pass, in 19 minutes |
| `bazel test --define checked=off //...` | 4,088 of 4,092 tests pass, in 69 minutes. The other 4 are `tests/ffi/callbacks`, whose C code didn't compile: upstream's `callers.c` has a function `call_once`, a name that `stdlib.h` of glibc 2.43 takes too. The port didn't change that file. With `--per_file_copt=tests/ffi/callbacks/callers.c@-std=gnu17` the 4 pass as well |
| `bazel build --define checked=off //compiler/cli/verified` | Passes, in 6 minutes |
| `bootstrap/recheck/listing.sh` and `mir.sh` | Pass, in 61 and 10 minutes |
| `bootstrap/recheck/recheck.sh` of `verified`, with both kernels, and with the MIR that `listing` made of the source | Passes, in 36 minutes with 25 GB of memory. The proof uses no axiom |

### The recheck on a Mac

Since 2026-12-23 it runs on the M5 Max. After a change to the x86-64 compiler, this proves it and checks the result, in `rattle/` with the GNU tools first on `PATH`:

```sh
bootstrap/darwin/prove.py --verdicts --caches //compiler/cli/verified

export RUN_UNDER=$PWD/bootstrap/darwin/harness/run-x86.sh LISTING=$PWD/build/listing
bootstrap/recheck/mir.sh $LISTING compiler/cli/verified > build/verified.mir
MIR=$PWD/build/verified.mir KERNEL=both bootstrap/recheck/recheck.sh verified build/verified \
  $(cat build/proofs/compiler/cli/verified/verified.verdict.caches)
```

The last command decides, on two questions:

- **Is the proof right?** If the native compiler accepted a bad proof, the recheck would have to accept it as well, with AnTT's own kernel and with its proved one, and neither runs code that Rattle compiled.
- **Is it a proof of this source?** A proof is about MIR. If the native compiler misread the source, it could prove a program that is a little different from the one in the source, and the first check would pass. So `listing`, which has the front end but which AnTT built, makes the MIR from the source again, and the proof has to be of that. Without `MIR` and `LISTING` this second check is left out, and a pass says nothing about the source.

`bootstrap/recheck/listing.sh build/listing` builds `listing`, in about an hour. It is the same x86-64 Linux program as on x86-64 Linux, from the backend that has a theorem, so on a Mac it runs under Rosetta in the harness's VM (D9: `harness.sh setup`, or `limactl start rattle-x86` later). It has to be built again only when the front end changes: with an old one, a source that the new front end reads in another way is refused.

What this still trusts: AnTT's build for macOS with the changes of D10, the recheck's scripts, the source of the front end and of `listing`, Rust, macOS's translator for x86-64, and the machine. A change to the front end needs upstream's tests as well, most of which run only on x86-64 Linux (see [What a pass covers](#what-a-pass-covers)).

Results on the M5 Max, 2026-12-23, for the source of `41ef013cf`:

| Program | `prove.py`, from nothing | `recheck.sh`, with both kernels | The executables, run on x86-64 Linux |
|---|---|---|---|
| `tests/programs/cat` | 25 steps, 4 minutes | Passes in 6 minutes | Both copy their input, and fail as they should when the disk is full |
| `compiler/cli/verified`, 191 crates | 760 steps, 27 minutes, 54 GB of disk with the caches | Passes in 16 to 19 minutes, with 28 GB of memory | Both compile `cat` with each of the three code generators, to the same bytes, and those programs work |

Each program has two executables: the verdict's, which the native compiler wrote, and the recheck's, which AnTT built from the proof. Eleven functions of `verified` overflow if they are called in the recheck's, since the small backend can't compile them. Other work ran beside these, so they can be faster.

With `MIR` and `LISTING` set, the same day:

| Step | Result |
|---|---|
| `mir.sh` for `compiler/cli/verified`, with the `listing` that `ore` built, under Rosetta | 15 minutes. The MIR, 104 MB, is the same as `ore`'s, byte for byte |
| `recheck.sh` for `verified` against that MIR, with both kernels | Passes, in 45 minutes with two builds of `listing` beside it. The executable is the same as without the MIR, and as `ore`'s |
| The same for `cat` | Passes, in 5 minutes, with the same executable as without the MIR |
| `mir.sh` for `cat` under QEMU, not Rosetta | The same MIR, in 14 minutes in place of 3, with the machine busy |
| `listing.sh`, by the M5's own AnTT | About an hour, beside other work. The program is the same as the one that `ore` built, byte for byte |
| `listing.sh` with `BOOTSTRAP_TARGET=a64` | A macOS program, which needs no VM. It makes the same MIR for `cat` and for `verified` (14 minutes). No theorem covers the backend that made it, so it is a second choice |
| `recheck.sh` with a translator that doesn't exist | Stops with an error, and leaves no executable |

After a change to the front end, run `bootstrap/darwin/tests/front-end.py` too, before the hours of proving. It has the 444 of upstream's tests that expect an error message, and the 832 in which the compiler's interpreter runs a program's MIR. None of these runs a compiled program, so they work on a Mac. All 1,276 pass there, as on x86-64 Linux, in 7 minutes on the M5 Max and 12 on an M1 Max. The other 2,816 of upstream's tests, most of which run compiled programs, still need x86-64 Linux.

A pass of this recheck is about the x86-64 Linux compiler only, like every check here.

### What was done to see that these checks refuse bad proofs

Proofs that pass don't show that a checker would refuse bad ones. So both were given some, on 2026-12-23:

| Test | Result |
|---|---|
| `tests/broken-proofs.py`: 12 faults in the code, the claims or the proofs of `cat`, the assembler, the object format and the linker, and 2 harmless edits | `prove.py` refuses the 12 in the theorem of the crate that has the fault, and proves the 2 |
| The same 14 on x86-64 Linux, with the compiler that was built there | The same answer for each, with the same error |
| `tests/broken-proofs.py --recheck`: a claim that asks for more, other specs, another program's proofs, its verdict beside the right proofs, a changed bit, missing proofs, and a run with no fault | `recheck.sh` refuses the 6, and passes the last. With `LISTING` set and the final scripts, the same again |
| The same script with `LISTING` and `RUN_UNDER`: the right proofs of `cat`, but the source that `listing` reads returns 7 where the proved program returns 0, as if the compiler had misread it | `recheck.sh` refuses it: AnTT's kernel finds that the proof is of another program |
| `tests/damaged-proofs.py WORK 150 7`: 150 proofs with one flipped bit each and the file's checksum repaired, for `antt-core` with both kernels | It refuses 144. The other 6 are harmless: 5 change only a name, everywhere that the file has it, and 1 changes nothing that AnTT prints of the file |
| The same 150 files on x86-64 Linux, with AnTT built there | The same output, byte for byte |
| The M5's proofs of `cat`, rechecked on x86-64 Linux | They pass. The executable that AnTT builds from them there is the same, byte for byte, as the one from the M5, and it copies its input as it should |

This is evidence that AnTT on a Mac decides as it does on Linux. It is no proof of that, so these tests are worth repeating when AnTT, its Rust version, the scripts or macOS change.

### What the two machines make of the same source

Compared on 2026-12-23, between the M5 Max and the x86-64 machine above, leaving out the 16 digits in the first line of each file that name the compiler that wrote it:

| What | Files | Result |
|---|---|---|
| The code of the x86-64 compiler: 210 crates, each with the baseline, the dev and the O3 code generator, and what each crate passes on to the next | 2,310 | All the same |
| The contents of the proofs of `compiler/cli/verified`: every definition, statement and proof in AnTT's caches | 82,154 | All the same but one, which has the path of a generated source file |

The rechecks of `verified` on the two machines built the same executable, byte for byte (SHA-256 `2739779dbe33edf20f2b65a236ca11d1a5dc319c8a6f748aaebfe4c1c2971c91`). The one on x86-64 Linux also checked that the proof is of the source's MIR, so that holds of the M5's executable too.

So the native compiler made the same x86-64 code and the same proofs as the x86-64 one, for this source. It took 4, 4 and 14 minutes for the three code generators on the M5. Each checked file also names the build of AnTT that wrote it, and hashes that depend on that, so whole files differ.

### What a pass covers

- **Only the x86-64 Linux compiler.** Its proofs are about source in which `aarch64::is_chosen` always says no, and they assume that no AArch64 code runs.
- **Not the compiler that is built on a Mac, nor any program that it writes.** That one has the files below `bootstrap/darwin/overlay` in place of the proved ones, and runs the code that these proofs leave out. What is proved of the programs is in [ARM64-PROOF.md](ARM64-PROOF.md). The compiler itself has only tests.
- **For x86-64 Linux, no more than upstream claims.** The full verdict is that of `compiler/cli/verified`, the compiler without its prover. `rattle` itself links AnTT as foreign code and has a weaker verdict, and the front end isn't proved correct (`rattle/docs/THREAT_MODEL_DETAILS.md`).
- **Not whether the front end reads Rattle correctly.** The proofs start from MIR, and the front end makes that from the source. Upstream trusts this part, on x86-64 Linux too. The recheck's `listing` doesn't help here: it is built from the same front end's source, so it shows only that the Mac's build of the front end reads the source as that source says. If the source of the front end itself has a mistake, every proof can pass.

Tests are what looks for such mistakes: upstream's 4,092 (`bazel test --define checked=off //...`), of which about 1,400 are about the language, its dialects and its errors alone. All of them together need x86-64 Linux. On a Mac, `bootstrap/darwin/tests/front-end.py` runs the 1,276 that run no compiled program, and nothing else in [the recheck on a Mac](#the-recheck-on-a-mac) runs any. So after a change to the front end (reading the source, macros, types, borrows, constants, and lowering to MIR), or to anything else that has no theorem, such as the prover or AnTT, run all of them on such a machine before relying on the change. A pass there isn't a proof either: upstream lists known bugs of the front end that remain.

## Later phases

Theorems for programs on a Mac that the baseline builds are in [ARM64-PROOF.md](ARM64-PROOF.md). Theorems for O3 and dev on a Mac, and for the Mac's compiler itself, would come after that.

## Licensing

Rattle is under the Apache License 2.0, and the fork follows its section 4:

- A file the fork adds starts with `Copyright 2026 The rattle-arm64 authors` and `SPDX-License-Identifier: Apache-2.0`, in the file's comment syntax. It does not say Anthropic.
- A file the fork changes keeps every notice it had and gets one more line below them: `Modified by the rattle-arm64 authors, YYYY-MM-DD`, the date of the first change. Upstream marks its own changes to others' files the same way.
- `rattle/library/darwin/std.patch` holds parts of upstream's files. The files that it makes keep their notices, and each has the line above.
- `NOTICE` keeps Anthropic's notices and says what the fork changed. `LICENSE` stays as it is.
- Generated files without a header, such as `Cargo.lock`, get no line.

## Where the code goes

```
ARM64-BOOTSTRAP.md                         this document
ARM64-PROOF.md                             what is proved of programs on a Mac, and what is assumed
a64-model/                                 the models of the processor and of macOS, for those proofs
rattle/bootstrap/proof-a64/                the proofs of the code that makes a verdict's file for a Mac
rattle/bootstrap-darwin.sh                 D1
rattle/bootstrap/darwin/sys.c              D2 (Linux system calls on macOS, for stage 1)
rattle/bootstrap/darwin/start.c            D7 (runs an image; pages, threads, futexes)
rattle/bootstrap/darwin/link-image.sh      D7 (makes a Mach-O program of an image, and copies a file that is one)
rattle/bootstrap/darwin/host.sh            D10 (sourced by steps.sh)
rattle/bootstrap/darwin/setup-host.sh      D10 (GNU tools and Rust, without sudo)
rattle/bootstrap/backend-a64/              D7
rattle/bootstrap/darwin/image/             D3 (AnTT and its facade as a static library, built by Cargo)
rattle/bootstrap/darwin/rebuild.py         D1 (builds the compiler, or another program of it, again after a change)
rattle/bootstrap/darwin/build-program.sh   D1 (makes a macOS program of one crate)
rattle/bootstrap/darwin/build-target.py    D1 (makes a macOS program of a `rattle_binary` of this repository, with the crates that it uses)
rattle/bootstrap/darwin/bench/             speed against LLVM on the same source (see ARM64-BENCHMARKS.md)
rattle/bootstrap/darwin/tests/             tests of D4, D7 and D8 (see Tests), of whether bad proofs are refused, and upstream's
                                           tests that run no compiled program. random/ and sources/ write the random
                                           programs, random-mir/ runs upstream's, and lowering/ is for a64_lower
rattle/bootstrap/darwin/prove.py           checks proofs on a Mac, for x86-64 Linux or for macOS (see the follow-ups)
rattle/compiler/backend/aarch64/           D8 (A64 encodings, the choice of target as the proofs have it)
rattle/bootstrap/darwin/overlay/           D8 (what a compiler that is built on a Mac has in place of the proved files)
rattle/compiler/backend/a64_lower/         D8 (an empty crate, whose files in overlay/ have the A64 code that dev and O3 share)
rattle/compiler/backend/codegen/optimizing/a64_back/   D8 (an empty crate, whose files in overlay/ are O3's last steps for A64)
rattle/compiler/backend/x86/assembler/src/a64.rt   D8 (native code for each instruction)
rattle/compiler/backend/link/macho/        D3 (the executable with its signature)
rattle/compiler/backend/link/sha256/       D3 (SHA-256, for the signature)
rattle/compiler/backend/link/src/image.rt  D3 (the descriptor image)
rattle/compiler/backend/runtime/src/macos.rt, macos/   D8 (start, threads, pages, waits, without foreign code)
rattle/compiler/backend/runtime/src/darwin.rt      D8 (the same with foreign code, through start.c)
rattle/compiler/backend/abi/ffi/adapters/src/a64.rt   D4 (calls of C functions)
rattle/compiler/backend/runtime/src/foreign.rt     D3 (the C functions that a program imports)
rattle/compiler/cli/src/macos.rt           D3 (the link of a program that calls them)
rattle/compiler/backend/runtime/src/system_library.rt   D2 (the functions of libSystem that std may call)
rattle/library/darwin/                     D2 (std for macOS, as a patch of upstream's)
antt/crates/*                              D10 changes, behind cfg(target_os = "macos")
rattle/bootstrap/darwin/harness/          D9 (lima.yaml, harness.sh), and run-x86.sh, which runs the recheck's `listing` in the VM
```
