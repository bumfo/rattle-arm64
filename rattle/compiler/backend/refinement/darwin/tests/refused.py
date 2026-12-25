#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Changes the statement in one place and expects that an example in src then fails. Then it changes the
statement or the model of macOS so that MIR would not allow all that the model does, and expects that a
lemma in ../lemmas or ../verdicts fails. And it changes the MIR of the examples that write or map memory, and expects that
their files are no longer shown to be compiled from it.

    refused.py FOLDER [NAME]

FOLDER gets a changed copy of ../specs, ../lemmas and src, and of the model and the table of calls. Run
../check.py first, which writes what they need. ANTT names the `antt` program. With NAME only that change is
tried."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DARWIN = Path(__file__).resolve().parent.parent
# The libraries below the statement that a change can be in, by the first part of its path: the folder, and where its files are.
BELOW = {
    "MacOS": (DARWIN.parents[4] / "a64-model/macos/antt", "MacOS"),
    "MacOSTable": (DARWIN.parents[4] / "a64-model/macos/table", "src"),
    "RattleDarwinCalls": (DARWIN.parents[2] / "../logic/darwin/calls", "src"),
}
BELOW = {name: (folder.resolve(), source) for name, (folder, source) in BELOW.items()}

# The file in specs, what stands there once, and what to write instead.
CHANGES = {
    "no IsMacHost": ("Executable", "        → IsMacHost host launch\n", ""),
    "no Loaded": ("Executable", "        → Loaded (layout_of form.plain) file launch start\n", ""),
    "no IsSafe": ("Executable", "        → IsSafe (launched launch locals_size source)\n", ""),
    "unfair runs too": ("Executable", "        → IsFair (may_wait may_hang) run\n", ""),
    "killed runs too": ("Executable", "        → IsNeverKilled run.state\n", ""),
    "sysconf may hang": ("Executable", "not (sizes_pages it) && may_hang", "may_hang"),
    "another target": ("Executable", "lp64 16384", "lp64 4096"),
    "any calls": ("Executable", " × (program.system_calls ≡ darwin_calls)", ""),
    "is_explained left out": ("Executable", "    pub is_explained : (now : Process M) → Reachable start now → MayShow source (snapshot now)\n", ""),
    "is_allowed left out": ("Executable", "    pub is_allowed : (run : Run start)\n        → IsFair (may_wait may_hang) run\n        → IsNeverKilled run.state\n        → Allows source may_hang λ time. without_start source.config (snapshot (run.state time))\n", ""),
    "is_defined left out": ("Executable", "    pub is_defined : IsAlwaysDefined start\n", ""),
    "explained by nothing": ("Executable", "      × Explains source run time (without_start source.config seen)) ∥₁", "      ) ∥₁"),
    "MIR may start anywhere": ("Executable", " × StartsIn source (run.state 0)\n", "\n"),
    "exit code is dropped": ("Observe", "(some (Mac.Status.exited code)) = exited code", "(some (Mac.Status.exited code)) = exited 0"),
    "a kill looks like a crash": ("Observe", "status_of (some (Mac.Status.killed _)) = running", "status_of (some (Mac.Status.killed _)) = crashed"),
    "a panic looks like an overflow": ("Observe", "cond (eqb signal SIGILL) panicked (cond (eqb signal SIGTRAP) overflowed crashed)", "cond (eqb signal SIGILL) overflowed (cond (eqb signal SIGTRAP) panicked crashed)"),
    "deadlock looks like running": ("Observe", "cond (all_stuck now.thread_count) deadlocked running", "running"),
    "running looks like deadlock": ("Observe", "cond (all_stuck now.thread_count) deadlocked running", "deadlocked"),
    "a thread that has ended still runs": ("Observe", "    | ended ↦ true\n", "    | ended ↦ false\n"),
    "a waiting thread is no deadlock": ("Observe", "  sleeps_in id (ask (wait false) _) =\n      not (any_sleeper (λ it. is_sleeper id it && it.is_woken) now.environment.sleepers)\n", ""),
    "mmap isn't counted": ("Observe", "asked_bytes (mapped size) = bytes_for size\n", ""),
    "threads aren't counted": ("Observe", "asks_for_thread (thread_started _) = 1\n", ""),
    "munmap isn't counted": ("Observe", "is_unmapping unmapped = 1\n", ""),
    "a refused map isn't counted": ("Observe", "is_refused_map has_size (map_refused size) =\n    cond (ltb 0 (bytes_for size) && has_size (bytes_for size)) 1 0\n", ""),
    "a refused guard isn't counted": ("Observe", "is_refused_thread protection_refused = 1\n", ""),
    "a refused guard shows as one that was granted": ("MacOS/Contracts/Contract", "(ask (notify protection_refused) λ _. fail_int refusal)", "(ask (notify protected) λ _. fail_int refusal)"),
    "a refused guard asks for a thread": ("Observe", "asks_for_thread _ = 0", "asks_for_thread it = is_refused_thread it"),
    "a refused thread isn't counted": ("Observe", "is_refused_thread thread_refused = 1\n", ""),
    "replies aren't shown": ("Observe", "cond (sizes_pages it) [] [ replied id (exchange_of it reply) ]", "[]"),
    "requests aren't shown": ("Observe", "events_of (Mac.Event.requested id it) = cond (sizes_pages it) [] [ requested id (request_of it) ]", "events_of (Mac.Event.requested id it) = []"),
    "every write to 2 is a report": ("Observe", "eqb descriptor 2 && eqb mark 1", "eqb descriptor 2"),
    "a failure is a success": ("Observe", "cond (is_failure kind reply.result) (negsuc (reply.error - 1)) (pos reply.result)", "pos reply.result"),
    "the runtime's sysconf is shown": ("Observe", "    eqb name _SC_PAGESIZE\nsizes_pages _ = false", "    false\nsizes_pages _ = false"),
    "unknown instructions are ours": ("Rights", "  IsOurs _ = ⊥", "  IsOurs _ = Unit"),
    "an access may fault": ("Rights", "      → verdict now.environment id asked ≡ allowed", "      → Unit"),
    "others' new pages may be used": ("Rights", "      → ¬ (page.opened_by ≡ some other)", "      → Unit"),
    "another environment": ("Settings", "environment = launch.environment", "environment = launch.arguments"),
    "the start takes nothing": ("Executable", "seen.ledger.asked resource - start_takes config resource", "seen.ledger.asked resource"),
    "the start may take 1 TiB": ("Settings", "first_stack = 2 ^ 32", "first_stack = 2 ^ 40"),
    "the start may start a thread": ("Settings", "start_takes _ _ = 0", "start_takes _ _ = 1"),
    "the strings take no room": ("Settings", "total_bytes all + 8 * (length all + 2)", "0"),
    "no thread locals": ("Settings", " + bytes_for locals_size", ""),
    "panic's text goes to 1": ("Observe", "eqb descriptor 2 && eqb mark 1", "eqb descriptor 1 && eqb mark 1"),
    "read has no bound": ("RattleDarwinCalls/Calls", "kind_of (output extent) = Kind.output (extent_of extent) true", "kind_of (output extent) = Kind.output (extent_of extent) false"),
    "O_ASYNC may pass": ("RattleDarwinCalls/Calls", "(has_bit flags O_CREAT || eqb mode 0) && not (has_bit flags O_ASYNC)", "(has_bit flags O_CREAT || eqb mode 0)"),
    "_exit takes a whole int": ("RattleDarwinCalls/Calls", "exit_operands [ int u8 (pos code) ]", "exit_operands [ int i32 (pos code) ]"),
    "fcntl may have another command": ("RattleDarwinCalls/Calls", "eqb command own\n", "true\n"),
    "a failure of close has any number": ("RattleDarwinCalls/Calls", "allows_failure _ error = ltb error 4095", "allows_failure _ _ = true"),
    "writev may fill": ("RattleDarwinCalls/Calls", "meaning (_, writev) = some (with_list false at_cursor)", "meaning (_, writev) = some (with_list true at_cursor)"),
    "fsync isn't there": ("RattleDarwinCalls/Calls", "  (\"fsync\", fsync),\n", ""),
    "_exit isn't there": ("RattleDarwinCalls/Calls", "  (\"_exit\", exit),\n", ""),
    "follows_table left out": ("Executable", "    pub follows_table : (now : Process M)\n        → Reachable start now\n        → IsRunFrom start.environment.is_open (snapshot now).trace\n", ""),
    "an impossible size excuses a thread": ("Observe", "cond (ltb 0 (bytes_for size) && has_size (bytes_for size)) 1 0", "cond (has_size (bytes_for size)) 1 0"),
    "any flags of a message may pass": ("RattleDarwinCalls/Messages", "only_if (may_pass flags && all ", "only_if (all "),
    "main gives anything": ("Executable", "(f.result ≡ Ty.int u8)", "(f.result ≡ f.result)"),
    "what main ensures is left out": ("Claim", "  pub ensures : (code : ℕ) → seen.status ≡ exited code → ∥ claim.ensures code seen.trace ∥₁\n", ""),
    "every status is main's": ("Claim", "(code : ℕ) → seen.status ≡ exited code → ∥", "(code : ℕ) → ∥"),
    "a message's address has no size": ("Observe", "address_in (input bytes) = [ 1, length bytes ]", "address_in (input bytes) = [ 1, 0 ]"),
    "a call without a name is a write": ("Observe", "        | none ↦ \"\"\n", "        | none ↦ \"write\"\n"),
    "a barrier uses all memory": ("Rights", "  NeedsByte (barrier _) _ = ⊥", "  NeedsByte (barrier _) _ = Unit"),
    "a refused map asks for nothing": ("Observe", "asked_bytes (map_refused size) = bytes_for size\n", ""),
    "a claim about unloaded starts": ("Claim", "      → Loaded (layout_of form.plain) file launch start\n", ""),
}

