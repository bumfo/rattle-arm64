#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# lowering-tests.sh [check|record]: tests the crate a64_lower of ../overlay, which has the A64 code for x86-64's instructions. It
# runs on any Mac with Apple silicon, in about a minute.
#
# 1. lowering-encodings.py compares each encoding with clang's, and checks that a number which doesn't fit in its field
#    changes no other bits: the encoder panics.
# 2. lowering/cases.rt makes pieces of x86-64 code for each shape of instruction that the dev and O3 generators can write, and
#    has the crate translate them. lowering/host.c runs the A64 code from many states, and compares registers, memory and
#    what later instructions read of the flags with what the x86-64 code left. lowering/expected.bin has a hash of that for
#    each piece. It also checks that no other register changes, but for the crate's scratch registers.
#    The shapes that the crate refuses have to be those of lowering/refused.txt.
# 3. lowering/functions.rt calls the crate's functions with the operands that `lower` never or seldom gives them, and
#    lowering/functions.c compares the code with a model of each function in C. It needs no recorded results.
# 4. Every word has to be an instruction, and none may name x18, which belongs to macOS.
#
# `record` makes lowering/expected.bin and lowering/refused.txt again, after a change of cases.rt that gives other x86-64 code.
# It needs the running VM of ../harness, where QEMU gives the results and Apple's translator is asked too. The two differ in
# `vpsllvq` and `vpsrlvq` with counts from 256 on, where Apple's is wrong by Intel's manual. `host rules` compares the results
# with the manual where processors and emulators are most likely to differ.
#
# RATTLE is the compiler, build/rattle if it isn't set, and LIBRARY the folder with the compiled crates that belong to it,
# build/stage2. WORK is a folder for what this makes, and a new one if it isn't set.

set -euo pipefail

mode=${1:-check}
[ "$mode" = check ] || [ "$mode" = record ] || { echo "usage: lowering-tests.sh [check|record]" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
rattle=$(cd "$root" && realpath "${RATTLE:-build/rattle}")
library=$(cd "$root" && realpath "${LIBRARY:-build/stage2}")
if [ "${WORK:-}" ]; then
  mkdir -p "$WORK"
  work=$(realpath "$WORK")
else
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
fi

below=(core os access heap global alloc std std_lemmas goal_lemmas machine x64 aarch64)
above=(x64_support parts x64_encode)
options=(--target aarch64-darwin --library-crates core,os,access,heap,global,alloc,std)
used=() objects=()
use() {
  used+=(--interface "$1.interface" --codegen-interface "$1.codegen-interface")
  objects+=("$1.object")
}

# program FILE OUTPUT [ARGUMENT..]: compiles a program that may use all the crates above, and links it with the arguments.
program() {
  "$rattle" object --baseline "${options[@]}" --crate-name main "${used[@]}" --output "$2.o" "$1"
  "$rattle" link --unproved "${options[@]}" --crate-name main --output "$2.image" "${objects[@]}" "$2.o"
  "$here/../link-image.sh" "$2.image" "$2" "${@:3}"
}

for crate in "${below[@]}"; do use "$library/$crate"; done
source=$here/../overlay/compiler/backend/a64_lower/src/lib.rt
for step in object interface codegen-interface; do
  baseline=()
  [ "$step" != object ] || baseline=(--baseline)
  "$rattle" "$step" ${baseline[@]+"${baseline[@]}"} "${options[@]}" --crate-name a64_lower "${used[@]}" \
    --output "$work/a64_lower.$step" "$source"
done
for crate in "${above[@]}"; do use "$library/$crate"; done
use "$work/a64_lower"

mkdir -p "$work/encodings"
python3 "$here/lowering-encodings.py" generate "$work/encodings"
program "$work/encodings/main.rt" "$work/encodings/main"
"$work/encodings/main" > "$work/encodings/words"
python3 "$here/lowering-encodings.py" check "$work/encodings" "$work/encodings/words"
mkdir -p "$work/beyond"
python3 "$here/lowering-encodings.py" beyond "$work/beyond"
clang -O1 -mmacosx-version-min=14.4 -c -o "$work/beyond/apart.o" "$here/lowering/apart.c"
program "$work/beyond/main.rt" "$work/beyond/main" "$work/beyond/apart.o"
"$work/beyond/main" > "$work/beyond/words"
python3 "$here/lowering-encodings.py" stops "$work/beyond" "$work/beyond/words"

program "$here/lowering/cases.rt" "$work/cases"
"$work/cases" > "$work/cases.txt"
clang -O1 -o "$work/host" "$here/lowering/host.c"
program "$here/lowering/functions.rt" "$work/functions"
"$work/functions" > "$work/functions.txt"
clang -O1 -o "$work/functions-host" "$here/lowering/functions.c"

# The shapes with a piece that is refused.
awk '$1 != "M" && $3 == "-" { print $1 }' "$work/cases.txt" | LC_ALL=C sort -u > "$work/refused.txt"

if [ "$mode" = record ]; then
  clang -target x86_64-linux-gnu -ffreestanding -fno-stack-protector -fno-pic -mno-red-zone -fno-asynchronous-unwind-tables \
    -O1 -c -o "$work/x86.o" "$here/lowering/x86.c"
  python3 "$here/lowering/link.py" "$work/x86.o" "$work/x86"
  # Apple's translator keeps what it made of a program, and then can't load that. So it gets a new program each time.
  head -c 16 /dev/urandom >> "$work/x86"
  rm -rf "$work/plan"
  mkdir "$work/plan"
  "$work/host" plan "$work/cases.txt" "$work/plan/plan"
  cd "$work/plan"
  EMULATOR=qemu-x86_64 "$here/../harness/run-x86.sh" "$work/x86" plan > "$work/qemu"
  "$here/../harness/run-x86.sh" "$work/x86" plan > "$work/rosetta"
  "$work/host" record "$work/cases.txt" "$work/qemu" "$work/rosetta" "$here/lowering/expected.bin"
  cp "$work/refused.txt" "$here/lowering/refused.txt"
fi

{
  awk '$1 != "M" && $3 !~ /[-.]/ { for (i = 1; i < length($3); i += 8) print ".inst 0x" substr($3, i, 8) }' "$work/cases.txt"
  awk '$1 != "R" { for (i = NF; $i != ":"; i--) print ".inst 0x" $i }' "$work/functions.txt"
} | sort -u > "$work/words.s"
clang -arch arm64 -march=armv8.5-a -c -o "$work/words.o" "$work/words.s"
objdump -d --no-show-raw-insn --mattr=+v8.5a,+sha3 "$work/words.o" > "$work/words"
if grep -E 'unknown|\b[wx]18\b' "$work/words"; then
  echo "error: a word is no instruction, or names x18" >&2
  exit 1
fi
echo "$(wc -l < "$work/words.s" | tr -d ' ') different words, all of them instructions, and none with x18"

if ! diff "$here/lowering/refused.txt" "$work/refused.txt"; then
  echo "error: the crate refuses other shapes than those of lowering/refused.txt" >&2
  exit 1
fi
"$work/functions-host" "$work/functions.txt"
"$work/host" rules "$work/cases.txt" "$here/lowering/expected.bin"
"$work/host" check "$work/cases.txt" "$here/lowering/expected.bin"
