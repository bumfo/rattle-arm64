#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Builds the compiler on macOS on Apple Silicon. ../ARM64-BOOTSTRAP.md has the design.
#
#   Stage 0 is antt, which Cargo builds for aarch64-apple-darwin.
#   Stage 1 is a slow compiler with no prover, which antt builds with the reference and the A64 backend.
#   Stage 2 is the compiler in native A64 code, which stage 1 builds with the baseline code generator.
#   Stages 3 and 4 are the same, each built by the one before. The two have to be equal, byte for byte.
#
# No stage has a theorem: there is no model of AArch64 or of macOS.
#
# bootstrap/darwin/setup-host.sh installs the GNU tools and Rust that this needs. With --stage0-only or
# --stage1-only it stops after that stage. Stage 1 writes x86-64 code by default, and native A64 code with
# `--target aarch64-darwin`. Stages 2 to 4 are for now the compiler without the prover (the crate
# compiler/cli/bootstrap), since linking the prover needs foreign calls on AArch64.

if [ -z "${RATTLE_DARWIN_SHELL:-}" ]; then
  # The steps need Bash 4.4 or later and the GNU tools, which macOS lacks.
  export PATH=${GNU:-$HOME/opt/gnu}/bin:$HOME/.cargo/bin:$PATH RATTLE_DARWIN_SHELL=1
  exec bash "$0" "$@"
fi

set -euo pipefail

stop_after=
case ${1:-} in
  --stage0-only) stop_after=0; shift ;;
  --stage1-only) stop_after=1; shift ;;
esac
given=${1:+$(realpath "$1")}
cd "$(dirname "$0")"
source bootstrap/steps.sh

rm -rf build/stage{1..4}
[ "$given" ] || rm -f build/rattle
mkdir -p build/stage{1..4}

# antt trusts its cache, and two builds that share one overwrite each other's modules.
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache

echo "Stage 0"
build_antt
generate_sources
bootstrap/mounts/generate.sh
antt --version

if [ "$stop_after" = 0 ]; then
  echo "Stopped after stage 0, as asked."
  exit 0
fi

# native_stage COMPILER FOLDER: the compiler, without the prover, as a macOS program of native A64 code.
native_stage() {
  TARGET=aarch64-darwin compile "$1" "$2" compiler/cli/bootstrap
  link "$1" "$2" bootstrap --target aarch64-darwin
  mv --no-target-directory "$2/bootstrap" "$2/bootstrap.image"
  bootstrap/darwin/link-image.sh "$2/bootstrap.image" "$2/bootstrap"
}

echo "Stage 1"
if [ "$given" ]; then
  # A compiler from this source or a later one, which writes A64 code when asked.
  native_stage "$given" build/stage1
else
  BOOTSTRAP_TARGET=a64 compile_with_antt build/stage1/bootstrap.image
  bootstrap/darwin/link-image.sh build/stage1/bootstrap.image build/stage1/bootstrap
fi

if [ "$stop_after" = 1 ]; then
  echo "Stopped after stage 1, as asked."
  exit 0
fi

for stage in 2 3 4; do
  echo "Stage $stage"
  native_stage build/stage$((stage - 1))/bootstrap build/stage$stage
done

diff --recursive --brief build/stage3 build/stage4
echo "Stages 3 and 4 are equal. The compiler, without the prover, is build/stage4/bootstrap; no theorem covers it."
shasum -a 256 build/stage4/bootstrap
