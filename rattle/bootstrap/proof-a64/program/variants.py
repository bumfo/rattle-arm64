#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""variants.py OUT WORK [WORD]: checks that wrong code and wrong statements on the way to a linked program are refused:
in the table routines, the generator, the runtime, the theorem about linked programs, the pass that drops items, the
example, and the crate that writes the file of a verdict. OUT is a folder that tree.sh made, WORK a folder of prove.py in which
//bootstrap/proof-a64/program:a64_program is proved, and RATTLE and ANTT are set as for prove.py, which PROVE may name
if it is another. Each variant changes one place of the tree, and the proof of the crate named beside it must then
fail, with the given words in an error. WORD picks those with this word in their names or their crates.
compiler/backend/link/a64/check.py has the linker's variants."""

import os
import subprocess
import sys

OUT, WORK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
B = "compiler/backend/"
TABLES, GENERATOR = B + "abi/tables:tables", B + "codegen/baseline:x64_backend"
LINKING, RUNTIME = B + "codegen/common/linking:x64_linking", B + "runtime:runtime"
EXAMPLE = "bootstrap/proof-a64/program:a64_program"
PROGRAM = B + "codegen/common/linking/specs/Program.antt"
ENTERING = B + "codegen/common/linking/lemmas/Entering.antt"
DRIVER, PRUNED = B + "codegen:codegen", B + "passes/prune/executable:pruned"
FILE, WRITE = "compiler/cli/mac:mac_file", "compiler/cli/mac/src/lib.rt"
WHOLE, COMPILE = "bootstrap/proof-a64/mac_program:mac_program", "bootstrap/proof-a64/mac_program/src/lib.rt"
GENERIC, EXAMPLE_CODE = B + "codegen/baseline/src/generic.rt", "bootstrap/proof-a64/program/src/example.rt"

