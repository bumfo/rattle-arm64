#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified by the rattle-arm64 authors, 2026-12-23

# listing.sh OUTPUT: builds compiler/cli/listing as ../../bootstrap.sh builds stage 1, with only antt.
# Run it after that script, which builds antt and writes the generated crates.
#
# On a Mac, OUTPUT is the same x86-64 Linux program as elsewhere. ../darwin/harness/run-x86.sh runs it there. With
# BOOTSTRAP_TARGET=a64 it is a macOS program instead, and the backend that makes it has no theorem.

set -euo pipefail
shopt -s inherit_errexit
output=$(realpath -m "$1")
cd "$(dirname "$0")/../.."
source bootstrap/steps.sh
link=$PWD/bootstrap/darwin/link-image.sh
[ "$(uname -s)" != Darwin ] || enter_linux_sources "build/$(basename "$output").sources"

rm -rf build/without-antt "$output".{work,cache}
export ANTT_CACHE_DIR=$output.cache
bootstrap/recheck/without-antt.sh build/without-antt
for crate in $(crates compiler/cli/listing); do
  echo "$(name "$crate") $PWD/$(root "$crate")" $(for below in $(dependencies "$crate"); do name "$below"; done)
done | sed "s|/compiler/antt/src/|/build/without-antt/|" > "$output.crates"

# Each job takes up to 4 GiB.
fit=$(available_kib | awk '{ print ($1 < 4.3e6 ? 1 : int($1 / 4.3e6)) }')
JOBS=${JOBS:-$((fit < $(nproc) ? fit : $(nproc)))} WORK=$output.work SKIPPED=$PWD/bootstrap/skipped UNCOMPILED=$PWD/bootstrap/uncompiled \
  reference/stage0/stage0.sh --unproved "$output.crates" "$output"
[ "${BOOTSTRAP_TARGET:-x86_64}" != a64 ] || { mv "$output" "$output.image"; "$link" "$output.image" "$output"; }
