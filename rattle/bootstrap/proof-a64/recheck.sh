#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# recheck.sh CACHE...: checks the verdict of mac_program/verified again, with only AnTT. That program is
# `mac_program::compile`, which writes the file of a verdict for macOS, with a `main` around it. It runs in the tree that
# tree.sh made:
#
#   .. python3 bootstrap/darwin/prove.py --work WORK --verdicts --caches //bootstrap/proof-a64/mac_program/verified:mac_verified
#   KERNEL=both bootstrap/proof-a64/recheck.sh $(cat WORK/bootstrap/proof-a64/mac_program/verified/mac_verified.verdict.caches)
#
# It does what ../recheck/recheck.sh does for the x86-64 compiler, up to the last step: neither the caches nor the compiler
# that left them are trusted. AnTT checks the claim (../recheck/claims/mac_verified.antt) from source, and then antt-core
# checks the caches, that claim and a term of the type `Wanted` of recheck/Result.antt.
#
# - The result is about the program's MIR. ../recheck/recheck.sh also makes an executable for x86-64 Linux with a backend
#   that AnTT runs. The theorem about that backend is not part of this tree, and there is no such backend for the Mac.
# - With MIR and LISTING set, as for ../recheck/recheck.sh, it also checks that the proof is of that file of MIR. The step
#   `../recheck/mir.sh LISTING bootstrap/proof-a64/mac_program/verified:mac_verified` makes it of this tree's source.
#   Without them a pass says nothing about the source.
#
# ANTT and ANTT_CORE are the two programs of ../../../antt, WORK a folder to work in, JOBS the number of threads.

set -euo pipefail
shopt -s inherit_errexit

here=$(dirname "$(realpath "$0")") root=$(realpath "$here/../..") program=mac_verified caches=()
[ -e "$root/bootstrap/proof-a64/mac_program/verified/BUILD.bazel" ] || { echo "error: this isn't a tree of tree.sh" >&2; exit 1; }
for cache in "${@:?names no cache}"; do caches+=("$(realpath "$cache")"); done
verdict=${caches[-1]}
[ -z "$(find "${caches[@]}" ! -type f ! -type d -print -quit)" ] || { echo "error: a cache has a link or a special file" >&2; exit 1; }
[ -z "${MIR:-}" ] || : "${LISTING:?}" "${RUN_UNDER?names what runs LISTING, and may be empty only for a faithful build}"
export LC_ALL=C ANTT=${ANTT:-$root/build/cargo/release/antt} JOBS=${JOBS:-8}
: "${ANTT_CORE:?}"
limits=(--step-limit 400000000000 --memory-limit 256GiB)
mkdir -p "${WORK:=$(mktemp -d)}" && cd "$WORK"
rm -rf src claim quoted ./*.cache
mkdir src claim quoted

# Excluded middle and choice are declared in antt's own library. The last step fails if anything uses them.
core() {
  "$ANTT_CORE" --kernel "${KERNEL:-new}" -j "$JOBS" "${limits[@]}" --arena-nodes 4000000000 \
    --allow-native-ext nat,char,string --allow-axioms Prim.Axiom.lem,Prim.Axiom.ac "$@"
}

# check CACHE FILE: starts from an empty cache, which then has all that the file imports.
check() {
  mkdir "$1"
  ANTT_CACHE_DIR=$PWD/$1 "$ANTT" check -j "$JOBS" "${limits[@]}" "$2" > "$1.log" 2>&1 || { cat "$1.log" >&2; exit 1; }
}

# mention NAME LEVEL TYPE TERM: a listing has the definitions that a statement mentions, so this writes one.
mention() {
  echo "\"Listing.$1\" : \"std.Path.◌≡◌\" {$2} ($3) ($4) ($4)"
  echo "\"Listing.$1\" = \"std.Path.refl\" {$2} ($3) ($4)"
}

echo "the claim, from source" >&2
"$root/bootstrap/recheck/claim.sh" $program claim
check claim.cache claim/Claim/src/All.antt
mention claim 1 '"RattleLinuxInputs.Inputs.Inputs" → "RattleGuarantees.Guarantee.Claim" {0, 0}' '"Claim.Wanted.claim"' > claim.core.antt
core --show Listing.claim claim.cache claim.core.antt > claim.listing

echo "the MIR, as modules" >&2
# Names from the caches go into commands, so they may have only these characters.
name="[-A-Za-z0-9_.']*"
statement=$(for file in "$verdict"/Program*.oantt; do "$ANTT" print "$file"; done | grep -E "^sealed \"Program$name\.theorem\"")
theorem=$(cut -d'"' -f2 <<< "$statement")
crates=$(grep -oE "Quoted$name" <<< "$statement" | paste -sd' ')
number() { grep -oE "$1"' \(lit nat \[[0-9a-f ]*' <<< "$statement" | sed 's/.*\[//' | tr ' ' '\n' | tac | paste -sd '' | sed 's/^/0x0/'; }
cp "$verdict"/Quoted*.oantt quoted
# Every library that these projects mount, and they too.
python3 -I - "$root"/logic/{generated,guarantees,linux/calls,linux/inputs} > antt-project.json << 'END'
import json, os, sys
mounts = {}
for folder in sys.argv[1:]:
    project = json.load(open(folder + '/antt-project.json'))
    mounts[project['name']] = folder
    mounts.update((name, os.path.realpath(os.path.join(folder, path))) for name, path in project['mounts'].items())
print(json.dumps({'name': 'Build', 'src': 'src', 'mounts': mounts, 'native-extensions': ['nat', 'char', 'string']}))
END
printf 'pub mod %s\n' Terms Loaded Crates Whole Result All > src/Lib.antt
cp "$root/bootstrap/recheck/Terms.antt" "$here/recheck/Result.antt" src
printf 'use Build.Terms\nuse RattleGenerated.Terms as Quoting\nuse RattleGuarantees.Crates\n' > src/Loaded.antt
check terms.cache src/Loaded.antt
code='"RattleGuarantees.Crates.CrateCode"'
mention code 0 "\"std.List.Defs.List\" {0} $code" "$(printf "\"Build.Terms.cons\" $code \"%s\" (" $crates
  echo "\"Build.Terms.nil\" $code $(printf ')%.0s' $crates)")" > quoted.core.antt
core --show Listing.code terms.cache quoted quoted.core.antt | awk -v crates="$crates" -f "$root/bootstrap/recheck/quote.awk"

# The modules can also come from a file of MIR. Then the proof is of the file that this leaves in cut.mir.
if [ "${MIR:-}" ]; then
  rm src/Mir*
  sed -i '/Mir/d' src/Lib.antt
  # It runs in a folder of its own, since this one has the statement.
  own=$(mktemp -d)
  cp crates "$own"
  env -C "$own" $RUN_UNDER "$LISTING" file crates < "$MIR" > cut.mir
  env -C "$own" $RUN_UNDER "$LISTING" terms crates < cut.mir > cut.listing
  digits() { sed -E 's/^ *(0x)?0*//'; }
  [ "$(number max_type_depth | digits)" = "$(od -An -tx4 -N4 --endian=little cut.mir | digits)" ] &&
    [ "$(number '\)\)' | digits)" = "$(od -An -tx8 -j4 -N8 --endian=little cut.mir | digits)" ] ||
    { echo "error: the file's limits or main aren't the proof's" >&2; exit 1; }
  awk -v crates="$(grep -oE '^"Quoted-[0-9]+.code' cut.listing | tr -d '"' | paste -sd' ')" \
    -v terms=RattleGenerated.Terms -f "$root/bootstrap/recheck/quote.awk" cut.listing
