# 5. O3 before instruction selection

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

The O3 generator ([README](../../compiler/backend/codegen/optimizing/README.md)) compiles one function at a time. This section covers it from MIR to the end of the pass `expand`. The READMEs of [the passes](../../compiler/backend/codegen/optimizing/passes/README.md), [`simplify`](../../compiler/backend/codegen/optimizing/passes/simplify/README.md) and [the vectorizer](../../compiler/backend/codegen/optimizing/passes/vector/README.md) list crates, stages, the order of the rules, and what the vectorizer leaves.

Some words of the source are used here. A *walk* is one pass of global value numbering. A *step* is a rewrite that is checked and then kept or dropped, and a *stage* is a sequence of steps. A *total* instruction can't get stuck, so it may run early or be dropped. The *head* of a loop is its header. (The source also calls an instruction a *line* and its place in the function's table a *row*.)

## 5.1 Order, and retries of one function

`run_once` in [`OPT/passes/src/lib.rt`] takes a function through `expand` (this section), and then `select` and `back::allocate` ([section 6](o3-back.md#6-o3s-back-end)). Inside the first, `optimize` in [`OPT/passes/src/middle.rt`] runs:

| Step | What it does |
|---|---|
| `load::load` | Copies the lowered graph into the tables. A function that doesn't fit is declined |
| `compose_lanes` | Writes vector operations that the processor lacks as several that it has, in at most `ROUNDS` = 4 rounds ([`OPT/passes/expand/src/composed.rt`]) |
| `simplify_function` | The largest pass ([5.4](#54-ssa-form-and-the-order-of-simplify) to [5.11](#511-sinking-constants-and-columns)) |
| `look_up_twice` | Turns switches that only pick numbers into loads from columns, and then simplifies again ([5.11](#511-sinking-constants-and-columns)) |
| `load_constants` | Puts constants for vector registers into the pool ([5.11](#511-sinking-constants-and-columns)) |
| `expand::expand` | Writes switches, long copies and divisions in the form that selection takes ([5.12](#512-expand)) |

`Options::usual` in [`OPT/passes/src/options.rt`] turns on every optional pass.

**Three kinds of failure are handled differently.**

1. *A step has no room for its new function, for liveness or for its equations.* Only that step is left out, and later ones run (`skip_for_room` in [`S/steps/keep.rt`]).
2. *A check refuses a step, or there is no room to write SSA form.* The function stays as it was before the step, and no later step runs (`note_check` and `note_room`, in the same file). If that happens in an optional loop stage, `attempt` in [`S/stages/optional.rt`] restores the function from before the stage. `simplify` then goes on with a walk and hoisting. Otherwise `simplify` ends there, and the function goes on to the next pass as it is.
3. *A whole pass refuses the function.* `run` in [`OPT/passes/src/lib.rt`] tries again with less:

| Refused by | Next try |
|---|---|
| `expand` or selection. Also allocation or its check, if it refused the code rather than ran out of room (`may_take_plainer_code`) | `run_scalar`, with no vectorizer. If that fails, `run_plain` |
| Another cause, if `simplify` had skipped a step | `run_plain` |
| Another cause, if nothing was skipped | None |

`run_plain` turns `simplify` off, except for dropping stores of undefined words (`drop_blanks`). A full table in allocation leads to no plainer try by itself, since "Allocation has no more room for code that isn't simplified". If the last try fails, the function is declined. Emission ([section 6.9](o3-back.md#69-emission)) runs after `run` and has no second try: if it fails, the function is declined at once (`optimize` in [`OPT/pipeline/src/lib.rt`]). `--notes` prints which of these happened ([`OPT/src/causes.rt`]).

**Size limits** are in [`compiler/limits/optimizing/src/lib.rt`]: `BLOCKS` = 2^19, `INSTRUCTIONS` and `REGISTERS` = 2^21. Steps that copy code stop at half of the last two (`MAX_GROWN_INSTS` and `MAX_GROWN_REGS` in [`OPT/ir/mid/src/lib.rt`]).

## 5.2 Mid

*Mid* is "a function as a graph of blocks over registers that may be written many times. It has no types: a register holds eight bytes, and an operation says how many of them it reads" ([`OPT/ir/mid/src/lib.rt`]).

- An operand is a register or a 64-bit number. An address is a base (a register or the *area*, which is the function's own stack memory), an index times 1, 2, 4 or 8, and a 32-bit displacement.
- Integer operations are total: they wrap, and shifts count modulo the size. Division is stuck at 0 and on overflow.
- A vector is several 64-bit registers. `Lanes` is one operation on a 64-bit word seen as lanes. Later passes pair the words.
- `AssumeFits` and `AssumeIs` get stuck unless a fact holds. Lowering uses them to pass on facts, such as that a sum doesn't overflow.
- `Copy` moves a fixed number of bytes: at most `MAX_COPY` = 128 where a pass makes one, and `MAX_LONG_COPY` = 240 where selection takes one, or `MAX_APART_COPY` = 400 if the ranges don't overlap. `Bulk` has its length in a register.

**Memory model.** Memory is bytes. Atomics are calls, and a thread holds the same bytes from one call to the next, so no pass reasons about threads ([README](../../compiler/backend/codegen/optimizing/passes/README.md#big-ideas)). No pointer reaches the home of a local (`load_apart` in [`OPT/lowering/src/place/access.rt`]). A MIR storage always has bytes in the area ([`OPT/lowering/src/place/storage.rt`]).

## 5.3 Homes

A *home* is where a local lives.

| Local | Home |
|---|---|
| At most `LARGEST_PAIR` = 16 bytes | One or two registers |
| At most `LARGEST_IN_REGISTERS` = 128 bytes | A register for each scalar or word, or memory; the plan decides |
| Larger | Memory, unless it is only loaded and read in small parts, up to `LARGEST_OPENED` = 2,048 bytes |

`plan_knowing` in [`OPT/homes/src/lib.rt`] plans the larger ones, with these modules in [`OPT/homes/src/`]:

- [`OPT/homes/src/lives.rt`] finds where each is live.
- [`OPT/homes/src/choice.rt`] chooses by estimated moves and stores. A value that takes more than `FREE_REGISTERS` = 5 registers by itself costs extra for each further one, at each write. Values with floats don't (`crowding`).
- [`OPT/homes/src/lending.rt`] leaves a value where it was loaded from, if nothing changes that memory.
- [`OPT/homes/src/classes.rt`] lays locals that are copied to each other over one another, so that the copy is no code.
- [`OPT/homes/src/packing.rt`] packs the rest into shared places in the area.

The cost model weights a block by `TURNS` = 4 for each loop around it, and takes a branch with nothing on its other side to run `RARE` = 8 times less often ([`OPT/homes/src/survey/control.rt`]). It counts `STALL` = 16 for a wide load that has to wait for narrower stores ([`OPT/homes/src/rows.rt`]). Lowering checks the plan. If it would lose a value, lowering starts again with a plan that shares nothing (`lower` in [`OPT/lowering/src/function.rt`]).

## 5.4 SSA form, and the order of `simplify`

There is no separate pass that promotes memory to registers here. MIR's `promote` and `split` did that before ([section 4.5](o3-mir.md#45-the-passes)), and small locals are registers from the start. [`S/ssa.rt`] puts registers into SSA form after Cytron et al., pruned by liveness. Mid has no phi instruction: "a phi is a register of its own: each predecessor ends by moving its input to the phi register". Words of the area become registers only by the rules for loads and stores in 5.6.

`run_stages` in [`S/stages.rt`] runs `simplify`. Each step writes a new function, and a check compares it with the old one.

1. **First rounds:** jump threading ([`S/stages/threading.rt`]). Each round tidies, drops idle loops, walks, converts small branches and threads edges. One call of `thread_rounds` has at most `MAX_ROUNDS` = 5 rounds, or `MAX_ROUNDS_FOR_NESTS` = 11 for nested branches. It is called again where a step after it leaves something to thread.
2. **Loop stages,** if there is a loop. The names are those of `Optional` in [`S/stages/optional.rt`], and all but one are run by `optimize_loops` in [`S/stages/widening.rt`]:

   | Stage | Main steps |
   |---|---|
   | `Shape` ([`S/stages/shaping.rt`]) | Gives an iterator's states their own loops, and peels first turns |
   | `Rotate` | Rotates loops, carries loads between turns, hoists invariants |
   | `Prepare` | Versions loops, converts branches to selects, unswitches, and copies loops without their bounds tests |
   | `UnrollEarly` | Full unrolling |
   | `Fuse` | Makes one block of a loop whose tests are all of counters |
   | `Widen` | The vectorizer |
   | `UnrollAgain` | Full unrolling of loops that waited for the vectorizer |
   | (`hold_loops` in [`S/stages/holding.rt`]) | Holds memory cells in registers |
   | `UnrollPartly` | Partial unrolling |

3. **Last:** the last walk, hoisting, merging of equal instructions and of stores, sinking, straight-line vectorization, and tidying.

If the first rounds find a switch that a column could replace, `simplify` stops there, and runs again once the column exists (`waits_for_tables`).

## 5.5 The walk

The walk ([`S/walk.rt`]) is "global value numbering with constant and range propagation, in one walk over the dominator tree". For each register it keeps an unsigned range and the bits known to be 0 ([`S/values/known.rt`]). Branches and switches narrow both. For registers that change in a loop, [`S/values/ranges.rt`] guesses ranges, in at most `MAX_SWEEPS` = 48 sweeps, and the walk verifies the guess. If the guess is wrong, it walks again with fewer claims, at most `MAX_RETRIES` = 2 times ([`S/steps/numbering.rt`]).

- **Common subexpressions.** The rewritten instruction is looked up in a hash table of `ENTRIES` = 2^20 entries ([`S/walk/tables/value_table.rt`]). An entry counts only in blocks that its block dominates.
- **Rules.** Each kind of instruction has an ordered list of rules ([table](../../compiler/backend/codegen/optimizing/passes/simplify/README.md#the-walks-rules)). They cover arithmetic with constants, products for division by a constant ([`S/walk/divide.rt`]), rotations, carry chains, casts, floats, and saturating, absolute and extreme values in lanes.
- **Reassociation.** [`S/walk/chains.rt`] orders the operands of a chain of `Add`, `And`, `Or` or `Xor` so that those whose values are ready last are used last. Products are never reordered (`associates` in [`S/walk/chains/costs.rt`]). It uses estimated latencies, such as 1 for most operations, 3 for products, 4 for loads and 12 for divisions (`latency` in [`S/walk/chains/costs.rt`]).
- **Jump threading.** The walk proposes edges whose target's branch it can decide. A copied block costs at most `MAX_COST` = 8, through at most `MAX_BLOCKS` = 4 blocks and `MAX_EDGES` = 16 edges ([`S/walk/threading.rt`]).
- **Picking values.** A chain of tests or a switch that only picks values becomes a linear formula, or bits packed into at most `WORDS` = 4 constants ([`S/walk/deciding/lookup/table.rt`]).

## 5.6 Loads and stores

"Memory gets a new version at each write, and equal loads of one version agree" ([`S/walk/memory.rt`]).

- **Loads.** A repeated load gives the earlier register, and a load after a store gives the stored value. After a store, the walk keeps those loads that the store surely misses, among the newest `MAX_RECENT` = 48 rows of its table, or `MAX_RECENT_VECTORS` = 200 for words of vectors ([`S/walk/memory/carrying.rt`]): same base and index at other displacements, or indexes whose ranges keep them apart. A call makes the walk forget memory.
- **Partial redundancy.** [`S/motion/carried.rt`] moves a load at a loop's head or a join into the edges, if some of them already have its value.
- **Load merging.** A sum or an "or" of loaded bytes that are adjacent becomes one load, with a byte swap for the opposite order ([`S/walk/bytes.rt`], `MAX_DEPTH` = 16). Tests of at least `FEWEST` = 8 adjacent bytes become one mask of their top bits ([`S/walk/bytes/masks.rt`]).
- **Store merging.** Two stores of adjacent parts of a word, or of constants, become one ([`S/cleanup/stores.rt`]).
- **Dead stores** go if later stores of the same block cover them within `MAX_AHEAD` = 1024 instructions ([`S/cleanup/overwritten.rt`]). Last stores to a storage go only up to 256 bytes ([README](../../compiler/backend/codegen/optimizing/README.md#speed)).
- **Store forwarding.** If a load would read bytes from several recent narrow stores, the processor makes it wait. [`S/walk/memory/blocked.rt`] splits such loads and copies, or takes the values from registers, looking back `MAX_BEHIND` = 64 instructions. "Nothing rests on the answer": it affects only speed.

## 5.7 Branches

[`S/diamonds.rt`] turns a branch into selects if both arms are total and cheap:

| Limit | Value | Name ([`S/diamonds/costs.rt`], [`S/diamonds/worth.rt`]) |
|---|---|---|
| Instructions in both arms together | 4 | `MAX_COST` |
| The same, for a test of a value just loaded in a loop. Addresses that both arms compute don't count | 8 | `MAX_COST_ON_DATA` |
| Selects | 3 | `MAX_SELECTS` |
| Selects, if the branch only swaps values | 8 | `MAX_SWAPPED` |
| Instructions and selects together | 6 | `MAX_LINES` |
| Instructions in both arms together, in a loop that the vectorizer may take | 32 | `MAX_COST_IN_MAP` |
| Selects, in such a loop | 4 | `MAX_SELECTS_IN_MAP` |

Float division and square roots are never made unconditional outside such loops. Some branches stay although they are cheap: those that are probably predicted well ([`S/diamonds/predicted.rt`]), and those whose test waits for a value from the last turn ([`S/diamonds/recurrences.rt`]). In the opposite direction, [`S/branches/costly.rt`] turns selects of which one arm waits for a long division into a branch.

## 5.8 Loops

We found no pass that turns an index into a moving pointer (classical strength reduction). The loops that we compiled keep the index in x86's scaled addresses. Related rules turn constant divisors into products ([`S/walk/divide.rt`]) and merge the steps of a counter ([`S/motion/paces.rt`]).

| Transformation | Where | Main limits |
|---|---|---|
| Rotation, by copying the head | [`S/branches/copies.rt`] | `MAX_HEAD_COST` = 24, `MAX_HEAD_ROWS` = 200 |
| Invariant code motion, only of total instructions | [`S/motion/hoist.rt`] | `MAX_NESTING` = 64, `MIN_LONG_LOOP` = 40 blocks |
| Versions that hold words of memory in registers, behind alias tests | [`S/motion/versions/search.rt`] | `MAX_WORDS` = 12 ([`S/motion/versions/search/words.rt`]), `MAX_TESTS` = 8 ([`S/motion/versions/search/tests.rt`]) |
| A version for the turns in which no sum can overflow, without the overflow tests | [`S/motion/versions/sums.rt`] | At least `LEAST_TURNS` = 1024 such turns ([`S/motion/versions/sums/parts.rt`]) |
| A copy for the last turn, as `chunks` needs | [`S/motion/versions/last.rt`] | |
| Unswitching: a copy of the loop for each answer of an invariant test | [`S/unroll/unswitch.rt`] | `MAX_TESTS` = 4 for each loop |
| A copy without the tests that stop the program, such as bounds tests, for the turns that surely pass them | [`S/unroll/limits.rt`] | `MAX_COST` = 160, `MIN_GAINS` = 3 |
| Peeling the first turn, if the loop then loses a test or a load | [`S/unroll/peel.rt`] | `MAX_COST` = 80; `MAX_STILL_COST` = 400 if the loop writes no memory and later turns reuse its loads; `MAX_RESTING_COST` = 24 if the first turn replaces a value for good |
| A second copy for a value that changes once and then stays, such as the state of `Iterator::chain` | [`S/unroll/states.rt`] | `MAX_COST` = 160 |
| Dropping a loop that does nothing and surely ends | [`OPT/passes/loops/src/counted.rt`] | `MAX_DEPTH` = 8 |
| Holding memory cells in registers through a loop | [`V/hold.rt`] | `CELLS` = 128, `MAX_TESTS` = 8 |
| Unrolling | [`S/unroll/counted.rt`] | Below |

**Unrolling** comes before and after the vectorizer. A loop that the vectorizer may take waits for it ([`S/unroll/waiting.rt`]).

| Kind | When | Limits ([`S/unroll/counted.rt`]) |
|---|---|---|
| Full | The number of turns is known, or found by running the loop in the compiler ([`S/unroll/running.rt`]) | `MAX_TRIPS` = 32 turns, or `MAX_COPIES` = 64 if the loop makes a bit of each byte. `MAX_FULL_COST` = 800 for all turns |
| Partial | A fast loop goes before the old one and takes `UNROLL_FACTOR` = 4 turns for one test of the counter | `MAX_PARTIAL_COST` = 28 for a turn, `MAX_EXITS` = 3 |

A loop of more than `MAX_BLOCKS` = 12 blocks is not unrolled by its counter. One whose turns are found by running it may have `MAX_RUN_BLOCKS` = 48.

A longer turn gets fewer copies (`copies_of`), only in a nested loop or a loop on lanes, and none if it divides floats, takes a root or rounds (`suits_partial`). At run time, a loop with few turns skips the fast loop, "whose tests would be mispredicted": it needs `MIN_PARTIAL_TRIPS` = 24 turns more than one round of copies, so our examples enter it from 28 turns. For a loop on lanes, or one that multiplies floats, the number is `MIN_WIDE_TRIPS` = 8. A function may grow by `UNROLL_GROWTH` = 16,000 instructions by unrolling ([`OPT/passes/src/middle.rt`]). Past that, a loop that isn't nested is unrolled only partly (`yields` in [`S/unroll/budget.rt`]), and past twice that no loop is unrolled (`search` in [`S/unroll/counted.rt`]).

## 5.9 The loop vectorizer

The vectorizer takes a loop of one block, whose counter steps by 1 or −1, with at most `MAX_WIDE_ROWS` = 128 instructions ([`V/turn.rt`]). (The step that holds memory cells in registers takes up to `ROWS` = 512.) Earlier steps bring loops into that shape: if-conversion, unswitching, the versions of 5.8, and [`V/chain.rt`], which makes one block of a path whose tests are all of counters, as in a zip of two slices. The vectorizer itself doesn't handle panics.

Each value of the loop becomes a *group*: its values in several turns, side by side in lanes of several Mid words. The *wide loop* computes groups, and one of its iterations is a *wide turn*. The old loop stays for the turns that are left.

- **Lane width.** [`V/widths.rt`] finds the narrowest lanes that hold each value. If a register that the loop keeps has no known range, [`V/wide.rt`] tries the four bounds in `GUESSES` (none, 0x101, 0x7fff, 0xffff), and the wide loop tests the guess at run time.
- **Turns at once.** `turns_at_once` in [`V/wide.rt`] takes `BYTES` = 32 divided by the bytes of the widest lane that works. So a loop on `u32` takes 8 turns, the size of one 256-bit register. Extremes of words take 8 turns, and products 32.
- **Interleaving.** The vectorizer interleaves wide turns, which means that several registers hold parts of one result, in two cases. A product is kept in `MULTIPLIED_WORDS` = 16 words, four 256-bit registers, since "a product waits long for the one before" ([`V/sums/totals.rt`]). The least or greatest of 64-bit words is kept in two registers for a like reason (`order_of_words` in [`V/wide.rt`]). A reduction by `Add`, `Or` or `Xor` has `ADDED_WORDS` = 4 words, one 256-bit register, and others, such as `And`, have `WORDS` = 2. The later partial unrolling takes four wide turns at a time.
- **Memory.** [`V/ranges.rt`] describes the accesses as at most `RANGES` = 12 ranges, with strides up to `MAX_STRIDE` = 1024 bytes. If ranges may overlap, the wide loop runs only if a test at run time shows them apart ([`V/wide/apart.rt`]).
- **Reductions.** At most `SUMS` = 8. Those that combine values do so by integer operations ([`V/roles.rt`]), or pick an extreme. We found no rule for sums of floats, and such a loop wasn't vectorized (*tried*, [section 9.8](examples.md#98-smaller-examples-at-o3)).

**Cost.** There is no cost model that compares the scalar and the wide loop. A candidate is written in full, and dropped if some instruction has no rule or needs an operation that the processor lacks. [`V/wide/gain.rt`] then says yes or no by the loop's form (`may_gain`, `pays_gathers`), and gives the fewest wide turns for which the wide loop runs. That is 1, or 4 for copies and for unsigned extremes of words (`MIN_MOVE_TURNS`, `MIN_PICK_TURNS`). It is also 4 for a loop that only tests bytes (`MIN_LONG_TURNS`), since such a loop gets a second wide loop for shorter runs, the lap below.

**The turns that are left.** The old loop takes them, except in two cases:

- *Tail:* a loop whose counter rises, that takes at least `MIN_TURNS` = 8 turns at once, has no reduction, at most `MAX_ROWS` = 40 instructions, no memory range that runs against the counter and no load from memory that it stores to, runs one more wide turn that ends with the loop and repeats some earlier turns (`suits` in [`V/wide/tail.rt`]). A loop with a single store that also loads doesn't get this.
- *Lap:* a loop that loads bytes, stores nothing and joins the results of tests gets a second wide loop, for short runs (`lap_loops` in [`S/stages/widening.rt`]). It takes every turn, and its last wide turn starts early enough to end with the loop ([`V/wide/laps.rt`]).

A loop that only copies becomes one `Bulk` copy ([`V/wide/moves.rt`]), and a fill is left to `expand`.

## 5.10 Vectorizing straight-line code

Four steps near the end of `simplify` find like operations outside loops, or in the copies of an unrolled loop:

| Step | What it groups | Limits |
|---|---|---|
| [`S/sink/merged.rt`] | Numbers of 8, 16 or 32 bits that go through the same operations share a word | `LEAST_LINES` = 8; gain at least `LEAST_GAIN` = 24 in a loop, `LEAST_GAIN_ONCE` = 6 outside ([`S/sink/merged/price.rt`]) |
| [`S/sink/ranks.rt`] | Runs of instructions that repeat | `MAX_PERIOD` = 24, `MAX_TIMES` = 8 |
| [`S/sink/packs.rt`] | Operations on doubles and words | `WINDOW` = 512 instructions, `LANES` = 4, `MIN_GAIN` = 2 ([`S/sink/packs/search.rt`]) |
| [`S/mates.rt`] | Pairs of neighbouring words, as the halves of one vector register | |

[`OPT/x86/double`] in the back end then joins pairs of 128-bit instructions into 256-bit ones ([section 6.4](o3-back.md#64-doubling-to-256-bits)).

## 5.11 Sinking, constants and columns

[`S/sink.rt`] moves a load, or a total instruction with at most one operand, down to the arm that reads it. [`S/sink/delay.rt`] lets instructions wait until each path first needs them, which also frees registers. In long blocks with more values than registers, [`S/sink/delay/crowded.rt`] delays more; its source calls its limits a guess.

Integer constants stay in operands. A constant too wide for the instruction is held in a register (`with_constants_held` in [`S/walk/state.rt`]). Constants for vector registers are loaded from the *pool*, the function's constants in read-only memory. They add at most `MOST_POOLED` = 256 words to the pool, "since finding one takes linear time" (`constants_of` in [`OPT/passes/src/middle.rt`]).

A *column* is a table in the pool that is indexed by a switch's key. Switches whose arms only give numbers become loads from columns ([`OPT/passes/columns/src/lib.rt`]): at least `MIN_CASES` = 3 cases ([`OPT/passes/expand/src/picks.rt`]), fewer than `MAX_SPREAD` = 12 rows for each case, at most `ROWS` = 512 rows and `COLUMNS` = 4 numbers for each arm. `look_up` in [`OPT/passes/src/switches.rt`] runs up to twice for a function. If the pool would come to more than `MOST_WORDS` = 4096 words, a run adds none of its columns.

## 5.12 `expand`

- **Switches** ([`OPT/passes/expand/src/switch.rt`], after LLVM's `LowerSwitch`): a jump table from `TABLE_SPANS` = 5 spans of keys, or 6 if there is no default (`spans_for_table`), if the table has fewer than `ROWS_PER_SPAN` = 12 rows for each. At most `MAX_CHAIN_SPANS` = 4 spans are tested one by one, if there is a default. Other switches are split in halves. Sets of keys may be tested by a bit mask ([`OPT/passes/expand/src/switch/masks.rt`]).
- **Copies** ([`OPT/passes/expand/src/moves.rt`], after LLVM's `memmove`): up to 128 bytes are moved by pieces from both ends, which may overlap. Longer copies add a loop of 64 bytes a turn, aligned to 32 at the destination. [`OPT/passes/expand/src/bulk.rt`] puts a fast path before a loop that still copies one element a turn, in pieces of up to 16 bytes, behind a test that the ranges are apart.
- **Fills** ([`OPT/passes/expand/src/fills.rt`]): 128 bytes a turn.
- **Divisions** ([`OPT/passes/expand/src/divide.rt`]): a 64-bit unsigned division by a register first tests whether both numbers fit 32 bits, and if so uses the faster 32-bit division. A remainder of a number that is likely below the divisor first tests for that case, in which the number is the answer.

[`OPT/homes/src/`]: ../../compiler/backend/codegen/optimizing/homes/src/
[`OPT/homes/src/choice.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/choice.rt
[`OPT/homes/src/classes.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/classes.rt
[`OPT/homes/src/lending.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/lending.rt
[`OPT/homes/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/lib.rt
[`OPT/homes/src/lives.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/lives.rt
[`OPT/homes/src/packing.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/packing.rt
[`OPT/homes/src/rows.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/rows.rt
[`OPT/homes/src/survey/control.rt`]: ../../compiler/backend/codegen/optimizing/homes/src/survey/control.rt
[`OPT/ir/mid/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/ir/mid/src/lib.rt
[`OPT/lowering/src/function.rt`]: ../../compiler/backend/codegen/optimizing/lowering/src/function.rt
[`OPT/lowering/src/place/access.rt`]: ../../compiler/backend/codegen/optimizing/lowering/src/place/access.rt
[`OPT/lowering/src/place/storage.rt`]: ../../compiler/backend/codegen/optimizing/lowering/src/place/storage.rt
[`OPT/passes/columns/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/columns/src/lib.rt
[`OPT/passes/expand/src/bulk.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/bulk.rt
[`OPT/passes/expand/src/composed.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/composed.rt
[`OPT/passes/expand/src/divide.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/divide.rt
[`OPT/passes/expand/src/fills.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/fills.rt
[`OPT/passes/expand/src/moves.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/moves.rt
[`OPT/passes/expand/src/picks.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/picks.rt
[`OPT/passes/expand/src/switch.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/switch.rt
[`OPT/passes/expand/src/switch/masks.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/switch/masks.rt
[`OPT/passes/loops/src/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/loops/src/counted.rt
[`OPT/passes/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/lib.rt
[`OPT/passes/src/middle.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/middle.rt
[`OPT/passes/src/options.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/options.rt
[`OPT/passes/src/switches.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/switches.rt
[`OPT/pipeline/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/pipeline/src/lib.rt
[`OPT/src/causes.rt`]: ../../compiler/backend/codegen/optimizing/src/causes.rt
[`OPT/x86/double`]: ../../compiler/backend/codegen/optimizing/x86/double
[`S/branches/copies.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/branches/copies.rt
[`S/branches/costly.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/branches/costly.rt
[`S/cleanup/overwritten.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/cleanup/overwritten.rt
[`S/cleanup/stores.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/cleanup/stores.rt
[`S/diamonds.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/diamonds.rt
[`S/diamonds/costs.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/diamonds/costs.rt
[`S/diamonds/predicted.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/diamonds/predicted.rt
[`S/diamonds/recurrences.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/diamonds/recurrences.rt
[`S/diamonds/worth.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/diamonds/worth.rt
[`S/mates.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/mates.rt
[`S/motion/carried.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/carried.rt
[`S/motion/hoist.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/hoist.rt
[`S/motion/paces.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/paces.rt
[`S/motion/versions/last.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/last.rt
[`S/motion/versions/search.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/search.rt
[`S/motion/versions/search/tests.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/search/tests.rt
[`S/motion/versions/search/words.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/search/words.rt
[`S/motion/versions/sums.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/sums.rt
[`S/motion/versions/sums/parts.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/sums/parts.rt
[`S/sink.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink.rt
[`S/sink/delay.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/delay.rt
[`S/sink/delay/crowded.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/delay/crowded.rt
[`S/sink/merged.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/merged.rt
[`S/sink/merged/price.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/merged/price.rt
[`S/sink/packs.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/packs.rt
[`S/sink/packs/search.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/packs/search.rt
[`S/sink/ranks.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/sink/ranks.rt
[`S/ssa.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/ssa.rt
[`S/stages.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages.rt
[`S/stages/holding.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/holding.rt
[`S/stages/optional.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/optional.rt
[`S/stages/shaping.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/shaping.rt
[`S/stages/threading.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/threading.rt
[`S/stages/widening.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/stages/widening.rt
[`S/steps/keep.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/steps/keep.rt
[`S/steps/numbering.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/steps/numbering.rt
[`S/unroll/budget.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/budget.rt
[`S/unroll/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/counted.rt
[`S/unroll/limits.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/limits.rt
[`S/unroll/peel.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/peel.rt
[`S/unroll/running.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/running.rt
[`S/unroll/states.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/states.rt
[`S/unroll/unswitch.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/unswitch.rt
[`S/unroll/waiting.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/waiting.rt
[`S/values/known.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/values/known.rt
[`S/values/ranges.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/values/ranges.rt
[`S/walk.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk.rt
[`S/walk/bytes.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/bytes.rt
[`S/walk/bytes/masks.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/bytes/masks.rt
[`S/walk/chains.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/chains.rt
[`S/walk/chains/costs.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/chains/costs.rt
[`S/walk/deciding/lookup/table.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/deciding/lookup/table.rt
[`S/walk/divide.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/divide.rt
[`S/walk/memory.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/memory.rt
[`S/walk/memory/blocked.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/memory/blocked.rt
[`S/walk/memory/carrying.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/memory/carrying.rt
[`S/walk/state.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/state.rt
[`S/walk/tables/value_table.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/tables/value_table.rt
[`S/walk/threading.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/walk/threading.rt
[`V/chain.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/chain.rt
[`V/hold.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/hold.rt
[`V/ranges.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/ranges.rt
[`V/roles.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/roles.rt
[`V/sums/totals.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/sums/totals.rt
[`V/turn.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/turn.rt
[`V/wide.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide.rt
[`V/wide/apart.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide/apart.rt
[`V/wide/gain.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide/gain.rt
[`V/wide/laps.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide/laps.rt
[`V/wide/moves.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide/moves.rt
[`V/wide/tail.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/wide/tail.rt
[`V/widths.rt`]: ../../compiler/backend/codegen/optimizing/passes/vector/src/widths.rt
[`compiler/limits/optimizing/src/lib.rt`]: ../../compiler/limits/optimizing/src/lib.rt