# What is wrong, the crate that has to fail, the file, its text there, what stands in its place, and words of the error.
VARIANTS = [
    # The word of a table that says "ready" is written last, with a compare-and-exchange, and is read with a load that
    # keeps the order of what comes after it.
    ("a routine reads the word that says ready with a plain load", TABLES, B + "abi/tables/src/line.rt",
     "asm.emit_ordered(instruction)", "asm.emit(instruction)",
     "`grind` found no proof"),
    ("a listing has a plain load of the word that says ready", TABLES, B + "abi/tables/specs/Listings.antt",
     "[ EmitOrdered (Mov", "[ Emit (Mov",
     "`Ordered` (expected)"),
    ("a function reads the word that says ready with a plain load", GENERATOR, GENERIC,
     "asm.emit_ordered(Mov(Rsi, Mem(ready)));", "asm.emit(Mov(Rsi, Mem(ready)));",
     "`generic-start_unless_ready` has goals"),
    ("a function reads a part of a vtable with a plain load", GENERATOR, GENERIC,
     "self.asm.emit_ordered(Mov(Rax, Mem(part)));", "self.asm.emit(Mov(Rax, Mem(part)));",
     "`grind` builds no proof here"),
    ("the word that says ready is written with a plain store", TABLES, B + "abi/tables/specs/Listings.antt",
     "Emit (Locked LockedOp.CompareSwap Bits64 (address_at base offset) (physical from))",
     "Emit (Store Bits64 (address_at base offset) (physical from))",
     "`Ordered` (expected)"),
    ("a table says ready before it is filled", TABLES, B + "abi/tables/runtime/src/Routines.antt",
     "    ⨾ at := piece recipe (# steps_unit)\n    ⨾ repeat turn (\n        call at force",
     "    ⨾ at := piece recipe (# steps_unit)\n"
     "    ⨾ call value put [ # function_frame, # 4 * # ready_slot + # slot_operand, # 1 ]\n"
     "    ⨾ repeat turn (\n        call at force", "RattleTableRuntime.Proofs.Steps.Starting"),
    ("a stack of 2^48 bytes", LINKING, PROGRAM, "stack_size ≤ 2 ^ 46", "stack_size ≤ 2 ^ 48",
     "expected type `stack_size ≤ 2 ^ 46`"),
    ("the tables start with ones", LINKING, PROGRAM, "growth.first address ≡ 0", "growth.first address ≡ 1",
     "`1` (expected)"),
    ("the statics have their values before the start code runs", LINKING, PROGRAM,
     "HasStatics source mapped (λ _. ⊥) [] ⊥", "HasStatics source mapped (λ _. ⊥) [] Unit",
     "expected type `HasStatics run (mapped_of inputs) (λ x. ⊥) [] (Unit {0})`"),
    ("a processor that needn't do what the model of A64 does", LINKING, PROGRAM,
     "(follows : Performs chip) (region : Region) (id : FunctionId)", "(region : Region) (id : FunctionId)",
     "expected type `Performs chip`, but this has type `Region`"),
    ("the tables' addresses that the start code copies are missing", LINKING, PROGRAM,
     "(has_runtime.2).holes ≡ holes_of (definitions_of objects)", "(has_runtime.2).holes ≡ []",
     "`(holes_of (definitions_of objects))` (expected)"),
    ("main starts with a stack pointer that isn't a multiple of 16", LINKING, ENTERING,
     "sp = end_of region.stack;", "sp = end_of region.stack - 8;",
     "is_aligned = omega only bounds;"),
    ("main starts with another limit of the stack", LINKING, ENTERING,
     "(region.stack.start + stack_reserve)", "(region.stack.start + stack_reserve + 8)",
     "has_limit = omega only bounds;"),
    ("the stack may be where the file is", LINKING, ENTERING,
     "→ is_present mapped address ≡ false\n", "→ is_present mapped address ≡ is_present mapped address\n",
     "cc only (is_free.is_apart address on_stack"),
    ("less room below the stack's limit than the table routines take", LINKING,
     B + "abi/tables/assembly/src/TheReserve.antt", "page_bytes + 2 ^ 17", "1024",
     "`used + 8 ≤ reserved_stack setting.program`"),
    ("the start code runs no recipe for the statics that hold a table", DRIVER, B + "codegen/src/fills.rt",
     "let ids = after_copies(copies, holders.as_slice());", "let ids = copies;",
     "`fills-of_statics` has goals"),
    ("the start code doesn't copy the tables' addresses of one object", DRIVER, B + "codegen/src/fills.rt",
     "    add_batches(it.batches(), out)?;\n", "",
     "`fills-add_object` has goals"),
    ("the objects needn't have the program's code", LINKING, PROGRAM,
     "pub code : HoldsCode source.program choices (definitions_of objects)", "pub code : Unit {0}",
     "this has type `Unit {0}`"),
    ("the objects needn't have the program's statics as they are", LINKING, PROGRAM,
     "pub statics : HoldsStatics source.program (definitions_of objects)",
     "pub statics : HoldsStatics source.program []",
     "this has type `HoldsStatics source.program []`"),
    ("code of the start that is longer than 2 GiB", RUNTIME, B + "runtime/src/fills.rt",
     "MOST_FOR_A64: usize = 1 << 22", "MOST_FOR_A64: usize = 1 << 23",
     "`fills-impl-Fills-is_short` has goals"),
    ("code of any length may have jumps to labels", B + "x86/assembler:assembler", B + "x86/assembler/specs/Own.antt",
     "KeepsJumps old new = new.jumps ≡ old.jumps", "KeepsJumps old new = old.jumps ≡ old.jumps",
     "expected type `KeepsJumps old new`"),
    ("a runtime without settings", RUNTIME, B + "runtime/src/macos.rt",
     "        crate::settings(tables),\n", "",
     "no field `vec!settings`"),
    ("the runtime lists a function that the model of macOS lacks", RUNTIME, B + "runtime/src/system_library.rt",
     'of("fsync", Answer::Int)', 'of("fork", Answer::Int)', "one has `services` (expected)"),
    ("the pass keeps what main can't reach", PRUNED, B + "passes/prune/executable/specs/Kept.antt",
     "→ Reaches (program_of limits crates) main id", "→ Unit {0}", "this has type `Unit {0}`"),
    ("the pass starts at another function than main", EXAMPLE, "bootstrap/proof-a64/program/src/lib.rt",
     "prune(crates, main, pool)", "prune(crates, generic_id(), pool)",
     "one has `known.args.main` (expected)"),
    ("the example returns another number", EXAMPLE, EXAMPLE_CODE,
     "Operand::Constant(BYTE, 42)", "Operand::Constant(BYTE, 43)",
     "`example-main_function` has goals"),
    ("the example's functions change places", EXAMPLE, EXAMPLE_CODE,
     "    functions.push(main_function());\n    functions.push(generic_function());\n",
     "    functions.push(generic_function());\n    functions.push(main_function());\n",
     "`example-example` has goals"),
    ("the example's file is another program's", EXAMPLE, "bootstrap/proof-a64/program/specs/Example.antt",
     "(example_program limits) main_number bytes", "(example_program limits) generic_number bytes",
     "`build_example` has goals"),
    # The crate that `rattle verdict` calls on a Mac.
    ("the file is of another function than the verdict's main", FILE, WRITE, "verdict.crates(), verdict.main(),",
     "verdict.crates(), base::ItemId::root(\"main\"),", "`write` has goals"),
    ("the file is of other limits than the verdict's", FILE, WRITE, "verdict.main(), verdict.limits())",
     "verdict.main(), limits::CompilationConfig::new(64))", "`write` has goals"),
    ("the file is of the last crate alone", FILE, WRITE, "mac_program::compile(crates,",
     "mac_program::compile(crates.last_chunk::<1>().unwrap(),", "`write` has goals"),
    ("the file is of no crate", FILE, WRITE, "mac_program::compile(crates,", "mac_program::compile(&[],", "`write` has goals"),
    ("the file has other sizes than the ones asked for", WHOLE, COMPILE, "sizes.with_avx512(false)",
     "sizes.with_avx512(false).with_stack_size(1 << 20)", "`compile` has goals"),
    ("the stack may have any size", WHOLE, COMPILE, "MOST_STACK_BYTES: u64 = 1 << 46", "MOST_STACK_BYTES: u64 = 1 << 47",
     "`compile` has goals"),
    ("the verdict may be for Linux", FILE, WRITE, "!matches!(verdict.platform(), Platform::Arm64Mac)", "false",
     "`write` has goals"),
    ("the program may have assembly", FILE, WRITE, "!verdict.assembly().is_empty()", "false", "`write` has goals"),
    ("the file is written twice", FILE, WRITE, "    match sparse_file::write_rope(file, &bytes) {",
     "    let _ = sparse_file::write_rope(file, &bytes);\n    match sparse_file::write_rope(file, &bytes) {",
     "`write` has goals"),
    ("nothing is written", FILE, WRITE, "    match sparse_file::write_rope(file, &bytes) {",
     "    match Ok::<(), io::Error>(()) {", "`write` has goals"),
    ("the file is what another build gave", FILE, WRITE, "    match sparse_file::write_rope(file, &bytes) {",
     "    let bytes = object::Rope::from_vec(bytes.to_vec().split_off(1));\n    match sparse_file::write_rope(file, &bytes) {",
     "`write` has goals"),
]


