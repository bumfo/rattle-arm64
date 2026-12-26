# a64-model

There is a formal model, in AnTT, of the A64 instructions that our compiler emits. It agreed with two Apple processors, an M1 Max and an M5 Max, on 411,066 cases. On 6,484 more it says nothing about what the processor does.

That is a test, not a proof. [ARM64-PROOF.md](../ARM64-PROOF.md) says what is proved with this model. The model has the words of the instructions, and what they do to one processor's registers and ask of memory.

## Contents

| Files in `a64/antt/A64` | |
|---|---|
| `Syntax` | The type `Instruction`: 113 constructors, for integers and branches, memory, vectors and floats |
| `Encoding` | `encode` and `decode`. Each form of a word is a list of fields, from bit 31 down |
| `Word`, `Mask` | Arithmetic on words, and the constants of logical instructions |
| `Machine/State` | x0 to x30, sp, pc, the flags, v0 to v31, FPCR and FPSR |
| `Machine/Program` | What an instruction asks of memory, as a tree of requests, and how it can end otherwise |
| `Meaning` | `step : Instruction → State → Program State`. `Ieee` has Arm's rules for floats, over the arithmetic of `x86-model` |
| `Meaning/Uses` | `uses : Instruction → Uses`: which registers the addresses, each stored number, each written register and the next PC come from |
| `Proofs` | `decode (encode i) = i` for every valid instruction, and every word that `decode` accepts is `encode` of what it gives. `Examples` computes some |
| `Proofs/Uses` | Nothing else matters: `sound`, for every instruction. Changing a register that isn't listed changes nothing but itself, and a register that isn't listed as written stays |

Compiler, model and proofs are meant to share the one `Instruction`.

`order` is about the order between threads, for two small languages, for threads that run these instructions, and for the memory of a process on macOS.

