# 6. O3's back end

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

This section starts with the last version of Mid, and ends with one function's bytes and relocations.

## 6.1 Steps, and what is trusted

`run_once` in [`OPT/passes/src/lib.rt`] calls `select` and `allocate` in [`OPT/passes/src/back.rt`]. `emit` in [`OPT/emit/src/lib.rt`] does the rest. A *search* is code whose answer isn't trusted. [Section 7.4](proofs.md#74-the-checks) says what happens when a check refuses it.

| Step | Where | Trust |
|---|---|---|
| Addresses computed again at each call that passes them | [`OPT/passes/src/addresses.rt`] | Proved |
| Instruction selection | [`OPT/passes/select_base/src/lib.rt`], [`OPT/x86/select/src/lib.rt`] | Proved. Its liveness is searched, then checked |
| Drop repeated compares | [`OPT/x86/select/src/flags.rt`] | Proved |
| Join pairs of 128-bit instructions (*doubling*) | [`OPT/x86/double/src/lib.rt`] | Search, then `check::holds` |
| Register allocation | [`OPT/passes/alloc/src/lib.rt`] | Search |
| Slot order, saves, second base | [`OPT/x86/layout/src/apart.rt`], [`OPT/x86/layout/src/saves.rt`], [`OPT/x86/layout/src/base.rt`] | Search |
| Tail sharing | [`OPT/passes/tails/src/lib.rt`] | Search |
| Check of all from allocation to here | [`OPT/passes/share/src/lib.rt`], [`OPT/passes/check_alloc/src/lib.rt`] | The check |
| Shorter forms | [`OPT/x86/select/src/shorter.rt`] | Proved |
| Block order, frame, jumps | [`OPT/passes/order/src/order.rt`], [`OPT/x86/layout/src/lib.rt`] | The order is a search, checked by `fits`; [`OPT/x86/layout/src/verify.rt`] checks labels |
| Late frame, pushes, use of the second base | [`OPT/emit/src/delay.rt`], [`OPT/emit/src/stack.rt`], [`OPT/emit/src/base.rt`] | Search, then `is_right` and `are_right` |
| Bytes | [`OPT/x86/assemble/src/lib.rt`] | Sizes are searched; writing checks each |

The first step undoes a part of `simplify`, which computes each address once. "Keeping that across calls takes a callee-saved register or a spill, and either costs more than a `lea`" (`recompute` in [`OPT/passes/src/addresses.rt`]).

## 6.2 Low

*Low* ([`OPT/ir/low/src/lib.rt`]) is a control-flow graph over a processor's own operations. Like Mid, it is not SSA. The same type serves before and after allocation.

- An instruction (`Inst`) is an `Op` of the processor, a `Move` of a whole register, a `Call`, a `Havoc` (the register gets any value; no code), or the `Address` of a symbol.
- A block ends in a `Term`: `Jmp`, `Jcc`, `JccEither` (branch if one of two conditions holds, which float equality needs), `Table` (jump table), `Ret` or `Trap`.
- A location (`Loc`) is a general register, a vector register, or a word of incoming or outgoing arguments on the stack.
- For x86-64, numbers below 16 are the processor's registers and numbers from `FIRST_VIRTUAL` = 32 are *virtual registers*. After allocation, a number from 32 on is a slot, a place in the frame for a spilled value ([`OPT/x86/low/src/lib.rt`]).

## 6.3 Instruction selection

`select` in [`OPT/passes/select_base/src/lib.rt`] goes through each block backwards. So an instruction may absorb an earlier one. The earlier one is then dropped if nothing else reads it (`live::is_needed`). There is no cost model over patterns: each rule is code that tests its own conditions (our reading). The walk is generic. The rules are in [`OPT/x86/select/src/rules.rt`], which implements the traits of [`OPT/passes/select_base/src/chip.rt`].

`sole_def` in [`OPT/passes/select_base/src/defs.rt`] finds the definition to absorb. It looks back at most `MAX_WINDOW` = 24 instructions in the same block, and only where the reader is the only one. Other functions there check that the operands, and memory if it is read, have not changed in between.

