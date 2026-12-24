# 7. How the proofs shape the design

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

## 7.1 The statement

The quick and the O3 generator prove the same statement about a function that they compile: `IsCompiled` in [`BE/codegen/common/interface/specs/Compiled.antt`]. In every linked program where the function's bytes are loaded, on an x86-64-v3 processor, a direct call runs as the MIR function does (`IsRight`). The definition of "runs as" is in [the function-level README](../../compiler/backend/refinement/function/README.md). The baseline generator's `compile` ensures an `IsCompiled` of its own ([`BE/codegen/baseline/specs/Compiled.antt`]), and the first statement "says of O3's bytes what the baseline generator's theorem says of its own" ([README](../../compiler/backend/codegen/common/interface/README.md)). So the choice between generators need not be trusted.

| Level | What is proved of its parts |
|---|---|
| Dev | The specializer proves that its instructions mean the source function, or an instance of it ([README](../../compiler/backend/passes/quick-specialize/README.md#what-is-proved)). `compile_code` proves that the bytes mean those instructions ([README](../../compiler/backend/codegen/quick/README.md#what-is-proved)) |
| O3 on MIR | Each pass proves its rewrite, and `AreDerived` in [`BE/passes/common/theory/src/Optimized.antt`] says that a program is another after any sequence of passes |
| O3 generator | Lowering proves the step from MIR to Mid (`IsLowered`), each pass proves `⊑`, and emission proves the step to bytes (`IsEmitted`) |

`f ⊑ f'` is defined in [`OPT/run/specs/Run.antt`]: "Unless the source may get stuck, the target makes only calls and returns that the source may, and goes on forever only if the source may." It is transitive, so a pass can be added without a change to the other proofs.

`build` joins the functions. It ensures `Builds` ([`BE/build/specs/Build.antt`]) "whatever its `Config`", so the theorem about the executable is the same at every level. Every fair run of the executable then looks like a fair run of the MIR: the same system calls, and the same end ([README](../../compiler/backend/refinement/README.md)).

## 7.2 What the statement leaves out

- **Speed and size.** "Changing nothing meets every contract" ([build](../../compiler/backend/build/README.md)), so only tests find a pass that stopped working.
- **Success.** A generator may decline any function. "Only `tests/` bounds how often it declines" ([O3](../../compiler/backend/codegen/optimizing/README.md)).
- **Stack.** The theorem allows a stack overflow at any call ([threat model](../THREAT_MODEL.md)).
- **Equal output on any number of threads** ([section 2.9](builds.md#29-threads)).
- **Programs with foreign code, and unproved builds.** Such a build runs the same compiler code, but no theorem covers its output.

## 7.3 Two ways to prove a pass

**Proved outright.** The code that makes the change has a contract that ends in `⊑` or the like. This is used where the change follows from local facts: the walk's rules, lowering, selection, `expand`, the writing of a vector loop, the MIR passes, and most of dev.

**Search, then check.** "Searches aren't trusted. Most passes search, and then a proved check accepts or refuses what they found" ([passes](../../compiler/backend/codegen/optimizing/passes/README.md)). The search has no contract about meaning, only the proof that it ends and doesn't panic. So its heuristics can change without a proof about meaning (our reading). The check runs on every function, each time the compiler runs.

## 7.4 The checks

| Check | What it compares | If it refuses |
|---|---|---|
| `lower_by` in [`OPT/lowering/src/function.rt`] | The plan of homes, in which large locals share memory | `lower` uses a plan that shares nothing. The note has the kind `PlainFrame` |
| `holds` in [`OPT/passes/check_rename/src/lib.rt`] | Two functions with the same blocks. It proposes equations between their registers for each block's start, and tests that each block keeps them | The step is dropped, and `simplify` ends, or goes back to the state before the loop stage ([5.1](o3-mid.md#51-order-and-retries-of-one-function)) |
| `holds` in [`OPT/passes/check_reshape/src/lib.rt`] | Blocks that were copied, joined, passed over or renumbered. Each new block names its origin | The same |
| `holds` in [`S/ssa/check.rt`] | SSA form and the dominator tree, "so that `ssa` and the analyses need no proof" | The same |
| Hoisting, carried loads, loop versions, sinking, packing, shared words, idle loops: in [`S/motion`] and [`S/sink`]. The names are in `Check` ([`S/steps/skipped.rt`]) | One kind of change each | The same |
| `holds` in [`OPT/x86/double/src/check.rt`] | Pairs of 128-bit instructions that became one of 256 bits | The function keeps its 128-bit instructions |
| `share_and_check` in [`OPT/passes/share/src/lib.rt`], with `check_alloc` | The function before and after allocation, with slots renamed and common tails shared ([6.5](o3-back.md#65-register-allocation)) | The sharing is undone and the plain allocation is checked, unless the check ran out of room. If that is refused too, the function is compiled again with less ([5.1](o3-mid.md#51-order-and-retries-of-one-function)) |
| `fits` in [`OPT/passes/order/src/order.rt`], called by `lay_out` ([`OPT/x86/layout/src/lib.rt`]) | That the block order starts at the entry and names only blocks of the function | The function is declined |
| `is_well_formed` in [`OPT/x86/layout/src/verify.rt`], called by `lay_out` | That each instruction can be encoded, and each label that is named stands somewhere | The function is declined |
| `is_right` in [`OPT/emit/src/plan.rt`] | The plan for a frame that is made late, and for pushes | The frame is made at the entry, or without pushes |
| `are_right` in [`OPT/emit/src/base.rt`] | Accesses through `rbp` as a second base | Accesses go through `rsp` |
| `write` in [`OPT/x86/assemble/src/lib.rt`] | The *places* that `places::search` guessed: the length of each instruction, the address of each label, and which jumps are short | The function is declined |
| Dev: [`Q/dispatch/check.rt`], [`Q/improve/decide/check.rt`], [`Q/improve/thread/check.rt`], [`Q/improve/thread/picks/check.rt`] | A search before a chain of tests, code that depends on one comparison, a path around tests, a conditional move | The change isn't made |
| MIR: `apply` ([`BE/passes/optimize/apply/src/lib.rt`]) | That what each run of the optimizer read still matches the program | The build is tried again with less ([2.4](builds.md#24-second-tries)) |

`simplify` uses `check_rename` and `check_reshape` for many steps. A step writes a new function, one of the `keep_if_...` functions in [`S/steps/keep.rt`] checks it, and the old function stays if the check fails.

**A refusal is no error for the user.** The compiler goes on with less, in the order of sections [2.4](builds.md#24-second-tries) and [5.1](o3-mid.md#51-order-and-retries-of-one-function). The reasons are ordinary values (`Refusal` in [`OPT/ir/refusal/src/lib.rt`]) and appear in the notes ([section 2.3](builds.md#23-who-compiles-a-function)). Some name a compiler bug, such as a refused allocation. The program is still right then, but slower. The one case that fails is a function in a proved build that reaches the baseline generator and isn't covered by its proof ([section 2.3](builds.md#23-who-compiles-a-function)).

## 7.5 Termination

Most O3 passes are `#![total]`: they are proved to end and not to panic, for every input. The planning of homes, lowering, emission, the crates that join the passes, the MIR optimizer and dev are `#![total(derives)]` and mostly `#![never_panics]`, so they may decline, run out of memory or not end.

So a total pass may repeat until nothing changes only if something is proved to shrink. The passes use these instead:

- **Fixed numbers of rounds.** One call of jump threading has `MAX_ROUNDS` = 5 ([`S/stages/threading.rt`]). The search for jump sizes has 3. Dev's liveness has `SWEEPING_ROUNDS` = 32 ([`compiler/limits/src/flat.rt`]).
- **Budgets,** such as dev's fuel.
- **No recursion.** "No function calls itself. A search of fixed depth is a loop" ([passes](../../compiler/backend/codegen/optimizing/passes/README.md#choices)).
- **Tables of fixed size,** in [`compiler/limits/optimizing/src/lib.rt`], such as `INSTRUCTIONS` = 2^21, `BLOCKS` = 2^19 and `EQUATIONS` = 2^25. A pass that finds its table full reports `TooLarge` or skips the step. The sizes are powers of two because passes index with `%`; the index then needs no proof of its bound (our reading).

## 7.6 What this means for the design

- **Undefined behaviour gives little to optimize with** (our reading). `⊑` does allow anything where the source gets stuck. But overflow and bounds failures in Rust code are defined panics, which are calls in MIR. A pass may drop such a test only if its facts decide it. References are treated the same way: O3 doesn't assume that `&mut` and `&` point to different memory. *Tried:* `*to += *from; *to += *from` (wrapping) loads `*from` twice, and a loop over two slices tests at run time that they are apart.
- **Endless loops are kept.** `⊑` covers runs that never end, so a loop that does nothing goes only if a check shows that it ends ([`OPT/passes/loops/src/counted.rt`]).
- **Only total instructions move up.** One that could get stuck, such as a division by a number that may be 0, isn't run earlier than in the source.
- **Large changes are made in several checked steps** (our reading). The vectorizer doesn't handle panics. An earlier step makes a version of the loop without them, which has its own check. The first two examples of [section 9](examples.md#9-worked-examples) show this.

[`BE/build/specs/Build.antt`]: ../../compiler/backend/build/specs/Build.antt
[`BE/codegen/baseline/specs/Compiled.antt`]: ../../compiler/backend/codegen/baseline/specs/Compiled.antt
[`BE/codegen/common/interface/specs/Compiled.antt`]: ../../compiler/backend/codegen/common/interface/specs/Compiled.antt
[`BE/passes/common/theory/src/Optimized.antt`]: ../../compiler/backend/passes/common/theory/src/Optimized.antt
[`BE/passes/optimize/apply/src/lib.rt`]: ../../compiler/backend/passes/optimize/apply/src/lib.rt
[`OPT/emit/src/base.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/base.rt
[`OPT/emit/src/plan.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/plan.rt
[`OPT/ir/refusal/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/ir/refusal/src/lib.rt
[`OPT/lowering/src/function.rt`]: ../../compiler/backend/codegen/optimizing/lowering/src/function.rt
[`OPT/passes/check_rename/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/check_rename/src/lib.rt
[`OPT/passes/check_reshape/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/check_reshape/src/lib.rt
[`OPT/passes/loops/src/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/loops/src/counted.rt
[`OPT/passes/order/src/order.rt`]: ../../compiler/backend/codegen/optimizing/passes/order/src/order.rt
[`OPT/passes/share/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/share/src/lib.rt
[`OPT/run/specs/Run.antt`]: ../../compiler/backend/codegen/optimizing/run/specs/Run.antt
[`OPT/x86/assemble/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/assemble/src/lib.rt
[`OPT/x86/double/src/check.rt`]: ../../compiler/backend/codegen/optimizing/x86/double/src/check.rt
[`OPT/x86/layout/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/lib.rt
[`OPT/x86/layout/src/verify.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/verify.rt
[`Q/dispatch/check.rt`]: ../../compiler/backend/codegen/quick/src/dispatch/check.rt
[`Q/improve/decide/check.rt`]: ../../compiler/backend/codegen/quick/src/improve/decide/check.rt
[`Q/improve/thread/check.rt`]: ../../compiler/backend/codegen/quick/src/improve/thread/check.rt
[`Q/improve/thread/picks/check.rt`]: ../../compiler/backend/codegen/quick/src/improve/thread/picks/check.rt
[`S/motion`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion
[`S/sink`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink
[`S/ssa/check.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/ssa/check.rt
[`S/stages/threading.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/threading.rt
[`S/steps/keep.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/steps/keep.rt
[`S/steps/skipped.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/steps/skipped.rt
[`compiler/limits/optimizing/src/lib.rt`]: ../../compiler/limits/optimizing/src/lib.rt
[`compiler/limits/src/flat.rt`]: ../../compiler/limits/src/flat.rt
