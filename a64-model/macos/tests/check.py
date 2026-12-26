#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Compares what macOS did with what the model allows.

    check.py run FOLDER [disturbed]
                                   builds calls.c, runs it, and writes FOLDER/calls.json. If disturbed, it stops and
                                   continues the process again and again, and sends it signals that it ignores
    check.py compare FILE FOLDER [MODEL]
                                   lets AnTT follow each call of such a file, and changed ones

The second needs no Mac. ANTT names the `antt` program. FOLDER gets the generated files. A changed record
is a control: it has one wrong thing, and the contract must refuse it. MODEL is another folder than ../antt to
take the contracts from. The records and controls stay those that this folder's table asks for."""

import json
import os
import random
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORD = 1 << 64


IGNORED = [signal.SIGURG, signal.SIGCONT, signal.SIGCHLD, signal.SIGIO, signal.SIGWINCH, signal.SIGINFO]


def disturb(process):
    """Until it ends. Nothing here depends on when a signal arrives, so the random times need no seed."""
    count = 0
    while process.poll() is None:
        for number in [random.choice(IGNORED), signal.SIGSTOP, random.choice(IGNORED), signal.SIGCONT]:
            process.send_signal(number)
            count += 1
            time.sleep(random.random() * 0.001)
    print(count, "signals sent")


def run(folder, disturbed=False):
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / "calls"
    subprocess.run(["clang", "-O1", "-Wall", "-Wextra", "-Wno-unused-value", "-o", program, HERE / "calls.c"], check=True)
    # Files, since nobody would empty a pipe while the process is disturbed.
    with open(folder / "out", "w+") as out, open(folder / "err", "w+") as err:
        process = subprocess.Popen([program, folder / "calls-files"], stdout=out, stderr=err)
        if disturbed:
            disturb(process)
        status = process.wait()
        out.seek(0), err.seek(0)
        output, errors = out.read(), err.read()
    build = subprocess.run(["sw_vers"], capture_output=True, text=True).stdout
    versions = dict(line.split(":", 1) for line in build.splitlines())
    chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    host = {"macos": versions["ProductVersion"].strip(), "build": versions["BuildVersion"].strip(), "chip": chip}
    (folder / "calls.json").write_text(json.dumps(host) + "\n" + output)
    print(host, output.splitlines()[-1], errors, "status", status)
    return status


# ---- Terms

def names():
    text = (HERE / "../table/src/Function.antt").read_text()
    return {symbol[1:]: name for name, symbol in re.findall(r'^symbol (\w+) = "(\w+)"', text, re.M)}


def rows():
    text = (HERE / "../table/src/Contracts/Table.antt").read_text()
    return dict(re.findall(r"^row_of (\w+) = row (?:Result\.)?(\w+|\(\w+ \d\))", text, re.M))


INTS = {"zero", "zero_or_told", "small", "flag", "any_int"}


def list_of(items):
    items = list(items)
    return "[ " + ", ".join(items) + " ]" if items else "[]"


def numbers(items):
    return list_of(map(str, items))


def arg(it):
    (kind, content), = it.items()
    if kind == "null":
        return "null"
    if kind in ("value", "output"):
        return f"Arg.{kind} {content}"
    if kind == "inputs":
        return f"Arg.inputs {list_of(map(numbers, content))}"
    return f"Arg.{kind} {numbers(content)}"


def areas(it, key):
    return list_of(f"record {{ start = {a['start']}; bytes = {numbers(a.get(key, a['before']))} }}" for a in it["memory"])


def shown_result(row, it):
    if row.startswith("(same_as"):
        return int(it["result"] == it["x"][0])
    return it.get("result", 0) % (1 << 32) if row in INTS else it.get("result", 0)


def request(it, function):
    first = it["arguments"][0] if it["arguments"] else {}
    mark = it["x"][0] >> 32 if "value" in first else 0
    return (f"record {{ function = {function}; arguments = {list_of(map(arg, it['arguments']))};"
            f" mark = {it.get('mark', mark)} }}")


def reply(it, row):
    return (f"record {{ result = {shown_result(row, it)}; error = {it.get('error', 0)};"
            f" outputs = {list_of(map(numbers, it.get('outputs', [])))} }}")


