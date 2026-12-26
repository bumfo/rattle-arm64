#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Checks the statement about programs for macOS, the proof about the linker's files, the lemmas about the
statement, that a verdict is its premise, the step from store buffers to Arm's memory in order, and the examples in
tests, with plain antt.

usage: check.py [arguments of `antt check`]
       check.py --calls FILE [COUNT]
                                compares `darwin_calls` with the calls in a file that
                                a64-model/macos/tests/check.py has written, and with COUNT random
                                replies to each

It writes folders below rattle/build for antt to load: call-table, as bootstrap/steps.sh does,
behavior-darwin, which is refinement/behavior with the target of behavior/TheTarget.antt,
instances-darwin, function-darwin and threads-darwin, which are those libraries on top of it,
behavior-tests-darwin, which has one file of its tests for that target, and traces-darwin, which has
one file of refinement/linux/specs. ANTT names another antt than
../antt/target/release/antt.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, "../../../.."))
MODEL = os.path.join(RATTLE, "../x86-model")
BUILD = os.path.join(RATTLE, "build")


def write(path, text):
    """An unchanged file stays as it is, since antt's cache goes by its content and another may read it."""
    if os.path.exists(path) and open(path).read() == text:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as out:
        out.write(text)


def body(text):
    """All but the license header, which the lock's sums leave out."""
    lines = text.splitlines(keepends=True)
    if lines and lines[0].startswith("-- Copyright "):
        end = 0
        for number, line in enumerate(lines):
            if not re.match(r"--( .*)?$", line):
                break
            if re.match(r"-- (SPDX-License-Identifier: |Modified by )", line):
                end = number + 1
                break
        return "".join(lines[end:])
    return text


def write_call_table():
    out = os.path.join(BUILD, "call-table/src")
    parents = {}
    for line in open(os.path.join(RATTLE, "logic/linux/table/model.lock")):
        wanted, path = line.split()
        text = body(open(os.path.join(MODEL, path)).read())
        if hashlib.sha256(text.encode()).hexdigest() != wanted:
            sys.exit(f"{path} in the model of x86 differs from logic/linux/table/model.lock")
        module = path.split("/", 3)[3]
        write(os.path.join(out, module), re.sub(r"\bX86(User)?\.([A-Z])", r"RattleCallTable.\2", text))
        parent = ""
        for part in module.removesuffix(".antt").split("/"):
            parents.setdefault(parent, {})[f"pub mod {part}\n"] = None
            parent += "/" + part
    for parent, children in parents.items():
        if not os.path.exists(out + parent + ".antt"):
            write(out + parent + "/Lib.antt", "".join(children))


def write_library(name, changed={}):
    """A library beside this folder, for the Mac's target. `changed` has other texts for some of its files."""
    source, out = os.path.join(HERE, "..", name), os.path.join(BUILD, name + "-darwin")
    wanted = dict(changed)
    for folder, _, names in os.walk(os.path.join(source, "src")):
        for file in names:
            path = os.path.join(folder, file)
            wanted.setdefault(os.path.relpath(path, source), open(path).read())
    project = json.load(open(os.path.join(source, "antt-project.json")))
    for library, path in project["mounts"].items():
        # That folder is three levels nearer to the top than this one's.
        up = "../../../../"
        project["mounts"][library] = "../../" + path[len(up):] if path.startswith(up) else path + "-darwin"
    wanted["antt-project.json"] = json.dumps(project, indent=2)
    for path, text in wanted.items():
        write(os.path.join(out, path), text)
    for folder, _, names in os.walk(out):
        for file in names:
            path = os.path.join(folder, file)
            if os.path.relpath(path, out) not in wanted:
                os.remove(path)


