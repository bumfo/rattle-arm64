#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Changes the statement in one place and expects that an example in src then fails.

    refused.py FOLDER [NAME]

FOLDER gets a changed copy of ../specs and of src. Run ../check.py first, which writes what they need.
ANTT names the `antt` program. With NAME only that change is tried."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DARWIN = Path(__file__).resolve().parent.parent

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
    "is_allowed left out": ("Executable", "    pub is_allowed : (run : Run start)\n        → IsFair (may_wait may_hang) run\n        → IsNeverKilled run.state\n        → Allows source may_hang λ time. snapshot (run.state time)\n", ""),
    "is_defined left out": ("Executable", "    pub is_defined : IsAlwaysDefined start\n", ""),
    "explained by nothing": ("Executable", "      × Explains source run time seen) ∥₁", "      ) ∥₁"),
    "MIR may start anywhere": ("Executable", " × StartsIn source (run.state 0)\n", "\n"),
    "exit code is dropped": ("Observe", "(some (Mac.Status.exited code)) = exited code", "(some (Mac.Status.exited code)) = exited 0"),
    "a kill looks like a crash": ("Observe", "status_of (some (Mac.Status.killed _)) = running", "status_of (some (Mac.Status.killed _)) = crashed"),
    "a panic looks like an overflow": ("Observe", "cond (eqb signal SIGILL) panicked (cond (eqb signal SIGTRAP) overflowed crashed)", "cond (eqb signal SIGILL) overflowed (cond (eqb signal SIGTRAP) panicked crashed)"),
    "deadlock looks like running": ("Observe", "cond (all_stuck now.thread_count) deadlocked running", "running"),
    "running looks like deadlock": ("Observe", "cond (all_stuck now.thread_count) deadlocked running", "deadlocked"),
    "a waiting thread is no deadlock": ("Observe", "  sleeps_in id (ask (wait false) _) =\n      not (any_sleeper (λ it. is_sleeper id it && it.is_woken) now.environment.sleepers)\n", ""),
    "mmap isn't counted": ("Observe", "asked_bytes (mapped size) = bytes_for size\n", ""),
    "threads aren't counted": ("Observe", "asks_for_thread (thread_started _) = 1\n", ""),
    "munmap isn't counted": ("Observe", "is_unmapping unmapped = 1\n", ""),
    "a refused map isn't counted": ("Observe", "is_refused_map has_size (map_refused size) = cond (has_size (bytes_for size)) 1 0\n", ""),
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
    "no thread locals": ("Settings", " + bytes_for locals_size", ""),
    "panic's text goes to 1": ("Observe", "eqb descriptor 2 && eqb mark 1", "eqb descriptor 1 && eqb mark 1"),
    "read has no bound": ("Calls", "kind_of (output extent) = Kind.output (extent_of extent) true", "kind_of (output extent) = Kind.output (extent_of extent) false"),
    "O_ASYNC may pass": ("Calls", "(has_bit flags O_CREAT || eqb mode 0) && not (has_bit flags O_ASYNC)", "(has_bit flags O_CREAT || eqb mode 0)"),
    "_exit isn't there": ("Calls", "  (\"_exit\", exit),\n", ""),
    "follows_table left out": ("Executable", "    pub follows_table : (now : Process M)\n        → Reachable start now\n        → IsRunFrom start.environment.is_open (snapshot now).trace\n", ""),
    "main gives anything": ("Executable", "(f.result ≡ Ty.int u8)", "(f.result ≡ f.result)"),
}


def failure(folder):
    """Which declaration AnTT refuses, or nothing. A change that is no AnTT any more counts as nothing."""
    env = dict(os.environ)
    env.setdefault("ANTT_CACHE_DIR", str(folder.parent / "cache"))
    result = subprocess.run([env.get("ANTT", "antt"), "check", "-j", "4", "."], cwd=folder, env=env, capture_output=True, text=True)
    shown = result.stdout + result.stderr
    failed = [m for m in re.findall(r"(\w+)\.antt:\d+:\d+: (\w+)[^\n]*?in `([^`]+)`", shown) if m[1] not in ("note", "warning")]
    if result.returncode and (not failed or re.search(r"\.antt:\d+:\d+: (Scope|Parse)", shown)):
        sys.exit(shown[-3000:])
    return f"{failed[0][2]} of {failed[0][0]} fails" if result.returncode else ""


def main(folder, only):
    copy, accepted = folder.resolve() / "changed", 0
    for name, (file, old, new) in CHANGES.items():
        if only not in (None, name):
            continue
        shutil.rmtree(copy, ignore_errors=True)
        for part in (".", "tests"):
            project = json.loads((DARWIN / part / "antt-project.json").read_text())
            for library, path in project["mounts"].items():
                real = (DARWIN / part / path).resolve()
                project["mounts"][library] = str(copy if real == DARWIN else real)
            source = Path(part, project["src"])
            shutil.copytree(DARWIN / source, copy / source)
            (copy / part / "antt-project.json").write_text(json.dumps(project))
        target = copy / "specs" / f"{file}.antt"
        text = target.read_text()
        if text.count(old) != 1:
            sys.exit(f"{name}: {file} has {text.count(old)} times {old}")
        target.write_text(text.replace(old, new))
        how = failure(copy) or failure(copy / "tests")
        accepted += not how
        print(f"{'refused' if how else 'ACCEPTED'}: {name}: {how}", flush=True)
    print(accepted, "changes accepted")
    return bool(accepted)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) == 3 else None))
