#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# build-program.sh [--level LEVEL] [--notes] FILE OUTPUT [ARGUMENT..]: makes a macOS program of a crate, whose root module is
# FILE and which uses only the standard library. No theorem covers it, and none of its proofs is checked: in plain Rattle
# a wrong index or an overflow then goes unnoticed. See ../../../ARM64-BOOTSTRAP.md for how to check them.
#
# LEVEL is one of the levels of `rattle build`:
#
#   dev        the default, which compiles quickly
#   o3         optimizes most, and takes longest
#   baseline   the generator that builds the compiler's stage 2. Its code is slow
#
# With --notes, dev and o3 name each function that they leave to the baseline's generator.
#
# It needs what ../../bootstrap-darwin.sh leaves: the compiler, and the library's files in build/stage2. RATTLE and LIBRARY
# name others. The further arguments go to Apple's linker, for a crate that calls C: files to link with, or options for clang.
# At o3 such a crate needs at least one, if only -lSystem, since `rattle build -O3` takes no foreign code.

set -euo pipefail

usage() {
  echo "usage: $0 [--level baseline|dev|o3] [--notes] FILE OUTPUT [ARGUMENT..]" >&2
  exit 2
}

level=dev notes=()
while [[ ${1:-} = --* ]]; do
  case $1 in
    --level) level=${2:-}; shift $(($# < 2 ? $# : 2)) ;;
    --notes) notes=(--notes); shift ;;
    *) usage ;;
  esac
done
case $level in baseline | dev | o3) ;; *) usage ;; esac
[ $# -ge 2 ] || usage

top=$(cd "$(dirname "$0")/../.." && pwd)
rattle=$(realpath "${RATTLE:-$top/build/rattle}") library=$(realpath "${LIBRARY:-$top/build/stage2}")
[ -x "$rattle" ] && [ -e "$library/std.object" ] && { [ $level = baseline ] || [ -e "$library/std.specialized" ]; } ||
  { echo "error: run ./bootstrap-darwin.sh in $top first" >&2; exit 1; }

# A crate's name has only letters, digits and `_`.
name=$(basename "$1") name=${name%.r[st]} name=${name//[^A-Za-z0-9_]/_}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

crates=(core os access heap global alloc std)
common=(--target aarch64-darwin --library-crates "$(IFS=,; echo "${crates[*]}")" --crate-name "$name")
used=()
for crate in "${crates[@]}"; do
  used+=(--interface "$library/$crate.interface" --codegen-interface "$library/$crate.codegen-interface")
done

# take KIND: the library's files of a kind, as `files`.
take() {
  files=()
  for crate in "${crates[@]}"; do files+=("$library/$crate.$1"); done
}

echo "note: this checks no proof, and plain Rattle doesn't test indices or overflow at run time" >&2
if [ $level = o3 ] && [ $# = 2 ]; then
  # It finds a built crate's other files beside its .rti.
  built=() below=
  for crate in "${crates[@]}"; do
    for kind in interface:rti codegen-interface:rtc bodies:rtb; do
      ln -s "$library/$crate.${kind%:*}" "$work/$crate.${kind#*:}"
    done
    built+=("$crate=$work/$crate.rti$below") below+=,$crate
  done
  "$rattle" build --unproved -O3 ${notes[@]+"${notes[@]}"} "${common[@]}" --output "$work/image" "${built[@]}" "$name=$1$below"
else
  case $level in
    baseline)
      "$rattle" object --baseline "${common[@]}" "${used[@]}" --output "$work/object" "$1"
      take object ;;
    dev)
      "$rattle" bodies "${common[@]}" "${used[@]}" --output "$work/bodies" "$1"
      take export
      "$rattle" object ${notes[@]+"${notes[@]}"} "${common[@]}" --output "$work/object" "$work/bodies" "${files[@]}"
      take specialized ;;
    o3)
      # One object of all crates.
      "$rattle" bodies "${common[@]}" "${used[@]}" --output "$work/bodies" "$1"
      take bodies
      "$rattle" object -O3 --whole-program ${notes[@]+"${notes[@]}"} "${common[@]}" --output "$work/object" "$work/bodies" "${files[@]}"
      files=() ;;
  esac
  "$rattle" link --unproved "${common[@]}" --output "$work/image" ${files[@]+"${files[@]}"} "$work/object"
fi
"$top/bootstrap/darwin/link-image.sh" "$work/image" "$2" "${@:3}"
