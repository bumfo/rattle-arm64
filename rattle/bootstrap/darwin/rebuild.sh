#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# rebuild.sh [COMPILER]: builds build/quick/rattle again after a change of some crates, in seconds.
#
# The first time, build/quick starts as a copy of build/stage2, which bootstrap-darwin.sh made. After that this compiles each
# crate whose sources differ from those that build/quick was built from, and each crate that uses one whose
# interface changed. COMPILER, by default build/stage1/bootstrap, compiles them with the baseline generator. The new compiler keeps
# the source hash of stage 2, so it takes the library's files of an older one. It is for tests: only the stages
# of bootstrap-darwin.sh show that a compiler builds itself. OUT names another folder than build/quick.

if [ -z "${RATTLE_DARWIN_SHELL:-}" ]; then
  export PATH=${GNU:-$HOME/opt/gnu}/bin:$HOME/.cargo/bin:$PATH RATTLE_DARWIN_SHELL=1
  exec bash "$0" "$@"
fi

set -euo pipefail
cd "$(dirname "$0")/../.."
source bootstrap/steps.sh
compiler=$(realpath "${1:-build/stage1/bootstrap}")
export TARGET=aarch64-darwin
out=${OUT:-build/quick}

sum_of() {
  find "$1" -name '*.r[ts]' | sort | xargs cat | shasum | cut -d ' ' -f 1
}

# Where the sources of a crate come from: its overlay on top of the rest.
folders_of() {
  echo "$1/src"
  [ ! -d "bootstrap/darwin/overlay/$1/src" ] || echo "bootstrap/darwin/overlay/$1/src"
}

all=$(crates compiler/cli/rattle)
if [ ! -d $out ]; then
  mkdir -p $out.new/sums
  /bin/cp -c build/stage2/*.{interface,codegen-interface,object} $out.new
  mv $out.new $out
fi

declare -A changed
built=0
for crate in $all; do
  folder=${crate%:*} own=$out/$(name "$crate")
  [ -d "$folder/src" ] || continue
  now=$(for it in $(folders_of "$folder"); do sum_of "$it"; done | xargs)
  dirty=
  [ "$now" = "$(cat "$out/sums/$(name "$crate")" 2> /dev/null)" ] || dirty=yes
  # The first time, only crates with an overlay may differ from stage 2.
  if [ ! -e "$out/sums/$(name "$crate")" ] && [ -z "${FRESH:-}" ] && [ ! -d "bootstrap/darwin/overlay/$folder/src" ]; then
    dirty=
  fi
  for it in $(dependencies "$crate"); do
    [ -z "${changed[$(name "$it")]:-}" ] || dirty=yes
  done
  if [ "$dirty" ]; then
    echo "  $(name "$crate")"
    if [ -d "bootstrap/darwin/overlay/$folder/src" ]; then
      rm -rf "build/$folder/src"
      mkdir -p "build/$folder"
      cp -RL "$folder/src" "build/$folder"
      cp -R "bootstrap/darwin/overlay/$folder/src" "build/$folder"
    fi
    for it in interface codegen-interface; do
      cp "$own.$it" "$own.$it.old" 2> /dev/null || : > "$own.$it.old"
      source_step "$compiler" $out "$crate" $it
      cmp -s "$own.$it" "$own.$it.old" || changed[$(name "$crate")]=yes
      rm "$own.$it.old"
    done
    source_step "$compiler" $out "$crate" object
    built=$((built + 1))
  fi
  echo "$now" > "$out/sums/$(name "$crate")"
done
echo "compiled $built crates"

link "$compiler" $out rattle --target $TARGET
mv --no-target-directory $out/rattle $out/rattle.image
bootstrap/darwin/link-image.sh $out/rattle.image $out/rattle $image
