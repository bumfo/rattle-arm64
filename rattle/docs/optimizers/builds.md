# 2. Builds, and how the levels' code fits together

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

This section gives the details behind [section 1](README.md#1-the-levels-and-the-path-of-a-function). On a first reading, 2.3 (who compiles a function) and 2.5 (the calling convention) are the parts that later sections use.

## 2.1 Presets and steps

The presets are functions of `Config` in [`BE/build/src/config.rt`]. `of` in [`CLI/rattle/src/config.rt`] picks one from the command line, and `of_whole_build` does so for a verdict.

| | baseline | dev | O3 |
|---|---|---|---|
| Preset | `Config::baseline` | `Config::dev(fuel)`; for a verdict `Config::dev_over_optimized_library` | `Config::o3(scope)` |
| MIR passes before the main one | Prune | None. For a verdict: prune, and prune methods | Prune, prune methods, empty statics. For a whole program also loads of statics. Then atomics to plain operations |
| Main MIR pass | None | The specializer. For a verdict, the MIR optimizer runs before it, on plain library functions only ([2.3](#23-who-compiles-a-function)) | The MIR optimizer |
| MIR passes after the MIR optimizer | None | None. For a verdict, the same as at O3, over all crates and before the specializer | Recursion to loops, loads of statics, prune methods, prune |

The last row is `run` in [`BE/build/src/optimize.rt`]. `over_library` in [`BE/build/src/lib.rt`] calls it for a dev verdict too. The READMEs of [recursion](../../compiler/backend/passes/recursion/README.md) and [statics](../../compiler/backend/passes/statics/README.md) say that dev builds don't have these two passes, which holds only for unproved ones.

`--fuel 0` makes dev compile everything with the baseline generator (`define` in [`BE/build/objects/src/emitter.rt`]). *Tried:* `--fuel 0` and `--baseline` gave executables of the same size.

**Front end.** `Session` in [`compiler/driver/src/lib.rt`] runs the front end as queries of an engine, so an edit reruns only what it reaches. `elaborate` writes every drop, temporary and coercion as a statement ([typed bodies](../../compiler/body/README.md)). Dev and O3 read the same MIR files.

**Steps.** Each step is one run of the `rattle` command, so a build system can cache its file (`USAGE` in [`CLI/src/arguments.rt`]; file names in `_compile` in [`bazel/rules.bzl`](../../bazel/rules.bzl)). A crate's *bodies* are all its MIR, each function with a *summary* (hint, size, loop depth, references; [`BE/bodies/src/summary.rt`]). Its *export* is the part of the bodies that other crates' dev code may copy.

| Step | Reads | Writes |
|---|---|---|
| `interface` | Source, and the interfaces below | `.rti`: what other crates are checked against |
| `codegen-interface` | The same | `.rtc`: the layouts that other crates' code needs |
| `bodies` | Source | `.rtb`: the crate's bodies |
| `export` | `.rtb` | `.rtg`: headers, and those bodies that are generic or marked inline or that belong to a function no other item can name, as far as the crate's roots reach (`visible_source` in [`BE/bodies/src/mentions.rt`]) |
| `object` | `.rtb`, and every `.rtg` below | `.rts`: the *specialized* object, dev |
| `object -O3` | `.rtb`, and every `.rtb` below (`with_whole` in [`CLI/rattle/src/bodies.rt`]) | `.crates.rts`: the crate at O3 |
| `object -O3 --whole-program` | Every crate's `.rtb` (`as_one`, in the same file) | `.program.rts`: one object for all |
| `object --baseline` | Source | `.rto`: one shared copy of each generic function |
| `imports`, `link --image` | Objects, and what the system's linker made of the foreign code | An executable that calls foreign code |
| `link` | Objects of any level | The executable (`link_program` in [`BE/codegen/src/program.rt`]) |
| `verdict` | Theorems, and `.rtb` files as untrusted hints | The proved executable |
| `build` | Sources, and built crates' files | An executable, in one process |

For the standard library, Bazel compiles `.rto` and `.rts` at O3 and calls the baseline object `.baseline.rto` (`_compile`).

An object lists a version of each file it was made from, and `link` refuses files that don't fit together. Specialized objects need specialized objects below them, since they list the bodies that they read. Baseline objects may lie above specialized ones ([README](../../compiler/backend/README.md#steps)). The link adds what every program has: start code, the runtime that builds tables, and routines that copy, fill and compare bytes (`runtime_objects` in [`BE/codegen/src/program.rt`]).

## 2.2 Three routes to an executable

1. *Step by step.* Each crate becomes an object. The crate [`BE/build/objects`] does this at dev and O3.
2. *`rattle build`* (`build_listed` in [`CLI/rattle/src/build.rt`]). At dev, the crates given as source become one object and share their instances (`compile_shelved`), and built crates are only linked. The README calls this "the fastest clean build". At O3 every crate is compiled again from its MIR, the library too (`write_executable` in [`CLI/rattle/src/build/whole.rt`]).
3. *A verdict* compiles the whole program from the proved MIR (`executable` in [`CLI/rattle/src/proved.rt`]).

Only a verdict and `rattle build -O3` call `backend::build` ([`BE/build`](../../compiler/backend/build/README.md)), whose result has the theorem `IsBuiltFrom`. It computes which MIR the executable has to be the code of, and compares. At baseline and O3 it does so just before it links (`executable_beside` in [`BE/codegen/src/linked.rt`]). A dev verdict does so after the link (`executable_beside` in [`BE/build/specializing/src/verdict.rt`]). So hints, plans and objects need not be trusted. `BE/build/objects` has no theorem.

## 2.3 Who compiles a function

A generator is offered a function and may decline it. No step estimates which generator would do better.

| Build | Order |
|---|---|
| baseline | Baseline only |
| dev, unproved | Quick, from the specializer's instructions. Then quick again, from MIR (only if the function has no generic parameters left). Then baseline. Shared code goes to baseline (`draft` and `define` in [`BE/build/objects/src/emitter.rt`]) |
| dev, verdict | For offered library functions O3 first. Then quick. Then baseline (`Flat::compile_proved` in [`BE/build/specializing/src/backend.rt`]) |
| O3 | O3, also for shared code. Then baseline (`compile_function` in [`BE/codegen/src/code.rt`]) |

In `backend::build`, a generator is offered a function through the trait `ProvedBackend` ([`BE/codegen/src/code/optimize.rt`]). Its `compile_proved` returns code, or `None`, which "leaves the function to the one-pass backend".

**O3 in a dev verdict.** A verdict reads no objects, so it also compiles the library. The MIR optimizer rewrites those plain library functions that are unmarked or `#[inline(never)]` (`is_plain_in_library` in [`BE/build/src/rewrites.rt`]). O3 is offered all plain library functions, and those library instances whose arguments name neither a type or impl of the program nor an impl of `Ord` or `PartialOrd` (`Offers::has` in [`BE/build/specializing/src/offers.rt`]). Unmarked plain library functions with a loop, with over `MAX_INLINED_LIBRARY_STATEMENTS` = 40 statements, or with floats and over `MAX_INLINED_FLOAT_STATEMENTS` = 12 are not inlined, so that they keep O3's code (`add_hints` and `stays`, in the same file). An unproved dev build links the library's O3 objects instead.

**What is declined.** The READMEs of [quick](../../compiler/backend/codegen/quick/README.md) and [O3](../../compiler/backend/codegen/optimizing/README.md#what-it-leaves-to-the-baseline-generator) have the full lists. In short:

- Quick: a value over 1 MiB (`MAX_FLAT_VALUE_BYTES`), a frame over 2 MiB (`MAX_FLAT_FRAME_BYTES`), liveness tables that are too large (`MAX_FLAT_LIVE_WORDS` = 2^21), some operations on vectors and on 128-bit integers, and all shared code. *Tried:* a function with an array of 1.6 MB got baseline code at dev, `main` called it directly, and `--notes` named the reason. O3 compiled it. For [`library/core`], `--notes` names one function.
- O3: a `with_witness` ([section 11](README.md#11-glossary)), some operations on vectors and on 128-bit integers, a frame of 2 GiB, a function that outgrows a table (`BLOCKS` = 2^19 and `INSTRUCTIONS` = 2^21 in [`compiler/limits/optimizing/src/lib.rt`]), or one that fails a check that can't be skipped ([section 7.4](proofs.md#74-the-checks)).
- Baseline: nothing follows it, so its refusal fails the build. In a proved build, a function that is left to it must also be covered by its proof, which leaves out vectors of generic lanes and folds by comparisons. Otherwise the build ends as `Unproved` ([O3's README](../../compiler/backend/codegen/optimizing/README.md#what-it-leaves-to-the-baseline-generator)).

**Notes.** Each loss is a `Fallback` with a pass and a reason ([`BE/fallback/src/lib.rt`]). The kinds include "is left to the baseline generator", "gets no specializing or inlining", "stays shared in" and "stays a call in". O3 prints them except for library crates, and other levels print them with `--notes` (`wants_notes` in [`CLI/src/arguments.rt`]).

## 2.4 Second tries

There are three kinds of second try: of one function inside the O3 generator ([section 5.1](o3-mid.md#51-order-and-retries-of-one-function)), of the MIR optimizer because of functions that grew, and of a whole build that failed.

**Outgrown functions.** At O3 a function is *outgrown* in two cases (`of` and `has_outgrown` in [`BE/build/src/fallbacks.rt`]). Both compare with twice the number of variables in the function as written:

- O3 declined it, the MIR optimizer had changed it, and it has more variables than that plus `SPARE_LOCALS` = 64.
- O3 compiled it, but keeps more values in the frame than that plus `SPARE_PLACES` = 512.

The MIR optimizer then runs again over the same crate or program, with those functions marked in `Outgrown`. A marked function is treated as *large*, like one of over `MAX_ORDINARY_STATEMENTS` = 20,000 statements (`Plan::is_large` in [`MO/heuristics/plan.rt`]), which limits how much its variables may grow ([section 4.9](o3-mir.md#49-limits-and-retries)). Once more than `MOST_TRIES` = 4 tries have found new ones, every function counts as outgrown, which ends the repetition (`Outgrown::contains` in [`MO/heuristics/outgrown.rt`]). A function that is declined without such growth causes no second try.

**Whole builds.** If a build fails, it is repeated without one optimization at a time. The order is in `Config::give_up` for `backend::build`, in [`BE/build/objects/src/tries.rt`] for dev objects and in `compile` in [`BE/build/objects/src/optimize.rt`] for O3 objects.

| Build | Given up, in order |
|---|---|
| Dev verdict | O3 for the library; copies behind pointers ([2.6](#26-instances-behind-pointers)); specializing, which leaves baseline |
| Dev objects | Copies behind pointers, if the failed try had come to one; all specializing |
| O3 in `backend::build` | Copies that functions declare, only on the error `UnusableCopy`; emptied statics, only if the link failed; plain atomics; the MIR optimizer's rewrites |
| O3 objects | Copies behind pointers; all specializing |

`--no-fallback` makes a failed first try an error. It doesn't affect functions that a generator declines.

## 2.5 The calling convention, and shared code

[`BE/codegen/baseline/refinement/specs/Convention.antt`] states the calling convention for every level:

| What | Where |
|---|---|
| Words of arguments | `rdi, rsi, rdx, rcx, r8, r9`, then the stack (`word_register`) |
| Floats | `xmm0` to `xmm7` (`float_register`) |
| Arguments by size | To 8 bytes one word, to 16 two words, larger ones by address (`passing_by_size`) |
| Results by size | To 56 bytes in up to seven registers, `rax, rdx, rcx, rsi, rdi, r8, r9` (`returning_by_size`, `result_register`). Larger ones at the address in `r11` |
| `r10` | A generic function's descriptor, which holds its tables |
| `r14`, `r15` | The distance to this thread's thread locals, and the stack's limit |
| Kept by the callee | `rbx, rbp, r12` to `r15` (`callee_saved`). No vector register is kept |

A generic function passes a value by address if its layout depends on a type parameter. So its declared signature decides how it is called.

**Tables.** Shared code reads sizes, offsets and methods from *tables*. A table stands for a type, or for a *witness*, which is the impl that meets a bound. A *recipe* is constant data that lists the steps to build a table. A small runtime follows it at the first use, and tables are never freed ([tables](../../compiler/backend/abi/tables/README.md)). The recipes have the same form at all levels, so shared code can use a table that code of another level asked for (our reading of "one ABI").

**Two ways into a function.** A *descriptor* is what a function pointer or a `dyn`'s table points to. A *direct* call uses the convention above. A call through a descriptor knows less, so each argument is one word (`word_passing`). The *thunk* is the entry for such calls and converts them into a direct call. Where nothing has to be converted, the function is its own thunk (`thunk` in [`BE/codegen/baseline/src/thunks.rt`]). The baseline generator writes the thunks for all levels: `define_compiled` in [`BE/codegen/src/define.rt`] adds thunk, tables and descriptor to code from any generator. An instance that is only called directly gets neither thunk nor descriptor (`define_private`).

## 2.6 Instances behind pointers

Direct calls to an instance use its own symbol. A call through a pointer or a `dyn` can't name an instance, so by default it reaches shared code. Dev (`buys_exposed`) and O3 (`specializes_pointers`) make instances for such uses too, called *exposed copies*. The program's start puts each one behind its callee's descriptor before `main` runs (`start` in [`BE/codegen/src/copies.rt`]). At O3 an ordinary function may do that itself when it first runs, for up to `MAX_USED_COPIES` = 16 copies. A generic *method* that is called through a `dyn` always stays shared.

*Tried:* a program with a generic function that takes a closure, and a generic `impl` that is used through a `dyn`.

| | baseline | dev | O3 |
|---|---|---|---|
| Executable, with the library | 313 KB | 84 KB | 87 KB |
| Generic function with a closure | One shared copy, plus a thunk | Inlined | Inlined and computed at build time |
| Method behind the `dyn` | Shared only | Shared code and an instance | Shared code and an instance |
| Call through the `dyn` | Loads the descriptor into `r10`, and calls the address 8 bytes before it | The same | The same, as a tail jump |

## 2.7 A crate at a time, or the whole program

| | O3, each crate | O3, whole program |
|---|---|---|
| Option | `-O3` | `-O3 --whole-program` |
| What the MIR optimizer sees | One crate, and all bodies below it | All crates as one (`whole_program` in [`BE/build/src/rewrites.rt`]) |
| The same instance in two crates | May be made in each | Made once |
| Knows all callers (`sees_all_calls`) | No | In `rattle build` and verdicts. Not in the `object` step |
| Loads of statics folded before the optimizer runs (`FoldStatics` in `WHOLE_PROGRAM_PASSES`, [`BE/build/src/config.rt`]) | No | In `rattle build` and verdicts. Not in the `object` step |
| After an edit | The crate and those above it | Everything |

The step `object -O3 --whole-program` differs from the other two. It makes one object of all crates and drops what neither `main` nor foreign code reaches (`as_one` in [`CLI/rattle/src/bodies.rt`]). Then it goes on like the object of one crate (`compile` in [`BE/build/objects/src/optimize.rt`]): with `Budget::large()`, in which `sees_all_calls` is false, and with none of the passes of `Config`.

Every O3 object keeps its atomics. For the object of one crate, the reason is that a crate above it may start a thread ([README](../../compiler/backend/build/README.md)).

An `.rtg` keeps its contents when a body that is neither generic nor inline changes, so in a dev build the crates above aren't compiled again. O3 reads whole `.rtb` files, so any edit below a crate makes its O3 object stale.

## 2.8 Profiles

`--profile FILE` works only with `-O3`. The file lists, for functions that ran, how often each block ran (as a number of bits), and the calls that ran often ([`BE/profile/src/lib.rt`]). It guides these choices:

| Choice | Where |
|---|---|
| Which calls to inline | [Section 4.8](o3-mir.md#48-inlining) |
| Order of functions | `arrange` in [`MO/waves/order.rt`] |
| Which case of a jump table to test first: one that ran nearly as often as the table | `hot_cases` in [`OPT/passes/src/counts.rt`], `test_first` in [`OPT/passes/expand/src/lib.rt`] |
| Where spills go | `take_counts` in [`OPT/passes/alloc/src/regions.rt`] |
| Order of blocks | [`OPT/passes/order/src/counted.rt`] |

Counts are matched to blocks by a hash of the selected function's shape, or by marks if the function has changed (`of_selected` in [`OPT/passes/src/counts.rt`]). No proof reads them, so "a stale or wrong one costs only speed, and stack where it has a call inlined" ([README](../../compiler/backend/README.md#o3)). The only tool that makes a profile is [for the compiler itself](../../tools/profile/README.md), whose profile is [`CLI/rattle/profile.txt`].

## 2.9 Threads

A step uses one thread unless `--threads` says otherwise. `build` uses up to one per processor: it starts with at most `OPENING_THREADS` = 8 ([`compiler/limits/src/threads.rt`]), and the cube root of the source's size decides how many it adds (`run` in [`CLI/rattle/src/main.rt`]; `threads_for` in [`CLI/rattle/src/build/schedule.rt`]). For its last stage, O3 takes all of them, because it also compiles the built crates (`build_listed`).

- **Between crates.** Interfaces are made first, because a chain of dependent crates keeps few threads busy. Bodies fill the free threads ([`CLI/rattle/src/build/schedule.rt`]).
- **Dev.** The first thread that asks for a function or an instance compiles it ([`BE/build/objects/src/claims.rt`]). A thread takes functions through each stage in runs of up to `SPECIALIZED_PER_RUN` = 1024.
- **O3's MIR optimizer.** One thread plans. Functions are then rewritten in waves, each of up to `MAX_WAVE_BATCHES` = 64 batches ([section 4.3](o3-mir.md#43-the-plan)).
- **Generating at O3, and in baseline verdicts.** [`BE/build/lanes/src/lib.rt`] (its lanes are threads, not vectors) cuts the program into parts of at most `ITEMS_PER_PART` = 64 items or about `BYTES_PER_PART` = 16,384 bytes of MIR, and takes the largest first. The cut doesn't depend on the number of threads. In the step `object -O3`, each item is a part by itself (`parts_of` in [`BE/build/src/steps.rt`]).

Each O3 thread needs a `Worker`. Its tables take 7 GiB of addresses, "of which a function touches little" ([O3's README](../../compiler/backend/codegen/optimizing/README.md)). If there is room for only some workers, fewer threads generate code, with a note (`workers` in [`CLI/rattle/src/config.rt`]). A dev verdict uses at most `MAX_LIBRARY_WORKERS` = 8 of them for the library. If there is room for none, the library isn't optimized, a note says so, and the executable differs (`workers_for_library`, in the same file).

The code shouldn't depend on the number of threads. That isn't proved, and [the MIR optimizer's README](../../compiler/backend/passes/optimize/README.md) reports O3 builds that differed, with "different but correct code". `--threads 1` fixes the order.

## 2.10 Incremental builds

With steps, the build system reruns those whose inputs changed. `rattle build --incremental` and `--watch` instead keep one process alive, but not at O3 (`check_level` in [`CLI/src/arguments.rt`]):

1. The front end reruns the queries that an edit reaches.
2. Each crate has its own object here. At dev, `Kept` in [`BE/build/objects/src/kept.rt`] recompiles only the items that the edit reaches, which includes those that copied a changed body.
3. `Relinker` in [`BE/link/src/relink.rt`] patches the executable in place. A function that no longer fits moves, and its old place gets a jump.

The result behaves like a fresh build's but has other bytes. That is tested, not proved, so no verdict uses it ([`CLI/rattle/src/build/incremental.rt`]).

## 2.11 Compile time as a goal

**Dev** has it as a stated goal: quick "aims at good code for little build time" ([README](../../compiler/backend/codegen/quick/README.md)). These choices follow from it, by the READMEs of [the backend](../../compiler/backend/README.md), [`build`](../../compiler/backend/build/README.md) and [the specializer](../../compiler/backend/passes/quick-specialize/README.md):

- It has its own specializer, "since one for both is slower".
- The specializer hands its instructions straight to the generator, "since writing MIR between them would slow the build".
- Specializing, inlining and folding are one walk, which reads only what the roots reach. So an unproved dev build needs no pruning (`Config::dev`).
- Fuel bounds a function's specialized code by a multiple of its size ([section 3.3](dev.md#33-fuel)).
- Functions go through the stages in runs, because all of them together "have more code than a processor's caches hold" ([`BE/build/objects/src/worker/stages.rt`]).
- Constants bound how often quick repeats a pass and how much it unrolls ([`compiler/limits/src/flat.rt`]).

**O3** has no stated time goal that we found. It has bounds against extreme growth: `Budget::large()` ([section 4.3](o3-mir.md#43-the-plan)), the fixed tables, and the treatment of outgrown functions. Our reading is that O3 accepts long builds, and that these bounds keep builds finite and frames small.

[`BE/bodies/src/mentions.rt`]: ../../compiler/backend/bodies/src/mentions.rt
[`BE/bodies/src/summary.rt`]: ../../compiler/backend/bodies/src/summary.rt
[`BE/build/lanes/src/lib.rt`]: ../../compiler/backend/build/lanes/src/lib.rt
[`BE/build/objects/src/claims.rt`]: ../../compiler/backend/build/objects/src/claims.rt
[`BE/build/objects/src/emitter.rt`]: ../../compiler/backend/build/objects/src/emitter.rt
[`BE/build/objects/src/kept.rt`]: ../../compiler/backend/build/objects/src/kept.rt
[`BE/build/objects/src/optimize.rt`]: ../../compiler/backend/build/objects/src/optimize.rt
[`BE/build/objects/src/tries.rt`]: ../../compiler/backend/build/objects/src/tries.rt
[`BE/build/objects/src/worker/stages.rt`]: ../../compiler/backend/build/objects/src/worker/stages.rt
[`BE/build/objects`]: ../../compiler/backend/build/objects
[`BE/build/specializing/src/backend.rt`]: ../../compiler/backend/build/specializing/src/backend.rt
[`BE/build/specializing/src/offers.rt`]: ../../compiler/backend/build/specializing/src/offers.rt
[`BE/build/specializing/src/verdict.rt`]: ../../compiler/backend/build/specializing/src/verdict.rt
[`BE/build/src/config.rt`]: ../../compiler/backend/build/src/config.rt
[`BE/build/src/fallbacks.rt`]: ../../compiler/backend/build/src/fallbacks.rt
[`BE/build/src/lib.rt`]: ../../compiler/backend/build/src/lib.rt
[`BE/build/src/optimize.rt`]: ../../compiler/backend/build/src/optimize.rt
[`BE/build/src/rewrites.rt`]: ../../compiler/backend/build/src/rewrites.rt
[`BE/build/src/steps.rt`]: ../../compiler/backend/build/src/steps.rt
[`BE/codegen/baseline/refinement/specs/Convention.antt`]: ../../compiler/backend/codegen/baseline/refinement/specs/Convention.antt
[`BE/codegen/baseline/src/thunks.rt`]: ../../compiler/backend/codegen/baseline/src/thunks.rt
[`BE/codegen/src/code.rt`]: ../../compiler/backend/codegen/src/code.rt
[`BE/codegen/src/code/optimize.rt`]: ../../compiler/backend/codegen/src/code/optimize.rt
[`BE/codegen/src/copies.rt`]: ../../compiler/backend/codegen/src/copies.rt
[`BE/codegen/src/define.rt`]: ../../compiler/backend/codegen/src/define.rt
[`BE/codegen/src/linked.rt`]: ../../compiler/backend/codegen/src/linked.rt
[`BE/codegen/src/program.rt`]: ../../compiler/backend/codegen/src/program.rt
[`BE/fallback/src/lib.rt`]: ../../compiler/backend/fallback/src/lib.rt
[`BE/link/src/relink.rt`]: ../../compiler/backend/link/src/relink.rt
[`BE/profile/src/lib.rt`]: ../../compiler/backend/profile/src/lib.rt
[`CLI/rattle/profile.txt`]: ../../compiler/cli/rattle/profile.txt
[`CLI/rattle/src/bodies.rt`]: ../../compiler/cli/rattle/src/bodies.rt
[`CLI/rattle/src/build.rt`]: ../../compiler/cli/rattle/src/build.rt
[`CLI/rattle/src/build/incremental.rt`]: ../../compiler/cli/rattle/src/build/incremental.rt
[`CLI/rattle/src/build/schedule.rt`]: ../../compiler/cli/rattle/src/build/schedule.rt
[`CLI/rattle/src/build/whole.rt`]: ../../compiler/cli/rattle/src/build/whole.rt
[`CLI/rattle/src/config.rt`]: ../../compiler/cli/rattle/src/config.rt
[`CLI/rattle/src/main.rt`]: ../../compiler/cli/rattle/src/main.rt
[`CLI/rattle/src/proved.rt`]: ../../compiler/cli/rattle/src/proved.rt
[`CLI/src/arguments.rt`]: ../../compiler/cli/src/arguments.rt
[`MO/heuristics/outgrown.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/outgrown.rt
[`MO/heuristics/plan.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/plan.rt
[`MO/waves/order.rt`]: ../../compiler/backend/passes/optimize/src/waves/order.rt
[`OPT/passes/alloc/src/regions.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/regions.rt
[`OPT/passes/expand/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/lib.rt
[`OPT/passes/order/src/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/order/src/counted.rt
[`OPT/passes/src/counts.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/counts.rt
[`compiler/driver/src/lib.rt`]: ../../compiler/driver/src/lib.rt
[`compiler/limits/optimizing/src/lib.rt`]: ../../compiler/limits/optimizing/src/lib.rt
[`compiler/limits/src/flat.rt`]: ../../compiler/limits/src/flat.rt
[`compiler/limits/src/threads.rt`]: ../../compiler/limits/src/threads.rt
[`library/core`]: ../../library/core
