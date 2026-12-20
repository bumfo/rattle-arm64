#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Builds the compiler on macOS on Apple Silicon, as build/rattle. ../ARM64-BOOTSTRAP.md has the design.
#
#   Stage 0 is antt, which Cargo builds for aarch64-apple-darwin.
#   Stage 1 is a slow compiler with no prover, which antt builds with the reference and the A64 backend.
#   Stage 2 is the whole compiler, which stage 1 builds with the baseline code generator.
#   Stages 3 and 4 are the same, each built by the one before. The two have to be equal, byte for byte.
#
# No stage has a theorem: there is no model of AArch64 or of macOS.
#
# bootstrap/darwin/setup-host.sh installs the GNU tools and Rust that this needs. With --stage0-only or
# --stage1-only it stops after that stage. Stages 2 to 4 need the A64 code generator, which isn't written
# yet: until then stage 1 is a compiler that runs on the Mac but writes x86-64 code.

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

echo "Stage 1"
if [ "$given" ]; then
  echo "error: a given compiler can't build stage 1 yet: it would write x86-64 code" >&2
  exit 1
fi
BOOTSTRAP_TARGET=a64 compile_with_antt build/stage1/bootstrap.image
bootstrap/darwin/link-image.sh build/stage1/bootstrap.image build/stage1/bootstrap

if [ "$stop_after" = 1 ]; then
  echo "Stopped after stage 1, as asked."
  exit 0
fi

echo "error: stages 2 to 4 need the A64 code generator, which isn't written yet" >&2
exit 1