| Group | What is selected | Where |
|---|---|---|
| Memory operands | A load folds into its reader if that is the only one, the load is wide enough, and no store or call lies between. Load, operation and store to one address become one instruction for add, sub, and, or, xor | `rm_operand` in [`OPT/x86/select/src/operand.rt`], `update` in [`OPT/x86/select/src/memory.rt`] |
| Addressing | Mid's addresses already have base, scaled index and offset. Sums and small shifts become `lea` where that saves a copy or absorbs another instruction | [`OPT/x86/select/src/ints/lea.rt`] |
| Compare fusion | A test is selected together with the branch, `setcc` or `cmov` that reads it. A comparison with 0 becomes `test`; a single-bit test may become `bt` | `compare` in [`OPT/x86/select/src/compare.rt`], [`OPT/x86/select/src/ints/one_bit.rt`] |
| Compare width | A comparison is made at the width of a load or extension that feeds it. 16-bit compares with a constant above `MAX_SHORT` = 0x7F are avoided, since the longer constant "stalls the decoder" | `narrowest` in [`OPT/x86/select/src/compare.rt`] |
| Carries and overflow | Checked arithmetic reads the operation's own flags. Wide sums become `add`/`adc` and `sub`/`sbb`, and comparisons on two keys become `cmp`/`sbb` | [`OPT/x86/select/src/ints/overflow.rt`], [`OPT/x86/select/src/ints/carry.rt`], [`OPT/x86/select/src/ints/keys.rt`] |
| x86-64-v3 forms | `shlx`, `shrx`, `sarx`, `rorx`, `mulx`, `andn`, `blsr`, `pdep`, `pext`, `tzcnt`, `lzcnt`, fused multiply-add | [`OPT/x86/select/src/ints/bits.rt`], [`OPT/x86/select/src/vectors/float.rt`] |
| Two words at once | Two neighbouring Mid instructions may be selected as one *joint*, such as a product with its high half | [`OPT/passes/select_base/src/pairs.rt`], `Joins` in [`OPT/x86/select/src/rules.rt`] |

x86's two-operand form is written as a `Move` to the destination and then the operation. The allocator removes most of these moves by putting both in one register.

**Flag reuse.** After selection, `drop_redundant_compares` in [`OPT/x86/select/src/flags.rt`] walks the blocks in reverse postorder with the known state of the flags. It drops a `cmp`, `test` or `bt` whose answer the flags already have. A block with one predecessor starts with that predecessor's state, and any other starts with none. `wants_swap` in [`OPT/x86/select/src/compare.rt`] helps: it orders the operands of a comparison so that a `sub` or `add` at most `MAX_DISTANCE` = 4 instructions away can serve it.

*Tried:* `if x < limit { n += 1 }` over a slice became `cmp dword ptr [rdi + 4*rcx], edx` and `adc rax, 0` in the scalar loop: a folded load, a fused comparison and a carry in place of a branch.

With a profile, selection may run twice: if a jump table has a case that ran nearly as often as the table, that case gets a test before the table, and the function is selected again (`select_by_counts` in [`OPT/passes/src/lib.rt`]).

## 6.4 Doubling to 256 bits

Selection keeps two of Mid's words in one 128-bit register and writes most vector code at that width. `double` in [`OPT/x86/double/src/lib.rt`] joins two 128-bit instructions that do the same into one 256-bit instruction.

- [`OPT/x86/double/src/find.rt`] looks for partners less than `DISTANCE_LIMIT` = 24 instructions apart, and follows operands and readers from each pair, in `ROUNDS` = 4 rounds.
- A block starts the search with `MIN_STORES` = 4 vector stores. Else it needs `MIN_FOR_CALL` = 24 vector operations for each call; without calls, one in a loop and `MIN_STRAIGHT` = 12 outside. Fewer "do not pay for the `vzeroupper` and the wider moves".
- [`OPT/x86/double/src/weigh.rt`] counts `SAVED` = 2 for each instruction that goes (`SAVED_SLOW` = 10 for a division or root) against `ACROSS` = 4 for each move between halves, with more weight in loops. Losing groups are taken apart.
- `check::holds` compares the result with the original. If it refuses, the function stays as it was.

