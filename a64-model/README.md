# a64-model

A formal model, in AnTT, of the A64 instructions that this fork's compiler emits for Apple silicon. It has their words, and what they do to one processor's registers and ask of memory. The meaning of arithmetic on vectors and floats is still missing.

The integer, memory and atomic part agreed with two Apple processors, an M1 Max and an M5 Max, on 241,368 random cases each. That is a test, not a proof. Nothing is proved about any program for the Mac yet.

## Contents

| Files in `a64/antt/A64` | |
|---|---|
| `Syntax` | The type `Instruction`: 113 constructors, for integers and branches, memory, vectors and floats |
| `Encoding` | `encode` and `decode`. Each form of a word is a list of fields, from bit 31 down |
| `Word`, `Mask` | Arithmetic on words, and the constants of logical instructions |
| `Machine/State` | x0 to x30, sp, pc, the flags, v0 to v31, FPCR and FPSR |
| `Machine/Program` | What an instruction asks of memory, as a tree of requests, and how it can end otherwise |
| `Meaning` | `step : Instruction → State → Program State` |
| `Proofs` | `decode (encode i) = i` for every valid instruction, and every word that `decode` accepts is `encode` of what it gives. `Examples` computes some |

Compiler, model and proofs are meant to share the one `Instruction`.

`order` is about the order between threads, for two small languages. It isn't about the real instructions yet.

