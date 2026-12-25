#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks that linked programs meet the first premise of the theorem in a64-model/order/instructions. It
# needs what bootstrap/proof-a64/check.sh writes to build. JOBS is how many threads antt uses, 4 unless it is set.

set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/../../../../../.."
antt=${ANTT:-build/cargo/release/antt}

# A copy, since the project file beside the original mounts the model of A64 under another project file.
rm -rf build/a64-order
cp -R ../a64-model/order/instructions/A64Order build/a64-order

"$antt" check -j "${JOBS:-4}" compiler/backend/refinement/races/a64/order
exec "$antt" check -j "${JOBS:-4}" compiler/backend/refinement/races/a64/order/tests