# The same for ../lemmas.
FOR_LEMMAS = {
    "a failure's number is one too high": ("Observe", "(negsuc (reply.error - 1))", "(negsuc reply.error)"),
    "a report shows as another call": ("Observe", "  name = \"report\";", "  name = \"write\";"),
    "a mapping may end at 2 ^ 47": ("MacOSTable/Numbers", "address_end = 0x7fff_fe00_0000", "address_end = 2 ^ 47"),
    "an error may be 5000": ("MacOSTable/Numbers", "leb 1 number && leb number 4095", "leb 1 number && leb number 5000"),
    "a new descriptor may be open": ("MacOS/Machine/Step", "are_all_new now.is_open (new_descriptors asked.function asked.arguments reply) ≡ true", "Unit {0}"),
    "close frees no number": ("MacOS/Contracts/Allowed", "closed_descriptors close arguments = [ value_at arguments 0 ]\n", ""),
    "pipe's numbers lie elsewhere": ("MacOS/Contracts/Allowed", "take 4 (drop 4 bytes)", "take 4 (drop 2 bytes)"),
    "write may take more than it was given": ("MacOS/Contracts/Allowed", "is_used count (input bytes) _ = leb count (length bytes)", "is_used count (input bytes) _ = true"),
    "more may come back than there is room for": ("MacOS/Contracts/Allowed", "leb (length bytes) room && are_bytes", "are_bytes"),
    "fcntl knows F_DUPFD": ("MacOS/Contracts/Contract", "is_among [ F_GETFD, F_SETFD, F_GETFL,", "is_among [ 0, F_GETFD, F_SETFD, F_GETFL,"),
    "SIGPIPE becomes deadly again": ("MacOS/Contracts/Contract", "changed now.is_deadly SIGPIPE false", "changed now.is_deadly SIGPIPE true"),
    "mmap of nothing": ("MacOS/Contracts/Contract", "\n        && ltb 0 (s.x 1) in", " in"),
    "a wait compares 8 bytes": ("MacOS/Contracts/Contract", "is_word && ltb (s.x 1) (2 ^ 32) && eqb", "is_word && eqb"),
    "a thread stays among the sleepers": ("MacOS/Machine/Step", "sleepers = change_sleepers (is_sleeper id) gone now.environment.sleepers;", "sleepers = now.environment.sleepers;"),
    "a sleeper returns without its wait": ("MacOS/Contracts/Contract", "(ask (wait has_limit) λ was_woken. cond was_woken done (", "(ask (choose λ _. true) λ number. cond (eqb number 0) done ("),
    "a wake wakes nobody": ("MacOS/Machine/Environment", "woken it = [ record it { is_woken = true } ]", "woken it = [ it ]"),
    "a wake of one thread wakes all": ("MacOS/Machine/Step", "                    (λ it. is_asleep_at address it && is_sleeper other it)\n                    woken", "                    (is_asleep_at address)\n                    woken"),
}

