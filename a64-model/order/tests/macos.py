#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""Weakens one rule of `../macos` at a time and expects that a proof then fails.

    python3 -I macos.py --antt ANTT --work DIR [--only NAME] [--jobs N]

DIR is a folder for changed copies of the model and for AnTT's cache. A change takes away a premise of the
theorems about a process, a promise of Arm's model, or makes the machine with store buffers do less than Arm
does. If all proofs were still accepted, that rule would be one that nothing needs, or the theorem would say
less than it seems. A proof that fails doesn't show that the weaker statement is false. For some there are programs
that show it, in `Examples` here and of `../instructions`.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.normpath(os.path.join(HERE, "..", ".."))

# The file, what stands there once, and what to write instead.
CHANGES = {
    "a thread may load old stores for ever": (
        "Model.antt",
        "(views (suc after) id).is_late store ≡ true)",
        "(views (suc after) id).is_late store ≡ (views (suc after) id).is_late store)"),
    "a promise may stay open for ever": (
        "Model.antt",
        "((views later ((memory time).message store).by).views.made store ≡ true)",
        "((views later ((memory time).message store).by).views.made store ≡ (views later ((memory time).message store).by).views.made store)"),
    "a promise may be one that can't be kept": (
        "Model.antt",
        "→ (later.message time).by ≡ id\n          → v.views.made time ≡ true)",
        "→ (later.message time).by ≡ id\n          → v.views.made time ≡ v.views.made time)"),
    "a settled state may have open promises": (
        "Model.antt",
        "→ time ≤ memory.length\n    → (views (memory.message time).by).views.made time ≡ true",
        "→ time ≤ memory.length\n    → (views (memory.message time).by).views.made time ≡ (views (memory.message time).by).views.made time"),
    "nothing waits for x19 to x29 after a function": (
        "Model.antt",
        "returns = λ v. record v { views = passed leaves_needs v.views };",
        "returns = λ v. record v { views = passed (sets_needs 18) no_views };"),
    "with store buffers each call waits for an empty buffer": (
        "Buffers.antt",
        "calls : (is_drained ≡ true → buffer ≡ []) →",
        "calls : (is_drained ≡ is_drained → buffer ≡ []) →"),
    "with store buffers a function's stores are in memory at once": (
        "Buffers.antt",
        "fills : Fills ram buffer address bytes ram (buffer ++ filling address bytes)",
        "fills : buffer ≡ [] → Fills ram buffer address bytes ram (buffer ++ filling address bytes)"),
    "two buffers may have stores to the same byte": (
        "Runs/Calm.antt",
        "→ holds address (now.views other) ≡ false",
        "→ holds address (now.views other) ≡ holds address (now.views other)"),
    "a thread may load a byte for which a plain store waits": (
        "Runs/Calm.antt",
        "→ ¬ LoadsNext other address is_plain",
        "→ LoadsNext other address is_plain → LoadsNext other address is_plain"),
    "a byte may change that a thread loads plainly next": (
        "Runs/Calm.antt",
        "→ after address ≡ now.memory address",
        "→ after address ≡ after address"),
    "the bytes that a function reads aren't loads": (
        "Runs/Calm.antt",
        "→ in_part start size address ≡ true",
        "→ in_part start 0 address ≡ true"),
    "a string that a function reads isn't loaded": (
        "Runs/Calm.antt",
        "→ offset < path_bytes",
        "→ offset < 0"),
    "the comparison before a sleep isn't a load": (
        "Runs/Calm.antt",
        "→ in_part start 4 address ≡ true",
        "→ in_part start 0 address ≡ true"),
    "code needn't wait": (
        "Runs/Same.antt",
        "    → RunWaits reached\n",
        "    → ArmReaches (code T) arm\n"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--antt", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--only")
    parser.add_argument("--jobs", type=int, default=4)
    given = parser.parse_args()
    if given.only and given.only not in CHANGES:
        sys.exit("no such change: " + given.only)
    antt = os.path.abspath(given.antt)
    changed = os.path.join(os.path.abspath(given.work), "changed")
    env = dict(os.environ, ANTT_CACHE_DIR=os.path.join(os.path.abspath(given.work), "cache"))
    accepted = 0
    for name, change in [("nothing", None), *CHANGES.items()]:
        if given.only and change and name != given.only:
            continue
        copy = os.path.join(changed, "a64-model")
        shutil.rmtree(changed, ignore_errors=True)
        for part in ("macos/antt", "macos/table", "a64/antt", "order/bytes", "order/instructions", "order/macos"):
            shutil.copytree(os.path.join(TOP, part), os.path.join(copy, part))
        for other in ("antt", "x86-model"):
            os.symlink(os.path.realpath(os.path.join(TOP, "..", other)), os.path.join(changed, other))
        project = os.path.join(copy, "order/macos")
        if change:
            path, old, new = change
            target = os.path.join(project, "MacOSOrder", path)
            text = open(target).read()
            if text.count(old) != 1:
                sys.exit(f"{name}: {path} has {text.count(old)} times {old}")
            with open(target, "w") as out:
                out.write(text.replace(old, new))
        result = subprocess.run([antt, "check", "-j", str(given.jobs), "."], cwd=project, env=env, capture_output=True, text=True)
        shown = result.stdout + result.stderr
        if change is None:
            if result.returncode:
                sys.exit("without a change AnTT refuses:\n" + shown[-2000:])
            print("ok       without a change all proofs are accepted", flush=True)
            continue
        failed = [m for m in re.findall(r"MacOSOrder/(\S+)\.antt:\d+:\d+: (\w+)[^\n]*?in `([^`]+)`", shown) if m[1] not in ("note", "warning")]
        # A change that is no AnTT any more shows nothing.
        broken = re.search(r"\.antt:\d+:\d+: (Scope|Parse)", shown)
        is_refused = result.returncode and failed and not broken
        accepted += not is_refused
        print(f"refused  {name}: {failed[0][2]} of {failed[0][0]} and others" if is_refused else f"ACCEPTED {name}\n{shown[-900:]}", flush=True)
    print(accepted, "changes accepted")
    sys.exit(bool(accepted))


if __name__ == "__main__":
    main()
