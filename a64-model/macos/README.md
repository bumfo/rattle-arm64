# A model of macOS

What this fork assumes of macOS, written down in AnTT: how a process starts, what 58 functions of libSystem do, and which files the system loads. It has no kernel. A program of the model never makes a system call itself, so what a function of libSystem does inside is not said.

What we assume of macOS is written down and tested on the builds 26B131 (macOS 27.2.1) and 26C91 (macOS 27.3.1), on an M1 Max and an M5 Max. The tests ran on no other build. [ARM64-PROOF.md](../../ARM64-PROOF.md) says what is proved with this model.

## Contents

| Files in `antt/MacOS`, or in `table/src` | |
|---|---|
| [`Function`](table/src/Function.antt) | The listed functions and their symbols |
| [`Contracts/Table`](table/src/Contracts/Table.antt) | For the 44 functions that only ask the outside: their arguments, their buffers and the kind of result, with the manual page that each row follows |
| [`Contracts/Allowed`](antt/MacOS/Contracts/Allowed.antt) | Which answers a row allows |
| [`Contracts/Contract`](antt/MacOS/Contracts/Contract.antt) | The steps of every function. Those for memory, threads, waiting and signals have their own |
| [`Machine/Memory`](antt/MacOS/Machine/Memory.antt), [`Laws`](antt/MacOS/Machine/Laws.antt) | What a model of memory must give |
| [`Machine/Environment`](antt/MacOS/Machine/Environment.antt) | Pages and rights, imports, stacks, sleepers, descriptors |
| [`Machine/Process`](antt/MacOS/Machine/Process.antt) | The state of a process, and where the model says what happens (`IsDefined`) |
| [`Machine/Step`](antt/MacOS/Machine/Step.antt), [`Run`](antt/MacOS/Machine/Run.antt) | Every step of threads that run `../a64`'s instructions, and which runs are fair |
| [`File/Plain`](antt/MacOS/File/Plain.antt), [`Sha256`](antt/MacOS/File/Sha256.antt) | The plain Mach-O file: `encode`, `is_valid`, `IsPlainMachO` |
| [`Start`](antt/MacOS/Start.antt), [`Host`](antt/MacOS/Host.antt) | The state that dyld leaves (`Loaded`), and the Macs of which the model speaks (`IsMacHost`) |
| `Proofs` | What shows that the definitions aren't empty, see below. Nothing here has to be trusted |

`table` is a library of its own, `MacOSTable`, with the names, numbers and rows of the functions. The contracts of Rattle programs for the Mac are stated with it, and `rattle/logic/darwin/model` is a link to it. `MacOS` passes its modules on, so `MacOS.Function` and `MacOSTable.Function` are one module.

The statement about programs that uses all this is in [`refinement/darwin`](../../rattle/compiler/backend/refinement/darwin/README.md), with a table that says where each assumption stands.

## How a function works in the model

A thread that jumps to an import's address is `calling`. It takes the function's steps one by one, and other threads may take theirs between them. The function reads its arguments and its buffers, shows a request, gets an answer, writes, and returns with `x0`. What a caller has to do comes first: `sp` is a multiple of 16 with 64 KiB below it, each buffer is the program's and lies outside those 64 KiB, and no other thread uses a buffer that is lent. A thread ends only when no call of another uses its stack, which is unmapped. A program that does otherwise gets to a state that isn't `IsDefined`, and the model claims nothing of it.

- A function keeps x19 to x29, `sp`, the low halves of v8 to v15 and FPCR. All else may change.
- The outside may give any answer that the row allows. No row says which errors there are, or what a file holds.
- A new descriptor's number is one that wasn't open. That is all that the set of open descriptors (`is_open`) is for: a call on a number outside of it may succeed or fail like any other. So the set needn't have a descriptor that libSystem opened for itself, but libSystem may close none that it has. The set of open descriptors changes when the outside answers, and the caller sees the reply later. So a `close` that hangs may have freed its number already, and another thread may get it.
- A failure sets `errno`, and a success may change it too. The manual pages promise neither that it stays nor that it doesn't.
- A wait may end early, with or without an error. `os_sync_wake_by_address_*` fails only if nobody sleeps there.
- No mapping ends above 0x7FFFFE000000, Apple's `MACH_VM_MAX_ADDRESS`.
- `mmap` gives private memory without a file, `mprotect` only takes all rights away, `sigaction` only ignores SIGPIPE, and `pthread_create` only makes detached threads. Everything else is undefined.
- The system may change x18 between any two instructions, and a deadly signal may end the process at any time.

