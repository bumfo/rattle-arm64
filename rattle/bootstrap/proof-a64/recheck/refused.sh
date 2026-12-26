#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# refused.sh CACHE...: checks that ../recheck.sh refuses other claims, other specs and changed proofs. The caches are those
# that it takes, and its variables too, but for MIR: with LISTING there is one case more, which takes some ten minutes. It runs in the tree that tree.sh made. Each case is one run on a copy of the tree
# whose files it edits, and has to end with the words that stand after its name.

set -uo pipefail
root=$(realpath "$(dirname "$0")/../../..") top=$(mktemp -d) wrong=0
claims=bootstrap/recheck/claims program=bootstrap/proof-a64/mac_program/specs/Program.antt
caches=(); for it; do caches+=("$(realpath "$it")"); done

# edit FILE OLD NEW: the old text has to stand once in the file.
edit() {
  python3 -I - "$top/rattle/$1" "$2" "$3" << 'END'
import sys
path, old, new = sys.argv[1:]
text = open(path).read()
assert text.count(old) == 1, (path, old)
open(path, 'w').write(text.replace(old, new))
END
}

# refused NAME WORDS: recheck.sh in the copy.
refused() {
  local log=$top/$1.log
  if WORK=$top/work bash "$top/rattle/bootstrap/proof-a64/recheck.sh" "${given[@]}" > "$log" 2>&1; then
    echo "WRONG    $1 passes"; wrong=1
  elif grep -qF -- "$2" "$log"; then echo "refused  $1: $(grep -F -- "$2" "$log" | head -n 1 | cut -c1-160)"
  else echo "WRONG    $1 ends for another reason: $(tail -n 3 "$log" | cut -c1-300)"; wrong=1; fi
}

# start: a new copy of the tree, without what builds left there.
start() {
  rm -rf "$top/rattle"; mkdir "$top/rattle"; given=("${caches[@]}")
  rsync -a --exclude /build "$root/" "$top/rattle/"; mkdir "$top/rattle/build"
  for it in call-table x86-model; do [ ! -e "$root/build/$it" ] || cp -R "$root/build/$it" "$top/rattle/build/"; done
}
for it in antt x86-model a64-model; do ln -s "$(realpath "$root/../$it")" "$top/$it"; done
unset MIR; export ANTT=${ANTT:-$root/build/cargo/release/antt}

start; edit $claims/mac_verified.antt 'status calls);' '0 calls);'
refused stronger-claim '"Final.theorem": 1:1: TypeMismatch'

start; edit $program '(config.stack_size ≡ 8 * 1024 * 1024)' '(config.stack_size ≡ 16 * 1024 * 1024)'
refused other-specs "the caches' specs differ from the source's"

start; edit $claims/mac_verified.specs/codegen/Program.antt 'link the_target limits darwin_calls' 'link the_target limits λ _. none'
edit $claims/mac_verified.specs/codegen/Program.antt 'from std.List use List' $'from std.List use List\nfrom std.Option use none'
refused other-cut-file "the caches' specs differ from the source's"

# Some caches have the same items, but only this one has the proofs of `compile`.
start; given=(); for it in "${caches[@]}"; do [[ $it == */mac_program.theorem.cache ]] || given+=("$it"); done
[ ${#given[@]} = $((${#caches[@]} - 1)) ] || { echo "WRONG    there is no cache mac_program.theorem.cache"; wrong=1; }
refused missing-proofs 'no definition `Rattle-mac_program-crate-code.own` is installed'

# The MIR of a program that writes its input, as if the compiler had proved something else than the source says.
if [ "${LISTING:-}" ]; then
  start; edit bootstrap/proof-a64/mac_program/verified/src/main.rt 'write_output(input, output.as_slice())' 'write_output(input, input)'
  mkdir -p "$top/rattle/build/cargo"; ln -s "$(dirname "$(realpath "$ANTT")")" "$top/rattle/build/cargo/release"
  "$top/rattle/bootstrap/recheck/mir.sh" "$LISTING" bootstrap/proof-a64/mac_program/verified:mac_verified > "$top/other.mir" 2> "$top/mir.log"
  MIR=$top/other.mir refused other-source '"Final.theorem": 1:1: TypeMismatch'
fi
rm -rf "$top/rattle" "$top/work"
[ $wrong = 0 ] && rm -rf "$top"
exit $wrong
