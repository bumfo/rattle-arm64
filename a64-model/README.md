# a64-model

There is a formal model, in AnTT, of the A64 instructions that our compiler emits. It agreed with two Apple processors, an M1 Max and an M5 Max, on 411,066 cases. On 6,484 more it says nothing about what the processor does.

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

## What is trusted

A theorem about a program will rest on `Syntax`, `Encoding`, `Word`, `Mask`, `Machine` and `Meaning` (without `Uses`) saying what the processor does.

The arithmetic of IEEE 754 isn't written again. `Meaning/Ieee` takes the values of words, rounding, sums, products, fused products, quotients, roots and conversions from `X86.Arith.Ieee` in `../x86-model`, and with it `X86.State.Mxcsr`, `X86.Base` (`Prelude`, `Bits`, `Table`), and some of `X86.Std`. These are shared, and trusted here as they are there. NaNs, zeros, the order of floats and FPSR are Arm's, and aren't shared.

A theorem about threads will also rest on two more things: that Arm counts the dependencies that `uses` and `control` list, and that each kind of request orders what Arm's rules say. `uses.py` tests values, not order. `order.py` compares the lists with herd7 7.59, which has Arm's rules, for 347 forms: the loads and stores of all registers, the atomic operations, and most forms on integers. `kinds.py` compares the kinds, with one size of access at each address. No test here has accesses of different sizes that overlap.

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
