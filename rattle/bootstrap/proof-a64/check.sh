#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks with plain antt that the proofs about one function hold of an A64 build of the assembler, and
# the examples in src. It needs build/mounts, which bootstrap/mounts/generate.sh writes.
#
# The files in assembler and object take the place of those with the same path in compiler/backend/x86/assembler and
# compiler/backend/object. All other files are the ones that x86-64's proof uses. The words that they give for an
# instruction are those of specs/Aarch64/Sequences.antt, and tree.sh makes the tree in which prove.py proves that the
# emission functions write them. No crate that uses the assembler is proved in that tree yet, so this proves nothing
# about a function that the compiler has compiled for a Mac. The page size is still x86-64's: with `lp64 16384` in
# compiler/backend/refinement/behavior/src/TheTarget.antt, this check passes too. It says nothing about threads: the
# model has no order between their accesses.
#
# JOBS is how many threads antt uses, 6 unless it is set.

set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/../.."
antt=${ANTT:-build/cargo/release/antt} out=build/mounts-a64

rm -rf $out build/a64-model
cp -R build/mounts $out
# A copy, since the project file beside the original mounts another folder for the library X86.
cp -R ../a64-model/a64/antt/A64 build/a64-model
for crate in object assembler; do
  specs=$out/$crate/src/specs
  while read -r file; do
    to=$specs/${file#specs/}
    [[ $file != lemmas/* ]] || to=$specs/Lemmas/${file#lemmas/}
    mkdir -p "${to%/*}"
    ln -sf "$PWD/bootstrap/proof-a64/$crate/$file" "$to"
  done < <(cd bootstrap/proof-a64/$crate && find . -name '*.antt' | sed 's|^\./||')
done
echo 'pub mod Aarch64' >> $specs.antt
# The model of the processor, and what is proved about the floats that it shares with x86-64's.
model=../../../compiler/backend/refinement/model
sed -i.old "s|\"mounts\": {|& \"A64\": \"../../../bootstrap/proof-a64/model\", \"RattleSep\": \"../../../logic/sep\",\
    \"RattleX86Floats\": \"$model/floats\", \"RattleX86Words\": \"$model/words\", \"X86\": \"$model/source/x86\",|" \
  $out/assembler/antt-project.json
rm $out/assembler/antt-project.json.old
# These are about x86-64's bytes, or need one step for an instruction, where A64 may take several.
rm -f $specs/OneStep.antt
sed -i.old '/^pub mod OneStep$/d' $specs.antt
rm $specs.antt.old
for file in $specs/Lemmas/*.antt; do
  name=${file##*/}
  grep -q "^pub mod ${name%.antt}$" $specs/Lemmas.antt || rm "$file"
done

exec "$antt" check -j "${JOBS:-6}" bootstrap/proof-a64
