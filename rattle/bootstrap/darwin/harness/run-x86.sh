#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# run-x86.sh PROGRAM ARGUMENT..: runs a program for x86-64 Linux in the VM that `harness.sh setup` made, under Rosetta.
# It is meant for RUN_UNDER of ../../recheck, with the `listing` that antt built for x86-64. Rosetta can't run a compiler
# that Rattle itself built (see harness.sh). With EMULATOR=qemu-x86_64 it runs under QEMU instead, which is slower but
# doesn't depend on what macOS offers.
#
# The program runs in a copy of the current folder's files, in the folder that the VM shares with the Mac. Nothing that it
# writes there is copied back: its result is what it prints.

set -euo pipefail
export PATH=${LIMA:-/opt/homebrew}/bin:$HOME/opt/lima/bin:$PATH
name=rattle-x86 share=$HOME/misc/harness-share/run
limactl list "$name" --format '{{.Status}}' < /dev/null | grep -qx Running ||
  { echo "error: the VM $name isn't running; start it with \`limactl start $name\`" >&2; exit 1; }

mkdir -p "$share"
own=$(mktemp -d "$share/XXXXXX")
trap 'rm -rf "$own"' EXIT
mkdir "$own/files"
cp "$1" "$own/program"
find . -maxdepth 1 -type f -exec cp {} "$own/files" \;
limactl shell --workdir "$own/files" "$name" ${EMULATOR:-} "$own/program" "${@:2}"
