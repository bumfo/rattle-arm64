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

`order/antt/A64Order` is a study of the order between threads, for a tiny language with one size of word: its model of Arm's order, and a theorem that a program without races shows nothing on it that a machine with store buffers, as in `x86-model`, doesn't show. [`Statement.antt`](order/antt/A64Order/Statement.antt) says it with its two premises. It isn't about real instructions yet. `order/tests/run.py` compares its model with Arm's axioms.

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

`words.py` was run on the compiler, built at the baseline and with O3, and on four programs built with dev and with O3. No linker's list says what is code there, so the script finds it: it follows the text from the starts of functions along branches and tables of jumps. Every word that it reaches is in the model, prints as `llvm-objdump` prints it, and is what clang makes of that text. There are 1.3 million different ones. The rest is padding, constants and tables: in no program are more than 4 words in a row of it instructions.

To run the hardware tests:

```
clang -O1 -o FOLDER/processor processor.c
python3 hardware.py make FOLDER FOLDER/cases 100
FOLDER/processor FOLDER/cases FOLDER/results
python3 hardware.py compare FOLDER FOLDER/cases FOLDER/results
```

`FOLDER/processor` and the cases can be copied to another Mac. Sources and licenses are in [NOTICE](NOTICE).
