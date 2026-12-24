#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# rebuild.sh OUTPUT [CRATE..]: makes a compiler from stage 4 of ../../bootstrap-darwin.sh in which only these crates are
# built again, by default those with files in overlay/. A crate is named by its Bazel label, without the leading slashes.
#
# This is for trying a change of a generator, in seconds. The compiler still has the old hash of the sources, so it takes the
# library's files that stage 4's wrote. Build them again for a test of the change, as tests/programs.py does with FRESH=1.
# The script refuses a crate whose interface has changed, since the crates above it would need a build too.

if [ -z "${RATTLE_DARWIN_SHELL:-}" ]; then
  export PATH=${GNU:-$HOME/opt/gnu}/bin:$HOME/.cargo/bin:$PATH RATTLE_DARWIN_SHELL=1
  exec bash "$0" "$@"
fi

set -euo pipefail
shopt -s inherit_errexit
[ $# -gt 0 ] || { echo "usage: $0 OUTPUT [CRATE..]" >&2; exit 2; }
output=$(realpath -m "$1") changed=("${@:2}")
cd "$(dirname "$0")/../.."
source bootstrap/steps.sh
export TARGET=aarch64-darwin
folder=build/rebuilt

lay_overlay
if [ ${#changed[@]} = 0 ]; then
  for crate in $(crates compiler/cli/rattle); do
    [ ! -d "bootstrap/darwin/overlay/${crate%:*}/src" ] || changed+=("$crate")
  done
fi

rm -rf $folder
mkdir $folder
# Copies that share their blocks with the originals.
/bin/cp -c build/stage4/*.{object,interface,codegen-interface} $folder

jobs=()
for crate in "${changed[@]}"; do
  source_step build/rattle $folder "$crate" object &
  jobs+=($!)
done
for job in "${jobs[@]}"; do wait "$job"; done

# These are the inputs of the steps above, so they are written after those.
for crate in "${changed[@]}"; do
  for step in interface codegen-interface; do
    source_step build/rattle $folder "$crate" $step
    cmp "$folder/$(name "$crate").$step" "build/stage4/$(name "$crate").$step" ||
      { echo "error: the interface of $crate has changed, so run ./bootstrap-darwin.sh build/rattle" >&2; exit 1; }
  done
done
link_native build/rattle $folder rattle $image
install $folder/rattle "$output"
