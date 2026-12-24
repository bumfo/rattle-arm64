# 4. O3 on MIR

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

O3 first rewrites MIR to better MIR. This is the work of [the MIR optimizer](../../compiler/backend/passes/optimize/README.md) and of four smaller passes beside it: [prune](../../compiler/backend/passes/prune/README.md), [statics](../../compiler/backend/passes/statics/README.md), [atomics](../../compiler/backend/passes/atomics/README.md) and [recursion](../../compiler/backend/passes/recursion/README.md).

A MIR body is a list of statements, and `Block`, `Loop`, `Cond`, `Switch` and `WithStorage` hold further bodies (`Statement` in [`compiler/mir/src/body.rt`]). There is no control flow graph. A *local* holds a value and has no address. A *storage* is a stack variable with an address, open for the body of one `WithStorage`.

## 4.1 Order of the steps

`Config::o3` in [`BE/build/src/config.rt`] sets the steps. For a build with a `main`, the order is:

1. The passes of the list `WHOLE_PROGRAM_PASSES`: `Prune`, `PruneMethods`, `FoldStatics`, `EmptyStatics`. If crates are optimized apart, the list is `O3_PASSES`, which lacks `FoldStatics` ([`BE/build/src/passes.rt`]).
2. `remove_atomics`, `rewrites::run` (the MIR optimizer), `recur::crates`, `fold_loads`, `hollow` and `prune`, in this order (`run` in [`BE/build/src/optimize.rt`]).