- `order/antt/A64Order` has one size of word: a model of Arm's order, and a theorem that a program without races shows nothing on it that a machine with store buffers, as in `x86-model`, doesn't show. [`Statement.antt`](order/antt/A64Order/Statement.antt) says it with its two premises.
- `order/bytes/ByteOrder` does the same with bytes, for the kinds of access and the barriers that the compiler emits. See [below](#the-order-of-memory-with-bytes).

## What the model doesn't say

An instruction can end in `stuck`, which means that the model makes no claim:

- `no_meaning`: arithmetic on vectors and floats, for now, and `ldadd` and the like, or `swp`, into the zero register. Loads and stores of vector registers have a meaning.
- `unpredictable`: where Arm leaves open what happens, as for a load into its own base register that is written back. Both processors raised the exception of an undefined instruction in all such cases.
- `misaligned`: an atomic operation or an ordered load or store at an address that is no multiple of its size, or an access through an `sp` that is no multiple of 16. Both processors do some of the former, and raised an exception in all cases of the latter.

`decode` refuses every other word: the instructions that the compiler doesn't emit, such as `svc`, load-exclusive and store-exclusive, and SVE. It also refuses the conditions `al` and `nv`, and prefetch hints from 24.

Left to whoever puts processors and memory together:

- The order between instructions and between processors. A request has its kind (plain, acquire, release, barrier), but a tree doesn't say which registers an address or a value came from. An order that ignores such dependencies allows more than Arm does.
- Which addresses have memory, that the system ignores an address's top byte, and that code has to lie at a multiple of 4.
- What macOS does at an exception. x18 is a register like the others here, but macOS doesn't keep it.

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

[`Buffers.antt`](order/bytes/ByteOrder/Buffers.antt) is a small copy of the compiler's machine with store buffers. [`Statement.antt`](order/bytes/ByteOrder/Statement.antt) has the theorem, and [`Hiding.antt`](order/bytes/ByteOrder/Proofs/Hiding.antt) its proof. If a program has no race on the machine with store buffers (`IsRaceFree`), and each of its atomic operations waits for what decides whether it stores (`UpdatesWait`), then:

- Whatever a finished run on Arm ends with, a run on that machine ends with, and its memory gets the same stores in the same order (`ShowsNoMore`).
- The same holds for the stores that memory has had at any moment of a run (`ShowsNoMoreSoFar`).
- Beside a run on Arm without an end there is one on that machine without an end (`ShowsNoMoreForEver`). It is one run: the steps from each moment to the next bring exactly Arm's next stores, in Arm's order. Memory gets each of Arm's stores, each thread executes as many instructions and is at the same places, and no store stays in a buffer for ever. The run on Arm has to meet `SeesAll`: from some time on, no thread loads anything older than a given store.

`Examples/Allowed.antt` applies it to a flag and to a lock, `Examples/Fencing.antt` to two threads with `dmb ish`, and `Examples/Waiting.antt` to a loop that never ends. `Examples/Choosing.antt` has what waits for a `csel` and what doesn't. `Examples/Comparing.antt` and `Examples/Waiting.antt` show that it is false without `UpdatesWait`, without `SeesAll` and without two of the three parts of `IsRaceFree`. For the third, `StoresAlone`, no such program is known.

The premises are meant to come from the invariants that the compiler's proof has for its machine with store buffers, in `rattle/compiler/backend/refinement`. Nothing of that is written yet:

| Premise | From |
|---|---|
| `stores_alone` | `loose_alone` of `IsCoherent`, in `threads/src/Proofs/Landing/Invariant.antt` |
| `unseen`, for plain loads | `shared_has_buffer`, in `threads/src/Proofs/Sharing/Rights.antt` |
| `unseen`, for ordered loads and atomic operations | `guarded` of `IsCoherent` |
| `loads_alone`, for MIR's memory | `shared_has_rights`, in `Rights.antt` |
| `loads_alone`, for the cache of tables | `stays_fixed`, in `function/src/Cache.antt`: a byte that code may read at any time never changes |
| `UpdatesWait` | the code: the address of each `casal` is computed from the register to compare with. `waits_by_code` proves the premise from that |
| `SeesAll` | an assumption about the processor, as `to_stores` is for x86-64 |

Between this and the real machine there is still more than the premises:

- The threads are lists of instructions of the small language. The real ones are the trees of requests of `a64`, and one instruction can have several accesses.
- The machine with store buffers is the small copy. In the compiler's, a compare-and-exchange that fails has to wait for an empty buffer, and here it is a load that doesn't. With that wait memory can't get the stores in Arm's order: one thread does `str x` and a `casal` on `y` that fails, the other does `stlr y`. On Arm the store to `y` can come first and the `casal` still load the old `y`. So the machine for the Mac should let a failing one go on. In random programs without races no end was lost with the wait.
- An output is a request to the system. The theorem speaks of the stores that memory has had, so an output has to become a step in the order of memory.

## What is trusted

A theorem about a program will rest on `Syntax`, `Encoding`, `Word`, `Mask`, `Machine` and `Meaning` saying what the processor does. `Proofs` needs no trust. It uses no axiom, only AnTT's native numbers (`"native-extensions": ["nat"]`), whose results AnTT doesn't check.

## Tests

Check the proofs with `antt check --no-cache .` in `a64/antt`. For the tests, build AnTT or name it in the variable `ANTT`. They need Python 3.10 and Apple's command line tools. `FOLDER` is any folder for temporary files.

| In `tests` | Compares | Result |
|---|---|---|
| `words.py FOLDER PROGRAM...` | the words of compiled programs with `llvm-objdump` and clang | See below |
| `python3 -I leaves.py Instructions.json > LEAVES`, then `arm_list.py FOLDER LEAVES` | random words of each of the 899 forms with Arm's list of encodings and clang | 17,773 words. The model refuses 558, and there is no difference in the meaning of the rest |
| `hardware.py` | random cases with the processor at hand, with all registers but x18, flags and memory. No processor shows the kinds and the order of an instruction's requests, so these are compared with a second description of them, in the script | 249,900 cases of 357 forms. The model is silent on 8,532 and agrees on the rest |
| `hardware.py compare ... wrong` | the same with one thing changed in each result | Every change is found |
| `mutants.py` | copies of the model with one mistake each | All 51 mistakes are found |

| In `order/tests` | Compares | Result |
|---|---|---|
| `run.py` | the model for one size of word with Arm's axioms | No difference |
| `bytes.py` | the model with bytes with Arm's axioms, by a copy of both in C++, and the axioms with what the theorem claims of finished runs | No difference in 10,290 programs, and none in 14,906 programs without races. All 29 changes to the copy are noticed, and so are two premises left out |
| `bytes.py` | that copy with `execute`, as AnTT evaluates it | No difference in 2,400 cases, nor in those picked because one of the 29 changes shows there |
| `herd.py` | the axioms, as `bytes.cpp` has them, with herd7: on random programs, on tests that herd7's own generator makes, and on herd7's own tests | No difference in 4,839 random programs with aligned accesses, 646 of them with accesses of 8 bytes and 1,828 made for `csel`, in 2,456 generated tests and in 146 of herd7's own. With misaligned accesses herd7 shows less in 192 of 928, as its variant for them doesn't let a load take its bytes from several such stores. 218 generated tests were too large, and 5 have something that the language hasn't |

The axioms are those of herd7's `aarch64.cat`. They have two rules that the model leaves out, so the model allows more:

- `Exp-haz-ob`, for bytes that are loaded together: once a load has read a byte, a later load that reads it too takes none of its other bytes from before what the first one needed. The model's source leaves it out too.
- `pick-lob`: a load may take its value from a store of its own thread whose data a `csel` chose. What decided the choice then comes before each store that a barrier or a release puts after that load.

`bytes.cpp` adds both to its copy of the model to compare the two for equality. Without them the model allows all that the axioms do. Nothing compares the machine with store buffers in that copy with `Buffers.antt` but reading, and the examples that `Buffers.antt` is evaluated in.

`words.py` was run on the compiler, built at the baseline and with O3, and on four programs built with dev and with O3. No linker's list says what is code there, so the script finds it: it follows the text from the starts of functions along branches and tables of jumps. Every word that it reaches is in the model, prints as `llvm-objdump` prints it, and is what clang makes of that text. There are 1.3 million different ones. The rest is padding, constants and tables: in no program are more than 4 words in a row of it instructions.

To run the hardware tests:

```
clang -O1 -o FOLDER/processor processor.c
python3 hardware.py make FOLDER FOLDER/cases 100
FOLDER/processor FOLDER/cases FOLDER/results
python3 hardware.py compare FOLDER FOLDER/cases FOLDER/results
```

`FOLDER/processor` and the cases can be copied to another Mac. Sources and licenses are in [NOTICE](NOTICE).