fi
# The caches choose this limit, and the claim holds only at it.
depth=${MAX_TYPE_DEPTH:-$(sed -En 's/^pub const DEFAULT_TYPE_DEPTH: u32 = ([0-9]+);/\1/p' "$root/compiler/limits/src/lib.rt")}
[ "$(number max_type_depth | sed -E 's/^0x0*//')" = "$(printf %x "$depth")" ] ||
  { echo "error: the proof isn't for a type depth of $depth; MAX_TYPE_DEPTH chooses another" >&2; exit 1; }
cat > src/Whole.antt << END
from Prim.Native.Nat use ℕ
from RattleLanguage.Limits use CompilationConfig

abbrev pub limits : CompilationConfig
limits = record { max_type_depth = $(number max_type_depth) }

abbrev pub main : ℕ
main = $(number '\)\)')
END
echo 'use Build.Result' > src/All.antt
check build.cache src/All.antt

echo "the program's proof" >&2
target='("RattleSpecs.ThisTarget.targeting" "RattleLanguage.Target.x86_64")'
level=$(sed -En 's/.*main-guarantee" ([0-9]+) ⊔.*/\1/p' <<< "$statement")
proved="($(grep -oE "\"$name\.main-guarantee\"" <<< "$statement") {${level:-0}} $target)"
same=$(< "$root/bootstrap/recheck/claims/$program.same")
same=${same//PROVED/"$proved"}
same=${same//TARGET/"$target"}
mkdir claim.only.cache
cp claim.cache/Claim.Wanted.oantt claim.only.cache
{
  echo '"Final.theorem" : "Build.Result.Wanted" "Claim.Wanted.claim"'
  echo "\"Final.theorem\" = \"Build.Result.result\" $proved \"Claim.Wanted.claim\"" \
    "($same) (\"$theorem\" {0})"
  echo '"Final.is_proved" : "Prim.Unit" {0}'
  echo '"Final.is_proved" = let it : "Build.Result.Wanted" "Claim.Wanted.claim" = "Final.theorem" in record {}'
} > final.core.antt
core --show Listing.claim --show Final.is_proved build.cache "${caches[@]}" claim.only.cache {claim,final}.core.antt > final.listing

# The caches have their own copies of the crates' specs, which the claim now cites.
items() {
  sed -n '1,/^native extensions enabled/d; p; /^"Listing.claim" :/q' "$1" | awk -v RS= '{ gsub(/\n/, " ¶ "); print }' | sort
}
[[ $(items claim.listing) == *'"Listing.claim" :'* ]] || { echo "error: the claim has no listing" >&2; exit 1; }
! grep -qF 'its body is not printed' claim.listing || { echo "error: the claim is too large to compare" >&2; exit 1; }
diff <(items claim.listing) <(items final.listing) >&2 || { echo "error: the caches' specs differ from the source's" >&2; exit 1; }
[ "$(grep -c "^-- it rests on .*; axioms: none$" final.listing)" = 2 ] || { echo "error: the proof uses an axiom" >&2; exit 1; }
echo "the MIR of $program${MIR:+, which is that of $MIR,} meets $root/bootstrap/recheck/claims/$program.antt"
