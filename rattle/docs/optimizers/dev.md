# 3. Dev

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

Dev runs two components: the specializer ([README](../../compiler/backend/passes/quick-specialize/README.md)) and the quick generator ([README](../../compiler/backend/codegen/quick/README.md); its crate is named `flat`). The specializer hands each function straight to the generator. In an unproved build, no MIR pass runs before the two. In a verdict, the MIR optimizer first rewrites library functions, and then the passes for recursion, for loads of statics and for pruning run over all crates ([section 2.1](builds.md#21-presets-and-steps)).

The subsections follow the order in which the passes run. A † after a constant means that it is in [`compiler/limits/src/flat.rt`].

## 3.1 The specializer

A *template* is a function as written. An instance is a generic function at closed (fully known) arguments.

**Decode.** Each function's MIR is read once, into the specializer's own instructions (`Instruction` in [`QS/code.rt`]).

**Order.** A function's small callees are finished before the function itself, depth first ([`QS/finish.rt`]), so a caller copies code that is already simplified. In a cycle of small functions, the largest, or one with a loop, stays a call and the others may be inlined ([`QS/finish/cycles.rt`], at most `MAX_CYCLE_BREAKS` = 8 times). A trial walk first inlines only the *guards*, which are calls with no operands whose result is tested. Callees that a guard rules out are not finished, and no fuel is spent on them ([`QS/finish/guards.rt`]).

**The walk.** One walk over a template's instructions writes the instance (`specialize` in [`QS/walk.rt`]). While copying, it also simplifies:

- It resolves methods, and computes `size_of`, `align_of` and constants of traits.
- It folds integers and booleans of up to 64 bits, and drops `x + 0`, `x - 0`, `x * 1` and `x / 1` ([`QS/builder/fold.rt`], [`QS/builder/simplify.rt`]). Signed division, remainder and right shift are not folded here.
- It knows the fields and the variant of a value that it saw constructed, what each variable holds up to the next join or loop, and the last whole store to storage.
- Of a switch on a known value, it copies only the arm that is taken.
- It sends each `return` of an inlined callee straight to the arm of the caller's `match` that it selects, if the match has at most `MAX_THREADED_ARMS` = 8 arms (`switch_after` in [`QS/walk/thread.rt`]). This removes the `Option` that an inlined `next` returns.

**The specializer's sweep.** A variable that is set only to be returned is returned at once ([`QS/sweep/tails.rt`]). Then a backward marking drops what nothing uses ([`QS/sweep/mark.rt`]). If it finds that it dropped a `Set` in a loop too soon, it goes through the outermost loop again. If it dropped a store too soon, it goes through the function again. Both are bounded by `EXACT_MARKING_ROUNDS` = 8. After 8 repeats of one loop, all variables that are set in it count as read (`read_all_set`). After 8 passes over the function, no more stores are dropped (`use_all_storage`).

*Tried:* a loop over `iter().map(..).filter(..)` becomes one loop with no call. With `--fuel 0`, the same function calls `iter`, `map`, `filter` and `next` as shared code.

## 3.2 What the specializer inlines

The numbers are in `Policy::new` ([`QS/policy.rt`]). There are two tests. The first is made right after decoding, so its sizes are in statements of the function as written. The callee has to be a *candidate* (`Policy::is_small`):

| Callee | Largest size |
|---|---|
| `inline(always)` | `INSISTENT_SIZE` = 256 |
| `inline`, or unmarked with a leading switch on the variant behind its first parameter (`sized_as`) | `marked_candidate_size` = 128 |
| Generic | `candidate_size` = 80 |
| Plain (not generic) | `plain_candidate_size` = 48 |
| `inline(never)` | Never |

The second is made at a call, once the callee is finished. The *cost* of the finished callee has to be within a limit (`Policy::largest_inlined`). The cost is its size in statements, plus an eighth of its listed operands and switch keys. Large values add to it: a quarter of the words above `FREE_WORDS` = 12 in each storage and in the largest other value (`cost_of` in [`QS/policy/inlining.rt`]). A callee is *favored* if it is marked `inline`, or if inlining it with all its callees costs at most `favored_size` = 192 and so leaves no call.

| Call site | Favored | Other |
|---|---|---|
| In a loop | `favored_size` = 192 | `loop_size` = 20 |
| Outside loops | `outside_size` = 16 | `tiny_size` = 12 |
| Caller has no loop and at most `helper_size` = 80 statements, and the callee with its callees costs at most 64 | `helped_size` = 64 | `helped_size` = 64 |

- `inline(always)` has the limit 192, except for a function of a crate below (its limits are given further down in this list).
- A finished callee is never inlined if its size is above 192, if it is still in a cycle, if it has a `black_box`, or if it has a rare operation on vectors, such as a shuffle by a vector (`cost_of`; `is_rare_work` in [`QS/policy/vectors.rt`]).
- A callee that waits is not inlined into a caller that asks for pages or threads, or the other way round (`inlinable` in [`QS/policy/inlining.rt`]).
- The limits in the table rise by 3 for each parameter, and by 12 if several returns give a result that is not a scalar, but by no more than `MOST_SAVED` = 64. They don't rise for a callee that is a member of a cycle. That one has the limit 12 outside loops (`largest_at` in [`QS/policy.rt`]).
- A plain, unmarked callee with a loop has at most `looping_size` = 16.
- If a callee starts with a switch on the variant behind its first parameter, and the caller's last store wrote a known variant there, only one arm is copied. Such a callee is inlined at any cost up to 192, and counts as 12 against the room below (`is_decided` in [`QS/walk/calls.rt`], `room_left` in [`QS/policy/inlining.rt`]).
- A plain function of a crate below has the limit 12, or 24 if marked `inline(always)`. This doesn't apply if the call is in a loop, if the caller is a small one without a loop as in the table, or if the caller is itself of a crate below. "The library's own code for it is at least as good" (`inlinable`).
- A call from outside a cycle into it is not inlined.
- A call in a loop does not count as such if the run gets from it to a stop or a return within `MAX_ROWS_TO_A_STOP` = 100 instructions (`comes_again` in [`QS/walk/calls.rt`]).
- Inlining may add `inlining_room` = 500 to one function. After that, each of its own calls still has `ROOM_PER_CALL` = 64. Callees of at most 12 do not count.

## 3.3 Fuel

*Fuel* is how much specialized code a function may have, as a multiple of its own size: `--fuel`, by default `DEFAULT_FUEL` = 1024. With 0, no function is changed. [The README](../../compiler/backend/passes/quick-specialize/README.md#fuel) explains the rules. In numbers:

- The *price* of a function is the number of its instructions, plus the terms and callees that it names, plus an eighth of its listed operands and switch keys (`price` in [`QS/policy.rt`]).
- A function of price *p* that is not generic may spend (*p* + `HEAD_START` 64) · fuel − *p* (`Policy::allowance`). Instances add nothing to that.
- If that pays for all that the function reaches, it gets all. For this test the first copy of each generic function is free, up to fuel²/4 instructions, which is 262,144 by default (`Policy::first_copies`).
- Otherwise it gets instances in the order of their rank, and calls shared code for the rest ([`QS/policy/fuel.rt`]). A call weighs 8 times as much for each loop around it, up to `MAX_WEIGHED_LOOPS` = 3, and cheap callees go first.
- `buys_exposed`, which dev sets, gives a second allowance of the same size for exposed copies, and one more for each static that the function names, by the static's own price (`open` in [`QS/policy/exposed.rt`]).

Specialization stops where the fuel ends, and where arguments nest more than `MAX_SPECIALIZED_NESTING` = 120 deep. It also stops at polymorphic recursion: if 2 of an instance's last `MAX_GROWING_CYCLE` = 32 callers are the same function at arguments that nest less deeply (`keeps_growing` in [`QS/policy/fuel/offers.rt`]). Everything below a call of shared code is also shared, and is much slower for that ([README](../../compiler/backend/passes/quick-specialize/README.md#fuel)). A function's code depends only on what it reaches, not on threads.

## 3.4 Flat operations

The generator's program is one array of 20-byte *flat operations* (`Op` in [`BE/codegen/quick/ir/src/lib.rt`]). There are 49 kinds. A *value* is the position of the operation that makes it: a word, a float or a 16-byte vector. A *variable* is read by `Get` and written by `Set`. An *object* is a piece of the frame. Control flow is `Label`, `Loop`, `Jump` and `Branch` in the same array. There is no graph of blocks.

`Backend::compile_code` in [`Q/lib.rt`] runs all steps. [`Q/from_code.rt`] reads the specializer's instructions, and [`Q/from_mir.rt`] reads MIR.

**Values.** A struct or enum of up to `LARGEST_SPLIT` = 64 bytes is a list of words, one value or variable for each ([`Q/data.rt`]). So is a vector of up to `LARGEST_VECTOR` = 128 bytes in a function that works on vectors. A larger value is in memory. It may stay where it was loaded from for `LONGEST_LOAN` = 48 instructions if nothing may write there, and is copied otherwise ([`Q/from_code/loans.rt`]).

**Copies.** A copy of up to `LONGEST_UNROLLED` = 256 bytes is written out, and a longer one calls a routine. With one side in the frame and up to 128 bytes, or both and up to 256, it becomes separate loads and stores, because a `Copy` "would keep an object in the frame from becoming variables" (`goes_in_pieces` in [`Q/data/memory.rt`]).

**Folding.** Operations are added through functions in [`Q/fold/`], which may return an older value or a cheaper operation, so each rebuild of a function folds again. The builder ([`Q/builder.rt`]) also knows what a variable holds along the only path to a place, and leaves out code that no run reaches. The main folds are these:

- [`Q/fold/arithmetic.rt`]: constants, sums into addresses, products by powers of two into shifts, and division by a constant into a product with a reciprocal.
- [`Q/fold/address.rt`]: base + index · scale + offset in one address.
- [`Q/fold/bytes.rt`], [`Q/fold/overflow.rt`]: extracting what was just inserted, extensions that change nothing, and a test for signed overflow into one comparison.
- [`Q/fold/selects.rt`], [`Q/fold/choices.rt`]: choices between constants, also those that turn a tag into a variant's number.
- [`Q/fold/weaves.rt`]: a vector built from the bytes of one or two others into one shuffle or unpack (`MOST_STEPS` = 16).

**Calls** follow [section 2.5](builds.md#25-the-calling-convention-and-shared-code) ([`Q/calls.rt`]). A constant or a symbol's address that was made more than `NEARBY` = 4 operations before a call is made again for it ([`Q/calls/renewing.rt`]).

**Operations on vector types** ([`Q/lanes.rt`]). The quick way does one operation on all integer lanes of 16 bytes, or on each half of 32 (`is_quick` in [`Q/lanes/tasks.rt`]). The slow way halves longer vectors ([`Q/lanes/halving.rt`]), treats 8 bytes as half of 16 ([`Q/lanes/doubling.rt`]), and otherwise writes scalar code for each lane ([`Q/lanes/slow.rt`]). No 32-byte registers are used.

## 3.5 Improving the flat code

For the specializer's code, the steps run in this order (`compile_code_once` in [`Q/lib.rt`]). All but the first three are started by `finish`, in the same file. A function that is read from MIR has no Shorten and no Unroll (`compile_once`).

| Step | Where | What it does | Bounds |
|---|---|---|---|
| Shorten | [`Q/improve/shortcut.rt`] | A jump to a jump goes to the end. A branch over a jump is turned around | |
| Unroll | [`Q/improve/unroll.rt`] | Writes out all turns of an innermost loop with a known count (a *turn* is one iteration) | `MAX_UNROLLED_TESTS`† = 17 tests of the counter, `MAX_UNROLLED_OPERATIONS`† = 1024. The counter is set at most `MAX_STEPS_TO_A_COUNTER`† = 32 operations before the loop. All unrolling moves at most `MAX_UNROLLING_MOVES`† = 32 times the function. Loops that only move lanes of vectors may have up to `MORE_MOVES_FOR_LANES` = 224 times more (`Budget::pays`) |
| Promote | [`Q/promote.rt`] | Moves objects into variables, by building the function again | `MAX_FLAT_PROMOTED_BYTES` = 256 |
| Recall | [`Q/improve/recall.rt`] | Uses again an earlier load of the same address, or in some cases the stored value. Drops branches that an earlier test decides. Joins loads of adjacent bytes into one ([`Q/improve/recall/merge.rt`]) | `MAX_RECALLED_STEPS`† = 32 operations back, `MAX_MERGED_STEPS` = 64 for bytes |
| Decide | [`Q/improve/decide.rt`] | Replaces code that depends only on how two values compare. It may run again after Thread, followed by one more build (`Steering::run` in [`Q/improve.rt`]) | `MAX_DECIDED_SPAN`† = 128, `DECIDING_TRIES`† = 3, `MAX_STEPS_TO_A_SECOND_TEST`† = 8 |
| Thread | [`Q/improve/thread.rt`] | Drops branches to `Unreachable` ([`Q/improve/dead_ends.rt`]). Then sends a run around tests that a known `Set` decides | `MAX_WAY_STEPS` = 48 operations followed, `MAX_WAY_COPIES` = 32 repeated |
| Pick | [`Q/improve/thread/picks.rt`] | Turns branches that only choose a variable's value into `Select`, which becomes `cmov` | `MAX_PICK_STEPS` = 192, `MAX_PICK_TESTS` = 8, `MAX_PICK_COPIES` = 4 operations that may run for nothing |
| Dispatch | [`Q/dispatch.rt`] | Puts a binary search or a table before a long chain of tests | From `FEWEST_SEARCHED_KEYS`† = 8 keys. An arm with at least `FEWEST_SHARED_KEYS`† = 4 keys is searched too |

**Promotion** makes locals eligible for registers. An object qualifies if its address is used only as the base of loads and stores at constant offsets inside it. Passing the address to a call, storing it, or indexing with a variable keeps the object in memory. A promoted object gets one variable for each 8 bytes, or a float or vector variable where the accesses have that form.

**Unrolling** happens only for the specializer's code. The turns are written before the loop, and the next build folds each test. It is tried again after promotion, when a count may show (`unroll_again` in [`Q/lib.rt`]). A function that was unrolled is built up to `BUILDS_AFTER_UNROLLING`† = 4 times, and one that is read from MIR up to 3 times.

**Recall** looks for repeated loads and for branches that an earlier test decides, but only in a function with a loop or with at most `MAX_RECALLED_WITHOUT_LOOP` = 128 operations (`repays`; the README mentions only the loop). The search ends at a join, another store, a call, an atomic operation or a barrier. The joining of byte loads runs in every function.

**Rebuilding.** Threading makes code known that the builder can fold, so the function is built once more if it is small enough: `ALWAYS_REBUILT` = 150 operations, plus `REBUILT_PER_WAY` = 60 for each new path ([`Q/improve.rt`]). Each operand also has to be made on every path to its use, which [`Q/improve/available.rt`] checks up to `MAX_STEPS_UP` = 256 joins back.

**Plans and checks.** Decide, thread, pick and dispatch each search in one file, and a separate `check.rt` decides whether the change is made. *Our reading:* so a search may use any heuristic without a proof about it.

**Jump tables.** MIR's `switch` arrives as a chain of equality tests. A long chain gets a binary search before it ([`Q/dispatch/plan.rt`], derived from LLVM's LowerSwitch). A part of the keys becomes a table if it has at least 8 keys, its span is below `MAX_JUMP_TABLE_KEYS` = 256 and below 2.5 times the number of keys, and its last key is below 2^31 (`dense`, in the same file). The table is code: a row of 5-byte jumps that is entered at `index` · 5 ([`Q/emit/tables.rt`]; `enter_table` in [`Q/encode/control.rt`]). [Section 9.4](examples.md#94-a-match-with-a-jump-table) shows one. *Tried:* if each of ten dense arms only gives a constant, there is no table. Picking runs first, and turns eight of the tests into a `setcc` and seven `cmov`s in a row.

## 3.6 Sweep and allocation

**The sweep** ([`Q/sweep.rt`]) is one pass backward. It drops dead operations and `Set`s, shortens jumps, and gives each value and variable a *life*: its last use and a *weight*. A use weighs 8 to the power of the loops around it, up to 6 loops. A value that is put in a variable is computed in the variable's place where nothing reads the variable in between (`goes_straight`). What is live around a loop lives to the loop's end, which takes repeated rounds to find. After `EXACT_SWEEPING_ROUNDS`† = 6 it takes more to be live than is, so that it ends sooner.

**The allocator** ([`Q/allocate.rt`]) is a linear scan forward. "A life has one register or none for all of its length": live ranges are not split.

| Registers | Use |
|---|---|
| `rcx rdx rsi rdi r8 r9 r10` | Overwritten by calls (`LOST_WORDS`), taken first |
| `rbx rbp r12 r13` | Kept by calls (`KEPT_WORDS`) |
| `xmm0`–`xmm13` | Floats and vectors, all overwritten by calls |
| `rax r11 xmm14 xmm15` | Scratch for the emitter, never allocated |
| `rsp r14 r15` | Frame, distance to the thread locals, stack limit |

- **Hints** (`choose`). In order: the register in which a value arrives, the register in which it leaves (`Outgoing`), that of the variable it is copied to or from, and that of its first operand. Otherwise the lowest free register that calls overwrite.
- **Advice** ([`Q/allocate/advice.rt`]). Before the scan, the lives that cross a call are ranked by weight over the square root of their length, and the four kept registers are shared out in that order. A life of weight 2 or less (`LIGHT`) gets only a register that a life of higher rank also has.
- **Crossing a call** (`lost_registers`). A life that crosses a call gets a kept register. If none is free, it may have an overwritten one and be loaded again after each call, provided that its weight is above the cost of the loads (`is_worth_reloading`, at most 8 calls). It may also if it crosses at most 4 calls, all rare, and no register that is already saved is free. A call that a jump passes over counts as an eighth ([`Q/allocate/survey.rt`], `RARE` = 3 halvings).
- **Eviction.** With no register free, the life with the least weight for its length, weight · 2^16 / (length + 8), goes to the frame, whether that is a holder or the new one (`evict`).
- **Saves** ([`Q/allocate/saving.rt`]). A life that is loaded again is stored either at each write or before each call, whichever is rarer.
- **Slots** ([`Q/allocate/slots.rt`], derived from regalloc2). A *slot* is a place in the frame for a value without a register. It has 8 bytes, or 16 for a float or a vector. It is used again only if its last life ended before the latest call, and `MAX_SLOTS_TRIED` = 8 are looked at.
- **Objects** ([`Q/allocate/objects.rt`]). Nested scopes share bytes as a stack does. The frame is aligned to 16, so an object with an alignment of 32 or more needs padding if it stays in memory. If it has at most 256 bytes and an alignment of 32 or 64, it may become variables. If it doesn't, the function is read a second time, with padding. Any other such object is padded at once (`pads` in [`Q/data.rt`], `is_padded` in [`Q/fold/storage.rt`]).
- Constants and frame addresses get no register, and are made at each use.

## 3.7 Emitter and encoder

The emitter ([`Q/emit.rt`]) makes one pass forward. It picks each instruction's form by where each operand is: register, slot, constant or frame address.

- Addition into another register is a `lea`. A product by 3, 5 or 9 is a `lea` too (`binary` in [`Q/emit/words.rt`]).
- An operand in a slot is used from memory. A constant is an immediate if it fits 32 bits. A comparison with zero is a `test`.
- The high and low halves of a product come from one `mul` ([`Q/emit/products.rt`]).
- A pointer that lives in a slot stays in `rax` from one access to the next ([`Q/emit/pointers.rt`]).
- A set of moves for a call is ordered so that nothing is overwritten. Cycles use `xchg`, or `xmm15` for floats (`make_moves` in [`Q/emit/moves.rt`]).
- A jump back to a loop that starts with a test repeats the test, if at most 15 operations come between the loop's start and the test, and all of them are reads, loads or simple arithmetic (`has_head` in [`Q/emit/turns.rt`]). Such a loop has one taken branch for each turn.

**Frame** ([`Q/emit/frame.rt`]). The *stack test* compares `rsp` with the limit in `r15`. A function without a frame and without calls that return has none. A frame of up to `MAX_FRAME_TESTED_LATE` = 3072 bytes is taken and then tested, or tested just before its calls if no run goes on after them. A larger frame is tested before it is taken. A call that no run returns from is a jump if there is no frame. Other calls before a return stay calls: dev has no general tail call (*tried*).

**Encoder** ([`Q/encode.rt`]). Jumps are kept apart from the bytes until the end. Then the files in [`Q/encode/`] do this:

1. [`Q/encode/outline.rt`] moves a stretch of code to the end of the function if one jump goes over it and it ends where no run goes on, such as a panic, or if no run falls into it. The branch over it is turned around. No profile or estimate of frequency is used.
2. [`Q/encode/routes.rt`] drops a jump that only follows another jump, and sends what came to it on.
3. [`Q/encode/finish.rt`] gives each jump 0, 2, 5 or 6 bytes (`size_of`). It is one pass that takes the jumps between a forward jump and its target to be 6 bytes long, so some jumps are longer than they need to be.

*Tried:* in a function with two failed checks that panic, both panics move behind the `ret` and are written as jumps, and the function has no frame.

## 3.8 What dev does not do

None of the files in `Q/` or `QS/` has these. We tried those marked with a star.

| Missing | Effect |
|---|---|
| Common subexpressions other than loads* | `x * y` written twice is computed twice |
| Loop-invariant code motion* | `x * y` in a loop is computed on each turn |
| Sinking of a value to its use* | A quotient that one arm reads is computed before the branch |
| Making a call through a known pointer or table direct* | A `&dyn` made from a local struct in the same function is still called through its table |
| Live range splitting | A life that loses its register has none anywhere |
| Allocating `rax`* | Many functions end with `mov rax, reg` |
| Vectorizing, 32-byte registers | Scalar loops stay scalar |
| Partial unrolling | Only short loops of known count are written out |
| Instruction scheduling, block order by frequency | Code stays in source order but for outlining |

**Why.** The sources give one general reason: the generator "aims at good code for little build time" ([README](../../compiler/backend/codegen/quick/README.md)), and the specializer "does little else, so that this usually costs about as much as copying the code". They give no reason for each missing item. *Our reading:* each step is a few passes over one array with bounded searches, so time grows about as code size does, and most missing items would need a graph of blocks or another analysis.

Tests such as `tests/corpus` in both crates set floors on what is changed.

## 3.9 Other limits of dev

| Constant | Value | What happens past it |
|---|---|---|
| `MAX_SPECIALIZED_LABELS`, `MAX_SPECIALIZED_COROUTINE_BYTES` | 4096, 2^22 | The coroutine stays shared |
| `MAX_TAG_TESTS`† | 2^17 | A body of at least 4096 bytes with more reads of variants times gapped tags stays as written |
| `FUEL_SURVEY_BITS`, `MAX_SURVEYED_PRICE` | 4, 2^17 | A look at what a callee reaches ends at 16 times the fuel, or at the larger of 2^17 and twice the fuel if that is less |
| `MAX_EVALUATION_DEPTH`, `MAX_EVALUATION_STEPS` | 128, 2^14 | A type term is not evaluated |
| `MAX_EXPOSED_TURNS`, `MAX_EXPOSED_STATIC_PARTS` | 2, 4096 | Exposed callees stay shared |
| `MAX_MOVED_EXITS` | 256 | The specializer does not forward a block's exits |
| `SWEEPING_ROUNDS`† | 32 | Bounds the work of the sweep, as passes over the code |
| `MAX_OPERATIONS_WITH_TAG_CHAINS`†, `SHORT_TAG_CHAIN`† | 2^19, 256 | Declined, if both are passed |
| `MAX_COUNTED_SAVES`† | 9 | No more calls are counted when a save is priced |
| `MAX_CHANGES_KEPT` | 256 | The builder forgets what older variables held |
| `MAX_PADDED` ([`Q/fold/storage.rt`]) | 2^24 | Bounds the size of storage with a large alignment |

[`BE/codegen/quick/ir/src/lib.rt`]: ../../compiler/backend/codegen/quick/ir/src/lib.rt
[`Q/allocate.rt`]: ../../compiler/backend/codegen/quick/src/allocate.rt
[`Q/allocate/advice.rt`]: ../../compiler/backend/codegen/quick/src/allocate/advice.rt
[`Q/allocate/objects.rt`]: ../../compiler/backend/codegen/quick/src/allocate/objects.rt
[`Q/allocate/saving.rt`]: ../../compiler/backend/codegen/quick/src/allocate/saving.rt
[`Q/allocate/slots.rt`]: ../../compiler/backend/codegen/quick/src/allocate/slots.rt
[`Q/allocate/survey.rt`]: ../../compiler/backend/codegen/quick/src/allocate/survey.rt
[`Q/builder.rt`]: ../../compiler/backend/codegen/quick/src/builder.rt
[`Q/calls.rt`]: ../../compiler/backend/codegen/quick/src/calls.rt
[`Q/calls/renewing.rt`]: ../../compiler/backend/codegen/quick/src/calls/renewing.rt
[`Q/data.rt`]: ../../compiler/backend/codegen/quick/src/data.rt
[`Q/data/memory.rt`]: ../../compiler/backend/codegen/quick/src/data/memory.rt
[`Q/dispatch.rt`]: ../../compiler/backend/codegen/quick/src/dispatch.rt
[`Q/dispatch/plan.rt`]: ../../compiler/backend/codegen/quick/src/dispatch/plan.rt
[`Q/emit.rt`]: ../../compiler/backend/codegen/quick/src/emit.rt
[`Q/emit/frame.rt`]: ../../compiler/backend/codegen/quick/src/emit/frame.rt
[`Q/emit/moves.rt`]: ../../compiler/backend/codegen/quick/src/emit/moves.rt
[`Q/emit/pointers.rt`]: ../../compiler/backend/codegen/quick/src/emit/pointers.rt
[`Q/emit/products.rt`]: ../../compiler/backend/codegen/quick/src/emit/products.rt
[`Q/emit/tables.rt`]: ../../compiler/backend/codegen/quick/src/emit/tables.rt
[`Q/emit/turns.rt`]: ../../compiler/backend/codegen/quick/src/emit/turns.rt
[`Q/emit/words.rt`]: ../../compiler/backend/codegen/quick/src/emit/words.rt
[`Q/encode.rt`]: ../../compiler/backend/codegen/quick/src/encode.rt
[`Q/encode/`]: ../../compiler/backend/codegen/quick/src/encode/
[`Q/encode/control.rt`]: ../../compiler/backend/codegen/quick/src/encode/control.rt
[`Q/encode/finish.rt`]: ../../compiler/backend/codegen/quick/src/encode/finish.rt
[`Q/encode/outline.rt`]: ../../compiler/backend/codegen/quick/src/encode/outline.rt
[`Q/encode/routes.rt`]: ../../compiler/backend/codegen/quick/src/encode/routes.rt
[`Q/fold/`]: ../../compiler/backend/codegen/quick/src/fold/
[`Q/fold/address.rt`]: ../../compiler/backend/codegen/quick/src/fold/address.rt
[`Q/fold/arithmetic.rt`]: ../../compiler/backend/codegen/quick/src/fold/arithmetic.rt
[`Q/fold/bytes.rt`]: ../../compiler/backend/codegen/quick/src/fold/bytes.rt
[`Q/fold/choices.rt`]: ../../compiler/backend/codegen/quick/src/fold/choices.rt
[`Q/fold/overflow.rt`]: ../../compiler/backend/codegen/quick/src/fold/overflow.rt
[`Q/fold/selects.rt`]: ../../compiler/backend/codegen/quick/src/fold/selects.rt
[`Q/fold/storage.rt`]: ../../compiler/backend/codegen/quick/src/fold/storage.rt
[`Q/fold/weaves.rt`]: ../../compiler/backend/codegen/quick/src/fold/weaves.rt
[`Q/from_code.rt`]: ../../compiler/backend/codegen/quick/src/from_code.rt
[`Q/from_code/loans.rt`]: ../../compiler/backend/codegen/quick/src/from_code/loans.rt
[`Q/from_mir.rt`]: ../../compiler/backend/codegen/quick/src/from_mir.rt
[`Q/improve.rt`]: ../../compiler/backend/codegen/quick/src/improve.rt
[`Q/improve/available.rt`]: ../../compiler/backend/codegen/quick/src/improve/available.rt
[`Q/improve/dead_ends.rt`]: ../../compiler/backend/codegen/quick/src/improve/dead_ends.rt
[`Q/improve/decide.rt`]: ../../compiler/backend/codegen/quick/src/improve/decide.rt
[`Q/improve/recall.rt`]: ../../compiler/backend/codegen/quick/src/improve/recall.rt
[`Q/improve/recall/merge.rt`]: ../../compiler/backend/codegen/quick/src/improve/recall/merge.rt
[`Q/improve/shortcut.rt`]: ../../compiler/backend/codegen/quick/src/improve/shortcut.rt
[`Q/improve/thread.rt`]: ../../compiler/backend/codegen/quick/src/improve/thread.rt
[`Q/improve/thread/picks.rt`]: ../../compiler/backend/codegen/quick/src/improve/thread/picks.rt
[`Q/improve/unroll.rt`]: ../../compiler/backend/codegen/quick/src/improve/unroll.rt
[`Q/lanes.rt`]: ../../compiler/backend/codegen/quick/src/lanes.rt
[`Q/lanes/doubling.rt`]: ../../compiler/backend/codegen/quick/src/lanes/doubling.rt
[`Q/lanes/halving.rt`]: ../../compiler/backend/codegen/quick/src/lanes/halving.rt
[`Q/lanes/slow.rt`]: ../../compiler/backend/codegen/quick/src/lanes/slow.rt
[`Q/lanes/tasks.rt`]: ../../compiler/backend/codegen/quick/src/lanes/tasks.rt
[`Q/lib.rt`]: ../../compiler/backend/codegen/quick/src/lib.rt
[`Q/promote.rt`]: ../../compiler/backend/codegen/quick/src/promote.rt
[`Q/sweep.rt`]: ../../compiler/backend/codegen/quick/src/sweep.rt
[`QS/builder/fold.rt`]: ../../compiler/backend/passes/quick-specialize/src/builder/fold.rt
[`QS/builder/simplify.rt`]: ../../compiler/backend/passes/quick-specialize/src/builder/simplify.rt
[`QS/code.rt`]: ../../compiler/backend/passes/quick-specialize/src/code.rt
[`QS/finish.rt`]: ../../compiler/backend/passes/quick-specialize/src/finish.rt
[`QS/finish/cycles.rt`]: ../../compiler/backend/passes/quick-specialize/src/finish/cycles.rt
[`QS/finish/guards.rt`]: ../../compiler/backend/passes/quick-specialize/src/finish/guards.rt
[`QS/policy.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy.rt
[`QS/policy/exposed.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/exposed.rt
[`QS/policy/fuel.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/fuel.rt
[`QS/policy/fuel/offers.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/fuel/offers.rt
[`QS/policy/inlining.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/inlining.rt
[`QS/policy/vectors.rt`]: ../../compiler/backend/passes/quick-specialize/src/policy/vectors.rt
[`QS/sweep/mark.rt`]: ../../compiler/backend/passes/quick-specialize/src/sweep/mark.rt
[`QS/sweep/tails.rt`]: ../../compiler/backend/passes/quick-specialize/src/sweep/tails.rt
[`QS/walk.rt`]: ../../compiler/backend/passes/quick-specialize/src/walk.rt
[`QS/walk/calls.rt`]: ../../compiler/backend/passes/quick-specialize/src/walk/calls.rt
[`QS/walk/thread.rt`]: ../../compiler/backend/passes/quick-specialize/src/walk/thread.rt
[`compiler/limits/src/flat.rt`]: ../../compiler/limits/src/flat.rt