def write_starting():
    """Upstream's proof of how a program with inputs starts, for this target."""
    source, out = os.path.join(HERE, "../behavior/tests"), os.path.join(BUILD, "behavior-tests-darwin")
    text = open(os.path.join(source, "src/Starting.antt")).read()
    head, rest = text.split("from RattleLanguage.Target use max_type_size, x86_64\n")
    head += "from RattleBehavior.TheTarget use the_target\nfrom RattleLanguage.Target use max_type_size\n"
    write(os.path.join(out, "src/Starting.antt"), head + re.sub(r"\bx86_64\b", "the_target", rest))
    write(os.path.join(out, "src/Lib.antt"), "pub mod Starting\n")
    project = json.load(open(os.path.join(source, "antt-project.json")))
    for name, path in project["mounts"].items():
        project["mounts"][name] = path.replace("../../../../../", "../../")
    project["mounts"]["RattleBehavior"] = "../behavior-darwin"
    write(os.path.join(out, "antt-project.json"), json.dumps(project))


def write_traces():
    """Upstream's proof of how a trace grows, which names nothing of Linux but lies in its folder."""
    out = os.path.join(BUILD, "traces-darwin")
    write(os.path.join(out, "src/Traces.antt"), open(os.path.join(HERE, "../linux/specs/Lemmas/Traces.antt")).read())
    write(os.path.join(out, "src/Lib.antt"), "pub mod Traces\n")
    project = json.load(open(os.path.join(BUILD, "threads-darwin/antt-project.json")))
    project["name"] = "RattleTraces"
    project["mounts"]["RattleGuarantees"] = "../../logic/guarantees"
    write(os.path.join(out, "antt-project.json"), json.dumps(project))


