#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Starts of a program that Start.antt leaves out, or whose trace doesn't show all that they write.

    launches.py FOLDER

It runs faulty.c, and starts the "hello" of tiny.py with one variable after another that libSystem and dyld look at.
It fails if a variable changes what the program itself writes, or its status, unless the program doesn't start."""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VARIABLES = """
MallocStackLogging=1 MallocStackLoggingNoCompact=1 MallocScribble=1 MallocPreScribble=1 MallocGuardEdges=1
MallocCheckHeapStart=1 MallocCheckHeapEach=1 MallocHelp=1 MallocNanoZone=0 MallocErrorAbort=1 MallocProbGuard=1
MallocZeroOnFree=1 MallocTracing=1 MallocSecureAllocator=0 MallocMaxMagazines=1 MallocQuarantineZone=1
OBJC_HELP=YES OBJC_PRINT_OPTIONS=YES OBJC_PRINT_IMAGES=YES OBJC_PRINT_LOAD_METHODS=YES
OBJC_PRINT_INITIALIZE_METHODS=YES OBJC_PRINT_CLASS_SETUP=YES OBJC_PRINT_PREOPTIMIZATION=YES
DYLD_PRINT_LIBRARIES=1 DYLD_PRINT_SEGMENTS=1 DYLD_PRINT_INITIALIZERS=1 DYLD_PRINT_BINDINGS=1 DYLD_PRINT_ENV=1
DYLD_PRINT_APIS=1 DYLD_PRINT_SEARCHING=1 DYLD_LIBRARY_PATH=/tmp DYLD_ROOT_PATH=/tmp DYLD_IMAGE_SUFFIX=_debug
DYLD_SHARED_REGION=private DYLD_INSERT_LIBRARIES=/usr/lib/libz.dylib LIBDISPATCH_LOG=stderr LIBDISPATCH_DEBUG=1
OS_ACTIVITY_MODE=debug OS_ACTIVITY_DT_MODE=1 PTHREAD_MUTEX_DEFAULT_POLICY=3 COMMAND_MODE=legacy LC_ALL=xx TZ=:/x
""".split()


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    faulty, hello = folder / "faulty", folder / "hello"
    subprocess.run(["clang", "-O1", "-Wall", "-Wextra", "-o", faulty, HERE / "faulty.c"], check=True)
    wrong = subprocess.run([faulty]).returncode
    subprocess.run([sys.executable, HERE / "tiny.py", hello, "hello"], check=True)
    hello.chmod(0o755)
    writes = []
    for variable in VARIABLES:
        # One pipe for both, so that the order shows.
        it = subprocess.run([hello], env=dict([variable.split("=", 1)]), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        before, own, after = it.stdout.partition(b"hi!\n")
        if it.returncode == -5 and not it.stdout:
            print(variable, "doesn't start: SIGTRAP")
        elif it.returncode != 4 or not own or after:
            print(variable, "WRONG:", it.returncode, it.stdout[-200:])
            wrong = 1
        elif before:
            writes.append(f"{variable} ({len(before)} bytes)")
    print(len(VARIABLES), "variables. Before the program's first instruction libSystem writes to descriptor 2 with",
          ", ".join(writes) or "none")
    return wrong


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])) if len(sys.argv) == 2 else __doc__)
