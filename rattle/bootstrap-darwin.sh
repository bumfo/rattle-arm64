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
# bootstrap/darwin/setup-host.sh installs the GNU tools and Rust that this needs. With --stage0-only it
# stops after stage 0, which is all that runs until the A64 backend exists.

if [ -z "${RATTLE_DARWIN_SHELL:-}" ]; then
  # The steps need Bash 4.4 or later and the GNU tools, which macOS lacks.
  export PATH=${GNU:-$HOME/opt/gnu}/bin:$HOME/.cargo/bin:$PATH RATTLE_DARWIN_SHELL=1
  exec bash "$0" "$@"
fi

set -euo pipefail

stage0_only=
[ "${1:-}" != --stage0-only ] || { stage0_only=yes; shift; }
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

if [ "$stage0_only" ]; then
  echo "Stopped after stage 0, as asked."
  exit 0
fi

if [ ! -e bootstrap/backend/src/A64.antt ]; then
  echo "error: stage 1 needs the A64 backend (bootstrap/backend/src/A64.antt), which isn't written yet" >&2
  exit 1
fi

echo "error: stages 1 to 4 aren't written yet" >&2
exit 1