def term(it, functions, table):
    function = functions[it["call"]]
    asked = f"some ({request(it, function)})" if "arguments" in it else "none"
    result = it.get("result", 0)
    row = table.get(function, "long")
    # What a function leaves in memory may be its choice.
    choices = {0, it.get("error", 0), result, result % (1 << 32)}
    choices |= {int.from_bytes(bytes(a.get("after", a["before"])[:size]), "little") for a in it["memory"] for size in (8, 64)}
    attribute = "none"
    if "attribute" in it:
        has = it["attribute"]
        attribute = f"some ({has['start']}, ({numbers(has['bytes'])}, {str(has['is_detached']).lower()}))"
    exited = f"some {it['exited']}" if "exited" in it else "none"
    return (f"record {{ function = {function}; registers = {numbers(it['x'])};"
            f" stack = {numbers(it['stack'].to_bytes(8, 'little'))};"
            f" before = {areas(it, 'before')}; after = {areas(it, 'after')}; asked = {asked};"
            f" reply = {reply(it, row)};"
            f" result = {result}; error = {it.get('error', 0)}; exited = {exited};"
            f" candidates = {numbers(sorted(choices))}; errno_at = {it.get('errno_at', 0)};"
            f" attribute = {attribute}; has_sleeper = {str(it.get('has_sleeper', False)).lower()} }}")


# ---- Wrong records

def copy(it):
    return json.loads(json.dumps(it))


def wrong_ones(it, functions, table):
    """Each is the record with one thing wrong, and what that is."""
    function = functions[it["call"]]
    row = table.get(function, "")
    if "exited" in it:
        other = copy(it)
        other["exited"] = (it["exited"] + 1) % 256
        yield "another status", other
        return
    has_failed = it["result"] % (1 << 32) == (1 << 32) - 1 or (row.startswith("(same_as") and it["result"] == 0)
    if has_failed and row not in ("zero_or_told", "any_int", "any_long", "flag"):
        other = copy(it)
        other["error"] = 0
        yield "a failure without an error", other
        other = copy(it)
        other["error"] = 4096
        yield "a failure with no such error", other
    # -2 is no result that any of the others has.
    if row not in ("any_long", "any_int") and function != "sched_yield":
        other = copy(it)
        other["result"] = WORD - 2
        yield "a result of -2", other
    if row in ("(used 1)", "(used 2)") and not has_failed:
        other = copy(it)
        other["result"] = 1 + sum(a.get("output", len(a.get("input", []))) + sum(a.get("outputs", [])) + sum(map(len, a.get("inputs", [])))
                                  for a in it["arguments"])
        yield "more than the buffer has", other
    for i, area in enumerate(it["memory"]):
        other = copy(it)
        after = other["memory"][i].setdefault("after", list(area["before"]))
        after[-1] ^= 1
        yield "a changed byte after a buffer", other
    for i, a in enumerate(it.get("arguments", [])):
        other = copy(it)
        (kind, content), = a.items()
        if kind in ("value", "output"):
            other["arguments"][i][kind] = content + 1
        elif kind == "null":
            other["arguments"][i] = {"value": 0}
        elif kind in ("string", "input", "update"):
            other["arguments"][i][kind] = content + [1]
        else:
            other["arguments"][i][kind] = content + [content[0] if content else ([] if kind == "inputs" else 0)]
        yield "another argument", other
    if "arguments" in it and it["arguments"] and "value" in it["arguments"][0]:
        other = copy(it)
        other["mark"] = (it["x"][0] >> 32) + 1
        yield "another mark", other
    if it.get("outputs") and it["outputs"][0]:
        for area in it["memory"]:
            content, output = area.get("after", area["before"]), it["outputs"][0]
            # The byte that is there after the buffer, so that the memory after the call agrees.
            if content[:len(output)] == output:
                other = copy(it)
                other["outputs"][0].append(content[len(output)])
                yield "a longer output", other
                break
        other = copy(it)
        other["outputs"][0][0] = 256
        yield "a byte of 256", other
        other = copy(it)
        other["outputs"].pop()
        yield "an output less", other
    if function == "getcwd" and not has_failed and it["result"]:
        other = copy(it)
        for area in other["memory"]:
            area["after"] = [b or 1 for b in area["after"]]
        other["outputs"] = [[b or 1 for b in other["outputs"][0]]]
        yield "a name without an end", other


