#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# build-program.sh FILE OUTPUT [ARGUMENT..]: makes a macOS program of a crate, whose root module is FILE and
# which uses only the standard library. No theorem covers it, and none of its proofs is checked: in plain Rattle
# a wrong index or an overflow then goes unnoticed. See ../../../ARM64-BOOTSTRAP.md for how to check them.
#
# It needs what ../../bootstrap-darwin.sh leaves: the compiler, and the library's files from stage 4. The
# further arguments go to Apple's linker, for a crate that calls C: files to link with, or options for clang.

set -euo pipefail

if [ $# -lt 2 ]; then
  echo "usage: $0 FILE OUTPUT [ARGUMENT..]" >&2
  exit 2
fi

top=$(cd "$(dirname "$0")/../.." && pwd)
rattle=$top/build/rattle library=$top/build/stage4 crates=(core os access heap global alloc std)
[ -x "$rattle" ] && [ -e "$library/std.object" ] ||
  { echo "error: run ./bootstrap-darwin.sh in $top first" >&2; exit 1; }

# A crate's name has only letters, digits and `_`.
name=$(basename "$1") name=${name%.r[st]} name=${name//[^A-Za-z0-9_]/_}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

common=(--target aarch64-darwin --library-crates "$(IFS=,; echo "${crates[*]}")" --crate-name "$name")
used=() objects=()
for crate in "${crates[@]}"; do
  used+=(--interface "$library/$crate.interface" --codegen-interface "$library/$crate.codegen-interface")
  objects+=("$library/$crate.object")
done

echo "note: this checks no proof, and plain Rattle doesn't test indices or overflow at run time" >&2
"$rattle" object --baseline "${common[@]}" "${used[@]}" --output "$work/object" "$1"
"$rattle" link --unproved "${common[@]}" --output "$work/image" "${objects[@]}" "$work/object"
"$top/bootstrap/darwin/link-image.sh" "$work/image" "$2" "${@:3}"
