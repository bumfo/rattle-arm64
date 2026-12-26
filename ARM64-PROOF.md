# Proved programs on Apple Silicon

What `rattle verdict` proves of a program for macOS, what it doesn't, and what is trusted. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md) is about the port itself.

> [!WARNING]
> **Only files that `rattle verdict` writes for macOS have this theorem.** Those of `rattle build` don't, at any level, and neither does the compiler. Read below what is assumed and what isn't claimed.

## What may be said

**The sentence:** At the baseline, `rattle verdict` for macOS proves that a program without foreign code keeps the contract of its `main`, and a theorem that AnTT has checked says that the file that it writes does what was proved, on our model of an Apple processor and of macOS.

A contract is what the source says that a function needs (`requires`) and promises (`ensures`). AnTT is the program that checks the proofs. MIR is the form into which the compiler translates a program first. `rattle verdict` is the last step of a proof. [`prove.py`](rattle/bootstrap/darwin/prove.py)` --target aarch64-darwin --verdicts //FOLDER:NAME` runs all steps for a program, whose file is then `rattle/build/proofs/FOLDER/NAME.verdict`. `rattle build` makes only files without a proof, and asks for `--unproved`.

In that model, and under the assumptions below, for any arguments and environment variables, whatever macOS answers and however the threads take turns, a process that runs the file

- never does anything undefined, such as using memory that isn't its own;
- makes only calls to macOS that the source allows, in an order that it allows and with the same bytes, and they keep what `main` promises of them;
- ends with a status only if `ensures` holds of it, and panics only if the contract says that it may. It may also stop because it runs out of stack, memory or threads;
- ends, if `main` is marked `#[total]`. An end for lack of stack, memory or threads counts. Such a program neither reads nor writes, since such a call may wait for ever. Only a panic's message is written, if the contract allows a panic.

