#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# build-rust.sh TREE FOLDER: makes Rust of upstream's show cases in the repository's folder `rattle` TREE, and builds
# them with rustc in FOLDER/{faster,lean-zip,exprc,tracer}-{rattle,rust}. The last word is that of to-rust.py --checks.
# RUSTC is the compiler, such as "rustc +nightly-2026-08-15", which has to be a nightly one.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tree=$1 folder=$2
for checks in rattle rust; do
  while read -r name label more; do
    python3 "$here/to-rust.py" --tree "$tree" --checks $checks $more "$label" "$folder/$name-$checks"
    "$folder/$name-$checks/build.sh"
  done << 'END'
faster //examples/zlib/benchmark/drivers/rattle:driver --define variant=faster
lean-zip //examples/zlib/benchmark/drivers/rattle:driver --define variant=lean-zip
exprc //examples/exprc/cli
tracer //examples/ray_tracer/demo
END
done