def random_reply(call, random):
    """A reply that often is one that the function may give. `random` gives the same ones in each run."""
    rooms, sizes = [], [0, 1]
    for argument in call["arguments"]:
        (kind, it), = argument.items()
        rooms += [it] if kind == "output" else [len(it)] if kind == "update" else it if kind == "outputs" else []
        sizes += [it] if kind == "output" else [len(it)] if kind in ("input", "string", "update") else []
        sizes += [sum(it)] if kind == "outputs" else [sum(map(len, it))] if kind == "inputs" else []
    result = random.choice([0, 1, *sizes, max(sizes) + 1, 2**31 - 1, 2**31, 2**32 - 1, 2**32 - 1, 2**32, 2**63, 2**64 - 2, 2**64 - 1, 2**64 - 1])
    outputs = [[random.choice([0, 1, 255]) for _ in range(random.choice([room, room, 0, room // 2, room + 1]))] for room in rooms]
    return result, random.choice([0, 1, 2, 35, 4095, 4096]), outputs[:random.choice([len(outputs)] * 9 + [0])]


def compare_calls(antt, file, count):
    """Each recorded call that the outside answers has to be one that MIR allows, if MIR can make it. So has
    each of `count` random replies to it, if the model allows that."""
    import random
    sys.path.insert(0, os.path.join(RATTLE, "../a64-model/macos/tests"))
    import check as records
    source = random.Random(1)
    folder = os.path.join(BUILD, "calls-darwin")
    project = json.load(open(os.path.join(HERE, "antt-project.json")))
    mounts = {name: os.path.normpath(os.path.join(HERE, path)) for name, path in project["mounts"].items()}
    project.update(name="DarwinCalls", src="src", mounts={**mounts, "RattleDarwin": HERE})
    calls = [json.loads(line) for line in open(file)]
    # The memory here is a list, which is too slow for a list of 1,024 buffers.
    calls = [it for it in calls if "arguments" in it]
    calls = [it for it in calls if all(len(a.get("inputs", [])) < 100 for a in it["arguments"])]
    functions, table = records.names(), records.rows()
    write(os.path.join(folder, "antt-project.json"), json.dumps(project))
    write(os.path.join(folder, "src/Lib.antt"), "mod Agree\nmod Records\n")
    write(os.path.join(folder, "src/Agree.antt"), open(os.path.join(HERE, "tests/Agree.antt")).read())
    head = ("from DarwinCalls.Agree use Seen, code, is_allowed\nuse MacOS.Machine.Interface.{Arg}\n"
            "from MacOS.Machine.Interface use Reply, null\n"
            f"from MacOS.Function use {', '.join(sorted(set(functions.values())))}\n"
            "from Prim.Native.Nat use ℕ, ◌*◌, ◌+◌\nfrom std.List use List, [], ◌∷◌\n\n")
    codes, random_codes = [], []
    for start in range(0, len(calls), 20):
        text, names = head, []
        for number, it in enumerate(calls[start:start + 20]):
            function = functions[it["call"]]
            text += (f"abbrev r{number} : Reply → Seen\nr{number} reply = record {{ asked = {records.request(it, function)};"
                     f" reply = reply; registers = {records.numbers(it['x'])}; before = {records.areas(it, 'before')} }}\n\n")
            replies = [records.reply(it, table.get(function, "long"))]
            for _ in range(count):
                result, error, outputs = random_reply(it, source)
                replies.append(f"record {{ result = {result}; error = {error};"
                               f" outputs = {records.list_of(map(records.numbers, outputs))} }}")
            for index, reply in enumerate(replies):
                names.append(f"s{number}_{index}")
                text += f"abbrev {names[-1]} : Seen\n{names[-1]} = r{number} ({reply})\n\n"
        text += f"abbrev codes : List ℕ\ncodes = [ {', '.join(f'2 * code {n} + is_allowed {n}' for n in names)} ]\n"
        write(os.path.join(folder, "src/Records.antt"), text)
        out = subprocess.run([antt, "nf", "src/Records.antt", "codes"], cwd=folder, capture_output=True, text=True)
        if out.returncode:
            sys.exit(out.stdout + out.stderr)
        found = [int(n) for n in re.findall(r"\d+", out.stdout.split("=", 1)[-1])]
        if len(found) != len(names):
            sys.exit(out.stdout)
        codes += [n // 2 for n in found[::count + 1]]
        random_codes += [(n // 2, n % 2) for i, n in enumerate(found) if i % (count + 1)]
    meaning = ["agree", "can't be made by MIR", "other arguments", "other sizes sent",
               "other sizes to fill", "an answer that MIR doesn't allow"]
    for code, it in zip(codes, calls):
        if code:
            print(f"{meaning[code]}: {it['call']}", str([str(a)[:60] for a in it["arguments"]])[:200], it["result"], it["error"])
    print(len(calls), "calls:", ", ".join(f"{codes.count(n)} {text}" for n, text in enumerate(meaning) if n in codes))
    allowed = [code for code, is_allowed in random_codes if is_allowed]
    wrong = sum(code > 1 for code in allowed)
    if count:
        print(len(random_codes), "random replies: the model allows", len(allowed), "and MIR allows all but", wrong, "of these")
    return any(code > 1 for code in codes) or bool(wrong) or bool(count and not allowed)


write_call_table()
write_library("behavior", {"src/TheTarget.antt": open(os.path.join(HERE, "behavior/TheTarget.antt")).read()})
for library in ("instances", "function", "threads"):
    write_library(library)
write_traces()
write_starting()
if sys.argv[1:] == ["--only-write"]:
    sys.exit()
antt = os.environ.get("ANTT", os.path.join(RATTLE, "../antt/target/release/antt"))
if sys.argv[1:2] == ["--calls"]:
    sys.exit(compare_calls(antt, sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0))
# Beside `file/src` are the crates' definitions, and some of those need types that only the compiler makes.
for folder in (".", "file/src", "lemmas", "verdicts", "order", "tests", "order/tests"):
    result = subprocess.run([antt, "check", "-j", os.environ.get("JOBS", "4"), *sys.argv[1:], "."], cwd=os.path.join(HERE, folder))
    if result.returncode:
        sys.exit(result.returncode)
