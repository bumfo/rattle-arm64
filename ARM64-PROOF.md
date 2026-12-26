# Toward proved programs on Apple Silicon

What has to be proved before `rattle build` can prove a program for macOS, what of it is done, and what will still be trusted at the end. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md) is about the port itself.

> [!WARNING]
> **No program for macOS is proved today,** and neither is the compiler that writes it. What is done so far are models and theorems that a proof will need. Each row of [Progress](#progress) says what may be claimed of it, and no more.

## Goal

On x86-64 Linux, `rattle build` proves that a program meets the contract of its `main`, and upstream has a theorem that the finished file does what the program's source says, on a model of the processor and of Linux. The goal is the same for a Mac:

1. `rattle build` for macOS proves the contract of `main`.
2. For the file that it writes, a theorem says: on a model of an Apple processor and of macOS, everything that the program does is something that its source allows. That includes programs with threads.

**Not part of it:**

- **O3 and dev.** A proved program for the Mac will be built by the baseline, the simplest of the three code generators. Such programs are slow: on the show cases, the baseline's take 23 to 206 times as long as LLVM's ([ARM64-BENCHMARKS.md](ARM64-BENCHMARKS.md)). Programs built at O3 stay tested only. The theorem is worded so that O3 can be added later without a change to it.
- **The compiler itself.** Upstream's own compiler for x86-64 Linux has such a theorem. The Mac's won't have one yet.
- **Foreign code,** `asm fn`, signals as events, and the report that a crashing program prints.

## How

Upstream's proof goes from a function's source, step by step, down to the bytes of the file. Most of it is about an abstract machine, or about a processor that is a parameter. So the plan is to keep it and to supply what is about x86-64 and Linux a second time:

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
| The claim | "The claim is written down." | **Done:** [`IsCompiledForMac`](rattle/compiler/backend/refinement/darwin/README.md), with a table that names the line for each assumption, and lists those that no line states. It speaks of any code generator. The model of memory is still a parameter of it. AnTT accepts that four small files, made by hand, meet the claim: they end with 42, write a line, map memory, and start a thread and wait for it. That is with a simple model of memory, which isn't Arm's |
| Model of the processor | "There is a formal model of the A64 instructions that our compiler emits. It agreed with two Apple processors on N cases." | **Done:** [`a64-model`](a64-model/README.md) agreed with an M1 Max and an M5 Max on 411,066 cases, and says nothing on 6,484 more. In no case did it say something else than the processors. Which registers an address or a value depends on was compared with herd7 for 347 of the 899 forms, and with Arm's text for the others |
| Memory order | (part of the row on threads) | [A theorem](a64-model/README.md#the-order-of-memory-for-a64s-instructions) for threads that run the instructions of our model, with accesses of all sizes: if a program has no races, and its jumps and compare-and-exchanges wait as the theorem asks, it shows nothing on Arm's order that a machine with store buffers doesn't show. It covers runs that end, that are stopped, and that go on for ever. The model of the order was compared with herd7 and with Arm's published axioms on thousands of small programs. Calls of the system read and fill memory in it. The model takes each call for a full barrier. We have measured since that some functions of macOS aren't one, `getpid` for example. So the runtime will get a barrier on both sides of each call, which this version doesn't have yet |
| Model of macOS | "What we assume of macOS is written down and tested on these builds." | **Done:** [`a64-model/macos`](a64-model/macos/README.md), 58 functions of libSystem, the start of a process and the form of its file. Tested on two builds, macOS 27.2.1 (26B131) and 27.3.1 (26C91), on an M1 Max and an M5 Max |
| Programs without clang, `ld` and `codesign` | "Tested, not proved." | **Done** for programs without foreign code: the compiler writes the signed Mach-O file, and the start and the runtime are its own routines. Tested, not proved. The compiler itself still needs clang and `ld`, since it has AnTT in it |
| The baseline | "For each function that the baseline compiles, a theorem relates its A64 code to its source, for one thread and in the model." | **Proved, for one thread and in the model** ([`program`](rattle/bootstrap/proof-a64/program)): if the proved build of a program at the baseline returns a file, then each function in it does what its source says, in every process that has the file in its memory. That covers generic functions, tables and statics. The theorem assumes that the start code and the routines of the runtime have done their work, which isn't proved. It also asks that the program is complete, that it doesn't use `getpwuid_r`, and that a stack has at most 2^46 bytes. It is about the program without what `main` never reaches. The proved build refuses two kinds of vector operations. An example with a generic function meets all premises |
| Whole programs without threads | "The claim is proved for programs that start no thread and can't fault, under the listed assumptions." | Not yet. Proved so far, each apart from the others: the source's semantics allows every reply that the model of macOS allows ([`Replies.antt`](rattle/compiler/backend/refinement/darwin/lemmas/src/Replies.antt)). A file that our writer of Mach-O files gives is one that the model of macOS loads, with its contents where they belong ([`file`](rattle/compiler/backend/refinement/darwin/file)). If the linker gives a file, then each part of the program is at its address with its rights ([`link/a64`](rattle/compiler/backend/link/a64)). How a process on the Mac follows the machine on which upstream's theorem about threads stands is written down as a relation, and its cases are being proved. The start and the routines of the runtime aren't proved |
| Threads | The same, for programs with threads | Not yet. Proved so far: a linked program that can't fault has no races in any state it comes to, on the machine with store buffers for A64 ([`races`](rattle/compiler/backend/refinement/races)). The example that meets all premises is a tiny one, made by hand. The theorem about memory order has another premise: as we read Arm's text, a plain return gives no order. The baseline and the runtime now write one more instruction before each return and each jump through a register, so that their code can meet it. That a whole file does isn't proved in this version |
| `rattle build` | "It proves the contract of `main`, and the file does what was proved." | Not yet. The first half works at the baseline: [`prove.py`](rattle/bootstrap/darwin/prove.py)` --target aarch64-darwin` proves the contract of `main` against our description of macOS, and says that no theorem covers the file. [std for macOS](rattle/library/darwin) has proofs for this, but for `io::messages` |

## What will still be trusted

- **AnTT,** as for x86-64 Linux, and that the front end reads the source correctly.
- **The model of the processor.** It is compared with real processors, and with Arm's machine-readable list of encodings. The order between threads is compared with Arm's published axioms, since real chips don't show all that Arm allows.
- **More of the system than on Linux.** Upstream models the Linux kernel. For macOS we assume a contract for each function of libSystem that a program calls, and that macOS loads the file as described ([the full list](rattle/compiler/backend/refinement/darwin/README.md)). Tests compare the contracts with real systems, but Apple publishes no source for the newest release.
- **That nothing else acts on the process:** no debugger, no inserted library, nobody who writes to its memory or its file.

## Checking it

`antt` is AnTT's program, built from `antt/`.

```
(cd a64-model/a64/antt && antt check --no-cache .)        # the model of the processor, a second
(cd a64-model/order/antt && antt check --no-cache .)      # the first theorem about memory order, a second
(cd a64-model/order/bytes && antt check --no-cache .)     # the one with bytes, some seconds
(cd a64-model/order/instructions && antt check --no-cache .)   # the one for A64's instructions, some seconds
(cd a64-model/macos/antt && antt check --no-cache .)      # the model of macOS, some seconds
(cd rattle/compiler/backend/refinement/darwin && ANTT=antt python3 check.py)   # the claim and the files, half a minute
```

[`a64-model/README.md`](a64-model/README.md) names the tests on hardware. The proofs of the x86-64 compiler are checked by [`prove.py`](ARM64-BOOTSTRAP.md#the-recheck-on-a-mac), and `rattle/bootstrap/proof`, which `prove.py` leaves out, by `antt check`. The crates of the compiler that writes A64 code are proved in a tree of their own, which [`tree.sh`](rattle/bootstrap/proof-a64/tree.sh) makes; its first lines say how, and which crates pass.