# The same for ../verdicts: what a verdict names is no longer what the statement asks for.
FOR_VERDICTS = {
    "a verdict for pages of 4 KiB": ("RattleDarwinCalls/Target", "aarch64_darwin = lp64 16384", "aarch64_darwin = lp64 4096"),
    "a loader that gives any input": ("RattleDarwinCalls/Loading", "\n\nabbrev pub darwin_loader : Loader Inputs\ndarwin_loader = linux_loader",
        "\nfrom std.Bool use true\n\nabbrev pub darwin_loader : Loader Inputs\ndarwin_loader = record linux_loader { may_give = λ _. true }"),
}


# Other programs, which the files of MacOS.Proofs.Hello and MacOS.Proofs.Maps are no executables of. The file
# is one of src.
FOR_PROGRAMS = {
    "it writes another text": ("src/Hello", "letters = [ 104, 105, 33, 10 ]", "letters = [ 104, 105, 63, 10 ]"),
    "it writes to descriptor 2": ("src/Hello", "[ int u32 (pos 1), ptr buffer", "[ int u32 (pos 2), ptr buffer"),
    "it writes three bytes": ("src/Hello", "int u64 (pos 4) ]", "int u64 (pos 3) ]"),
    "it returns 254 if write fails": ("src/Hello", "code_of (negsuc _) = 255", "code_of (negsuc _) = 254"),
    "it stores 43": ("src/Maps", "(cond (eqb n 0) 42 0)", "(cond (eqb n 0) 43 0)"),
    "it returns 254 without a page": ("src/Maps", "with_page none = gives 255", "with_page none = gives 254"),
    "it returns 43 after the wait": ("src/Waiting", "(wait word 0 false))) λ _. gives 42", "(wait word 0 false))) λ _. gives 43"),
    "it returns 254 without a thread": ("src/Waiting", "if_started _ false = gives 255", "if_started _ false = gives 254"),
    "it starts no thread": ("src/Waiting", "(small_number 0)))) λ _. node (spawning word)", "(small_number 0)))) λ _. node (waiting word)"),
    "only the first thread may return": ("MacOS/Machine/Process", "finish = ¬ (id ≡ 0) ×", "finish = (id ≡ 0) ×"),
    "a new thread starts at its second instruction": ("MacOS/Machine/Step", "pub at_start : registers.pc ≡ start\n", "pub at_start : registers.pc ≡ start + 4\n"),
}


