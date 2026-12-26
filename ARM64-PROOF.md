# Toward proved programs on Apple Silicon

What has to be proved before a program for macOS can be proved as one for x86-64 Linux is, what of it is done, and what will still be trusted at the end. [ARM64-BOOTSTRAP.md](ARM64-BOOTSTRAP.md) is about the port itself.

> [!WARNING]
> **No program for macOS is proved today,** and neither is the compiler that writes it. What is done so far are models and theorems that a proof will need. Each row of [Progress](#progress) says what may be claimed of it, and no more.

## Goal

On x86-64 Linux, `rattle verdict` proves that a program meets the contract of its `main` and writes the executable, and upstream has a theorem that this file does what the program's source says, on a model of the processor and of Linux. The goal is the same for a Mac:

1. `rattle verdict` for macOS proves the contract of `main`. It is the last step of a proved build. `rattle build` makes only files without a proof, and asks for `--unproved`.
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
| `rattle verdict` | "It proves the contract of `main`, and the file does what was proved." | Not yet. At the baseline, `rattle verdict --target aarch64-darwin --baseline` proves the contract of `main` against our description of macOS, and [`prove.py`](rattle/bootstrap/darwin/prove.py)` --target aarch64-darwin --verdicts` runs all steps for a program. It makes the file with [`mac_program::compile`](rattle/bootstrap/proof-a64/mac_program), or gives none. The checks of all this on one commit aren't finished. [std for macOS](rattle/library/darwin) has proofs for this, but for `io::messages` |

## What may be said when all checks have passed

> [!IMPORTANT]
> **Not in force.** This is the wording for the day on which all proofs, readers and tests agree on one commit. Until then the warning at the top of this page holds, and nothing in this section is a result.

**The sentence:** At the baseline, `rattle verdict` for macOS proves that a program without foreign code keeps the contract of its `main`, and a theorem that AnTT has checked says that the file that it writes does what was proved.

`rattle verdict` is the last step of a proof. [`prove.py`](rattle/bootstrap/darwin/prove.py)` --target aarch64-darwin --verdicts //FOLDER:NAME` runs all steps for a program, whose file is then `rattle/build/proofs/FOLDER/NAME.verdict`. `rattle build` makes only files without a proof, and asks for `--unproved`.

"The file does what was proved" is about our model of an Apple processor and of macOS. In it, for any arguments and variables, whatever macOS answers and however the threads take turns, a process that runs the file

- never does anything undefined, such as using memory that isn't its own;
- makes only calls to macOS that the program allows, in an order that it allows and with the same bytes, and they keep what `main` promises of them;
- ends with a status only if `ensures` holds of it, and panics only if the contract says that it may. It may also stop because it runs out of stack, memory or threads;
- ends in every run, if `main` is `total` and macOS answers the calls that it waits for.

**What is assumed.** Nothing checks these at run time. [The full list](rattle/compiler/backend/refinement/darwin/README.md#where-each-assumption-stands) names the line that states each of the last eleven, or says that none does.

1. AnTT accepts only correct proofs, and the scripts around it pass on what it says. It has [known holes](rattle/docs/THREAT_MODEL.md#known-holes).
2. The front end reads the source and its contracts as you do. The theorem begins at the MIR that it makes, and [some programs are translated wrongly](rattle/docs/THREAT_MODEL.md#known-bugs-in-the-front-end).
3. The contracts of the standard library say what you take them to say.
4. The program `rattle` does what its source says. That source is proved for this step, but no theorem covers `rattle` itself, which also has AnTT in it.
5. The Mac has an Apple processor, M1 or later, that acts as our model says, also in the order in which threads see each other's stores.
6. It runs macOS 14.4 or later, and each of the 58 functions of libSystem that a program may call keeps the contract that we wrote for it. Apple promises only part of what these say. We tested macOS 27.2.1 and 27.3.1 on an M1 Max and an M5 Max.
7. A memory barrier before and after such a call orders what the call does for the thread as it orders the thread's own loads and stores.
8. macOS loads the file as described, or doesn't start it.
9. Nobody else touches the memory of the process: no debugger, no code that another program puts into it.
10. The file stays as it is, and can be read, as long as the process runs.
11. The program doesn't open its own memory, its own file for writing, or special files such as most devices, also not through a link. No proof checks this.
12. Descriptors 0, 1 and 2 are open at the start, and whoever starts the program has neither blocked nor ignored SIGTRAP and SIGILL.
13. Nobody sends the process a signal that stands for a fault, such as SIGSEGV, SIGILL or SIGTRAP.
14. No sandbox profile makes a call fail in a way that its contract excludes.
15. Only for "ends": each thread gets to run again and again, a wait with a limit ends, a stopped process is continued, and a store reaches the other threads at some time.

**What isn't claimed:**

- **That the program is of use.** It may run out of stack at any call, even at the first, and a file that always does so meets the theorem. macOS may refuse to start a file, for example one that was downloaded. Only running it shows that it starts and works. In a shell, status 133 means that it ran out of stack or couldn't start its runtime, and 132 that it panicked.
- **Memory and threads.** macOS may refuse either. The theorem bounds only how much a process asks for in total, and the start may ask for a stack of 4 GiB besides, which costs memory only where it is used.
- **Time,** and what can be learned from it.
- **What becomes of the calls.** The theorem speaks of what the program asks and what it is told, not of what a file holds afterwards or what arrives elsewhere. After a call that failed, the program knows the error's number, and its buffer may be partly filled.
- **That a call returns.** It may wait for ever, unless the contract of `main` assumes that it doesn't.
- **A process that is killed.** What it did before keeps what `main` promises at all times, but `ensures` says nothing of it.
- **What macOS does by itself.** After a panic, or when a program ran out of stack, it writes a crash report with the program's path to `~/Library/Logs/DiagnosticReports`.
- **What Apple's libraries do by themselves.** If the variable `OBJC_HELP` is set to `YES`, for example, one of them writes to descriptor 2 before the program begins.
- **Programs that aren't proved,** or that have foreign code or an `asm fn`. If a program can fault, nothing is said of its file. `rattle verdict` gives no file for a program with foreign code, an `asm fn`, `io::messages`, `getpwuid_r` or two kinds of vector operations. `rattle build --unproved` can make one, and no theorem covers it.
- **Dev and O3.** Their files are tested only, and dev is the default. The baseline's programs are slow: on the show cases they take 23 to 206 times as long as LLVM's.
- **The compiler.** That its own file does what its source says isn't proved for the Mac.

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
