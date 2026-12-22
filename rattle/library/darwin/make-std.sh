#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# make-std.sh: writes the sources of std for macOS to build/library/darwin/std/src: a copy of
# ../std/src with std.patch applied and the files of std/ added. README.md says what differs.
#
# make-std.sh --save: writes std.patch and std/ again, from the edited sources in that folder.

set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/../.."
here=library/darwin tree=build/library/darwin/std

# What macOS has no use for, or what has no version for macOS yet.
left_out=(fs/extended.rt net/{dns,encoding,lookup,socket,tcp,udp}{,.rt} os/linux{,.rt} os/unix/net{,.rt} signal.rt)

# copy FOLDER: upstream's std less those, with a file in place of each link.
copy() {
  mkdir -p "$1"
  cp -RL library/std/src "$1/src"
  (cd "$1/src" && rm -rf "${left_out[@]}")
}

if [ "${1:-}" = --save ]; then
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  copy "$work/a"
  cp -R "$tree" "$work/b"
  rm -rf "$here/std"
  (cd "$work/b" && find src -name '*.rt') | sort | while read -r file; do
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
cp -R "$here/std/src/." "$tree/src"
# Neither a backup nor a rejected hunk may stay behind.
[ -z "$(find "$tree" -name '*.orig' -o -name '*.rej')" ] || { echo "error: $here/std.patch doesn't fit library/std" >&2; exit 1; }