def failure(folder, file):
    """Which declaration AnTT refuses, or nothing. A change that is no AnTT any more counts as nothing."""
    env = dict(os.environ)
    env.setdefault("ANTT_CACHE_DIR", str(folder.parent / "cache"))
    result = subprocess.run([env.get("ANTT", "antt"), "check", "-j", "4", file], cwd=folder, env=env, capture_output=True, text=True)
    shown = result.stdout + result.stderr
    failed = [m for m in re.findall(r"^(\S*?)(\w+)\.antt:\d+:\d+: (\w+)[^\n]*?in `([^`]+)`", shown, re.M) if m[2] not in ("note", "warning")]
    # Where only lemmas are to fail, the changed model itself has to be right.
    broken = file != "." and any("/model/" in path for path, *_ in failed)
    if result.returncode and (not failed or broken or re.search(r"\.antt:\d+:\d+: (Scope|Parse)", shown)):
        sys.exit(shown[-3000:])
    # An example says more than a lemma whose proof merely has to change.
    failed.sort(key=lambda it: "lemmas/" in it[0])
    return f"{failed[0][3]} of {failed[0][1]} fails" if result.returncode else ""


def copy_changed(copy, file, old, new, parts):
    """Copies these parts of the statement, and the libraries below it, with that change."""
    shutil.rmtree(copy, ignore_errors=True)
    places = {folder: copy / "model" / name for name, (folder, _) in BELOW.items()}
    for folder, place in places.items():
        project = json.loads((folder / "antt-project.json").read_text())
        for library, path in project["mounts"].items():
            real = (folder / path).resolve()
            project["mounts"][library] = str(places.get(real, real))
        shutil.copytree(folder, place)
        (place / "antt-project.json").write_text(json.dumps(project))
    for part in parts:
        project = json.loads((DARWIN / part / "antt-project.json").read_text())
        for library, path in project["mounts"].items():
            real = (DARWIN / part / path).resolve()
            if real in (DARWIN, DARWIN / "lemmas"):
                real = copy / real.relative_to(DARWIN)
            project["mounts"][library] = str(places.get(real, real))
        source = Path(part, project["src"])
        shutil.copytree(DARWIN / source, copy / source)
        (copy / part / "antt-project.json").write_text(json.dumps(project))
    library, _, rest = file.partition("/")
    if library in BELOW:
        target = copy / "model" / library / BELOW[library][1] / f"{rest}.antt"
    else:
        target = copy / ("tests" if library == "src" else "specs") / f"{file}.antt"
    text = target.read_text()
    if text.count(old) != 1:
        sys.exit(f"{file} has {text.count(old)} times {old}")
    target.write_text(text.replace(old, new))


def main(folder, only):
    copy, accepted = folder.resolve() / "changed", 0
    for changes, part in ((CHANGES, "tests"), (FOR_PROGRAMS, "tests"), (FOR_LEMMAS, "lemmas"), (FOR_VERDICTS, "verdicts")):
        for name, change in changes.items():
            if only not in (None, name):
                continue
            copy_changed(copy, *change, (".", "lemmas", "tests", "verdicts"))
            if part == "lemmas":
                # These two use all others. A check of the folder would also try the model's own examples.
                how = failure(copy / part, "src/Kernel.antt") or failure(copy / part, "src/Signals.antt")
            elif part == "verdicts":
                how = failure(copy / part, "src/Lib.antt")
            else:
                how = failure(copy, ".") or failure(copy / part, ".")
            accepted += not how
            print(f"{'refused' if how else 'ACCEPTED'}: {name}: {how}", flush=True)
    shutil.rmtree(copy, ignore_errors=True)
    print(accepted, "changes accepted")
    return bool(accepted)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) == 3 else None))