- The trace has what the program asks for. What libSystem writes or opens by itself isn't in it, such as the lines that it writes to descriptor 2 before the program's first instruction if a variable like `OBJC_HELP` asks for them, or the socket to the system's log that libmalloc opens then and keeps with a variable like `MallocScribble`. With `MallocStackLoggingNoCompact` it also opens a file of its own, `/tmp/stack-logs.*.index`. Nobody has looked at what libSystem opens after the start.

`getpwuid_r` isn't there, nor are signals that a program subscribes to.

### The barriers at a call

macOS doesn't say what a function of libSystem orders for its caller, and on a Mac seven of them order nothing (`barriers.c` below). So the model asks the program for it. **A thread may call a function only if it has run `dmb ish` since its last access to memory, and only if a `dmb ish` stands at the address to which the function returns.** A call without one of the two isn't defined, like one with a bad `sp`. It is a part of `IsCallDefined` in [`Process`](antt/MacOS/Machine/Process.antt).

- Between the first barrier and the call any instructions on general registers may stand: moves, sums, `cbz`, `b`, `blr`. The compiler's runtime has `dmb ish`, `cbz x8` to the next instruction, `blr x8`, `dmb ish`. A load, a store or an instruction on vector registers in between makes the call undefined.
- `Process.fenced` says of each thread whether it is behind a barrier. A `dmb ish` that the thread runs sets it, each instruction with an access to memory clears it (`stays_fenced`), and so does a call. The words before the call wouldn't do: a program could jump to the `blr` behind the barrier. It depends on the thread's instructions alone, so it is the same for every model of memory.
- dyld enters the program with an ordinary call, so the first thread starts without one (`Loaded.fenced`), and the first call needs its barriers as all others do.
- A function that never returns, such as `_exit`, needs both too. The model asks before the call, and doesn't look which function it is.
- A thread that ends by a jump to a function, which then returns to libpthread, needs only the first. Nothing of the program comes after it.
- The first instruction of a new thread has to be `dmb ish` (`spawn` in `IsAskDefined`). libpthread has run in the thread before, as a function does before it returns.

