#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks what the routines of the Mac's runtime do, the examples, and that wrong variants are refused. It needs what bootstrap/proof-a64/check.sh writes to
# build. JOBS is how many threads antt uses, 4 unless it is set.

set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/../../../.."

# A copy, since the project file beside the original mounts the model of A64 under another project file.
rm -rf build/a64-macos
cp -R ../a64-model/macos/antt/MacOS build/a64-macos

"${ANTT:-build/cargo/release/antt}" check -j "${JOBS:-4}" compiler/backend/runtime/mac/tests
compiler/backend/runtime/mac/tests/variants.py
