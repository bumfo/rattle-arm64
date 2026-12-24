#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# build-libdeflate.sh DRIVERS FOLDER: builds upstream's driver for libdeflate 1.26 as FOLDER/driver, with clang.
# DRIVERS is the folder examples/zlib/benchmark/drivers. The archive is the one in upstream's sources.txt.
set -euo pipefail
drivers=$(cd "$1" && pwd)
mkdir -p "$2"
cd "$2"
known=$(awk '$2 == "libdeflate" { print $1 }' "$drivers/../sources.txt")
address=$(awk '$2 == "libdeflate" { print $3 }' "$drivers/../sources.txt")
[ -f archive.tar.gz ] || curl --fail --silent --show-error --location -o archive.tar.gz "$address"
rm -rf source && mkdir source
tar xzf archive.tar.gz -C source --strip-components 1
# As upstream's unpack.sh has it, the sum is one of the sums of all files.
files=$(cd source && find . ! -type d -exec shasum -a 256 {} + | LC_ALL=C sort | shasum -a 256)
[ "files:$files" = "$known  -" ] || { echo "error: the archive has other files than upstream's" >&2; exit 1; }
# macOS has no huge pages to ask for, so that request of the driver becomes one that changes nothing.
clang -std=gnu23 -O3 -mcpu=native -flto -DNDEBUG -DMADV_HUGEPAGE=MADV_NORMAL -Isource -I"$drivers" -o driver \
  source/lib/*.c source/lib/arm/*.c source/lib/x86/*.c "$drivers/main.c" "$drivers/libdeflate.c"
clang --version | head -1