HEAD = """from Follows.Follow use Seen, is_followed
use MacOS.Machine.Interface.{Arg}
from MacOS.Machine.Interface use null
from MacOS.Function use %s
from Prim.Native.Nat use ℕ
from std.Bool use Bool, cond, false, true
from std.List use List, [], ◌++◌, ◌∷◌
from std.Option use none, some

"""


def evaluate(folder, terms, model):
    """The numbers of the terms that the contracts don't allow."""
    project = folder / "follow"
    (project / "src").mkdir(parents=True, exist_ok=True)
    lib = (HERE / "../../../antt/lib").resolve()
    mounts = {"MacOS": model.resolve(), "A64": (model / "../../a64/antt").resolve(), "std": lib, "native": lib / "native"}
    (project / "antt-project.json").write_text(json.dumps({
        "name": "Follows", "src": "src", "mounts": {k: str(v) for k, v in mounts.items()},
        "native-extensions": ["nat", "char", "string"]}))
    (project / "src/Follow.antt").write_text((HERE / "Follow.antt").read_text())
    (project / "src/Lib.antt").write_text("mod Follow\nmod Records\n")
    env = dict(os.environ)
    env.setdefault("ANTT_CACHE_DIR", str(folder / "cache"))
    refused = []
    size = 150
    for start in range(0, len(terms), size):
        part = terms[start:start + size]
        text = HEAD % ", ".join(sorted(set(names().values())))
        for i, it in enumerate(part):
            text += f"abbrev r{i} : Seen\nr{i} = {it}\n\n"
        checks = "\n    ++ ".join(f"cond (is_followed r{i}) [] [ {start + i} ]" for i in range(len(part)))
        text += f"abbrev refused : List ℕ\nrefused =\n    {checks}\n"
        (project / "src/Records.antt").write_text(text)
        out = subprocess.run([env.get("ANTT", "antt"), "nf", "src/Records.antt", "refused"], cwd=project, env=env,
                             capture_output=True, text=True)
        if out.returncode or "∷" not in out.stdout and "[" not in out.stdout:
            sys.exit((out.stdout + out.stderr)[:3000])
        refused += map(int, re.findall(r"\d+", out.stdout.split("=", 1)[-1]))
    return refused


def compare(file, folder, model=HERE / "../antt"):
    lines = [json.loads(line) for line in file.read_text().splitlines()]
    calls = [it for it in lines if "call" in it]
    functions, table = names(), rows()
    missing = set(functions) - {it["call"] for it in calls}
    broken = [it for it in lines if it.get("holds") is False or it.get("keeps") is False]
    refused = evaluate(folder, [term(it, functions, table) for it in calls], model)
    print({k: v for k, v in lines[0].items() if k != "call"})
    print(f"{len(calls)} calls of {len(functions) - len(missing)} of {len(functions)} functions,"
          f" {sum('holds' in it for it in lines)} other properties, {len(broken)} broken")
    for it in lines:
        if "skipped" in it:
            print("skipped:", it["skipped"], "errno", it["errno"])
    for i in refused:
        print("not allowed:", json.dumps(calls[i])[:600])
    controls = [(name, it) for call in calls if len(call["memory"]) < 100 for name, it in wrong_ones(call, functions, table)]
    seen = set(evaluate(folder, [term(it, functions, table) for _, it in controls], model))
    missed = [it for i, it in enumerate(controls) if i not in seen]
    print(f"{len(refused)} calls refused, {len(controls)} changed records, {len(missed)} of them not refused")
    for name, it in missed[:20]:
        print("not refused:", name, json.dumps(it)[:500])
    print("most stack that a call used:", max(it.get("used", 0) for it in calls), "bytes")
    return bool(missing or broken or refused or missed)


if __name__ == "__main__":
    if len(sys.argv) in (3, 4) and sys.argv[1] == "run" and sys.argv[3:] in ([], ["disturbed"]):
        sys.exit(run(Path(sys.argv[2]), len(sys.argv) == 4))
    if len(sys.argv) in (4, 5) and sys.argv[1] == "compare":
        sys.exit(compare(*map(Path, sys.argv[2:])))
    sys.exit(__doc__)