**What is assumed.** Nothing checks these at run time. [The full list](rattle/compiler/backend/refinement/darwin/README.md#where-each-assumption-stands) names the line that states each of the last eleven, or says that none does, and has more detail.

1. AnTT accepts only correct proofs, and the scripts around it pass on what it says. It has [known holes](rattle/docs/THREAT_MODEL.md#known-holes). If a program's proofs use axioms, these are true. `rattle verdict` prints them and writes them to `NAME.verdict.axioms`. The standard library uses none.
2. The front end reads the source and its contracts as you do. The theorem begins at the MIR that the front end makes, and [some programs are translated wrongly](rattle/docs/THREAT_MODEL.md#known-bugs-in-the-front-end).
3. The definitions say what you take them to say: the contracts of the standard library, what a program in MIR means, and [the statement of the theorem](rattle/compiler/backend/refinement/darwin/README.md).
4. The program `rattle` does what its source says. Only the part that makes the file's bytes from the MIR is proved. The code around it, which hands over the MIR that AnTT accepted and writes the file, isn't. No theorem covers `rattle` itself, which also has AnTT in it. The code that runs differs from the proved code in [a few functions](rattle/bootstrap/proof-a64/same_code.txt). The list has a reason for each why nothing is lost by it.
5. The Mac has an Apple processor, M1 or later, that acts as our model says, also in the order in which threads see each other's stores.
6. It runs macOS 14.4 or later, and each of the 58 functions of libSystem that a program may call keeps the contract that we wrote for it. Apple promises only part of what these say. We tested macOS 27.2.1 and 27.3.1 on an M1 Max and an M5 Max.
7. A memory barrier before and after such a call orders what the call does for the thread as it orders the thread's own loads and stores.
8. macOS loads the file as described, or doesn't start it.
9. Nobody else touches the memory of the process: no debugger, no code that another program puts into it.
10. The file stays as it is, and can be read, as long as the process runs.
11. The program doesn't open its own memory, its own file for writing, or special files such as most devices, also not through a link. No proof checks this.
12. Whoever starts the program leaves descriptors 0, 1 and 2 open and a limit for the stack (`ulimit -s`) of at least 2 MiB, and has neither blocked nor ignored SIGTRAP and SIGILL. A shell does so, unless it is told otherwise.
13. Nobody sends the process a signal that stands for a fault, such as SIGSEGV, SIGILL or SIGTRAP.
14. No sandbox profile makes a call fail in a way that its contract excludes.
15. Only for "ends": each thread gets to run again and again, a wait with a limit ends, a stopped process is continued, a store reaches the other threads at some time, and the call that writes a panic's message returns.

**What isn't claimed:**

- **That the program is of use.** It may run out of stack at any call, even at the first, and a file that always does so meets the theorem. macOS may refuse to start a file, for example one that was downloaded. Only running it shows that it starts and works. In a shell, status 133 means that it ran out of stack or couldn't start its runtime, and 132 that it panicked.
- **Memory and threads.** macOS may refuse either. The theorem bounds only how much a process asks for in total, and the start may ask for a stack of 4 GiB besides, which costs memory only where it is used.
- **Time,** and what can be learned from it.
- **What becomes of the calls.** The theorem speaks of what the program asks and what it is told, not of what a file holds afterwards or what arrives elsewhere. After a call that failed, the program knows the error's number, and its buffer may be partly filled.
- **That a call returns.** It may wait for ever.
- **A process that is killed.** What it did before keeps what `main` promises at all times, but `ensures` says nothing of it.
- **What macOS does by itself.** After a panic, or when a program ran out of stack, it writes a crash report with the program's path to `~/Library/Logs/DiagnosticReports`.
- **What Apple's libraries do by themselves.** With some environment variables they act before the program begins. With `OBJC_HELP=YES`, for example, one writes to descriptor 2. With `MallocScribble=1` another opens a connection to the system's log and keeps it, so one more descriptor is open than the program was given. Some variables also have it make files, such as `MallocStackLoggingNoCompact=1`. The theorem holds then too, but says nothing of these acts.
- **Programs without a verdict.** `rattle verdict` gives no file for a program with foreign code, an `asm fn`, `getpwuid_r`, a function of the standard library that has no proofs, such as those of `io::messages`, or [two kinds of vector operations](rattle/compiler/backend/codegen/baseline/README.md#what-it-refuses) (`Unproved` there). `rattle build --unproved` can make one, and no theorem covers it.
- **Dev and O3.** Their files are tested only, and dev is what `rattle build` uses if no level is named. The baseline's programs are slow: on the show cases they take 24 to 215 times as long as LLVM's.
- **The compiler.** That its own file does what its source says isn't proved for the Mac.

## Goal

On x86-64 Linux, `rattle verdict` proves that a program meets the contract of its `main` and writes the executable, and upstream has a theorem that this file does what the program's source says, on a model of the processor and of Linux. The goal is the same for a Mac:

1. `rattle verdict` for macOS proves the contract of `main`. It is the last step of a proved build. `rattle build` makes only files without a proof, and asks for `--unproved`.
2. For the file that it writes, a theorem says: on a model of an Apple processor and of macOS, everything that the program does is something that its source allows. That includes programs with threads.

**Not part of it:**

- **O3 and dev.** A proved program for the Mac is built by the baseline, the simplest of the three code generators. Such programs are slow: on the show cases, the baseline's take 24 to 215 times as long as LLVM's ([ARM64-BENCHMARKS.md](ARM64-BENCHMARKS.md)). Programs built at O3 stay tested only. The theorem is worded so that O3 can be added later without a change to it.
- **The compiler itself.** Upstream's own compiler for x86-64 Linux has such a theorem. The Mac's has none.
- **Foreign code,** `asm fn`, signals as events, and the report that a crashing program prints.

## How

Upstream's proof goes from a function's source, step by step, down to the bytes of the file. Most of it is about an abstract machine, or about a processor that is a parameter. So we keep that part, and supply what is about x86-64 and Linux a second time:

| Part | For the Mac |
|---|---|
| The processor | [`a64-model`](a64-model/README.md): the instructions that our compiler emits, their words, and what they do. Tested against real processors |
| Memory between threads | x86-64 keeps the order of stores, and Arm doesn't. Upstream's proof about threads is kept, and one theorem says that a program without races shows nothing on Arm's order that it doesn't show on upstream's machine |
| The system | macOS has no stable system calls, so programs call libSystem. Each of the 58 functions that a program may call has a contract, which is assumed. The model starts where macOS calls the program |
| The baseline | It writes a fixed sequence of A64 instructions for each abstract instruction. Each sequence gets a lemma |
| Statements that upstream made for x86-64 | They get parameters whose value for x86-64 is what stood there: page size, return address, meaning of the carry flag, comparison of NaNs, several steps for one instruction |
| The file, its start, memory and threads | Written in Rattle and proved, in place of `start.c`, clang, Apple's linker and `codesign` |

## Progress

| Milestone | What may be said when it is done | State, 2026-12-26 |
|---|---|---|
| The claim | "The claim is written down." | **Done:** [`IsCompiledForMac`](rattle/compiler/backend/refinement/darwin/README.md), with a table that names the line for each assumption, and lists those that no line states. It speaks of any code generator. The model of memory is a parameter of it, and Arm's is the one that is meant for a Mac. Four small files, made by hand, meet the claim with a simple model of memory: they end with 42, write a line, map memory, and start a thread and wait for it. The first does so with Arm's too |
| Model of the processor | "There is a formal model of the A64 instructions that our compiler emits. It agreed with two Apple processors on N cases." | **Done:** [`a64-model`](a64-model/README.md) agreed with an M1 Max and an M5 Max on 411,066 cases, and says nothing on 6,484 more. In no case did it say something else than the processors. Which registers an address or a value depends on was compared with herd7 for 347 of the 899 forms, and with Arm's text for the others |
| Memory order | (part of the row on threads) | [A theorem](a64-model/README.md#the-order-of-memory-for-a64s-instructions) for threads that run the instructions of our model, with accesses of all sizes: if a program has no races, and its jumps and compare-and-exchanges wait as the theorem asks, it shows nothing on Arm's order that a machine with store buffers doesn't show. It covers runs that end, that are stopped, and that go on for ever. The model of the order was compared with herd7 and with Arm's published axioms on thousands of small programs. Calls of the system read and fill memory in it. The model takes each call for a full barrier. We have measured since that some functions of macOS aren't one, `getpid` for example. So the runtime has a barrier on both sides of each call, and the model asks for both |
| Model of macOS | "What we assume of macOS is written down and tested on these builds." | **Done:** [`a64-model/macos`](a64-model/macos/README.md), 58 functions of libSystem, the start of a process and the form of its file. Tested on two builds, macOS 27.2.1 (26B131) and 27.3.1 (26C91), on an M1 Max and an M5 Max |
| Programs without clang, `ld` and `codesign` | "Tested, not proved." | **Done** for programs without foreign code: the compiler writes the signed Mach-O file, and the start and the runtime are its own routines. At the baseline this code is part of the proof, at dev and O3 it is tested. There, one routine isn't used, the one that grows a mapping: O3 writes code of its own for that. The compiler itself still needs clang and `ld`, since it has AnTT in it |
| The baseline | "For each function that the baseline compiles, a theorem relates its A64 code to its source, for one thread and in the model." | **Proved, for one thread and in the model** ([`program`](rattle/bootstrap/proof-a64/program)): if the proved build of a program at the baseline returns a file, then each function in it does what its source says, in every process that has the file in its memory. That covers generic functions, tables and statics. The theorem assumes that the start code and the routines of the runtime have done their work. The next row has the proof of that. It also asks that the program is complete, that it doesn't use `getpwuid_r`, and that a stack has at most 2^46 bytes. It is about the program without what `main` never reaches. The proved build refuses two kinds of vector operations. An example with a generic function meets all premises |
| Whole programs | "The claim is proved for programs that can't fault, under the listed assumptions." | **Done at the baseline, with threads:** `compile` in [`mac_program`](rattle/bootstrap/proof-a64/mac_program) promises `IsFileOf` of each file that it returns, which is the claim with Arm's order of memory. The parts are the theorem about functions, the linker and the file, the start and the routines of the runtime, a theorem that each run of the process follows the machine on which upstream's theorem about threads stands ([`whole`](rattle/compiler/backend/refinement/darwin/whole)), that a linked program that can't fault has no races ([`races`](rattle/compiler/backend/refinement/races)), and that its code waits where the theorem about memory order asks for it. Each state that a process can reach is one of a fair run, so what is said of fair runs leaves none out |
| `rattle verdict` | "It proves the contract of `main`, and the file does what was proved." | **Done at the baseline.** `rattle verdict --target aarch64-darwin --baseline` proves the contract of `main` against our description of macOS. It hands the same crates, `main` and limits to `compile`, and writes the file that this returns. If there is none, it says why. [`prove.py`](rattle/bootstrap/darwin/prove.py)` --target aarch64-darwin --verdicts` runs all steps for a program. [std for macOS](rattle/library/darwin) has proofs for this, but for `io::messages` |

## What is trusted

- **AnTT,** as for x86-64 Linux, and that the front end reads the source correctly.
- **The program `rattle`,** as for x86-64 Linux: it is built by a compiler without a theorem, and has AnTT in it.
- **The model of the processor.** It is compared with real processors, and with Arm's machine-readable list of encodings. The order between threads is compared with Arm's published axioms, since real chips don't show all that Arm allows.
- **More of the system than on Linux.** Upstream models the Linux kernel. For macOS we assume a contract for each function of libSystem that a program calls, and that macOS loads the file as described ([the full list](rattle/compiler/backend/refinement/darwin/README.md)). Tests compare the contracts with real systems, but Apple publishes no source for the newest release.
- **That nothing else acts on the process:** no debugger, no inserted library, nobody who writes to its memory or its file.

## Who has reviewed it

**No person has reviewed the statement, the models or the proofs of this port yet, as far as we know.** AI agents (Claude) wrote them, and other agents of the same kind reviewed them. The reviews found real mistakes, and all that we know of are repaired. But reviewers of one kind can overlook the same things.

AnTT checks the proofs, so a reviewer doesn't need to read them. What AnTT can't check is whether the definitions mean what this page says, and whether a real Mac behaves as the models say. A person would have to read these, about 9,000 lines without blank lines and comments:

| What | Where | Lines |
|---|---|---|
| The claim | [`refinement/darwin/specs`](rattle/compiler/backend/refinement/darwin/specs), and what `compile` promises: [`mac_program/specs`](rattle/bootstrap/proof-a64/mac_program/specs) | 540 |
| macOS: the functions, the start, the file | [`a64-model/macos/antt/MacOS`](a64-model/macos/antt/MacOS) without `Proofs`, and the table of calls in [`a64-model/macos/table`](a64-model/macos/table) and [`logic/darwin/calls`](rattle/logic/darwin/calls) | 2,800 |
| The processor | [`a64-model/a64/antt/A64`](a64-model/a64/antt/A64) without `Proofs` | 4,300 |
| The order of memory between threads | [`Model.antt`](a64-model/order/macos/MacOSOrder/Model.antt) with its `arm`, and what it uses of [`a64-model/order`](a64-model/order) | about 1,300 |

They stand on upstream's definition of MIR and on the contracts of the standard library, which are upstream's but for the calls of macOS. The claim is the shortest part and the best one to begin with: [its page](rattle/compiler/backend/refinement/darwin/README.md) compares it with upstream's field by field.

## Checking it

`antt` is AnTT's program, built from `antt/`. Put it and the GNU tools first on `PATH`.

```
(cd a64-model/a64/antt && antt check --no-cache .)        # the model of the processor, a second
(cd a64-model/order/antt && antt check --no-cache .)      # the first theorem about memory order, a second
(cd a64-model/order/bytes && antt check --no-cache .)     # the one with bytes, some seconds
(cd a64-model/order/instructions && antt check --no-cache .)   # the one for A64's instructions, some seconds
(cd a64-model/macos/antt && antt check --no-cache .)      # the model of macOS, some seconds
(cd a64-model/order/macos && antt check --no-cache .)     # the order of memory for a process, half a minute
(cd rattle && bootstrap/mounts/generate.sh && ANTT=$(command -v antt) bootstrap/proof-a64/check.sh)   # what the next two need, some minutes
(cd rattle/compiler/backend/refinement/darwin && ANTT=antt python3 check.py)   # the claim and the files, a minute
(cd rattle/compiler/backend/refinement/darwin/whole && ANTT=antt python3 check.py)   # the theorem about whole programs. Its first lines say what has to run before
```

These are the models and the theorems about them. That the code which makes a file keeps the claim is the contract of `mac_program::compile`. [`mac_verified`](rattle/bootstrap/proof-a64/mac_program/verified/BUILD.a64) is a program around that function, and its verdict checks the function with all crates below it. In `rattle/`, with the compiler that `./bootstrap-darwin.sh` made and an empty folder outside of the repository for `OUT`:

```
bootstrap/proof-a64/tree.sh OUT
RATTLE=$PWD/build/rattle ANTT=$PWD/build/cargo/release/antt python3 OUT/rattle/bootstrap/darwin/prove.py --work OUT/proofs --verdicts //bootstrap/proof-a64/mac_program/verified:mac_verified
```

From nothing this took 6 minutes on an M5 Max, and 23 on an M1 Max with `--threads 2 --cpus 2`.

[`a64-model/README.md`](a64-model/README.md) names the tests on hardware. The proofs of the x86-64 compiler are checked by [`prove.py`](ARM64-BOOTSTRAP.md#the-recheck-on-a-mac), and `rattle/bootstrap/proof`, which `prove.py` leaves out, by `antt check`. The crates of the compiler that writes A64 code are proved in a tree of their own, which [`tree.sh`](rattle/bootstrap/proof-a64/tree.sh) makes; its first lines say how, and which crates pass.

### What was checked on 2026-12-26

All of it was run on one tree, `44940a5c4`, on an M1 Max and an M5 Max. The commits that follow it that day change documents, comments, tests and their scripts. The checks that read those files passed again.

| Check | Result |
|---|---|
| The verdict of `mac_verified`, from an empty folder | Passes, without an axiom |
| The recheck of that verdict against the MIR of its source, with AnTT alone and both kernels | Passes. It refuses five wrong inputs: a stronger claim, two changed definitions, a missing proof, and the MIR of another source |
| The code of the Mac's compiler against the proved code, function by function | 6,396 items are the same, and [19 differ](rattle/bootstrap/proof-a64/same_code.txt), each with its reason |
| Programs of the tests, proved for macOS, built by `rattle verdict` and run | 97 of 97 are right |
| Starts and calls of 87 programs against the model of macOS | As the model says, also when five of them are started in 35 ways |
| Changed statements, routines and programs that a proof has to refuse | All are refused |
| The bootstrap on the M5 Max, and upstream's programs at the three levels | The last two stages are equal. No program fails, and 119 to 121 of 1,111 are passed over |
| The x86-64 compiler's 301 crates, the verdict of `compiler/cli/verified`, and its recheck | Pass, on a Mac |

**On 2026-12-27 the code that O3 writes for a growing mapping changed** (`8b594ff03`). It is in files of `bootstrap/darwin/overlay` that no proof reads, and no file of a proved crate changed, so the results about proofs still hold: the first two rows, the one on changed statements and the last one. These weren't run again. The other four were, on an M5 Max, and gave the same. Each of the 97 files is also the one that the proved code makes, byte for byte.

Upstream's own tests on x86-64 Linux have not been run on this tree. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md#upstreams-run-on-x86-64-linux) names the last commit for which they were.

### The recheck of the code that writes the file

`rattle verdict` for macOS makes the file with `mac_program::compile`. [`mac_verified`](rattle/bootstrap/proof-a64/mac_program/verified) is a program around that function: it reads MIR and writes the file. Like every program with a verdict in that tree it is one for x86-64 Linux. Its verdict covers the crates below it, and [`recheck.sh`](rattle/bootstrap/proof-a64/recheck.sh) checks that verdict again without trust in the compiler that made the proof or in what it left. This is what [the recheck of the x86-64 compiler](ARM64-BOOTSTRAP.md#the-recheck-on-a-mac) does, up to its last step. In the folder `rattle` that `tree.sh` made, with the GNU tools first on `PATH` and `RATTLE`, `ANTT` and `ANTT_CORE` set:

```sh
verified=bootstrap/proof-a64/mac_program/verified
python3 bootstrap/darwin/prove.py --verdicts --caches //$verified:mac_verified
bootstrap/recheck/mir.sh $LISTING $verified:mac_verified > build/mac_verified.mir
RUN_UNDER= MIR=$PWD/build/mac_verified.mir KERNEL=both bootstrap/proof-a64/recheck.sh \
  $(cat build/proofs/$verified/mac_verified.verdict.caches)
```

`LISTING` is the program that `bootstrap/recheck/listing.sh` builds with AnTT alone. With `BOOTSTRAP_TARGET=a64` it runs on a Mac without the VM. The backend that AnTT runs for that has no theorem. The one for x86-64 Linux has, and needs the VM (`RUN_UNDER`).

- **What a pass says:** AnTT's own kernel and its proved one both accept, without an axiom, that the MIR of `mac_verified` keeps [this claim](rattle/bootstrap/recheck/claims/mac_verified.antt), which AnTT has checked from source. If the program ends with status 0, the bytes that it wrote are a file of which `IsBuiltForMac` holds, for the program whose MIR it has read. That MIR is what the front end makes of this source when AnTT, and not our compiler, has built the front end.
- **What it doesn't say:** nothing about an executable. The recheck of the x86-64 compiler also makes one, with a small backend that AnTT runs and that has a theorem. That theorem is about Linux on x86-64, whose logic this tree doesn't have, and there is no such backend for the Mac. So the `rattle` that runs on a Mac is a program that a compiler without a theorem has built. `same_code.py` compares its MIR for this step with the proved one: 19 of 6,415 items differ, each listed with a reason. It gets both from our compiler, and its first lines say what it doesn't compare.
- **What it doesn't check again:** the verdict of a program of yours for macOS. That is the work of `rattle verdict` alone.
- **What it trusts:** AnTT and `antt-core`, as Cargo has built them; the scripts; the source of the front end and of `listing`; the claim, and the definitions that it cites, the models of the processor and of macOS among them; and the machine.

[`recheck/refused.sh`](rattle/bootstrap/proof-a64/recheck/refused.sh) checks that it refuses a stronger claim, other specs, missing proofs and the MIR of another program.
