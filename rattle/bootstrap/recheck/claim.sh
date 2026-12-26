#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified by the rattle-arm64 authors, 2026-12-23

# claim.sh PROGRAM FOLDER: lays out the claim, and the crates that it cites under the names that the prover uses.
# A line of claims/PROGRAM.crates that ends in `specs` leaves out the crate's lemmas.
# A file in claims/PROGRAM.specs/CRATE takes the place of the crate's own, and has only what the claim cites of it.
# recheck.sh compares all that the claim cites with the compiler's copies, so such a file can't change the claim unseen.

set -euo pipefail
shopt -s inherit_errexit

here=$(dirname "$(realpath "$0")") root=$(realpath "$here/../..") out=$(realpath "$2")
export LC_ALL=C

# The models of A64 and macOS come first, by the paths that RattleDarwin has. Other libraries have links to some of them.
libraries=$(find -L "$root"/../a64-model/{a64/antt,macos,order/bytes,order/instructions,order/macos} \
    "$root"/{logic,compiler,antt/lib,antt/port} -name antt-project.json -not -path '*/tests/*' |
  while read -r file; do
    printf '"%s": "%s",\n' "$(grep -om1 '"name": *"[^"]*' "$file" | sed 's/.*"//')" "$(realpath -ms "${file%/*}")"
  done | awk -F'"' '!named[$2]++')

# library NAME SOURCES: it mounts the crates before it, and the libraries that its files name.
library() {
  local named
  named=$(grep -RhoE '\b(Rattle[A-Za-z0-9]+|A64|A64Order|ByteOrder|MacOS|MacOSOrder|MacOSTable|X86|X86User|std|native|text|reals|mathlib|seplogic)\.[A-Z]' "$2" | sed 's/..$//' | sort -u || :)
  mkdir -p "$out/$1"
  printf '{"name": "%s", "src": "%s", "mounts": {\n%s%s}, "native-extensions": ["nat", "char", "string"]}\n' "$1" "$2" \
    "$(for it in $named; do grep "^\"$it\"" <<< "$libraries" || :; done)" "$below" > "$out/$1/antt-project.json"
}

# crate_library CRATE PART: its sources are in place already.
crate_library() {
  below+="\"Rattle.$1.${2//-/.}\": \".\""
  library "Rattle-$1-$2" "$out/Rattle-$1-$2/src"
  below=${below%\".\"}"\"$out/Rattle-$1-$2\","
}

# The compiler makes these from a crate's source. Here they are written out, to be read beside it.
written() {
  [ -e "$here/types/$1-$2.antt" ] || return 0
  install -D -m 644 "$here/types/$1-$2.antt" "$out/Rattle-$1-$2/src/Lib.antt"
  crate_library "$@"
}

below=
while read -r crate folder only; do
  written "$crate" types
  mkdir -p "$out/Rattle-$crate-specs"
  cp -rL "$root/$folder/specs" "$out/Rattle-$crate-specs/src"
  [ ! -d "$root/$folder/lemmas" ] || [ "$only" = specs ] || cp -rLT "$root/$folder/lemmas" "$out/Rattle-$crate-specs/src/Lemmas"
  [ ! -d "$here/claims/$1.specs/$crate" ] || cp -r "$here/claims/$1.specs/$crate/." "$out/Rattle-$crate-specs/src"
  crate_library "$crate" specs
  written "$crate" crate-declarations
done < <(tac "$here/claims/$1.crates")

mkdir -p "$out/Claim/src"
cp "$here/claims/$1.antt" "$out/Claim/src/Wanted.antt"
printf 'pub mod Wanted\npub mod All\n' > "$out/Claim/src/Lib.antt"
echo 'use Claim.Wanted' > "$out/Claim/src/All.antt"
below=${below%,}
library Claim "$out/Claim/src"
