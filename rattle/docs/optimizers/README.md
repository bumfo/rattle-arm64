# How the optimizers work

This document describes how the Rattle compiler turns MIR into fast x86-64 code: the three levels (baseline, dev and O3), what each one does to a function, and why it does it that way where the source says so. It is about upstream's design for x86-64 Linux, as it is in this tree. It is written for an engineer who knows compilers but not this one. [Section 1](#1-the-levels-and-the-path-of-a-function) can be read alone. Each of the longer sections has a file of its own.

1. [The levels, and the path of a function](#1-the-levels-and-the-path-of-a-function)
2. [Builds, and how the levels' code fits together](builds.md): presets and steps, who compiles a function, second tries, the calling convention, profiles, threads
3. [Dev](dev.md): the specializer, flat operations, allocation, the emitter
4. [O3 on MIR](o3-mir.md): the plan, inlining, the passes and their order
5. [O3 before instruction selection](o3-mid.md): Mid, `simplify`, loops, the vectorizer
6. [O3's back end](o3-back.md): Low, instruction selection, the allocator, frames, block order, emission
7. [How the proofs shape the design](proofs.md): what the theorem says, and the checks
8. [The strategies compared](#8-the-strategies-compared): inlining, specialization, vectors, allocation and layout at the three levels
9. [Worked examples](examples.md): small functions at the three levels, with disassembly
10. [Where to look for what](#10-where-to-look-for-what)
11. [Glossary](#11-glossary)
12. [This fork's AArch64 port](#12-this-forks-aarch64-port)

**Conventions**

- *Our reading* marks a reason or a conclusion that no comment or README states.
- *Tried* marks what we saw by compiling a small function for x86-64 Linux and reading the disassembly. We did not run those programs. [Section 9.1](examples.md#91-how-we-made-them) says how they were built.
- A constant is given as `NAME` = value. If no file is named with it, it is in [`compiler/limits/src/lib.rt`](../../compiler/limits/src/lib.rt).
- Paths in code font start with one of these prefixes:

| Prefix | Folder, below `rattle/` |
|---|---|
| `BE/` | [`compiler/backend/`](../../compiler/backend/README.md) |
| `CLI/` | [`compiler/cli/`](../../compiler/cli/) |
| `QS/` | [`compiler/backend/passes/quick-specialize/src/`](../../compiler/backend/passes/quick-specialize/README.md) |
| `Q/` | [`compiler/backend/codegen/quick/src/`](../../compiler/backend/codegen/quick/README.md) |
| `MO/` | [`compiler/backend/passes/optimize/src/`](../../compiler/backend/passes/optimize/README.md) |
| `OPT/` | [`compiler/backend/codegen/optimizing/`](../../compiler/backend/codegen/optimizing/README.md) |
| `S/` | [`compiler/backend/codegen/optimizing/passes/simplify/src/`](../../compiler/backend/codegen/optimizing/passes/simplify/README.md) |
| `V/` | [`compiler/backend/codegen/optimizing/passes/vector/src/`](../../compiler/backend/codegen/optimizing/passes/vector/README.md) |

## 1. The levels, and the path of a function

The front end checks the source and lowers it to *MIR*. MIR is the language that programs are proved in and compiled from ([semantics](../../logic/semantics/README.md)). It has structured control flow (blocks, loops, switches) and no lifetimes, drops or closures. A generic function in MIR takes its types and constants as arguments. All optimization happens after that, in [the backend](../../compiler/backend/README.md), between MIR and x86-64 code.

The backend has three *levels*. A level is a preset of passes over MIR and one *generator*, which turns a function into machine code.

| | baseline | dev | O3 |
|---|---|---|---|
| Option | `--baseline` | None, it is the default | `-O3` |
| Purpose | Bootstrapping, testing, and what the other two decline | Everyday builds | Releases |
| Before the generator | Nothing but pruning | The *specializer*: copies generic code, inlines and folds, in one walk | The *MIR optimizer*: the same and more, in rounds, with four smaller passes beside it |
| Generator | The *baseline generator*: one pass, with every value in the frame | The *quick generator*: a flat array of operations on words, a few bounded passes, and registers by linear scan | The *O3 generator*: two IRs called Mid and Low, optimization in SSA form, vectorization, and an allocator that splits live ranges |
| Generic functions | One shared copy each | Copies for fixed arguments, as far as a budget (*fuel*) goes | Copies for fixed arguments, by a plan for the crate or the program |
| Main limit | None | `DEFAULT_FUEL` = 1024 | `Budget::large()` in [`MO/heuristics/budget.rt`] |

```
   source (.rt)  +  interfaces of the crates below
                          |
        front end:  syntax > resolve > typeck > elaborate > borrowck > lower
                          |
                         MIR
                          |
     +--------------------+-------------------------+
     | baseline           | dev                     | O3
     |                    v                         v
     |              specializer               MIR optimizer, recursion
     |                    |                   to loops, statics, pruning
     |                    | its own                 | MIR
     |                    | instructions            v
     |                    v                   lowering                  > Mid
     |              quick generator           simplify, vectorize,
     |                fold, promote,            columns, expand         > Mid
     |                reuse loads,            selection, doubling       > Low
     |                thread jumps,           allocation, tail sharing  > Low
     |                sweep, allocate,        block order, frame,
     |                emit                      encoding                > bytes
     |                    |                         |
     |      declined      |        declined         |
     +<-------------------+<------------------------+
     v                    |                         |
  baseline generator      |                         |
     |                    |                         |
     +--------------------+-------------------------+
                          |
     entries for calls through pointers, tables for shared code
                          |
              objects  >  link  >  static ELF executable
```

These points hold for the whole design:

- **Any function may be declined.** The quick and the O3 generator may each *decline* a function, which leaves it to the baseline generator. The choice is made for each function. A declined function is slower, but no less correct.
- **There is one calling convention.** So code of all three generators can be mixed in one program. A dev program normally uses a library that was compiled at O3.
- **Generic code always has a shared form.** This one compiled copy reads sizes and methods from tables at run time, so making a copy for fixed arguments is never required. Such a copy is an *instance*. When a budget ends, calls use the *shared code*.
- **The theorem is the same at each level.** A *verdict*, which is the step that checks a program's proofs and compiles it, gives a program that does what its MIR does, whatever the optimizers chose. All other builds are *unproved*: the same compiler code runs, but no theorem covers the output. Heuristics have no influence on the theorem. Many steps of O3 *search* for a change with code that isn't trusted, and a proved *check* then accepts or refuses it. If a check refuses a step, the function stays as it was before that step.
- **No theorem says that a pass improves anything.** Only tests do that.

**A function at dev.** The specializer copies the function's MIR once. While copying, it substitutes generic arguments, resolves methods, copies in small callees that are already finished, and folds constants. It hands the result, in instructions of its own, to the quick generator. That turns them into *flat operations*, which are one array of operations on words. It moves stack objects into variables, reuses loads, unrolls short loops of known length and removes tests that are already decided. One backward pass drops dead code, one forward pass gives out registers, and one pass writes instructions. There is no graph of blocks, no general common-subexpression elimination, no code motion out of loops and no vectorization ([section 3](dev.md#3-dev)).

**A function at O3.** The MIR optimizer picks the instances for the whole crate or program. It then optimizes functions in *waves*, each callee before the callers that may inline it, so a caller copies code that is already optimized ([section 4](o3-mir.md#4-o3-on-mir)). The O3 generator lowers the result to Mid and simplifies it: value numbering with ranges, jump threading, loop versions, unrolling, vectorization and sinking ([section 5](o3-mid.md#5-o3-before-instruction-selection)). Instruction selection gives Low. The allocator splits live ranges by loops and branches. A check compares the allocated function with the one before allocation. Then blocks are ordered, the frame is moved to the paths that need it, and bytes are written ([section 6](o3-back.md#6-o3s-back-end)).

## 8. The strategies compared

Numbers in parentheses are the sections that give details and constants. For the baseline generator, the table names the source.

| Strategy | baseline | dev | O3 |
|---|---|---|---|
| **Inlining** | None | In the specializer's walk, callees first. Fixed size limits, larger in loops (192 or 20 statements against 16 or 12), and larger for a callee whose first switch is decided (192). At most 500 statements more for one function, and then 64 for each call ([3.2](dev.md#32-what-the-specializer-inlines)) | Callees first, in waves of already optimized bodies. A price against an estimate of what the call saves and how often it runs, then a test of likelihood, then fuel of 1500 plus the function's own cost. A second run for functions that still call in loops ([4.8](o3-mir.md#48-inlining)) |
| **Specialization** | None. One shared copy that reads tables ([2.5](builds.md#25-the-calling-convention-and-shared-code)) | On demand, within fuel for each function: 1024 times its size ([3.3](dev.md#33-fuel)) | Planned for the crate or program: 200,000 statements plus ten times its size, and the first 4 instances below each entry free ([4.3](o3-mir.md#43-the-plan)) |
| **Calls through pointers and `dyn`** | Indirect | Indirect, with exposed copies behind the descriptors ([2.6](builds.md#26-instances-behind-pointers)) | The same, and made direct where the target is known (`devirtualize`) ([4.5](o3-mir.md#45-the-passes)) |
| **Aggregates and stack variables** | In the frame | Structs of up to 64 bytes are words from the start. Objects of up to 256 bytes become variables if their address doesn't escape ([3.4](dev.md#34-flat-operations), [3.5](dev.md#35-improving-the-flat-code)) | `promote` and `split` on MIR, up to 65,536 bytes for one storage ([4.5](o3-mir.md#45-the-passes)). Locals of up to 128 bytes may live in registers ([5.3](o3-mid.md#53-homes)) |
| **Redundant computation** | None | Constant folding and local facts while building. Repeated loads up to 32 operations back ([3.5](dev.md#35-improving-the-flat-code)) | Global value numbering with ranges and known bits, and memory versions ([5.5](o3-mid.md#55-the-walk), [5.6](o3-mid.md#56-loads-and-stores)) |
| **Code motion** | None | None | Hoisting of total instructions out of loops, partial redundancy of loads, sinking ([5.6](o3-mid.md#56-loads-and-stores), [5.8](o3-mid.md#58-loops), [5.11](o3-mid.md#511-sinking-constants-and-columns)) |
| **Tests and branches** | As written. An enum's switch may go by its tag ([`BE/codegen/baseline/src/statement/variants.rt`]) | Threading of up to 48 operations, up to 8 tests into `cmov`s, comparisons decided together ([3.5](dev.md#35-improving-the-flat-code)) | Threading on MIR and on Mid, if-conversion, and versions of loops without overflow or bounds tests ([4.5](o3-mir.md#45-the-passes), [5.5](o3-mid.md#55-the-walk), [5.7](o3-mid.md#57-branches), [5.8](o3-mid.md#58-loops)) |
| **Unrolling** | None | Full, for at most 17 tests of the counter and 1024 operations ([3.5](dev.md#35-improving-the-flat-code)) | Full on MIR (8 to 64 turns) and on Mid (32 turns), and partial by 4 ([4.6](o3-mir.md#46-loops), [5.8](o3-mid.md#58-loops)) |
| **Vectorization** | None. Operations on vector types go a lane at a time or, for bytes, eight ([`BE/codegen/baseline/src/vector.rt`]) | None. Operations on vector types use 16-byte registers where there is a quick way ([3.4](dev.md#34-flat-operations)) | Loops of one block, 32 bytes at once, and straight-line code. Pairs of 128-bit instructions become 256-bit ones ([5.9](o3-mid.md#59-the-loop-vectorizer), [5.10](o3-mid.md#510-vectorizing-straight-line-code), [6.4](o3-back.md#64-doubling-to-256-bits)) |
| **Switches** | Up to 4 keys are tested in turn (`MOST_TESTS`). More become a table, if it has at most 3 entries for each key (`MOST_ENTRIES_PER_KEY`), and are otherwise split in halves until each part is short or a table. A table is a row of 5-byte jumps ([`BE/codegen/baseline/src/statement/cases.rt`], [`BE/codegen/baseline/src/statement/keys.rt`]) | The same shape, from 8 keys and with fewer than 2.5 entries for each key ([3.5](dev.md#35-improving-the-flat-code)) | Tables of 4-byte distances from 5 or 6 spans of keys, bit masks, and loads from columns where arms only give numbers ([5.11](o3-mid.md#511-sinking-constants-and-columns), [5.12](o3-mid.md#512-expand), [6.8](o3-back.md#68-block-order-and-jumps)) |
| **Instruction selection** | A fixed sequence for each MIR statement, through scratch registers | By where each operand is: `lea`, memory operands, immediates ([3.7](dev.md#37-emitter-and-encoder)) | Backward walk with rules: memory operands, fused compares, carries, BMI and FMA forms, and reuse of flags ([6.3](o3-back.md#63-instruction-selection)) |
| **Register allocation** | None. Each local has a home in the frame, except values that are built where they go ([`BE/codegen/baseline/src/frame.rt`]) | Linear scan. A life has one register or none. 11 general and 14 vector registers. Weights by loop depth ([3.6](dev.md#36-sweep-and-allocation)) | Priority order over live ranges, with splitting by regions and up to 12 rounds. 13 general and 16 vector registers. Frequencies by loops, arms or a profile ([6.5](o3-back.md#65-register-allocation)) |
| **Values across calls** | In the frame | Four kept registers, or an overwritten one that is loaded again ([3.6](dev.md#36-sweep-and-allocation)) | Kept registers if they are worth the save, else a split or a slot. Constants are set again, addresses computed again ([6.1](o3-back.md#61-steps-and-what-is-trusted), [6.5](o3-back.md#65-register-allocation)) |
| **Frame and stack test** | `rbp` frame. Tested at the entry, before the frame is taken (`open_frame` in [`BE/codegen/baseline/src/prologue.rt`]) | `rsp` frame at the entry. No test if there is neither a frame nor a call that returns. Tested late where no run returns from the calls ([3.7](dev.md#37-emitter-and-encoder)) | `rsp` frame, made and tested only on the paths that need it, up to 3072 bytes. Slots ordered by use, and `rbp` as a second base in large frames ([6.6](o3-back.md#66-the-frames-layout), [6.9](o3-back.md#69-emission)) |
| **Tail calls** | None that we found | Only a call that no run returns from ([3.7](dev.md#37-emitter-and-encoder)) | Any last call that needs nothing of the frame ([6.8](o3-back.md#68-block-order-and-jumps)). A function's last calls of itself become a loop ([4.2](o3-mir.md#42-the-four-smaller-passes)) |
| **Block layout** | MIR's order | MIR's order. Code that ends where no run goes on moves to the end ([3.7](dev.md#37-emitter-and-encoder)) | Chains by loop depth, likely edges or a profile, with cold code last. Equal tails are shared ([6.7](o3-back.md#67-tail-sharing-and-shorter-forms), [6.8](o3-back.md#68-block-order-and-jumps)) |
| **Jump sizes** | Jumps to labels take 4-byte distances (`jump` in [`BE/x86/assembler/src/assembler.rt`]) | Short where one pass can show it ([3.7](dev.md#37-emitter-and-encoder)) | Short, by up to 3 rounds of search ([6.9](o3-back.md#69-emission)) |
| **Order of functions** | Each after its first caller, and shared code last (`arrange` in [`BE/build/objects/src/linking.rt`]) | The same | The same, or hottest first with a profile ([4.9](o3-mir.md#49-limits-and-retries)) |

## 10. Where to look for what

| Question | Place |
|---|---|
| Which passes run at which level? | `Config` in [`BE/build/src/config.rt`], and the lists in [`BE/build/src/passes.rt`] |
| Which options does the compiler take? | `USAGE` in [`CLI/src/arguments.rt`] |
| Which generator compiled a function, and why was one declined? | Build with `--notes`. The reasons are in [`OPT/src/causes.rt`] for O3, and `Fallback` is in [`BE/fallback/src/lib.rt`] |
| How large may something be? | [`compiler/limits/src/lib.rt`], [`compiler/limits/src/flat.rt`] for dev, [`compiler/limits/optimizing/src/lib.rt`] for O3 |
| Why was a call not inlined? | Dev: [`QS/policy.rt`], [`QS/policy/inlining.rt`]. O3: [`MO/heuristics/advisor.rt`], [`MO/heuristics/sites.rt`], [`MO/heuristics/odds.rt`] |
| Why is a generic function shared? | Dev: [`QS/policy/fuel.rt`]. O3: [`MO/heuristics/plan.rt`] |
| Which operations does dev have? | `Op` in [`BE/codegen/quick/ir/src/lib.rt`], and [`Q/fold/`] |
| In which order do dev's steps run? | `compile_code` and `finish` in [`Q/lib.rt`], [`Q/improve.rt`] |
| In which order does the MIR optimizer run its passes? | `improve` in [`MO/worker.rt`] |
| In which order do O3's later passes run? | `run_once` in [`OPT/passes/src/lib.rt`], `run_stages` in [`S/stages.rt`], `optimize_loops` in [`S/stages/widening.rt`] |
| Which algebraic rules does O3 have? | The [table of rules](../../compiler/backend/codegen/optimizing/passes/simplify/README.md#the-walks-rules), and [`S/walk/`] |
| Why was a loop not vectorized? | [`V/turn.rt`] (form), [`V/widths.rt`] (lanes), [`V/ranges.rt`] (memory), [`V/roles.rt`] (sums), [`V/wide/gain.rt`] (expected gain). [The README](../../compiler/backend/codegen/optimizing/passes/vector/README.md) lists what is left scalar |
| Why was a loop not unrolled? | [`S/unroll/counted.rt`], [`S/unroll/budget.rt`], [`S/unroll/waiting.rt`] |
| Which instruction does an operation become? | O3: [`OPT/x86/select/src/rules.rt`]. Dev: [`Q/emit/`] |
| Why was a value spilled? | O3: [`OPT/passes/alloc/src/assign.rt`], [`OPT/passes/alloc/src/prices.rt`]. Dev: [`Q/allocate.rt`], [`Q/allocate/advice.rt`] |
| Why does a block stand where it does? | O3: [`OPT/passes/order/src/order.rt`]. Dev: [`Q/encode/outline.rt`] |
| Which checks can refuse a step? | [Section 7.4](proofs.md#74-the-checks) |
| What does a theorem say? | [`BE/codegen/common/interface/specs/Compiled.antt`] for a function, [`BE/build/specs/Build.antt`] for a program, [the threat model](../THREAT_MODEL.md) for what is trusted |
| Which tests set floors on what is optimized? | [`OPT/tests/`], [`BE/passes/optimize/tests/`], [`BE/codegen/quick/tests/`], [`BE/passes/quick-specialize/tests/`] |
| How does one make a profile, or see where the compiler spends time? | [`tools/profile`](../../tools/profile/README.md), [`tools/tracer`](../../tools/tracer/README.md) |

**Names of crates.** Some crates are named otherwise than their folders:

| Crate | Folder | Name here |
|---|---|---|
| `x64_backend` | [`BE/codegen/baseline`] | The baseline generator |
| `flat` | [`BE/codegen/quick`] | The quick generator |
| `specializer` | [`BE/passes/quick-specialize`] | The specializer |
| `mir_optimizer` | [`BE/passes/optimize`] | The MIR optimizer |
| `o3` | [`BE/codegen/optimizing`] | The O3 generator |
| `mir_library` | [`BE/bodies`] | Bodies, summaries and exports |
| `backend` | [`BE/build`] | The whole build |

**Sizes.** Lines in thousands, at upstream's commit `3237c1496`: Rattle in `src/`, AnTT in `specs/`, `proofs/` and `lemmas/`. Tests are left out. Files that are symlinks into `third_party/` count, since parts of the compiler derive from other projects.

| Folder | What it does | Rattle | AnTT |
|---|---|---|---|
| [`BE/codegen/optimizing`] (76 crates) | The O3 generator. Its largest crates are `passes/simplify` (102 of Rattle, 227 of AnTT), `lowering` (29, 109) and `passes/vector` (18, 75) | 212 | 653 |
| [`BE/codegen/quick`] | The quick generator | 45 | 342 |
| [`BE/passes/optimize`] | The MIR optimizer | 34 | 58 |
| [`BE/passes/quick-specialize`] | The specializer | 25 | 183 |
| [`BE/codegen/baseline`] | The baseline generator, thunks, statics | 20 | 108 |
| [`BE/abi`] | Layouts, tables, foreign calls | 18 | 38 |
| [`BE/build`] | Presets, stages, objects, threads | 11 | 10 |
| [`BE/codegen`] (the crate itself) | Calls the generators, adds entries, links proved programs | 8 | 14 |
| [`BE/passes/prune`], [`BE/passes/statics`], [`BE/passes/recursion`], [`BE/passes/atomics`], [`BE/passes/common`] | Smaller MIR passes | 7 | 18 |
| [`BE/link`], [`BE/object`] | Linker, object files | 9 | 13 |
| [`BE/x86`] | Instructions and assembler | 4 | 25 |
| [`BE/bodies`] | A crate's MIR, summaries, exports | 4 | 4 |
| [`BE/runtime`] | Start code, table runtime, byte routines | 3 | 19 |
| [`BE/codegen/common`], [`BE/refinement`] | Shared theory of the generators, and the theorem | 0.3 | 150 |
| All of `BE/` | | 400 | 1,635 |

So O3 ([`BE/codegen/optimizing`], [`BE/passes/optimize`] and the smaller passes) has about 250 thousand lines of Rattle, and dev ([`BE/codegen/quick`], [`BE/passes/quick-specialize`]) about 70 thousand.

## 11. Glossary

| Term | Meaning | Section |
|---|---|---|
| Area | The part of a function's frame that holds objects with an address, in Mid and after it | [5.2](o3-mid.md#52-mid) |
| Bundle | In O3's allocator, the live ranges that get one place together | [6.5](o3-back.md#65-register-allocation) |
| Check | Proved code that accepts or refuses what a search found | [7.3](proofs.md#73-two-ways-to-prove-a-pass) |
| Column | A table in the pool that is indexed by a switch's key | [5.11](o3-mid.md#511-sinking-constants-and-columns) |
| Decline | A generator leaves a function to the next generator | [2.3](builds.md#23-who-compiles-a-function) |
| Descriptor | What a function pointer or an entry of a `dyn`'s table points to | [2.5](builds.md#25-the-calling-convention-and-shared-code) |
| Doubling | Joining two 128-bit instructions into one of 256 bits | [6.4](o3-back.md#64-doubling-to-256-bits) |
| Exposed copy | An instance that is reached through a pointer or a `dyn` | [2.6](builds.md#26-instances-behind-pointers) |
| Flat operation | The instruction of dev's IR, which is one array | [3.4](dev.md#34-flat-operations) |
| Fuel | In dev, a budget for instances. In the MIR optimizer, how much a function may grow by inlining | [3.3](dev.md#33-fuel), [4.8](o3-mir.md#48-inlining) |
| Generator | The part of a level that turns one function into machine code | [1](#1-the-levels-and-the-path-of-a-function) |
| Home | Where lowering puts a local: in registers or in the area | [5.3](o3-mid.md#53-homes) |
| Instance | A copy of a generic function for fixed arguments | [1](#1-the-levels-and-the-path-of-a-function), [3.1](dev.md#31-the-specializer) |
| Large function | One that the MIR optimizer limits more, by its size or because it is outgrown | [2.4](builds.md#24-second-tries), [4.3](o3-mir.md#43-the-plan) |
| Level | A preset of MIR passes and one generator: baseline, dev or O3 | [1](#1-the-levels-and-the-path-of-a-function) |
| Life | In dev's allocator, how long a value or variable needs its place | [3.6](dev.md#36-sweep-and-allocation) |
| Local | A value of MIR with no address | [4](o3-mir.md#4-o3-on-mir) |
| Low | O3's IR over the processor's instructions, before and after allocation | [6.2](o3-back.md#62-low) |
| Mid | O3's IR over untyped 8-byte registers | [5.2](o3-mid.md#52-mid) |
| MIR | The language that programs are proved in and compiled from | [1](#1-the-levels-and-the-path-of-a-function) |
| Node | A function or an instance in the MIR optimizer's plan | [4.3](o3-mir.md#43-the-plan) |
| Object | In dev, a piece of the frame. In a build, a file with compiled code | [3.4](dev.md#34-flat-operations), [2.1](builds.md#21-presets-and-steps) |
| Offer, price, site | A possible inlining, what the callee costs, and the call | [4.8](o3-mir.md#48-inlining) |
| Outgrown | Said of a function that the MIR optimizer made too large for O3's generator, or gave too large a frame | [2.4](builds.md#24-second-tries) |
| Pool | A function's constants in read-only memory | [5.11](o3-mid.md#511-sinking-constants-and-columns) |
| Recipe | Constant data that lists the steps to build a table | [2.5](builds.md#25-the-calling-convention-and-shared-code) |
| Refuse | A check rejects what a search found | [7.4](proofs.md#74-the-checks) |
| Search | Code whose answer isn't trusted | [7.3](proofs.md#73-two-ways-to-prove-a-pass) |
| Shared code | The one compiled copy of a generic function that works for all arguments, through tables | [1](#1-the-levels-and-the-path-of-a-function), [2.5](builds.md#25-the-calling-convention-and-shared-code) |
| Slot | A place in the frame for a value that has no register | [3.6](dev.md#36-sweep-and-allocation), [6.2](o3-back.md#62-low) |
| Stack test | The comparison of `rsp` with the limit in `r15` | [3.7](dev.md#37-emitter-and-encoder), [6.9](o3-back.md#69-emission) |
| Stage, step | In `simplify`, a sequence of steps, and one checked rewrite | [5](o3-mid.md#5-o3-before-instruction-selection) |
| Storage | A stack variable of MIR, with an address | [4](o3-mir.md#4-o3-on-mir) |
| Summary | What the bodies' file says about a function: hint, size, loop depth, references | [2.1](builds.md#21-presets-and-steps) |
| Sweep | A pass that drops what nothing uses. The specializer, the quick generator, the MIR optimizer and O3's allocator each have one of their own | [3.1](dev.md#31-the-specializer), [3.6](dev.md#36-sweep-and-allocation), [4.5](o3-mir.md#45-the-passes), [6.5](o3-back.md#65-register-allocation) |
| Table | For shared code, the sizes, offsets and methods of a type or a witness. "Jump table" is always written in full | [2.5](builds.md#25-the-calling-convention-and-shared-code) |
| Template | A function as written, before the specializer copies it | [3.1](dev.md#31-the-specializer) |
| Thunk | A function's entry for calls through a descriptor | [2.5](builds.md#25-the-calling-convention-and-shared-code) |
| Total | Said of an instruction that can't get stuck. Said of a crate (`#![total]`), that its code always ends and doesn't panic | [5](o3-mid.md#5-o3-before-instruction-selection), [7.5](proofs.md#75-termination) |
| Turn | One iteration of a loop | [3.5](dev.md#35-improving-the-flat-code) |
| Unproved | Said of a build that no theorem covers | [1](#1-the-levels-and-the-path-of-a-function) |
| Verdict | The step that checks a program's proofs and compiles it | [1](#1-the-levels-and-the-path-of-a-function), [2.1](builds.md#21-presets-and-steps) |
| Walk | One pass of global value numbering in `simplify`. The specializer's walk is its one pass over a function | [5.5](o3-mid.md#55-the-walk), [3.1](dev.md#31-the-specializer) |
| Wave | Nodes that the MIR optimizer may treat in parallel | [4.3](o3-mir.md#43-the-plan) |
| Wide loop, wide turn | The loop that the vectorizer writes, and one iteration of it | [5.9](o3-mid.md#59-the-loop-vectorizer) |
| Witness | The impl that meets a bound. MIR's `with_witness` (`WithWitness` in [`compiler/mir/src/body.rt`]) turns a `dyn`'s table into a generic argument for the statements inside it | [2.5](builds.md#25-the-calling-convention-and-shared-code) |

## 12. This fork's AArch64 port

Sections [1](#1-the-levels-and-the-path-of-a-function) to [11](#11-glossary) describe upstream's design for x86-64 Linux. This fork ports the compiler to AArch64 on macOS. The port of dev and O3 keeps their front halves, which are the steps before machine code is written. Since 2026-12-24 it is in this tree, in files that only a Mac's compiler is built with (`rattle/bootstrap/darwin/overlay`). The files that the proofs read have none of that code, and a compiler built from them refuses the target `aarch64-darwin`. [ARM64-BOOTSTRAP.md](../../../ARM64-BOOTSTRAP.md) describes the port. No theorem covers the code that dev and O3 write for a Mac. [ARM64-PROOF.md](../../../ARM64-PROOF.md) says what is proved at the baseline.

[`BE/abi`]: ../../compiler/backend/abi
[`BE/bodies`]: ../../compiler/backend/bodies
[`BE/build/objects/src/linking.rt`]: ../../compiler/backend/build/objects/src/linking.rt
[`BE/build/specs/Build.antt`]: ../../compiler/backend/build/specs/Build.antt
[`BE/build/src/config.rt`]: ../../compiler/backend/build/src/config.rt
[`BE/build/src/passes.rt`]: ../../compiler/backend/build/src/passes.rt
[`BE/build`]: ../../compiler/backend/build
[`BE/codegen/baseline/src/frame.rt`]: ../../compiler/backend/codegen/baseline/src/frame.rt
[`BE/codegen/baseline/src/prologue.rt`]: ../../compiler/backend/codegen/baseline/src/prologue.rt
[`BE/codegen/baseline/src/statement/cases.rt`]: ../../compiler/backend/codegen/baseline/src/statement/cases.rt
[`BE/codegen/baseline/src/statement/keys.rt`]: ../../compiler/backend/codegen/baseline/src/statement/keys.rt
[`BE/codegen/baseline/src/statement/variants.rt`]: ../../compiler/backend/codegen/baseline/src/statement/variants.rt
[`BE/codegen/baseline/src/vector.rt`]: ../../compiler/backend/codegen/baseline/src/vector.rt
[`BE/codegen/baseline`]: ../../compiler/backend/codegen/baseline
[`BE/codegen/common/interface/specs/Compiled.antt`]: ../../compiler/backend/codegen/common/interface/specs/Compiled.antt
[`BE/codegen/common`]: ../../compiler/backend/codegen/common
[`BE/codegen/optimizing`]: ../../compiler/backend/codegen/optimizing
[`BE/codegen/quick/ir/src/lib.rt`]: ../../compiler/backend/codegen/quick/ir/src/lib.rt
[`BE/codegen/quick/tests/`]: ../../compiler/backend/codegen/quick/tests/
[`BE/codegen/quick`]: ../../compiler/backend/codegen/quick
[`BE/codegen`]: ../../compiler/backend/codegen
[`BE/fallback/src/lib.rt`]: ../../compiler/backend/fallback/src/lib.rt
[`BE/link`]: ../../compiler/backend/link
[`BE/object`]: ../../compiler/backend/object
[`BE/passes/atomics`]: ../../compiler/backend/passes/atomics
[`BE/passes/common`]: ../../compiler/backend/passes/common
[`BE/passes/optimize/tests/`]: ../../compiler/backend/passes/optimize/tests/
[`BE/passes/optimize`]: ../../compiler/backend/passes/optimize
[`BE/passes/prune`]: ../../compiler/backend/passes/prune
[`BE/passes/quick-specialize/tests/`]: ../../compiler/backend/passes/quick-specialize/tests/
[`BE/passes/quick-specialize`]: ../../compiler/backend/passes/quick-specialize
[`BE/passes/recursion`]: ../../compiler/backend/passes/recursion
[`BE/passes/statics`]: ../../compiler/backend/passes/statics
[`BE/refinement`]: ../../compiler/backend/refinement
[`BE/runtime`]: ../../compiler/backend/runtime
[`BE/x86/assembler/src/assembler.rt`]: ../../compiler/backend/x86/assembler/src/assembler.rt
[`BE/x86`]: ../../compiler/backend/x86
[`CLI/src/arguments.rt`]: ../../compiler/cli/src/arguments.rt
[`MO/heuristics/advisor.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/advisor.rt
[`MO/heuristics/budget.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/budget.rt
[`MO/heuristics/odds.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/odds.rt
[`MO/heuristics/plan.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/plan.rt
[`MO/heuristics/sites.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/sites.rt
[`MO/worker.rt`]: ../../compiler/backend/passes/optimize/src/worker.rt
[`OPT/passes/alloc/src/assign.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/assign.rt
[`OPT/passes/alloc/src/prices.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/prices.rt
[`OPT/passes/order/src/order.rt`]: ../../compiler/backend/codegen/optimizing/passes/order/src/order.rt
[`OPT/passes/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/lib.rt
[`OPT/src/causes.rt`]: ../../compiler/backend/codegen/optimizing/src/causes.rt
[`OPT/tests/`]: ../../compiler/backend/codegen/optimizing/tests/
[`OPT/x86/select/src/rules.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/rules.rt
[`Q/allocate.rt`]: ../../compiler/backend/codegen/quick/src/allocate.rt
[`Q/allocate/advice.rt`]: ../../compiler/backend/codegen/quick/src/allocate/advice.rt
[`Q/emit/`]: ../../compiler/backend/codegen/quick/src/emit/
[`Q/encode/outline.rt`]: ../../compiler/backend/codegen/quick/src/encode/outline.rt
[`Q/fold/`]: ../../compiler/backend/codegen/quick/src/fold/
[`Q/improve.rt`]: ../../compiler/backend/codegen/quick/src/improve.rt
[`Q/lib.rt`]: ../../compiler/backend/codegen/quick/src/lib.rt
[`QS/policy.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy.rt
[`QS/policy/fuel.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/fuel.rt
[`QS/policy/inlining.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/inlining.rt
[`S/stages.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages.rt
[`S/stages/widening.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/widening.rt
[`S/unroll/budget.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/budget.rt
[`S/unroll/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/counted.rt
[`S/unroll/waiting.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/waiting.rt
[`S/walk/`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/
[`V/ranges.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/ranges.rt
[`V/roles.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/roles.rt
[`V/turn.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/turn.rt
[`V/wide/gain.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide/gain.rt
[`V/widths.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/widths.rt
[`compiler/limits/optimizing/src/lib.rt`]: ../../compiler/limits/optimizing/src/lib.rt
[`compiler/limits/src/flat.rt`]: ../../compiler/limits/src/flat.rt
[`compiler/limits/src/lib.rt`]: ../../compiler/limits/src/lib.rt
[`compiler/mir/src/body.rt`]: ../../compiler/mir/src/body.rt
