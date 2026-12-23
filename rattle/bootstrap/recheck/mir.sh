#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified by the rattle-arm64 authors, 2026-12-23

# mir.sh COMPILER FOLDER: prints the file of MIR that the compiler's step `mir` makes of that program.
# Leave THREADS at 1 for a compiler that antt built.

set -euo pipefail
shopt -s inherit_errexit
compiler=$(realpath "$1")
cd "$(dirname "$0")/../.."
source bootstrap/steps.sh
archive=(tar c --format=ustar --dereference --hard-dereference -T -)
if [ "$(uname -s)" = Darwin ]; then
  # macOS's own tar has other options, and would add files for what else the Mac knows of a file.
  archive=(/usr/bin/tar -c --format ustar -L --no-mac-metadata -f - -T -)
  enter_linux_sources build/mir-sources
fi

words=() folders=()
for crate in $(crates "$2"); do
  words+=("$(name "$crate")=$(root "$crate")$(for below in $(dependencies "$crate"); do printf ,%s "$(name "$below")"; done)")
  folders+=("$(dirname "$(root "$crate")")")
done
find "${folders[@]}" -name '*.rt' | "${archive[@]}" |
  ${RUN_UNDER:-} "$compiler" mir --threads "${THREADS:-1}" --library-crates core,os,access,heap,global,alloc,std "${words[@]}"