def main():
    word, good = (sys.argv[3:] + [""])[0], True
    prove = [sys.executable, os.environ.get("PROVE", OUT + "/rattle/bootstrap/darwin/prove.py"), "--work", WORK]
    for what, crate, file, old, new, words in VARIANTS:
        if word not in what and word not in crate:
            continue
        path = os.path.join(OUT, "rattle", file)
        right = open(path).read()
        assert right.count(old) == 1, (what, right.count(old))
        logs = [os.path.join(WORK, crate.replace(":", "/") + "." + it + ".log") for it in ("contracts", "theorem")]
        logs.append(os.path.join(WORK, "compiler/front_logic.checked.log"))
        for log in logs:
            if os.path.exists(log):
                os.remove(log)
        try:
            open(path, "w").write(right.replace(old, new))
            status = subprocess.run([*prove, "//" + crate], stdout=subprocess.DEVNULL, cwd=OUT + "/rattle").returncode
        finally:
            open(path, "w").write(right)
        # Without a failed step of this crate itself or of the logic below it, something else is wrong.
        text = "".join(open(log).read() for log in logs if os.path.exists(log))
        errors = [line for line in text.splitlines() if line.startswith("error")]
        refused = status != 0 and bool(errors) and words in text
        good &= refused
        print("%s: %s" % (what, "refused" if refused else "NOT REFUSED"), flush=True)
        if not refused or not words:
            print("  " + "\n  ".join(errors[:4])[:1500], flush=True)
    sys.exit(not good)


main()
