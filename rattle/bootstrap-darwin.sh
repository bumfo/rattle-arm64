#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Builds the compiler on macOS on Apple Silicon. ../ARM64-BOOTSTRAP.md has the design.
#
#   Stage 0 is antt, which Cargo builds for aarch64-apple-darwin.
#   Stage 1 is a slow compiler with no prover, which antt builds with the reference and the A64 backend.
#   Stage 2 is the whole compiler in native A64 code, which stage 1 builds with the baseline code generator.
#   Stages 3 and 4 are the same, each built by the one before. The two have to be equal, byte for byte.
#
# No stage has a theorem: there is no model of AArch64 or of macOS.
#
# bootstrap/darwin/setup-host.sh installs the GNU tools and Rust that this needs. With --stage0-only or
# --stage1-only it stops after that stage. Given a compiler, as in `./bootstrap-darwin.sh build/rattle`, it has
# that build stage 1, which is much faster. All of them write x86-64 code by default, and native A64 code with
# `--target aarch64-darwin`.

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

# Every step is for this Mac, but for AnTT's, which take upstream's std and translate its system calls.
export TARGET=aarch64-darwin

# link_native COMPILER FOLDER NAME [LIBRARY]: links a macOS program, with what Cargo built if that is given.
link_native() {
  link "$1" "$2" "$3" --target $TARGET
  mv --no-target-directory "$2/$3" "$2/$3.image"
  bootstrap/darwin/link-image.sh "$2/$3.image" "$2/$3" "${@:4}"
}

echo "Stage 1"
if [ "$given" ]; then
  compile "$given" build/stage1 compiler/cli/bootstrap
  link_native "$given" build/stage1 bootstrap
else
  TARGET='' BOOTSTRAP_TARGET=a64 compile_with_antt build/stage1/bootstrap.image
  bootstrap/darwin/link-image.sh build/stage1/bootstrap.image build/stage1/bootstrap
fi

if [ "$stop_after" = 1 ]; then
  echo "Stopped after stage 1, as asked."
  exit 0
fi

echo "Stage 2"
compile_with_prover build/stage1/bootstrap build/stage2
build_image
link_native build/stage1/bootstrap build/stage2 rattle $image

for stage in 3 4; do
  echo "Stage $stage"
  compile build/stage$((stage - 1))/rattle build/stage$stage compiler/cli/rattle
  link_native build/stage$((stage - 1))/rattle build/stage$stage rattle $image
done

diff --recursive --brief build/stage3 build/stage4
install build/stage4/rattle build/rattle
# bootstrap/darwin/build-target.py takes these from there, for programs at dev and O3.
write_library build/rattle build/stage4
echo "Stages 3 and 4 are equal. The compiler is build/rattle, and no theorem covers it."
shasum -a 256 build/rattle
