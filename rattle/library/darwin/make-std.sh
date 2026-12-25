#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# make-std.sh: writes std for macOS to build/library/darwin/std: a copy of the sources, the specs and the proofs
# of ../std with std.patch applied and the files of std/ added. README.md says what differs.
#
# make-std.sh --save: writes std.patch and std/ again, from the edited sources in that folder.

set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/../.."
here=library/darwin tree=build/library/darwin/std

# What macOS has no use for, or what has no version for macOS yet.
left_out=(src/{fs/extended.rt,net/{dns,encoding,lookup,socket,tcp,udp}{,.rt},os/linux{,.rt},os/unix/net{,.rt},signal.rt}
  specs/System/Signals.antt
  proofs/Invariants/{Dns,Signals}.antt
  proofs/System/Linux/{Attributes,Header,Signals,Sockets,Wrappers}.antt
  proofs/System/Vectored/{Flags,Header,Peers,Receiving,Sending}.antt)

# copy FOLDER: upstream's std less those, with a file in place of each link.
copy() {
  mkdir -p "$1"
  cp -RL library/std/{src,specs,proofs} "$1"
  (cd "$1" && rm -rf "${left_out[@]}")
}

if [ "${1:-}" = --save ]; then
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  copy "$work/a"
  cp -R "$tree" "$work/b"
  rm -rf "$here/std/"{src,specs,proofs}
  (cd "$work/b" && find src specs proofs -type f) | sort | while read -r file; do
    if [ ! -e "$work/a/$file" ]; then
      mkdir -p "$(dirname "$here/std/$file")"
      cp "$work/b/$file" "$here/std/$file"
      rm "$work/b/$file"
    fi
  done
  # The names alone, with no times, so that the same edits give the same patch.
  (cd "$work" && diff -ru a b || [ $? = 1 ]) | sed -E $'/^diff -ru /d; s/^(---|\\+\\+\\+) ([^\t]*)\t.*/\\1 \\2/' > "$here/std.patch"
  exit
fi

rm -rf "$tree"
copy "$tree"
patch --quiet --batch --forward --fuzz=0 -p1 -d "$tree" < "$here/std.patch"
for folder in src specs proofs; do
  [ ! -d "$here/std/$folder" ] || cp -R "$here/std/$folder/." "$tree/$folder"
done
# Neither a backup nor a rejected hunk may stay behind.
[ -z "$(find "$tree" -name '*.orig' -o -name '*.rej')" ] || { echo "error: $here/std.patch doesn't fit library/std" >&2; exit 1; }