- `order/antt/A64Order` has one size of word: a model of Arm's order, and a theorem that a program without races shows nothing on it that a machine with store buffers, as in `x86-model`, doesn't show. [`Statement.antt`](order/antt/A64Order/Statement.antt) says it with its two premises.
- `order/bytes/ByteOrder` does the same with bytes, for the kinds of access and the barriers that the compiler emits. See [below](#the-order-of-memory-with-bytes).
- `order/instructions/A64Order` has the same theorem for threads that run the instructions of `a64`. See [below](#the-order-of-memory-for-a64s-instructions).
- `order/macos/MacOSOrder` has Arm's order and store buffers as two memories for `macos`, and the theorem that a process shows no more with the first than with the second. See [below](#the-memory-of-a-process-on-macos).

## What the model doesn't say

An instruction can end in `stuck`, which means that the model makes no claim:

- `no_meaning`: `ldadd` and the like, `swp` or `cas`, with the zero register for the number that they load. Then they don't acquire, unlike what `update` stands for. Our compiler emits none.
- `unpredictable`: where Arm leaves open what happens, as for a load into its own base register that is written back. Both processors raised the exception of an undefined instruction in all such cases.
- `misaligned`: an atomic operation or an ordered load or store at an address that is no multiple of its size, or an access through an `sp` that is no multiple of 16. Both processors do some of the former, and raised an exception in all cases of the latter.

- `other_fpcr`: an instruction whose result may depend on FPCR, if that isn't 0. macOS starts each thread with 0, and no instruction here writes it.

`decode` refuses every other word: the instructions that the compiler doesn't emit, such as `svc`, load-exclusive and store-exclusive, and SVE. It also refuses the conditions `al` and `nv`, and prefetch hints from 24.

Left to whoever puts processors and memory together:

- The order between instructions and between processors. A request has its kind (plain, acquire, release, barrier), and `uses` says which registers an address or a value came from. Where Arm sees no dependency, an order that adds one allows too little. An order that leaves one out allows more, which is safe. So each flag is a register by itself, and after CSEL and the like only the register counts that the condition chooses, which `counted` gives. `picked_by` is Arm's pick dependency, which orders only later stores. `control` has the registers for which the stores after an instruction wait. It is empty for `br`, `blr` and `ret`: herd7 orders the stores after these, but the manual gives control dependencies to conditional branches only.
- Which addresses have memory, that the system ignores an address's top byte, and that code has to lie at a multiple of 4.
- What macOS does at an exception. x18 is a register like the others here, but macOS doesn't keep it.

## Floats and vectors

FPCR is 0 in all of this. Then Arm says:

- An operation with a NaN gives the first signalling NaN among its operands, made quiet, or else the first quiet one. A result that has no other value is the default NaN, which is positive. x86 takes the first NaN of either kind, and its default is negative.
- Fused operations count the addend as the first operand. Infinity times zero with a quiet NaN as the addend gives the default NaN.
- The signs that FMSUB, FNMADD, FNMSUB and FMLS turn over are turned over before the NaN is chosen, and that of FNMUL after.
- FMAX and FMIN take +0 to be more than -0. FMAXNM and FMINNM take the number if one operand is a quiet NaN.
- A conversion to an integer that doesn't fit gives the nearest one that does, and 0 for a NaN. FRINT32Z and FRINT64Z give the lowest integer instead.
- A result counts as an underflow if it is below the normal numbers before rounding, and inexact.

`step` also sets the bits of FPSR for exceptions and saturation. Nothing that the model has reads them.

## The order of memory with bytes

[`Language.antt`](order/bytes/ByteOrder/Language.antt) has loads and stores of any number of bytes, plain or ordered (`ldr`, `ldar`, `ldapr`, `str`, `stlr`), atomic operations that acquire and release (`casal`, `swpal`, `ldaddal`), `dmb ish`, `ishld` and `ishst`, arithmetic, choices between two registers (`csel`, `cset`) and jumps. Registers hold numbers of any size.

[`Promising.antt`](order/bytes/ByteOrder/Promising.antt) is Arm's order as a function that can be run. Memory is the list of all stores, and each thread keeps a view for each byte.

- An access of 1, 2, 4 or 8 bytes at a multiple of its size is one store, or loads all its bytes as of one time. A load may still take single bytes from its own thread's stores that no other thread sees yet.
- Any other plain access is one access for each byte, without an order between them.
- `ldp`, `stp` and accesses of 16 bytes are two accesses, also without an order between them. Arm promises more only with FEAT_LSE2, which also makes some accesses whole that aren't aligned. The model doesn't use that, so it allows more than an Apple processor does.
- What a `csel` chooses by isn't what its result is computed from. If the result is an address, a later load waits for the register that was chosen, but not for those that were compared. A store waits for both, and so does every store after an access to that address. `cset`, `csinc` and `fcsel` are the same, so they have to become `choose` and not `compute`: with `compute` the model would allow less than Arm.
- `isb`, which the compiler emits for a pause, isn't in the language. Leaving it out allows more.
- An atomic operation or an ordered access that isn't aligned isn't something that the compiler emits. The model takes it as whole.
- A `casal` that fails is a load that acquires. The load of a `casal` waits for the address, but not for the register to compare with.

[`Buffers.antt`](order/bytes/ByteOrder/Buffers.antt) is a small copy of the compiler's machine with store buffers. [`Statement.antt`](order/bytes/ByteOrder/Statement.antt) has the theorem, and [`Hiding.antt`](order/bytes/ByteOrder/Proofs/Hiding.antt) its proof. If a program has no race on the machine with store buffers (`IsRaceFree`), and a run on Arm meets `RunWaits` (each atomic operation waits for what decides whether it stores, and later stores wait for what a jump's target rests on), then:

- Whatever a finished run on Arm ends with, a run on that machine ends with, and its memory gets the same stores in the same order (`ShowsNoMore`).
- The same holds for the stores that memory has had at any moment of a run (`ShowsNoMoreSoFar`).
- Beside a run on Arm without an end there is one on that machine without an end (`ShowsNoMoreForEver`). It is one run: the steps from each moment to the next bring exactly Arm's next stores, in Arm's order. Memory gets each of Arm's stores, each thread executes as many instructions and is at the same places, and no store stays in a buffer for ever. The run on Arm has to meet `SeesAll`: from some time on, no thread loads anything older than a given store.

Calls of the outside are barriers there. [Below](#calls-that-order-nothing) is what holds if they aren't.

`Examples/Allowed.antt` applies it to a flag and to a lock, `Examples/Fencing.antt` to two threads with `dmb ish`, and `Examples/Waiting.antt` to a loop that never ends. `Examples/Choosing.antt` has what waits for a `csel` and what doesn't, and `Examples/Jumping.antt` a jump without the second part of `RunWaits`. `Examples/Comparing.antt` and `Examples/Waiting.antt` show that it is false without the first part of `RunWaits`, without `SeesAll` and without two of the three parts of `IsRaceFree`. For the third, `StoresAlone`, no such program is known.

For the compiler's files the premises come from the invariants that its proof has for its machine with store buffers, in `rattle/compiler/backend/refinement`:

| Premise | From |
|---|---|
| `stores_alone` | `loose_alone` of `IsCoherent`, in `threads/src/Proofs/Landing/Invariant.antt` |
| `unseen`, for plain loads | `shared_has_buffer`, in `threads/src/Proofs/Sharing/Rights.antt` |
| `unseen`, for ordered loads and atomic operations | `guarded` of `IsCoherent` |
| `loads_alone`, for MIR's memory | `shared_has_rights`, in `Rights.antt` |
| `loads_alone`, for the cache of tables | `stays_fixed`, in `function/src/Cache.antt`: a byte that code may read at any time never changes |
| `RunWaits` | the code: the address of each `casal` is computed from the register to compare with, and a conditional branch on the target stands before each `br`, `blr` and `ret`. `waits_by_code` in `Examples/Running.antt` proves the premise for the former. For the latter see the next section |
| `SeesAll` | an assumption about the processor, as `to_stores` is for x86-64 |

Between this and the real machine there is still more than the premises:

- The machine with store buffers is the small copy. In the compiler's, a compare-and-exchange that fails has to wait for an empty buffer, and here it is a load that doesn't. With that wait memory can't get the stores in Arm's order: one thread does `str x` and a `casal` on `y` that fails, the other does `stlr y`. On Arm the store to `y` can come first and the `casal` still load the old `y`. So the machine for the Mac should let a failing one go on. In random programs without races no end was lost with the wait.
- Accesses to code aren't in it, so nothing here says when a thread sees code that another has written.

## The order of memory for A64's instructions

[`Code.antt`](order/instructions/A64Order/Code.antt) has any number of threads that run A64 instructions, or other trees of requests, and call the outside. Neither is one step: it begins, does the requests of its tree one after another, and ends. Other threads can do something in between. A tree with the registers that its parts depend on is a `Doing`, and `runs` makes one of an instruction. What a function does between its calls of the outside is others: it loads the bytes that the system reads for a call, stores those that it fills, and changes registers.

[`Arm.antt`](order/instructions/A64Order/Arm.antt) says what each of these steps does on Arm. It is one instruction of the small language, and `execute` of `ByteOrder.Promising` does it. The numbers come from the tree, and what they depend on from `uses`:

- An address, a stored number and a written register wait for the registers that `uses` lists for them. After CSEL, CSET, CSINC and FCSEL only the register counts that the condition chooses, and what decided comes with `picked_by`.
- Later stores wait for `control`, never for `target`. So BR, BLR and RET order nothing.
- `sp` carries no dependency, and neither do the flags that SETF8, SETF16 and RMIF leave alone.
- A call of the outside is a step in the order of memory. It comes after all earlier loads of its thread, and everything after it comes later. The outside sees the calls of all threads in that order.

[`Buffers.antt`](order/instructions/A64Order/Buffers.antt) is the machine with store buffers for the same threads. A CASAL that fails goes on there without an empty buffer.

[`Statement.antt`](order/instructions/A64Order/Statement.antt) has the theorem, and `hides_runs` in [`Proofs/Hiding.antt`](order/instructions/A64Order/Proofs/Hiding.antt) proves it for every instruction of `Syntax`. If code has no race on the machine with store buffers (`IsRaceFree`) and a run on Arm meets `RunWaits`, then that machine shows the same: the same registers, the same memory, and the same calls with the same answers. For a run without an end it shows the same at each time, and with `SeesAll` one run there does all that the run on Arm does. In a finite run each store that others have seen must be made (`IsSettled`).

`hides_stops` in [`Proofs/Cutting.antt`](order/instructions/A64Order/Proofs/Cutting.antt) is for a run that is stopped anywhere, as when a process ends while its threads go on. Some stores may then be promises that are still open. `IsReal` asks that each thread could keep its own if it went on alone, whatever the others do. Then the machine with store buffers can be where memory is the same and the outside has got the same calls. This is for what is seen while the process runs. Once it has ended, by `exit`, a signal or a fault, no thread takes another step, so `IsReal` leaves no promise open (`all_kept_at_the_end` in [`Proofs/Ending.antt`](order/macos/MacOSOrder/Proofs/Ending.antt)). The theorem for that is `hides_runs`, which has the registers too, and so the exit code. For `hides_stops` all runs of the code that end with every promised store made (`IsSettled`) must meet `RunWaits`. The proof lets the threads go on one after another until all promises are kept: until then a thread can't have learned of anything new, so it does what it can do alone. `Examples/Stopping.antt` has a program in which the outside, once it has seen a call, finds in memory what the thread had stored before it, wherever the run is stopped. The theorem is false without `IsReal` (`without_real` there).

The proof turns each step into one of the small language, for which `ByteOrder` has the theorem.

`RunWaits` asks three things of code:

| Before | What later stores must wait for already |
|---|---|
| a CASAL | what its compare register rests on, or else its address must rest on that too |
| the end of BR, BLR and RET | what the target rests on. A conditional branch on the register is enough, as in `cbz x30, next; next: ret`, or a load that acquires |
| the end of an instruction that writes `sp` or leaves a flag alone | what the value of `sp` or of the flag rests on |

The theorem is false without any one of them: `without_waiting` in `Examples/Exchanging.antt`, `jumping_shows_more` in `Examples/Jumping.antt` and `shows_more_through_sp` in `Examples/Leaving.antt` are programs without races that show more on Arm.

A plain RET at the end of a function that keeps its return address on the stack doesn't meet it. Nor is it enough that on the machine with store buffers no other thread ever has a store to that stack in its buffer: `stacking_shows_more` in `Examples/Stacking.antt` is such a program, and it shows more on Arm. On Arm the store at a wrong address can come first, and be the reason why the wrong address is on the stack.

[`Proofs/Waiting.antt`](order/instructions/A64Order/Proofs/Waiting.antt) has two tests that can be computed, for each item of the code and each way from one to the next. They need a table of what is known at each address, such as that x3 rests on nothing that x9 doesn't. Code that passes them meets `RunWaits` in all its runs (`always_waits`). For the compiler's files `waits_on_arm` in `refinement/darwin/whole` proves the premise in another way, from the form of its sequences.

The examples apply the theorem to a CASAL, to a jump, and to a thread that calls the outside to tell another that a number is there (`Examples/Calling.antt`).

## The memory of a process on macOS

`macos` leaves the memory between threads open: `MacOS.Machine.Memory` has what a model of it consists of, and `MacOS.Machine.Laws` what is asked of one. There are two:

- [`Model.antt`](order/macos/MacOSOrder/Model.antt) is Arm's order. `Proofs/Same.antt` says that a thread's steps for its instructions are those of `A64Order.Arm`, in both directions.
- [`Buffers.antt`](order/macos/MacOSOrder/Buffers.antt) has a buffer of its own stores for each thread, as on x86-64, but that a plain store may reach memory before older ones to other bytes.

`is_usable` in [`Proofs/Usable.antt`](order/macos/MacOSOrder/Proofs/Usable.antt) and [`Proofs/Buffered.antt`](order/macos/MacOSOrder/Proofs/Buffered.antt) proves the laws for each.

What instructions don't do is assumed of macOS and libSystem, in both:

- What the system reads for a call are plain loads of the calling thread, one for each byte, and what it fills are plain stores. A function loads and stores its bytes after all that the thread has loaded before.
- Each step on what the threads share (`Calls`) has a place in the order of memory: showing a request, its answer and its reply, new pages and lost ones, a new thread, falling asleep, a wait's end, a wake, and the end of a thread. It comes after all earlier loads of its thread, and everything after it comes later. Before new or lost pages, a new thread, a wake and a thread's end the thread's earlier stores are made too (`is_drained`). With Arm's memory each such step comes after all earlier stores, drained or not, so it is a full barrier (`is_drained_anyway` in [`Examples/Barriers.antt`](order/macos/MacOSOrder/Examples/Barriers.antt)). With store buffers one that isn't drained leaves them in the buffer.

  macOS doesn't do this in every function, see [below](#calls-that-order-nothing).
- A new thread begins with a step of this kind, so it sees what the one that started it had done. A thread that falls asleep compares the word between two of them, so it sees what those had done that woke threads there before.
- What x19 to x29 and v8 to v15 rest on is the same after a function as before. The other registers rest on nothing (`returns`). `Examples/Returning.antt` has a store that waits for a number which was loaded before the call. If those registers rested on nothing too, a value that no thread has computed could go round there.
- The system may change x18 between any two instructions. It then rests on nothing (`changes`).

### Calls that order nothing

Seven functions that don't enter the kernel are no barriers on an M1 Max and an M5 Max: `clock_gettime` for the real time, `getpid`, `sysconf`, `_NSGetExecutablePath`, `__error`, `pthread_attr_init` and `pthread_attr_setdetachstate` ([`barriers.c`](macos/tests/barriers.c)). Each lets a later load pass an earlier store. In up to 449 of 3,000,000 rounds two stores passed each other too, on both chips, and in up to 10 two loads, on the M5 Max only in one round of all. No function that enters the kernel was seen to let a load pass a store, but Apple promises nothing here, and for them the test can't show the other two. With a `dmb ish` before and after the call nothing of this was seen for any function. In `arm` every step of a function is a full barrier, also the one of `__error`, which looks up where the thread's `errno` is. So `arm` describes only programs that have a `dmb ish` before and after each call of libSystem, and **the model asks each program for them**: a call without one of the two isn't defined ([The barriers at a call](macos/README.md#the-barriers-at-a-call)). A file that lacks one meets no claim (`no_program_does_this` in [`NoBarrier.antt`](../rattle/compiler/backend/refinement/darwin/tests/src/NoBarrier.antt)).

With the barriers a call has the order that `arm` gives it, whatever the function does about order. This is proved in the small language:

- [`Loose.antt`](order/bytes/ByteOrder/Loose.antt) has a machine in which a call is no more than a store that only the outside looks at. Loads and stores pass it both ways, and its place is promised like that of any store. In a second one nobody promises a call, and it stands at the end of memory when it is made, as in `arm`.
- `is_placed` in [`Proofs/Placing.antt`](order/bytes/ByteOrder/Proofs/Placing.antt): if a run of the first keeps to `RunFenced` and all promises are kept, then the second has a run with the same memory, the calls included, in which each thread is at the same place with the same registers. `hides_loose` adds that the machine with store buffers has one too, if there is no race.
- `barred_fenced` in [`Proofs/Barring.antt`](order/bytes/ByteOrder/Proofs/Barring.antt): code with a `dmb ish` before and after each call keeps to `RunFenced` in all its runs. Between the two may stand the jumps to the function and back, and what a function does: loads of what it is asked with, its steps, and stores of what it was answered. Three functions of the model have another form. `pthread_attr_init` and `pthread_attr_setdetachstate` fill the attribute before their last step, which only notes for the model what is there, and `os_sync_wait_on_address` loads after its first.
- [`Examples/Loosened.antt`](order/bytes/ByteOrder/Examples/Loosened.antt): two threads each store, call, and load what the other stores. Without barriers both can find the old number in the first machine (`both_find_old`) and not in the second (`not_at_the_end`), and with barriers they can't in the first either (`one_sees_the_other`). With `dmb ishld` or `dmb ishst` in their places both still can, and neither of the two barriers may be left out (`one_before_is_needed`, `one_after_is_needed`). On Apple's chips `dmb ishld` and a single `dmb ish` let nothing pass that was looked for, so no test shows this. `runtime_is_barred` is a call in the form of the compiler's runtime.

What is still assumed of libSystem and the kernel:

- `dmb ish` orders the steps of a function as it orders stores. A function's request comes after what it has read for it, what it fills comes after the answer, and its last step after what it has filled.
- A function makes no access to the program's memory but those of its contract, and reads nothing after its first step. `os_sync_wait_on_address` does: it compares after it has begun. That it then sees what those had stored who woke threads there before is assumed of the kernel (`Compares`), and no barrier gives it.
- What a function stores for itself, in the 64 KiB below `sp` and in `errno`, no other thread looks at while the call lasts. The function may store there at any time between the two barriers, and in `arm` it does so when it returns.
- The steps of a function that don't enter the kernel, and those of the kernel, are ordered by the two barriers as stores and loads of the calling thread would be. That a byte in a pipe is there for another thread only after what was stored before the first barrier is an instance of it. `effects.c` in [`macos/tests`](macos/README.md#tests) looks for a case where it isn't so, and finds none.
- A new thread runs because of something that its creator's call of `pthread_create` has stored, or has done in the kernel, after the barrier before the call. The thread has seen that before its first instruction, which is a `dmb ish`. So it sees what the creator had stored before, by the two barriers and Arm's order. What libpthread does in the new thread before its first instruction comes before that instruction for the other threads too.
- When a thread ends, its stores are in memory before another thread or the kernel can learn that it has ended, and its stack goes to nobody else before its last loads are done. No barrier of the program gives this, and the model asks for none at the end: behind the last `dmb ish` the thread only loads what it had saved on that stack.
- With store buffers, `buffers` leaves the stores of a thread waiting at a step that isn't drained, so nothing changes there.

The proof is about runs in which all promises are kept. It says nothing about a run that is stopped before, or one without an end, and `MacOSOrder` doesn't use it: that a process with such calls is one of `arm` isn't stated for the whole machine.

### A process with store buffers shows all that one on Arm does

Two things are asked of a process that starts as `Starts` says, which each start of a plain file does:

| Premise | |
|---|---|
| [`IsRaceFree`](order/macos/MacOSOrder/Runs/Calm.antt) | In each state that the process with store buffers reaches, no other thread has a store in its buffer to a byte of a plain one that waits in this thread's, or is about to load such a byte, and no other thread's next step changes a byte that a thread may load plainly next. A thread in a function loads what the function reads next. Also each access of an instruction is one that the process may make |
| [`WaitsOnArm`](order/macos/MacOSOrder/Runs/Same.antt) | The code that stands for a run, the instructions with the pieces of the functions between them, meets `RunWaits` in its settled runs on Arm. This is about `A64Order.Arm`, but it can be proved from the code alone, by the tests of `Proofs/Waiting.antt` in `A64Order` or by one of the two below |

Two theorems give `WaitsOnArm` from a test of each instruction that the program has:

- `waits_if_simple` in [`Runs/Simple.antt`](order/macos/MacOSOrder/Runs/Simple.antt): no instruction decides about a CASAL, or about the address after a RET, BR or BLR, by what it loaded.
- `waits_if_ordered` in [`Runs/Ordered.antt`](order/macos/MacOSOrder/Runs/Ordered.antt): the same, but at given addresses x16 may come from a load, if the instruction before is a `dmb ish` or `dmb ishld`. A call through a slot has this form, as in the file of `Tiny`. The compiler's runtime has the address in x8, and a conditional branch on it after the barrier, so for its files `WaitsOnArm` is proved in another way (`waits_on_arm` in `File/Waits.antt` of `refinement/darwin/whole`). It uses that after such a barrier all later stores wait for what any register rests on ([`Ordering.antt`](order/instructions/A64Order/Proofs/Ordering.antt)).

Then, with nothing else asked of the process on Arm:

| Theorem | For |
|---|---|
| `shown_settled` in [`Runs/Stopped.antt`](order/macos/MacOSOrder/Runs/Stopped.antt) | a state with all promised stores made, also one after an exit, a fault or a signal: with store buffers a state is reached with the same memory, environment, trace and status and with empty buffers, in which each thread is at the same place with the same registers, but for x16 and x17 of a caller that is in a function |
| `seen_any` in [`Runs/Hidden.antt`](order/macos/MacOSOrder/Runs/Hidden.antt) | any state: one is reached with the same environment, count of threads, trace and status, whose memory has each store that is in Arm's, promised ones too. So the calls, their bytes and their replies are the same |
| `shown_reading` in [`Runs/Found.antt`](order/macos/MacOSOrder/Runs/Found.antt) | a settled state in which a function is still to read a buffer |
| `runs_beside` in [`Endless/Final.antt`](order/macos/MacOSOrder/Endless/Final.antt), stated in [`Statement.antt`](order/macos/MacOSOrder/Endless/Statement.antt) | a fair run, which need not end: there is a fair run with store buffers, and for each time on Arm a time there at which the two look the same. The times never go back and never stop. A thread that only another can wake is one there too. The run there ends if and as the one on Arm does |

[`refinement/darwin/order`](../rattle/compiler/backend/refinement/darwin/order/src) carries the claim about a compiled file over: with these two premises, `IsCompiledForMac buffers` gives `IsCompiledForMac arm`.

The proof writes the run on Arm down as code of `A64Order` without an environment (`Runs/Script`, `Covering`): what each thread does piece by piece, with the bytes that the system gave. `hides_runs` and `hides_stops` are used for that code, and the process with store buffers takes the steps that it gives (`Runs/Beside` and the files after it). For a run without an end there is one such code for the whole run (`Endless/Whole`), and `Endless/Clock` says when the two look the same.

[`Settling`](order/macos/MacOSOrder/Settling) proves of any start that Arm's memory doesn't get stuck on its promises: in a real state in which a promised store isn't made, the thread that promised it has a next step to a real state (`next_real`), and some steps lead to a state in which all are made, with the same environment and trace (`can_settle`). From there each step of a thread leads to such a state again (`settled_goes_on`).

[`Turns`](order/macos/MacOSOrder/Turns) proves that each state that a process can reach is one of a fair run, for every choice of the calls that may hang (`fair_run_exists` in [`Exists.antt`](order/macos/MacOSOrder/Turns/Exists.antt)). If nobody has killed the process in that state, nobody does on the run. So what a theorem says of fair runs, it says of each state that can be reached, and it can't hold because some states are on no fair run. Asked of the start are `Starts`, that its registers hold words (`first_fine` in [`macos/antt/MacOS/Proofs/Fine.antt`](macos/antt/MacOS/Proofs/Fine.antt) gives it for each start of a plain file), and that the model always says what happens. It uses that no contract of a listed function can get stuck: with each row that allows an answer the function can go on to its end (`contract_goes` in `GoesOn.antt` there). On the run the threads take turns, and in each round every one that has started gets a step, with loads of the latest stores.

| In `Examples` | |
|---|---|
| `Two` to `Through` | A program of two threads: one stores a byte again and again, the other writes a line with `write` and returns. It meets both premises (`Calm`, `Waiting`), and `Through` applies the first two theorems |
| `Once`, `Forever` | A fair run on Arm of that program, which never ends. So all premises of `runs_beside` hold together |
| `Racing` | The same program with another line has a race |
| `Tiny` | A run on Arm of the file of `a64-model/macos/antt/MacOS/Proofs/Tiny.antt`, up to its end with status 42 |
| `Ordered` | That file meets the test of `waits_if_ordered`, which is computed for the 4,096 words of the page that may be run. With the load directly before the call it doesn't |
| `Barriers` | What `arm` assumes of a step on what the threads share: that it is a full barrier |
| `Turns` | Without the premise that the model always says what happens, `fair_run_exists` would be false: a thread at an address of which nothing is known has no step, so no run on which it stands there is fair |
| `Overtaking` | Why fairness of the store buffers speaks of the oldest store of each: with "some store" one store could wait for ever |

## What is trusted

A theorem about a program will rest on `Syntax`, `Encoding`, `Word`, `Mask`, `Machine` and `Meaning` (without `Uses`) saying what the processor does.

The arithmetic of IEEE 754 isn't written again. `Meaning/Ieee` takes the values of words, rounding, sums, products, fused products, quotients, roots and conversions from `X86.Arith.Ieee` in `../x86-model`, and with it `X86.State.Mxcsr`, `X86.Base` (`Prelude`, `Bits`, `Table`), and some of `X86.Std`. These are shared, and trusted here as they are there. NaNs, zeros, the order of floats and FPSR are Arm's, and aren't shared.

A theorem about threads will also rest on two more things: that Arm counts the dependencies that `uses` and `control` list, and that each kind of request orders what Arm's rules say. `uses.py` tests values, not order. `order.py` compares the lists with herd7 7.59, which has Arm's rules, for 347 forms: the loads and stores of all registers, the atomic operations, and most forms on integers. `kinds.py` compares the kinds, with one size of access at each address. `instructions.py` in `order/tests` has accesses of different sizes that overlap.

herd7 can't read 541 forms. For these the lists rest on reading alone. `reading.py` follows the registers through Arm's pseudocode, but that isn't the memory model: the manual (DDI 0487 N.a, B2.3) only says that a data dependency inside an instruction is where its semantics consumes a value, also where the value makes no difference.

| Forms that herd7 can't read | Number | What Arm's pseudocode has |
|---|---|---|
| `adc`, `adcs`, `sbc`, `sbcs` | 4 | Both operands and `PSTATE.C` |
| `ccmp`, `ccmn`, `fccmp` | 10 | `if ConditionHolds(condition)`, the flags come from the operands, and else from the word. `uses` has the condition's flags in `picked_by` |
| `smulh`, `umulh`, `sdiv`, `udiv`, `clz`, `cls` | 10 | The operands |
| `bfm` | 2 | The operand and the old `X(d)` |
| `setf8`, `setf16`, `rmif` | 3 | The flags that they write come from `X(n)`. `setf8` and `setf16` only test it for Z, as `cmp` does |
| `cfinv`, `axflag` | 2 | C from C. In `axflag`, Z from Z and V, C from C and V, and N and V from nothing |
| `adr`, `adrp`, and `ldr` and `ldrsw` of a literal | 8 | `PC64()` and the word, so no register |
| `fcmp` | 4 | The flags come from the operands |
| `fcsel` | 2 | The operand that the condition chooses. The manual spells this out for `csel`, and says that conditional selection makes a choice inside the instruction |
| The others on floats | 82 | The operands. `fmov` to the upper half also has the old `V(d)`. The others read `V(d)` only `if IsMerging(FPCR())`, which is false with FPCR 0 |
| Comparisons of vectors, with `cmtst` | 42 | The operands are only tested, in `if test_passed then Ones() else Zeros()` or the like. The manual names conditional selection and compare-and-swap as instructions with a choice inside, and not these. Arm's code makes Z, C and V of `cmp` in the same way, and there herd7 has data. So `uses` has data here |
| `mla`, `fmla`, `sdot`, `bsl`, `tbx`, `sli`, `ssra`, `uadalp`, `xtn2` and their like | 76 | The operands and the old `V(d)` |
| The others on vectors | 296 | The operands. Constants have none |

Four more points rest on reading, although herd7 reads the forms:

- herd7 7.59 loses an `sp` that the load or store of a vector register writes back.
- For `casal`, `uses` has the loaded number as data of the result, while the manual lets that be only a pick dependency if the comparison succeeds. That makes no difference, since `casal` acquires, but it would for a `cas` that doesn't.
- The manual counts NZCV as one register, where herd7 and `uses` have four. So `uses` mostly lists less than the manual gives. But after `setf8`, `setf16` and `rmif`, a flag that they leave alone still rests on what it came from. Arm's code for them doesn't read the old flags, so the manual may not promise that.
- The manual's list of registers that carry dependencies (B2.3.1) has x0 to x30, the vector registers, NZCV, and system and special-purpose registers that an instruction reads or writes directly. It doesn't name `sp` as the base of an address or as an operand. herd7 treats `sp` like x0, and so does `uses`.

An order can leave out the dependencies through `sp` and those of the flags that `setf8`, `setf16` and `rmif` leave alone, unless a proof needs them.

`Proofs` needs no trust. It uses no axiom, only AnTT's native numbers (`"native-extensions": ["nat"]`), whose results AnTT doesn't check.

## Tests

`x86-model` finds AnTT's library through a link that `x86-model/env.sh` makes. Without it, make one with `ln -sfn ../antt/lib x86-model/antt.lib` at the top of the repository. A project that has another copy of `x86-model` mounted, as the compiler's proofs do, needs its own project file for `A64` that mounts the same copy.

Check the proofs with `antt check --no-cache A64` in `a64/antt`. For the tests, build AnTT or name it in the variable `ANTT`. They need Python 3.10 and Apple's command line tools. `FOLDER` is any folder for temporary files.

| In `tests` | Compares | Result |
|---|---|---|
| `words.py FOLDER PROGRAM...` | the words of compiled programs with `llvm-objdump` and clang | See below |
| `python3 -I leaves.py Instructions.json > LEAVES`, then `arm_list.py FOLDER LEAVES` | random words of each of the 899 forms with Arm's list of encodings and clang | 17,773 words. The model refuses 558, and there is no difference in the meaning of the rest |
| `hardware.py make` | random cases with the processor at hand, with all registers but x18, flags, FPSR and memory. No processor shows the kinds and the order of an instruction's requests, so these are compared with a second description of them, in the script | 359,600 cases of 899 forms. The model is silent on 6,484 and agrees on the rest |
| `hardware.py special` | the same for all combinations of special numbers in the operands of each form on lanes and floats: both zeros, infinities, the least and the greatest numbers, subnormal ones, quiet and signalling NaNs that differ from operand to operand, and the limits of integers | 57,950 cases of 542 forms. The model agrees on all |
| `hardware.py compare ... wrong` | the same with one thing changed in each result | Every change is found, on 89,900 cases |
| `mutants.py` | copies of the model with one mistake each | All 163 mistakes are found, 110 of them in lanes and floats |
| `uses.py` | what differs on the processor after one register is changed, with `uses` | 1,139,559 changes in 13,166 words. No difference that the lists don't allow. Of their 2,990 entries, all but 4 made a difference: a word of 32 bits that becomes a double is never inexact, so FPSR doesn't depend on it |
| `order.py` | the dependencies in `uses` with herd7 7.59, which has a control dependency for each entry of `target`, also for jumps: litmus tests with an instruction between a load and another access, or in place of one | 65,530 tests of 3,846 instructions of 347 forms, some with the zero register or one register twice. herd7 allows none of the 30,273 outcomes that the lists forbid. It has more only from the operands of `ands` and `bics` to C and V, which these set to 0, and from a stored vector register to the base that is written back. The script fails if herd7 has less than the lists, or anything else more. If one entry were missing or one too many, a test would show it, but for an `sp` that herd7 loses |
| `kinds.py` | the kinds of requests with herd7: all final states of small programs | 4,352 programs with two accesses in one of two threads, 312 with a third access between them, among these loads into the zero register, and 3,865 random ones of up to four threads: the same states in all. herd7 took too long for 135 more. All 19 mistakes in the kinds are found |
| `python3 -I reading.py` | `uses` with the pseudocode in Arm's A64 instruction set (XML), 2026-06 | 13,812 words of 897 forms. No list has a register that the pseudocode doesn't read for that result. The other two are `mrs` and `msr` of NZCV, whose pseudocode calls a function that isn't there |
| `features.py` | the processor features in `macos/antt/MacOS/Host.antt` with what clang needs beyond Armv8.0 | 2,697 instructions of all 899 forms need the 7 features that are listed, and no other |

The cases of `hardware.py` ran on both processors, with the same results to the last bit. So did all 1,155,569 runs of `uses.py`. FPCR wasn't 0 in some, and there the model is silent. M5 Max has instructions and bits of FPCR that M1 Max hasn't. They make no difference with FPCR 0.

`words.py` was run on the compiler that branch dev had on 2026-12-25, built at the baseline and with O3, and on 126 programs that it built: the ray tracer's demo and exprc, and 40 random programs with vectors, floats, loops and accesses to memory, each at the baseline, with dev and with O3. No linker's list says what is code there, so the script finds it: it follows the text from the starts of functions along branches and tables of jumps. Every word that it reaches is in the model, prints as `llvm-objdump` prints it, and is what clang makes of that text. The two compilers have 762,000 and 520,000 different ones. The rest is padding, constants and tables: in one program 8 words in a row of it are instructions, which are two constants for vectors, and in no other more than 4.

| In `order/tests` | Compares | Result |
|---|---|---|
| `run.py` | the model for one size of word with Arm's axioms | No difference |
| `bytes.py` | the model with bytes with Arm's axioms, by a copy of both in C++, and the axioms with what the theorem claims of finished runs | No difference in 10,290 programs, and none in 14,906 programs without races. All 29 changes to the copy are noticed, and so are two premises left out |
| `bytes.py` | that copy with `execute`, as AnTT evaluates it | No difference in 2,400 cases, nor in those picked because one of the 29 changes shows there |
| `herd.py` | the axioms, as `bytes.cpp` has them, with herd7: on random programs, on tests that herd7's own generator makes, and on herd7's own tests | No difference in 4,839 random programs with aligned accesses, 646 of them with accesses of 8 bytes and 1,828 made for `csel`, in 2,456 generated tests and in 146 of herd7's own. With misaligned accesses herd7 shows less in 192 of 928, as its variant for them doesn't let a load take its bytes from several such stores. 218 generated tests were too large, and 5 have something that the language hasn't |
| `instructions.py` | `A64Order.Arm`, as AnTT evaluates it, with a second reading of Arm's rules that turns random programs of real instructions into the small language of `bytes.cpp`. They have pairs, 16 bytes, lanes, sizes that overlap, and all atomic operations that the compiler emits | No difference in 3,654 programs with 3,655 different words, whose threads AnTT ran 16,301 times. 1,346 more were too large for the copy. With another seed there was none in 1,582 more. 17 changes to the second reading are noticed. The 18th, a start of an instruction that orders nothing, makes no difference, as expected |
| `instructions.py --herd` | the same reading with herd7, on those programs that it can read | The same states in 2,600 of 2,727 programs, and in 278 of 287 with another seed. herd7 refused 116 of the former and 9 of the latter, or took over two minutes. In 10 with misaligned accesses it shows less, as with `herd.py`. In one more it shows a single state, in which memory is as at the start although both threads store there, so that state is wrong. After the calls came into the model, 481 programs with seed 91: the same states in 456, 22 refused, 2 where it shows less with misaligned accesses, and one where its only state lacks bytes that a thread stored last. A first run of 215 programs had 16 with other numbers. Each has a STR or STP of a B, H or S register or an LD1R, which herd7 7.59 gets wrong: after `str b0, [x20]` the 7 bytes behind the stored one are wrong as well, and `ld1r` leaves the upper half 0. So the script now leaves such programs out |
| `macos.py` | nothing. It weakens one rule at a time of the theorems about a process, of Arm's memory for `macos`, or of its store buffers, and expects that a proof fails | All 14 changes are refused |

The axioms are those of herd7's `aarch64.cat`. They have two rules that the model leaves out, so the model allows more:

- `Exp-haz-ob`, for bytes that are loaded together: once a load has read a byte, a later load that reads it too takes none of its other bytes from before what the first one needed. The model's source leaves it out too.
- `pick-lob`: a load may take its value from a store of its own thread whose data a `csel` chose. What decided the choice then comes before each store that a barrier or a release puts after that load.

`bytes.cpp` adds both to its copy of the model to compare the two for equality. Without them the model allows all that the axioms do. Nothing compares the machine with store buffers in that copy with `Buffers.antt` but reading, and the examples that `Buffers.antt` is evaluated in.

To run the hardware tests:

```
clang -O1 -o FOLDER/processor processor.c
python3 hardware.py make FOLDER FOLDER/cases 100
FOLDER/processor FOLDER/cases FOLDER/results
python3 hardware.py compare FOLDER FOLDER/cases FOLDER/results
```

For the special numbers, `python3 hardware.py special FOLDER FOLDER/cases` makes the cases. The others are `python3 mutants.py FOLDER FOLDER/cases FOLDER/results` and `python3 uses.py FOLDER FOLDER/processor 6`.

These need herd7, and its library in the variable `HERDLIB`, or Arm's XML. The numbers after that are for the long runs above. Without them, each script takes about a minute.

```
python3 order.py FOLDER HERD7 5 7
python3 kinds.py FOLDER HERD7 4000 2 3
python3 -I reading.py FOLDER ISA_A64_xml_A_profile-2026-06
python3 features.py FOLDER
```

`FOLDER/processor` and the cases can be copied to another Mac. Sources and licenses are in [NOTICE](NOTICE).