The step `object -O3` for one crate makes code for a later link and has no `main` to start from. It runs only the optimizer, `recur` and `fold_loads_beside` (`parts_of` in [`BE/build/src/steps.rt`]), so atomics stay atomic there. [Section 2.7](builds.md#27-a-crate-at-a-time-or-the-whole-program) describes `object -O3 --whole-program`.

## 4.2 The four smaller passes

| Pass | What it does | Limits |
|---|---|---|
| prune | `prune` keeps what `main` and the statics reach. `hollow` empties methods whose trait and index no used code selects. `vacate` empties statics that nothing names | `vacate` needs at least two such statics (its [README](../../compiler/backend/passes/prune/README.md) gives the reason) |
| statics | Replaces a load of a read-only scalar static by its value, builds a short array or variant from its scalars, and folds a test of its variant | `MAX_INDEX` = 256, `MAX_FIELDS` = 32; above `FEW_FIELDS` = 4, a value that goes to memory or a call in one piece stays a load ([`BE/passes/statics/pass/src/parts.rt`]) |
| atomics | Turns integer `swap`, `fetch` and `compare_exchange` into plain loads and stores | Only if no function of the program spawns a thread (`make_plain` in [`BE/passes/atomics/pass/src/program.rt`]). Not in O3 objects ([2.7](builds.md#27-a-crate-at-a-time-or-the-whole-program)), and not with `--image`, since foreign code may start threads (`Config::keeping_atomics`, called in [`CLI/rattle/src/hosted.rt`]). A lone atomic load or store is left |
| recursion | Turns a function's last calls of itself into a loop | See below |

`recur` ([`BE/passes/recursion/pass/src/lib.rt`]) also handles a result that is added, multiplied or combined by `^` with an earlier value. A spare variable of the right type then gathers those values. The pass tries at most `MOST_GATHERERS` = 3 variables with each of the three operations, and keeps the version that turns the most calls ([`BE/passes/recursion/pass/src/plan.rt`]). A call inside a `WithStorage` or `WithWitness` stays a call.

## 4.3 The plan

One serial step decides which instances to make, from the summaries that `rattle bodies` wrote ([`MO/heuristics/plan.rt`], [`MO/heuristics/graph.rt`]). It follows calls from the crate's functions that are not generic. A *node* is a function or an instance in the plan. `Budget::large` in [`MO/heuristics/budget.rt`] has the settings. Sizes and fuel are counted in statements:

| Field | Value | Use |
|---|---|---|
| `specializing_fuel`, `specializing_percent` | 200,000 and 1000 | Budget for instances: ten times the crate's own size, plus 200,000 |
| `free_copies`, `free_statements` | 4 and 20,000,000 | Below each entry from non-generic code, the first 4 instances of a function are free, up to so many statements in all |
| `inlining_fuel` | 1500 | What inlining may add to each function, before the additions of [section 4.8](#48-inlining) |
| `tiny_size` | 8 | A callee of at most this price costs no fuel |
| `hot_size` | 80 | Limits which callees may be inlined at all |
| `rounds`, `split_depth` | 2 and 8 | Limits of the pass loop in [section 4.4](#44-one-function-the-pass-order) |
| `specializes_pointers` | true | Also makes exposed copies |

Rules of the plan:

- **Which instances.** `spend_fuel` gives fuel first to the chains of calls with the most loops. It counts the loops around an instance and those inside it and its callees, together up to `MOST_LOOPS` = 8. An instance is made only if one of its callers was chosen, since shared code only calls shared code. A call without an instance stays a call of shared code.
- **Polymorphic recursion.** An instance stays shared if more than `MAX_GROWING_INSTANCES` = 2 of its callers are the same function at arguments that the new ones contain (`is_growing`).
- **What may be inlined.** `may_be_inlined` accepts a callee with one call, with `#[inline]`, or of at most `hot_size` × `SHRINKING` 3 = 240 statements before optimization. A callee with `#[inline(never)]` is refused in any case (`offer` in [`MO/heuristics/advisor.rt`]).
- **Bottom-up waves.** A *wave* is a set of nodes that may be optimized in parallel. `pick_wave` puts each function in a wave after every callee that it may inline, up to `MAX_INLINING_WAVES` = 256. A function sees results of earlier waves only. So the inlined body is the callee's *optimized* result, already priced.
- **Shallow functions.** In a program of `LARGE_PROGRAM` = 20,000 functions or more, those with the fewest loops above them count as *shallow* and get less inlining. They are at most `SHALLOW_PERCENT` = 32 percent of all. A smaller program has a proportionally smaller share (`find_usual_depth`).
- **Large functions** have more than `MAX_ORDINARY_STATEMENTS` = 20,000 statements, or are outgrown (`is_large`, [section 2.4](builds.md#24-second-tries)).

Closures need no pass of their own (our reading, supported by an example in [section 9.8](examples.md#98-smaller-examples-at-o3)). A closure is a type with an impl of the call trait, so passing one makes an instance of the callee at that type, and the closure's method can then be inlined.

## 4.4 One function: the pass order

`Worker::improve` in [`MO/worker.rt`] optimizes one node:

```text
specialize
separate
expand:  inline, then simplify
expand:  inline again, then simplify if inlining brought work
devirtualize
finish

simplify = settle(2 rounds)
           settle(4 more), if threading moved code after an address that it reads through,
                           or the rounds ran out and promote still finds work
settle   = clean, then per round: restructure, clean     (stops when restructure finds nothing)
                                  tidy, if the rounds ran out
clean    = propagate, sweep
           if a loop was unrolled: separate, propagate, sweep (at most twice)
restructure = pick (first round only), promote, split (up to 8 times)
              if pick changed something:   clean, thread jumps, clean, thread jumps
              if none of the three did:    thread jumps
```

(This `simplify` is a function of the MIR optimizer, not the pass of [section 5](o3-mid.md#5-o3-before-instruction-selection).)

`restructure` finds nothing if none of its passes changed anything and the last `clean` unrolled no loop. The four further rounds are `MORE_ROUNDS`. The first `simplify` always runs. No loop here runs to a fixpoint: each has a fixed bound. `has_work` skips a pass when the last `sweep` saw nothing for it, for example `promote` in a function without storage.

If `devirtualize` made a call direct, the whole sequence runs again on the result, up to `DEVIRTUALIZING_ROUNDS` = 3 times ([`MO/waves/node.rt`]).

## 4.5 The passes

**specialize** ([`MO/passes/specialize.rt`]) substitutes the generic arguments and resolves trait methods. A call becomes a call of the instance if the plan has one, else of the shared code. **resolve** ([`MO/passes/resolve.rt`]) gives the function that reads a trait's constant its value, once the impl is known.

**separate** ([`MO/passes/separate.rt`]) gives each value of a reused local a local of its own. Its header says why: "That undoes lowering's reuse of temporaries, so that facts about those values last." Locals above `MAX_SEPARATED_BYTES` = 256 keep their name.

**propagate** ([`MO/passes/propagate.rt`]) is one forward walk that does copy, constant and address propagation, folding, and removal of dead arms. A fact lasts until the end of its body. The header states the consequence: "there are no joins and no fixed points". After a branch, only facts from before it hold, less those about locals that it may assign. It does not forward stores to loads, which `promote` makes unnecessary for a storage that it moves to locals.

**sweep** ([`MO/passes/sweep.rt`]) removes assignments that nothing reads and that have no effect. It also joins `t = e; x = t`.

**pick** ([`MO/passes/pick.rt`]) turns a load at a variable index into a switch over loads at constant indices, so that `promote` can take an iterator over an array. It applies only where the storage also holds the index, and the index only counts up or down ([`MO/passes/pick/survey.rt`]). An array may have `MOST_ELEMENTS` = 8 elements, and one run adds at most `MOST_ARMS` = 64 arms. If a loop of more than `MOST_IN_SHORT_LOOP` = 48 statements still has such a switch at the end, the function is optimized again without `pick`.

**promote** ([`MO/passes/promote.rt`]) moves a storage into locals, one for each part that needs its own. A storage qualifies only if its address is used for loads, stores and nothing else that would let it escape (`Survey` in [`MO/passes/promote/propose.rt`]). The pass proposes a plan, checks it, and drops the storages that fail until the check passes. The empty `WithStorage` stays, so that addresses of other storages do not change. Limits: `MAX_PROMOTED_BYTES` = 65,536 for one storage, `MAX_PROMOTED_PARTS` = 2^20 for a function, `MAX_KNOWN_VARIANTS` = 16 remembered enum tests. An array that is indexed by a variable may stay in memory while the rest of its storage moves to locals. For that it needs more than `SHORT` = 4 elements, or at most `SMALL` = 8 bytes. Where the function is optimized without `pick`, 2 elements are enough ([`MO/passes/promote/staying.rt`]).

**split** ([`MO/passes/split.rt`]) is scalar replacement for locals: each field of a struct or enum gets its own local. Locals that are copied to each other form a group and are split together. `Uses::suit` in [`MO/passes/split/groups.rt`] compares, weighted by loop depth, how often a value is built, tested and opened with how often it moves whole.

| Limit of split | Value |
|---|---|
| `MAX_SPLIT_VARIANTS`, `MAX_SPLIT_FIELDS` | 16 variants, 32 fields in all |
| `MAX_NESTED_PARTS`, `PARTS_OF_A_SWITCH` | For enums, 48 parts at all depths, without one of the fields. An inner enum with several payloads counts as 7 |
| `MAX_SPLIT_GROWTH`, `FREE_SPLIT_LOCALS`, `MAX_SPLIT_LOCALS` | 3 new locals for each other local, plus 128. No more than 2^22 locals in all |
| `MOST_FIELDS`, `MOST_FIELDS_APART` ([`MO/passes/split/groups.rt`]) | An enum with two or more payloads: 4 fields if it moves whole where it is tested, 12 if it moves whole elsewhere or has a compound field |
| `MAX_LOCALS_FOR_ENUMS`, `MAX_TESTED_IN_LOOPS` ([`MO/passes/split/groups.rt`]) | Above 8192 locals, only enums tested in loops, and none if there are more than 4096 of those |

**control** ([`MO/passes/control.rt`]) removes blocks and threads jumps. It moves or copies the code after a statement to the places that lead there. A test can be copied with at most `MAX_THREADED_STATEMENTS` = 6 assignments before it, if size × edges is at most `MAX_THREADED_COPIES` = 512 (`is_worth_copying` in [`MO/passes/control/shapes.rt`]). The header names the typical gain: an inlined `next` returns an `Option` that is matched at once. *Tidy* is the same pass without threading.

**devirtualize** ([`MO/passes/devirtualize.rt`]) makes a call through a table or a function pointer direct if every assignment to that local gives the same table or function (`MOST_PARTS` = 64). There is no guess with a guard: a call whose target is not known stays indirect.

**finish** ([`MO/passes/finish.rt`]) drops unused locals and renumbers the rest. It also adds spare variables, in whose place a back end may keep storage that is only loaded and stored ([`MO/heuristics/spares.rt`]).

## 4.6 Loops

The MIR optimizer's one loop transformation is full unrolling, inside `propagate` ([`MO/passes/propagate/turns.rt`]). A trial run follows the numbers that are known. It accepts a loop that ends after a few turns, and that indexes storage or switches by a number that differs between turns. A *turn* is one iteration.

| Constant | Value |
|---|---|
| `FEW_TURNS` | 8 turns at most for an ordinary loop |
| `MAX_TURNS` | 16 turns for some loops, such as one that carries a value from turn to turn or works on wide numbers (`most_turns`) |
| `FOR_TABLES`, `FOR_LANES` | Factors 4 and 8 on `FEW_TURNS`, so up to 32 or 64 turns, for a loop over a table of constants or one that fills a vector |
| `MAX_WRITTEN` | 64 statements for each turn on average, counting at least 8 turns. The factors apply here too, and `FOR_SMALL` = 6 if all indices stay below `SMALL_SIDE` = 4 (`most_written`) |
| `MAX_ADDED` ([`MO/passes/propagate.rt`]) | 8192 statements for one run of `propagate` |

Partial unrolling, vectorizing and moving code out of loops happen on Mid ([section 5](o3-mid.md#5-o3-before-instruction-selection)).

## 4.7 Bounds checks, overflow checks, drops and async

- **Checks.** In the Rattle dialect, `+` and indexing have no run-time check, since each is a proof obligation ([guide](../GUIDE.md)). In the Rust dialect, `+` calls the library's `Add`, which panics on overflow ([`library/core/src/ops.rt`]), and an index is checked likewise. No MIR pass is specific to checks: after inlining, each is an ordinary branch to a call that aborts. `propagate` removes one whose comparison folds to a constant, as after unrolling. [Section 5](o3-mid.md#5-o3-before-instruction-selection) describes what removes the others.
- **Drops.** MIR has no drop statement. Lowering writes drops as calls, and tests a drop flag, which is a `bool` local, with a `Cond` (`drop_if_full` in [`compiler/lower/src/emitter/flags.rt`]). The optimizer treats both like other code. A coroutine's `drop` of at least `LEAST_SHARED_BYTES` = 256 bytes is first rewritten so that its arms share their ends, if that saves about a quarter (`as_shorter_drop` in [`BE/passes/common/resume/src/lib.rt`]).
- **Async.** A coroutine is a function that enters at one of several labels. Before the passes, `as_plain` in the same file rewrites it as a plain function: load the state, then switch to the code of that label. A label inside a loop needs a copy of the rest of the turn. A coroutine is left alone above `MAX_OPTIMIZED_LABELS` = 1024 labels.

## 4.8 Inlining

A *site* is a call that might be inlined, and an *offer* is a site with what taking it would cost. The *price* of a callee is the cost of its optimized body, plus an amount for its frame. *Fuel* here is how much a function may still grow by inlining. (Dev's fuel, [section 3.3](dev.md#33-fuel), is a budget for instances.)

**Cost.** [`MO/heuristics/cost.rt`] prices a body. A call costs `CALL` = 5 plus 1 per argument, a load, store, arithmetic operation or loop about 1, a copy, cast or address 0. Code that ends in an abort counts for a sixteenth. The price adds an amount for frame bytes ([`MO/heuristics/frame.rt`]).

**Rarity.** [`MO/heuristics/sites.rt`] estimates how often a call runs, in powers of two. Code outside loops has rarity `OUTSIDE_LOOPS` = 9. A loop subtracts `LOOP_STEPS` = 3, so it is taken to run eight times. A branch adds the logarithm of the number of arms that stay in the loop, at most `MOST_ARM_STEPS` = 6. A call counts as *seldom* in cold code. It also does outside loops if no argument is known, and if either its rarity is `RARE` = 12 or more or the caller is shallow (`is_seldom`). Even `#[inline(always)]` is refused at such a call above a cost of `SELDOM_FORCED_COST` = 200 ([`MO/heuristics/advisor.rt`]).

**Highest price.** `Site::dearest` returns the highest price that is worth inlining: the cost of the call itself, plus a base amount, plus what inlining seems to save. The constants are in [`MO/heuristics/sites.rt`].

| Part | Constants |
|---|---|
| Base amount | `ADDED_COST` = 28; in a shallow function `SHALLOW_ADDED_COST` = 12; outside loops, in code that no loop leads to, `SELDOM_ADDED_COST` = 15 |
| Additions to the base | Callee without calls and loops `LEAF_SAVES` = 10, instance `INSTANCE_ADDS` = 3, callee with a loop `LOOP_ADDS` = 6. Caller that a loop leads to `IN_LOOP_ADDS` = 2, caller that several calls may inline `IN_SHARED_ADDS` = 2 |
| In an arm that returns early | At most the cost of the call plus `PARTING_COST` = 14, unless the call is the callee's only one, passes an address that a loop uses, or is `#[inline(always)]` |
| In a loop, or passes the address of a variable that a loop uses | `LOOP_SAVES` = 100, plus `FREEING_SAVES` = 60 if the callee passes that address to no one and gets a known argument; less if a turn costs more than `SHORT_TURN` = 600 |
| Passes the address of another stack variable | `LENDING_SAVES` = 25 |
| Constant arguments | `CONSTANT_SAVES` = 10, `ALL_CONSTANT_SAVES` = 30 |
| `#[inline]` | `MARK_SAVES` = 15 |
| Only call of the callee | `ONLY_CALL_COST` = 500, `LARGE_ONLY_CALL_COST` = 900, or `HANDING_CALL_COST` = 2000 if it passes a known function; no limit in a loop |
| `#[inline(always)]` | No limit |
| Cold, before an abort | Only the cost of the call itself |

A callee up to `MOST_TOLD` = 1000 can also be priced again with the known arguments ([`MO/heuristics/told.rt`]). Callees with few calls have a limit of their own (`dearest_of_few`: `FEW_IN_LOOPS_COST` = 500, `FEW_CALLS_COST` = 120).

**Likelihood.** A second test, [`MO/heuristics/odds.rt`], limits growth by a sum of weights in eighths of a doubling. It starts at `USUAL` = 138 and subtracts, for example, `RUNS_ONCE` = 31, `CALLEE_CALLS` = 12 and `PROGRAM_SIZE` = 5 for each doubling of the program. The header gives the origin: "The weights come from counts of calls in many programs."

**Fuel.** A function gets 1500 plus its own cost ([`MO/heuristics/advisor.rt`]). Offers are served by `rank`: first callees of at most `tiny_size`, then calls that a profile marks as hot, then by growth and rarity. The only call of a callee, a forced call and a hot call may also use *room*, which is `ROOM_PER_FUEL` = 2 times the base fuel. Calls that must be inlined may add `FORCED_GROWTH` = 8 times the caller's cost. All of this ends near `MAX_GROWN_BYTES` = 200,000 bytes of MIR.

**Profile.** With `--profile`, a call that the profile has as hot is taken up to a price of `MOST_HOT` = 400, without the later tests. Without a profile, the estimate rests on loops, branches, aborts and `#[cold]`.

**Recursion.** A function that calls itself has no price, so it is never inlined (`weight` in [`MO/waves/node.rt`]). Callees with large storage are refused inside a recursion ([`MO/heuristics/advisor/levels.rt`]).

**Second run.** After all waves, functions that still call in loops run once more (`run_again` in [`MO/waves.rt`]). Large functions don't, nor do those whose cost is above both `ORDINARY_COST` = 1500 and `MOST_PRODUCT` = 4·10^9 divided by the program's cost (`calls_left` in [`MO/waves/left.rt`]). They start from their own result and may inline any function's first result. Fuel is `FUEL_AGAIN` = 500 and the run has `PASSES_AGAIN` = 6 passes, more if the function costs at most `MOST_FINISHED` = 1000 and `promote` finds work ([`MO/heuristics/advisor/again.rt`]).

## 4.9 Limits and retries

`check_limits` in [`MO/waves/node.rt`] checks each result. The frame estimate must stay within a limit from the original function, plus `SPARE_FRAME_BYTES` = 16,384. For a function that may recurse, the addition is 16 bytes for each statement on its cycle, up to the same number (`spare_bytes`). The README calls the frame limit only a heuristic.

The locals of a large function have a limit too (`outgrows`). Those of `LARGE_LOCAL_BYTES` = 33 bytes or more may take twice the bytes of all the original's locals (`MAX_LOCALS_GROWTH` = 2), plus the same addition. All locals together may take eight times those bytes. If they take more than `MOST_GROWN_BYTES` = 2^23 bytes, or if the function is outgrown ([2.4](builds.md#24-second-tries)), the limit for all is twice as well.

The tries are, in this order: with full inlining, with only the calls that need no fuel, and with none. Each runs only if the one before missed a limit or was refused. Then these three run again without splitting values above 256 bytes. That makes 6 tries. A large function has 3, of which only the first may split such values or run `separate` (`tries` in [`MO/waves/node.rt`], and `may_separate` in [`MO/heuristics/advisor.rt`]). After that it stays as written, and the reason (`Missed` in [`BE/passes/optimize/rewrite/src/lib.rt`]) goes to the notes that `--notes` prints. If it is an instance, the rewrite starts over without it, and its callers use the shared code.

Shared code is not optimized. Other functions are left alone from the start in these cases (`fits` in [`BE/bodies/src/summary.rt`], `LeftAlone` in [`BE/bodies/src/left_alone.rt`]):

- It has more than `MAX_OPTIMIZED_STATEMENTS` = 2^20 statements.
- It has more than `MAX_ORDINARY_STATEMENTS` = 20,000 statements, and the numbers of blocks, loops and branches around each of them add up to more than `MAX_OPTIMIZED_NESTING` = 2^24.
- It is a coroutine with more than `MAX_OPTIMIZED_LABELS` = 1024 labels.
- It has a `WithWitness`, or it reads a trait's constant and is not just the function that gives this constant.

Functions are written after their first caller, hottest first with a profile (`arrange` in [`MO/waves/order.rt`]), and the executable keeps that order.

[`BE/bodies/src/left_alone.rt`]: ../../compiler/backend/bodies/src/left_alone.rt
[`BE/bodies/src/summary.rt`]: ../../compiler/backend/bodies/src/summary.rt
[`BE/build/src/config.rt`]: ../../compiler/backend/build/src/config.rt
[`BE/build/src/optimize.rt`]: ../../compiler/backend/build/src/optimize.rt
[`BE/build/src/passes.rt`]: ../../compiler/backend/build/src/passes.rt
[`BE/build/src/steps.rt`]: ../../compiler/backend/build/src/steps.rt
[`BE/passes/atomics/pass/src/program.rt`]: ../../compiler/backend/passes/atomics/pass/src/program.rt
[`BE/passes/common/resume/src/lib.rt`]: ../../compiler/backend/passes/common/resume/src/lib.rt
[`BE/passes/optimize/rewrite/src/lib.rt`]: ../../compiler/backend/passes/optimize/rewrite/src/lib.rt
[`BE/passes/recursion/pass/src/lib.rt`]: ../../compiler/backend/passes/recursion/pass/src/lib.rt
[`BE/passes/recursion/pass/src/plan.rt`]: ../../compiler/backend/passes/recursion/pass/src/plan.rt
[`BE/passes/statics/pass/src/parts.rt`]: ../../compiler/backend/passes/statics/pass/src/parts.rt
[`CLI/rattle/src/hosted.rt`]: ../../compiler/cli/rattle/src/hosted.rt
[`MO/heuristics/advisor.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/advisor.rt
[`MO/heuristics/advisor/again.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/advisor/again.rt
[`MO/heuristics/advisor/levels.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/advisor/levels.rt
[`MO/heuristics/budget.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/budget.rt
[`MO/heuristics/cost.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/cost.rt
[`MO/heuristics/frame.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/frame.rt
[`MO/heuristics/graph.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/graph.rt
[`MO/heuristics/odds.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/odds.rt
[`MO/heuristics/plan.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/plan.rt
[`MO/heuristics/sites.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/sites.rt
[`MO/heuristics/spares.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/spares.rt
[`MO/heuristics/told.rt`]: ../../compiler/backend/passes/optimize/src/heuristics/told.rt
[`MO/passes/control.rt`]: ../../compiler/backend/passes/optimize/src/passes/control.rt
[`MO/passes/control/shapes.rt`]: ../../compiler/backend/passes/optimize/src/passes/control/shapes.rt
[`MO/passes/devirtualize.rt`]: ../../compiler/backend/passes/optimize/src/passes/devirtualize.rt
[`MO/passes/finish.rt`]: ../../compiler/backend/passes/optimize/src/passes/finish.rt
[`MO/passes/pick.rt`]: ../../compiler/backend/passes/optimize/src/passes/pick.rt
[`MO/passes/pick/survey.rt`]: ../../compiler/backend/passes/optimize/src/passes/pick/survey.rt
[`MO/passes/promote.rt`]: ../../compiler/backend/passes/optimize/src/passes/promote.rt
[`MO/passes/promote/propose.rt`]: ../../compiler/backend/passes/optimize/src/passes/promote/propose.rt
[`MO/passes/promote/staying.rt`]: ../../compiler/backend/passes/optimize/src/passes/promote/staying.rt
[`MO/passes/propagate.rt`]: ../../compiler/backend/passes/optimize/src/passes/propagate.rt
[`MO/passes/propagate/turns.rt`]: ../../compiler/backend/passes/optimize/src/passes/propagate/turns.rt
[`MO/passes/resolve.rt`]: ../../compiler/backend/passes/optimize/src/passes/resolve.rt
[`MO/passes/separate.rt`]: ../../compiler/backend/passes/optimize/src/passes/separate.rt
[`MO/passes/specialize.rt`]: ../../compiler/backend/passes/optimize/src/passes/specialize.rt
[`MO/passes/split.rt`]: ../../compiler/backend/passes/optimize/src/passes/split.rt
[`MO/passes/split/groups.rt`]: ../../compiler/backend/passes/optimize/src/passes/split/groups.rt
[`MO/passes/sweep.rt`]: ../../compiler/backend/passes/optimize/src/passes/sweep.rt
[`MO/waves.rt`]: ../../compiler/backend/passes/optimize/src/waves.rt
[`MO/waves/left.rt`]: ../../compiler/backend/passes/optimize/src/waves/left.rt
[`MO/waves/node.rt`]: ../../compiler/backend/passes/optimize/src/waves/node.rt
[`MO/waves/order.rt`]: ../../compiler/backend/passes/optimize/src/waves/order.rt
[`MO/worker.rt`]: ../../compiler/backend/passes/optimize/src/worker.rt
[`compiler/lower/src/emitter/flags.rt`]: ../../compiler/lower/src/emitter/flags.rt
[`compiler/mir/src/body.rt`]: ../../compiler/mir/src/body.rt
[`library/core/src/ops.rt`]: ../../library/core/src/ops.rt