`is_mostly_scalar` in [`OPT/passes/src/back.rt`] skips the pass for functions that mostly compute on single floats and call. If the only 256-bit instruction is a broadcast or a byte test, `select` in the same file selects again without it, since every float would otherwise be moved and spilled as 32 bytes.

## 6.5 Register allocation

[`OPT/passes/alloc`] is a priority allocator over whole live ranges, with splitting by regions. It never evicts: once a register is given in a round, it stays. The files named below without a folder are in [`OPT/passes/alloc/src/`].

13 general registers are free for values: 16 less `rsp`, `r14` (distance to the thread locals) and `r15` (the stack's limit), and one fewer if `rbp` is the second base ([section 6.6](#66-the-frames-layout)). Of these, `rbx`, `rbp`, `r12` and `r13` are kept by calls (`KEPT` in [`OPT/x86/convention/src/lib.rt`]). All 16 vector registers are free, and a called function keeps none of them.

The input has fixed registers where the calling convention or an instruction needs them (`cl` for a shift, `rdx:rax` for a division). Selection also copies each callee-saved register to a virtual register at the entry and back at each return. So saving one is only the spill of an ordinary value.

**Preparation**

1. *Moves on edges* (`sink` in [`OPT/passes/alloc/src/edges.rt`]). A move or constant that only one successor reads goes to the block on that edge. In loops, some moves of arguments go back after the instruction that needed them.
2. *Live ranges* ([`OPT/passes/alloc/src/liveness.rt`]). Instruction *i* has the points 2*i* (reads) and 2*i*+1 (writes). Each register's ranges are found by walking back from its uses. Unread moves, constants and flag results are dropped here.
3. *Coalescing* ([`OPT/passes/alloc/src/coalesce.rt`], adapted from LLVM's `LiveInterval`). The two sides of a move join in one *bundle* if they never hold different values at once. Deep loops come first.
4. *Constants* ([`OPT/passes/alloc/src/constants.rt`]). A bundle with a single write that sets a constant never gets a slot: it is set again before each read. That is the only rematerialization in the allocator; it doesn't recompute addresses or loads.
5. *Costs and hints* ([`OPT/passes/alloc/src/costs.rt`]). A bundle's spill cost is the sum over its accesses of the block's frequency, once where the operand can be a memory operand or a constant, else twice. A *hint* is a fixed register on the other side of a move.

**Frequencies.** Without a profile, [`OPT/passes/alloc/src/regions.rt`] guesses. The entry has `ENTRY_FREQUENCY` = 2^12, and each loop multiplies by 8, up to `LEVELS` = 6 deep ([`OPT/passes/alloc/src/order.rt`]). An arm that must call is halved `RARE` = 4 times if it has at most `MAX_RARE_BLOCKS` = 40 blocks and no loop, and if the other arm need not call. It is halved only once if a loop takes it for a word that is not 0 or for a tag of 1. An arm with at most a quarter of the other's blocks (`MAIN_PATH_BLOCKS` = 4) is halved up to `SMALL` = 2 times (`odds`). The source calls these four constants guesses. An arm that traps is halved 12 times. If a profile has counts for every block, they replace the guess (`take_counts`).

**Assignment.** `search` runs up to `MAX_ROUNDS` = 12 rounds ([`OPT/passes/alloc/src/lib.rt`]). In each round, `Queue::registers` in [`OPT/passes/alloc/src/assign.rt`] takes the bundles in falling order of

    1 + min(cost, MAX_COST) / (length + LENGTH_BIAS)

with `LENGTH_BIAS` = 256, "so that a short bundle does not come first by its length alone". Bundles that hold a caller's callee-saved value come last. For each bundle, `place_or_split`

1. finds the registers that are free over its whole length;
2. takes a hinted one if it can, else one that no other bundle hints at, caller-saved first (`choose`);
3. takes a callee-saved register that nothing uses yet only if the bundle costs more than `SAVE_COST` = 4 times its save and restore. If only such registers are free, it first tries a split that costs less than the save;
4. else spills the bundle and tries to split it.

**Splitting.** [`OPT/passes/alloc/src/splitter.rt`] splits a bundle over *regions* ([`OPT/passes/alloc/src/regions.rt`]): loops, what follows them, and arms and joins that call or loop, as a tree that follows the dominators. In each region the bundle is in one register or in its slot, and moves between them stand at the region's *doors*. For each candidate register, [`OPT/passes/alloc/src/prices.rt`] finds the cheapest choice in one pass up the tree. It prices two ways to keep the slot current: a store after each write, or one store where the register is left. A split is accepted if it costs less than 7/8 of keeping the value in its slot.

After the first round, [`OPT/passes/alloc/src/clusters.rt`] looks at what was spilled. A *cluster* is a run of accesses to one bundle in a block, with no call and no gap over `MAX_GAP` = 32 instructions. It asks for a register for its own length, in the same queue.

**Slots and rewriting.** `Queue::slots` packs spilled bundles into slots, so that bundles never live at once share one. [`OPT/passes/alloc/src/rewrite.rt`] then writes the result. A spilled operand becomes a memory operand where the instruction allows it (`Machine::fold`). Otherwise the value is loaded into a register that is free there, and later reads in the block and the blocks after it use that register if all predecessors agree. If no register is free, one is reserved around that point and the next round starts. From `LOCAL_ROUNDS` = 6 on, reservations hold for the whole function ([`OPT/passes/alloc/src/rewrite/registers.rt`]).

Last, [`OPT/passes/alloc/src/sweep.rt`] goes once through the result with value numbers for registers and `CELLS` = 16 stack words ([`OPT/passes/alloc/src/sweep/values.rt`]). It drops moves, loads, constants and stores that repeat what is known.

**The check.** [`OPT/passes/check_alloc/src/lib.rt`] runs each block of the function before and after allocation in step, on symbolic values (`walk` in [`OPT/passes/check_alloc/src/walk.rt`]). For each block's start it finds equations between virtual registers and locations, and then checks that each block preserves them. Moves and constants may be added or dropped, and so may the lines that set the second base (`step_if_base`). An operation whose result nobody reads may be dropped (`unused`). Every other instruction must match its partner. It runs after slots are renamed, the base is set and tails are shared, so those searches need no check of their own.

## 6.6 The frame's layout

After allocation, the crate [`OPT/x86/layout`] makes these choices:

- **Slot order.** `by_use` in [`OPT/x86/layout/src/apart.rt`] gives the most used slots the lowest numbers, so that more accesses fit an 8-bit offset. `spread` moves a slot that is loaded soon after a store exactly 1024 bytes away, since "some processors are slow" there.
- **Saves.** `raise` in [`OPT/x86/layout/src/saves.rt`] puts the slots of callee-saved registers at the top of the frame, and `gather` moves their stores to the start of a block and their loads to the end of a returning one, "so that emission can push and pop".
- **Second base.** A byte reaches only 128 bytes up from `rsp`. If the stack objects and outgoing arguments take `FEWEST_BYTES` = 192 bytes, the function has `FEWEST_LINES` = 300 instructions, and at least 1 in `RAREST` = 14 of them (by weight) uses the frame or calls, `rbp` is kept out of allocation and set to the middle of the most used words out of reach ([`OPT/x86/layout/src/base.rt`]). Each access near it saves 3 bytes.
- **Upper halves.** `vzeroupper` is written only before calls and returns where the upper halves may be in use ([`OPT/x86/layout/src/uppers.rt`]).

`rsp` does not move in the body, except where the frame is made and unmade. From `rsp` up lie the outgoing arguments, the area, the vector slots and the other slots ([`OPT/x86/layout/src/frame.rt`]). If 256-bit instructions are used, all vector slots have 32 bytes, and `rsp` may first be lowered to a multiple of 64.

## 6.7 Tail sharing and shorter forms

Blocks that end in the same instructions and go to the same places jump to one copy of them ([`OPT/passes/tails/src/search.rt`], adapted from LLVM's `BranchFolding`). Outside loops one instruction is enough (`MIN_LINES`), in loops 4 (`MIN_LOOP_LINES`), unless two whole blocks are equal. A return counts as two, since it also gives back the frame, and a conditional branch as one. A block that is rare within its loop counts as outside it (`LOOP_DEPTH`). Two equal branches with nothing in common before them stay apart in loops, because "each is predicted by its own comparison". The pass runs after allocation, so only instructions with the same registers match (our reading). If the check refuses the shared form, `share_and_check` in [`OPT/passes/share/src/lib.rt`] checks the unshared one, unless the check ran out of room.

Then `shorten` in [`OPT/x86/select/src/shorter.rt`] writes `xor r32, r32` for `mov r, 0`, where nothing reads any flag later. For an addition of 1 or −1 it writes `inc` or `dec`. These leave the carry flag as it was, so nothing may read that flag later. Additions of 16 bits stay (`shorter`, `counted`).

## 6.8 Block order and jumps

`search` in [`OPT/passes/order/src/order.rt`] joins blocks into chains, each falling into the next, from the highest rank down. Blocks that only trap are *cold* and have rank 0. Other ranks rise with loop depth, and by one more where a path is *likely*. An edge is thought unlikely (`is_rare`) if it alone returns, or if it is taken for two equal numbers or for a value that is seldom seen, with some exceptions. At a branch, the edge on which the test fails is tried first, "since a test often guards against a rare case". The parts are then laid out in this order: main, aside, seldom, unseen, cold. Without a profile there are only main, aside and cold. A block is *aside* by a stricter test than `is_rare` (`turns_aside`). Its edge has to be taken for an unusual value, or for two equal words with a slow way after them. In a loop, only slow ways count. An edge that returns early is unlikely, but not aside. With a profile, the parts go by counts: at least `OFTEN` = 11 bits is main, `SOMETIMES` = 8 is aside, any lower count is seldom, and 0 is unseen ([`OPT/passes/order/src/counted.rt`]).

[`OPT/x86/layout/src/jumps.rt`] writes the jumps. A jump to a small block may be replaced by a copy of it: at most 3 instructions in a loop (`MAX_DUPLICATED` in [`OPT/passes/order/src/graph.rt`]), and only its end, a branch or a return, outside loops. A block with a call is never copied. At most 2 copies follow each other, or 4 on the way to a jump table (`MAX_DUPLICATION_DEPTH`, `DEPTH_TO_TABLE`). Blocks are not aligned: the list of instructions and labels that layout writes has no item for it ([`OPT/x86/asm/src/lib.rt`]).

- **Jump tables** have 4-byte entries, each the distance from the table to the target. They follow the function's code. The dispatch is `lea base, [rip + table]`, `movsxd target, [base + 4*index]`, `add target, base`, `jmp target`.
- **Tail calls.** Nothing before this makes them. `tail_call` turns a call at the end of a returning block into a jump, after the frame is given back. The conditions are that `rsp` wasn't lowered to a multiple of 64, that the call passes nothing on the stack, that the callee can't reach the area, if there is one, and that the callee isn't written in line, as an atomic is. *Tried:* a function with a frame and three earlier calls ends in `add rsp, 0x28` and `jmp`.
- **Atomics** are calls in Mid and Low. [`OPT/x86/layout/src/steps.rt`] writes a load, `lock xadd`, `xchg` or `lock cmpxchg` in place of the call.

## 6.9 Emission

`emit` first checks that the calls and reserved registers are as the passes were told ([`OPT/emit/src/convention.rt`], [`OPT/emit/src/scan.rt`]). It then makes three plans. Each comes from a search and a separate check, and is dropped if the check refuses it (`Refused`).

**Late frame** ([`OPT/emit/src/delay.rt`], checked by `is_right` in [`OPT/emit/src/plan.rt`]). By default the entry makes the frame, and also tests the stack if the function calls or its frame is larger than `UNCHECKED_SIZE` = 3072 bytes. The late plan makes the frame, and tests the stack, only on the paths that need them. It applies to frames of at most `UNCHECKED_SIZE`, since a function may use that much below the limit before it tests. The frame also needs 16 bytes above the area and the outgoing arguments, and the function has to start with the `sub rsp` that makes the frame (`may_wait`). So a function that lowers `rsp` to a multiple of 64 has no late frame and no pushes. Code without the frame may use words up to 128 bytes below `rsp` (the red zone). The plan is taken only if its estimated cost is below that of four instructions at the entry (`PROMPT`).

The stack test is `cmp rsp, r15; jl _overflow`, or first `lea rax, [rsp - size]` for a large frame.

**Pushes** (`search` in [`OPT/emit/src/stack.rt`], also checked by `is_right`). Stores of registers to the top of the frame, right where the frame is made, become `push`, and matching loads before the return become `pop`. If the function must test the stack first, there must be 2 pushes, or 3 where the frame is under 128 bytes, to repay the extra instruction.

**The second base** ([`OPT/emit/src/base.rt`], checked by `are_right`): accesses go through `rbp` on each path where it is set.

**Bytes.** [`OPT/emit/src/encode.rt`] calls the assembler. `places::search` in [`OPT/x86/assemble/src/places.rt`] starts with every jump long and shortens those whose target is within a byte, in up to `MAX_ROUNDS` = 3 rounds; `write` checks every size and distance. The linker puts each function at a multiple of 16, after `int3` bytes (`PADDING` in [`BE/link/src/contents.rt`]). The instructions and their encodings are in [`BE/x86`], which all code generators share ([README](../../compiler/backend/codegen/optimizing/passes/README.md)).

**Relocations and constants** ([`OPT/emit/src/relocate.rt`]). Calls, tail calls and stack tests refer to symbols with a 4-byte distance (`Field::Near`), and address loads with `Field::Address`; the linker fills them in. The pool goes after the code at a multiple of 16, reached by a `lea` whose distance is filled in at once.

## 6.10 What is generic over the processor

The traits `Machine` and `Odds` ([`OPT/ir/low_func/src/target.rt`]) and `Paired` ([`OPT/ir/low_pairs/src/lib.rt`]) describe a processor to the generic passes. There is one implementation of each, `X64` in [`OPT/x86/target/src/lib.rt`].

| Generic | For x86-64 only |
|---|---|
| Low's structure, the selection walk | Selection rules, flag reuse, shorter forms |
| Allocation, its check, tail sharing | Doubling |
| Block order | Frame, slot order, saves, base, jumps, `vzeroupper` |
| | All of `emit`, assembler and encodings |

[`BE/link/src/contents.rt`]: ../../compiler/backend/link/src/contents.rt
[`BE/x86`]: ../../compiler/backend/x86
[`OPT/emit/src/base.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/base.rt
[`OPT/emit/src/convention.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/convention.rt
[`OPT/emit/src/delay.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/delay.rt
[`OPT/emit/src/encode.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/encode.rt
[`OPT/emit/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/lib.rt
[`OPT/emit/src/plan.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/plan.rt
[`OPT/emit/src/relocate.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/relocate.rt
[`OPT/emit/src/scan.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/scan.rt
[`OPT/emit/src/stack.rt`]: ../../compiler/backend/codegen/optimizing/emit/src/stack.rt
[`OPT/ir/low/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/ir/low/src/lib.rt
[`OPT/ir/low_func/src/target.rt`]: ../../compiler/backend/codegen/optimizing/ir/low_func/src/target.rt
[`OPT/ir/low_pairs/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/ir/low_pairs/src/lib.rt
[`OPT/passes/alloc/src/`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/
[`OPT/passes/alloc/src/assign.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/assign.rt
[`OPT/passes/alloc/src/clusters.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/clusters.rt
[`OPT/passes/alloc/src/coalesce.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/coalesce.rt
[`OPT/passes/alloc/src/constants.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/constants.rt
[`OPT/passes/alloc/src/costs.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/costs.rt
[`OPT/passes/alloc/src/edges.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/edges.rt
[`OPT/passes/alloc/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/lib.rt
[`OPT/passes/alloc/src/liveness.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/liveness.rt
[`OPT/passes/alloc/src/order.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/order.rt
[`OPT/passes/alloc/src/prices.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/prices.rt
[`OPT/passes/alloc/src/regions.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/regions.rt
[`OPT/passes/alloc/src/rewrite.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/rewrite.rt
[`OPT/passes/alloc/src/rewrite/registers.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/rewrite/registers.rt
[`OPT/passes/alloc/src/splitter.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/splitter.rt
[`OPT/passes/alloc/src/sweep.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/sweep.rt
[`OPT/passes/alloc/src/sweep/values.rt`]: ../../compiler/backend/codegen/optimizing/passes/alloc/src/sweep/values.rt
[`OPT/passes/alloc`]: ../../compiler/backend/codegen/optimizing/passes/alloc
[`OPT/passes/check_alloc/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/check_alloc/src/lib.rt
[`OPT/passes/check_alloc/src/walk.rt`]: ../../compiler/backend/codegen/optimizing/passes/check_alloc/src/walk.rt
[`OPT/passes/order/src/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/order/src/counted.rt
[`OPT/passes/order/src/graph.rt`]: ../../compiler/backend/codegen/optimizing/passes/order/src/graph.rt
[`OPT/passes/order/src/order.rt`]: ../../compiler/backend/codegen/optimizing/passes/order/src/order.rt
[`OPT/passes/select_base/src/chip.rt`]: ../../compiler/backend/codegen/optimizing/passes/select_base/src/chip.rt
[`OPT/passes/select_base/src/defs.rt`]: ../../compiler/backend/codegen/optimizing/passes/select_base/src/defs.rt
[`OPT/passes/select_base/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/select_base/src/lib.rt
[`OPT/passes/select_base/src/pairs.rt`]: ../../compiler/backend/codegen/optimizing/passes/select_base/src/pairs.rt
[`OPT/passes/share/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/share/src/lib.rt
[`OPT/passes/src/addresses.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/addresses.rt
[`OPT/passes/src/back.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/back.rt
[`OPT/passes/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/src/lib.rt
[`OPT/passes/tails/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/passes/tails/src/lib.rt
[`OPT/passes/tails/src/search.rt`]: ../../compiler/backend/codegen/optimizing/passes/tails/src/search.rt
[`OPT/x86/asm/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/asm/src/lib.rt
[`OPT/x86/assemble/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/assemble/src/lib.rt
[`OPT/x86/assemble/src/places.rt`]: ../../compiler/backend/codegen/optimizing/x86/assemble/src/places.rt
[`OPT/x86/convention/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/convention/src/lib.rt
[`OPT/x86/double/src/find.rt`]: ../../compiler/backend/codegen/optimizing/x86/double/src/find.rt
[`OPT/x86/double/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/double/src/lib.rt
[`OPT/x86/double/src/weigh.rt`]: ../../compiler/backend/codegen/optimizing/x86/double/src/weigh.rt
[`OPT/x86/layout/src/apart.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/apart.rt
[`OPT/x86/layout/src/base.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/base.rt
[`OPT/x86/layout/src/frame.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/frame.rt
[`OPT/x86/layout/src/jumps.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/jumps.rt
[`OPT/x86/layout/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/lib.rt
[`OPT/x86/layout/src/saves.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/saves.rt
[`OPT/x86/layout/src/steps.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/steps.rt
[`OPT/x86/layout/src/uppers.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/uppers.rt
[`OPT/x86/layout/src/verify.rt`]: ../../compiler/backend/codegen/optimizing/x86/layout/src/verify.rt
[`OPT/x86/layout`]: ../../compiler/backend/codegen/optimizing/x86/layout
[`OPT/x86/low/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/low/src/lib.rt
[`OPT/x86/select/src/compare.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/compare.rt
[`OPT/x86/select/src/flags.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/flags.rt
[`OPT/x86/select/src/ints/bits.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/ints/bits.rt
[`OPT/x86/select/src/ints/carry.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/ints/carry.rt
[`OPT/x86/select/src/ints/keys.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/ints/keys.rt
[`OPT/x86/select/src/ints/lea.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/ints/lea.rt
[`OPT/x86/select/src/ints/one_bit.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/ints/one_bit.rt
[`OPT/x86/select/src/ints/overflow.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/ints/overflow.rt
[`OPT/x86/select/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/lib.rt
[`OPT/x86/select/src/memory.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/memory.rt
[`OPT/x86/select/src/operand.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/operand.rt
[`OPT/x86/select/src/rules.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/rules.rt
[`OPT/x86/select/src/shorter.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/shorter.rt
[`OPT/x86/select/src/vectors/float.rt`]: ../../compiler/backend/codegen/optimizing/x86/select/src/vectors/float.rt
[`OPT/x86/target/src/lib.rt`]: ../../compiler/backend/codegen/optimizing/x86/target/src/lib.rt
