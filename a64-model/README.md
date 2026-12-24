# a64-model

There is a formal model, in AnTT, of the A64 instructions that our compiler emits. It agreed with two Apple processors, an M1 Max and an M5 Max, on 363,021 cases. On 4,549 more it says nothing about what the processor does.

That is a test, not a proof. Nothing is proved about any program for the Mac yet. The model has the words of the instructions, and what they do to one processor's registers and ask of memory.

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

`order/antt/A64Order` is a study of the order between threads, for a tiny language with one size of word: its model of Arm's order, and a theorem that a program without races shows nothing on it that a machine with store buffers, as in `x86-model`, doesn't show. [`Statement.antt`](order/antt/A64Order/Statement.antt) says it with its two premises. It isn't about real instructions yet. `order/tests/run.py` compares its model with Arm's axioms.

## What the model doesn't say

An instruction can end in `stuck`, which means that the model makes no claim:

- `no_meaning`: `ldadd` and the like, `swp` or `cas`, with the zero register for the number that they load. Then they don't acquire, unlike what `update` stands for. Our compiler emits none.
- `unpredictable`: where Arm leaves open what happens, as for a load into its own base register that is written back. Both processors raised the exception of an undefined instruction in all such cases.
- `misaligned`: an atomic operation or an ordered load or store at an address that is no multiple of its size, or an access through an `sp` that is no multiple of 16. Both processors do some of the former, and raised an exception in all cases of the latter.

- `other_fpcr`: an instruction whose result may depend on FPCR, if that isn't 0. macOS starts each thread with 0, and no instruction here writes it.

`decode` refuses every other word: the instructions that the compiler doesn't emit, such as `svc`, load-exclusive and store-exclusive, and SVE. It also refuses the conditions `al` and `nv`, and prefetch hints from 24.

Left to whoever puts processors and memory together:

- The order between instructions and between processors. A request has its kind (plain, acquire, release, barrier), and `uses` says which registers an address or a value came from. Where Arm sees no dependency, an order that adds one allows too little. So each flag is a register by itself, and after CSEL and the like only the register counts that the condition chooses, which `counted` gives. `picked_by` is Arm's pick dependency, which orders only later stores.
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

## What is trusted

A theorem about a program will rest on `Syntax`, `Encoding`, `Word`, `Mask`, `Machine` and `Meaning` (without `Uses`) saying what the processor does.

The arithmetic of IEEE 754 isn't written again. `Meaning/Ieee` takes the values of words, rounding, sums, products, fused products, quotients, roots and conversions from `X86.Arith.Ieee` in `../x86-model`, and with it `X86.State.Mxcsr`, `X86.Base` (`Prelude`, `Bits`, `Table`), and some of `X86.Std`. These are shared, and trusted here as they are there. NaNs, zeros, the order of floats and FPSR are Arm's, and aren't shared.

A theorem about threads will also rest on Arm's order counting dependencies as `uses` lists them. That was read in Arm's text and in herd7's model of the instructions. `order.py` compares it with herd7 for 93 of the 124 forms of `Integer` that compute something from registers. herd7 doesn't know the others, among them `cfinv`, `axflag`, `rmif`, `setf8`, `ccmp`, `adc` and `udiv`, and nothing was compared for loads, stores, vectors and floats: `uses.py` tests values, not order.

`Proofs` needs no trust. It uses no axiom, only AnTT's native numbers (`"native-extensions": ["nat"]`), whose results AnTT doesn't check.

## Tests

`x86-model` finds AnTT's library through a link that `x86-model/env.sh` makes. Without it, make one with `ln -sfn ../antt/lib x86-model/antt.lib` at the top of the repository. A project that has another copy of `x86-model` mounted, as the compiler's proofs do, needs its own project file for `A64` that mounts the same copy.

Check the proofs with `antt check --no-cache A64` in `a64/antt`. For the tests, build AnTT or name it in the variable `ANTT`. They need Python 3.10 and Apple's command line tools. `FOLDER` is any folder for temporary files.

| In `tests` | Compares | Result |
|---|---|---|
| `words.py FOLDER PROGRAM...` | the words of compiled programs with `llvm-objdump` and clang | See below |
| `python3 -I leaves.py Instructions.json > LEAVES`, then `arm_list.py FOLDER LEAVES` | random words of each of the 899 forms with Arm's list of encodings and clang | 17,773 words. The model refuses 558, and there is no difference in the meaning of the rest |
| `hardware.py make` | random cases with the processor at hand, with all registers but x18, flags, FPSR and memory. No processor shows the kinds and the order of an instruction's requests, so these are compared with a second description of them, in the script | 309,620 cases of 899 forms. The model is silent on 4,549 and agrees on the rest |
| `hardware.py special` | the same for all combinations of special numbers in the operands of each form on lanes and floats: both zeros, infinities, the least and the greatest numbers, subnormal ones, quiet and signalling NaNs that differ from operand to operand, and the limits of integers | 57,950 cases of 542 forms. The model agrees on all |
| `hardware.py compare ... wrong` | the same with one thing changed in each result | Every change is found, on 111,890 cases |
| `mutants.py` | copies of the model with one mistake each | All 163 mistakes are found, 110 of them in lanes and floats |
| `uses.py` | what differs on the processor after one register is changed, with `uses` | 810,737 changes in 9,378 words. No difference that the lists don't allow. Of their 2,988 entries, all but 4 made a difference: a word of 32 bits that becomes a double is never inexact, so FPSR doesn't depend on it |
| `order.py` | the dependencies through general registers and flags with herd7 7.59, by litmus tests | 2,896 tests of 93 forms. herd7 has each of the 1,226 dependencies that `uses` lists. It has only one kind more, from the operands of `ands` and `bics` to C and V, which these set to 0 |

The cases of `hardware.py` ran on both processors, with the same results to the last bit. So did 299,607 runs of `uses.py`, but for 3 at addresses without memory, where macOS gave another signal. FPCR wasn't 0 in some, and there the model is silent. M5 Max has instructions and bits of FPCR that M1 Max hasn't. They make no difference with FPCR 0.

`words.py` was run on the compiler that branch dev had on 2026-12-25, built at the baseline and with O3, and on 126 programs that it built: the ray tracer's demo and exprc, and 40 random programs with vectors, floats, loops and accesses to memory, each at the baseline, with dev and with O3. No linker's list says what is code there, so the script finds it: it follows the text from the starts of functions along branches and tables of jumps. Every word that it reaches is in the model, prints as `llvm-objdump` prints it, and is what clang makes of that text. The two compilers have 762,000 and 520,000 different ones. The rest is padding, constants and tables: in one program 8 words in a row of it are instructions, which are two constants for vectors, and in no other more than 4.

To run the hardware tests:

```
clang -O1 -o FOLDER/processor processor.c
python3 hardware.py make FOLDER FOLDER/cases 100
FOLDER/processor FOLDER/cases FOLDER/results
python3 hardware.py compare FOLDER FOLDER/cases FOLDER/results
```

For the special numbers, `python3 hardware.py special FOLDER FOLDER/cases` makes the cases. The others are `python3 mutants.py FOLDER FOLDER/cases FOLDER/results` and `python3 uses.py FOLDER FOLDER/processor 6`.

With herd7 for `order.py`, on any computer:

```
python3 order.py make FOLDER FOLDER/tests 6 2
for test in FOLDER/tests/*.litmus; do herd7 $test; done > FOLDER/log 2>/dev/null
python3 order.py compare FOLDER/tests FOLDER/log
```

`FOLDER/processor` and the cases can be copied to another Mac. Sources and licenses are in [NOTICE](NOTICE).