What stays assumed at a call is in the [README of the order](../README.md#calls-that-order-nothing).

## What a model of memory must give

`MemoryModel` is a parameter of the machine, for `../order` to fill. It has a type for memory and one for what a thread has seen, and says:

| | |
|---|---|
| `begins`, `Serves`, `ends` | what an instruction does. `begins` gets the instruction and the registers, since its tree doesn't say which registers an address came from. `Serves` says which answers a request can get |
| `Moves` | how memory changes by itself |
| `changes` | that the system changed x18 |
| `enters`, `Reads`, `Fills`, `returns` | what a function of libSystem does to its thread, and to the bytes of a call |
| `Calls` | a step on what the threads share. It takes whether the thread's earlier stores have to be made before it. With `arm` of `../order/macos` they always are. On a Mac the two `dmb ish` see to it that the model asks for at each call |
| `Compares` | the load with which a thread that falls asleep compares the word |
| `IsReal`, `IsSettled` | for models with stores that are promised: that each promise can still be kept, and that each is |
| `IsFair` | what a run without an end must do, such as that stores arrive |

`IsUsable` in `Laws` has what a model must meet for a statement about all runs to say something: every request, read, fill, call and comparison has an answer in each state that a run can reach, and a load gives what was there at the start if nobody has stored. `Proofs/Simple` has a model that meets it, in which all threads see each store at once. It isn't Arm's. The same file has one that never answers, and shows that the laws refuse it. Two things aren't among the laws: that a real state always has a next one that is real, which `../order` proves of its model, and that the model allows all that Arm does.

## The plain file

`encode` gives every byte of the file, so there is nothing in it that isn't said: a header, the commands, a first segment `__TEXT` with the head and constants, further segments with any rights but writable and executable together, zeros after the last one if it has no code, imports from the list with one slot each, bound by chained fixups, and an ad hoc signature with the SHA-256 of each page. `is_valid` says which descriptions are allowed. The signature asks for the hardened runtime (`CS_RUNTIME`), with which dyld ignores inserted libraries.

## What is proved about the model

| In `Proofs` | |
|---|---|
| `Loading` | Every valid file has a `Loaded` state, for every launch and model of memory |
| `Reading` | A file has only one layout, whichever description it came from |
| `Tiny` | A description and the 33,280 bytes that `encode` gives for it. macOS runs them. It calls `_exit` between two `dmb ish` |
| `Hello`, `Maps`, `Threaded` | Three more descriptions with their bytes: a file that writes a line, one that maps a page and uses it, and one that starts a thread and waits for it. macOS runs all three. Each call in them stands between two `dmb ish`, and the new thread begins with one |
| `Placed` | Where the parts of such a small file lie, whatever launch it has: which pages are mapped, what they hold, that the 64 KiB below the first `sp` are apart from them, and the same of a page that `mmap` gave |
| `Running` | In the model the file of `Tiny` can end with status 42 |
| `Always` | It always does: on every run, from every `Loaded` state, unless it is killed. That is with each model of memory that meets `LoadsFirst` |
| `Unchanged` | `LoadsFirst`: as long as no thread stores, each load gives the first bytes. `Simple` meets it |
| `Fair` | The run that ends with 42 is a fair one, and nobody kills it. So what is said of fair runs is said of at least one |
| `GoesOn` | No contract of a listed function gets stuck, whatever answer its row allows, and what it gives fits a register |
| `Fine` | In every state that a process can reach, with each model of memory, its registers hold words, and each thread in a function can go on |
| `Buffers` | A call between two `dmb ish` is defined, also with `cbz` between the first and the call. It isn't without one of them, with a load behind the first, after a jump past it, or with `dmb ishst` in its place, and a new thread that doesn't begin with one isn't either. Calls with buffers beside the 64 KiB below `sp` are defined. The same with a byte in them aren't, nor is a `munmap` of the caller's stack, or the end of a thread whose stack another's call uses. While a buffer is lent, no other thread may read it. An empty buffer may lie anywhere, even among bytes that another thread is storing to. While a call only reads a buffer, an atomic operation of another thread that finds something else there than it wants is defined, and one that changes the bytes isn't |
| `Refused` | 26 wrong descriptions aren't valid. No page of a valid file is both writable and executable |
| `Steps` | Of single steps: new pages are none that the program has, `mmap` gives zeros, a new thread sees what its maker did, an answer follows its row, what is kept over a call and what is lost, and which accesses fault |
| `Answers` | Examples of answers that `allows` accepts and refuses |

No axiom, no hole. As in `../a64`, AnTT's native numbers, characters and strings compute without a check (`"native-extensions"`). Check it with `antt check --no-cache .` in `antt`.

## Tests

`ANTT` names the `antt` program. `FOLDER` is any folder for temporary files, and has to be outside of a sandbox: some calls need a terminal or a local socket. The records have paths and numbers of the user, so don't pass them on.

| In `tests` | Does | Result, the same on both builds |
|---|---|---|
| `check.py run FOLDER`, `check.py compare FILE FOLDER` | calls each function in ordinary and failing ways and compares registers, buffers, `errno` and results with the contracts. Then it changes each record and expects a refusal | 201 calls of all 58 functions agree, on both chips. 66 other properties hold. All of 1,335 changed records are refused. The most stack that a call used is 1,720 bytes. With 100 calls more that wait for a second thread or for the time, on 26C91: 301 calls and 76 properties, and 2,065 changed records |
| `check.py run FOLDER disturbed` | does the same while another process stops and continues this one and sends it signals that it ignores by default, 1,900 to 2,400 in one run | On 26C91 all calls agree, on both chips. No wait ended early, and no call failed with EINTR |
| `launches.py FOLDER` | runs `faulty.c`, in which the parent has blocked or ignored the signal of `brk` or `udf`, and starts the file `hello` with 43 variables that libSystem, libobjc and dyld look at | On 26C91, on both chips: with such a signal blocked or ignored the instruction doesn't end the process, which runs on. So `IsLaunch` asks that both are let in. With six variables, such as `OBJC_HELP=YES`, libobjc writes to descriptor 2 before the program's first instruction. No variable changed what the program did |
| `tiny.py FILE [NAME]` | writes the file of `Proofs/Tiny`, `Hello`, `Maps` or `Threaded` without AnTT, for `NAME` in small letters | The bytes are those of the proofs. When run they end with 42, with 4 after `hi!`, with 42, and with 42, on both chips. `Threaded` did so in 556 runs on the M1 Max and 300 on the M5 Max. `hello` ends with 255 if descriptor 1 is closed |
| `barriers.c` | lets two threads store and load around a call, for 56 of the 58 functions (all but `_exit` and `pthread_create`), and counts how often a load passed an earlier store or load, or a store an earlier store: once with the call alone, once with a `dmb ish` before and after it | Alone, seven functions let it pass, the same on both chips: `clock_gettime` for the real time, `getpid`, `sysconf`, `_NSGetExecutablePath`, `__error`, `pthread_attr_init`, `pthread_attr_setdetachstate`. The others were never seen to: those that enter the kernel, and `clock_gettime` for the monotonic time. For these seven stores also passed stores, far less often, on both chips, and loads passed loads, on the M5 Max only once. The functions that enter the kernel are too slow to show either. Between two `dmb ish` nothing was seen for any function |
| `effects.c` | one thread stores eight words and then sends a byte by a pipe, a local socket or a file. Another gets the byte and loads the words. It counts how often one of them was old, with no barrier, with one of the two and with both, in about 3.5 seconds for each. As a control a store and a load take the place of the calls | Through the kernel no old word was seen on either chip, also with no barrier, in 0.9 to 4.4 million rounds for each. The control shows old words with no barrier (19 of 19 million rounds on the M5 Max, 333 of 21 million on the M1 Max), and none with both. So the barriers weren't seen to be needed for these calls, but Apple promises nothing |
| `late.c` | closes a terminal whose output nobody reads, so that `close` hangs, and calls `dup` in another thread meanwhile | It gets the number that is being closed, on both chips |
| `files.py make FOLDER 20`, `files.py run FOLDER` | makes files with `encode`, 20 of them with random segments and imports, whose program looks at 15 properties of its first state | 25 files end with 42, and 45 with 40 random ones on 26C91. 3 with one changed byte are killed. All on both chips |
| `first.py run FOLDER FILE [ARG..]`, `first.py launches FOLDER FILE` | puts `first.c` into the free part of a file that the compiler wrote, which leaves all else where it was. It compares the process's first state with `Loaded`, each call with `IsCallDefined` and each new thread with `Birth`. After each call among the first 4,096 notes, of which a call takes two, it also counts the threads, since libSystem may start none of its own. `launches` does all this for 35 ways to start the file. It has to run outside of a sandbox | On the M1 Max with 26C91: 295 programs with 340,000 calls in up to 65 threads are as the model says, 284 of them the library's tests in `rattle/tests/library` and those in `rattle/bootstrap/darwin/tests`, two with the MIR of a verdict, and some that end by a panic or an overflow. None has sockets. For four of them all starts are as the model says too. 39 changed records are refused. With `XPC_FLAGS=0x1` a program gets `XPC_FLAGS=0x0`. These runs were in a sandbox. On the M5 Max, outside of one, 87 programs that `mac_program::compile` made are as the model says, and five of them in all ways to start. With six variables of libmalloc (`LOGS` in the script) a socket to `/private/var/run/syslog` is open there when the program begins, and with `MallocStackLoggingNoCompact` also libmalloc's file. The M1 Max opens the socket too, but not in a sandbox. No thread of libSystem's was seen, with these variables neither. One that ends before the next look isn't seen, nor one that comes when a thread of the program has ended or wasn't granted. Not tried: programs with sockets, and signals from any process but the one that started the program |
| `plain.py FILE..` | reads a file as a description of `File/Plain` and writes it again, without AnTT | The files of these 295 programs come out the same, and `is_valid` holds for them |
| `refused.py FILE FOLDER` | makes one mistake in the model after another, and expects one of the tests to fail | All 112 mistakes are found, 77 of them by a proof that fails |

What the tests don't show: a wait that ended early without a reason, which the contract allows; a `munmap`, `mprotect` or `pthread_create` that fails for lack of memory, because no test uses up a limit; and any other build.
