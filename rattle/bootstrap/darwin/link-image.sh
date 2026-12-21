#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# link-image.sh IMAGE OUTPUT: makes a macOS program of an image that the A64 backend wrote.
#
# The image is laid out from address 0 in pages of 16 KiB, and its code finds everything by distances,
# so the program keeps its parts at the same distances: its first page, pointers and constants in the
# segment __RATTLE0, its code in __RATTLE1 and its variables and zeros in __RATTLE2. macOS moves the
# three together. start.c finds them and runs the image.

set -euo pipefail

here=$(dirname "$(realpath "$0")")
image=$(realpath "$1") output=$2
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# The descriptor's words: kind, version, start, settings, inputs, pointers, their size, text,
# variables, zeros, locals, end.
words=($(od -An -v -t u8 -N 96 "$image"))
[ "${#words[@]}" = 12 ] && [ "${words[0]}" = 3762266334802755922 ] && [ "${words[1]}" = 1 ] ||
  { echo "error: $1 is no image of the A64 backend" >&2; exit 1; }
text=${words[7]} variables=${words[8]} zeros=${words[9]} end=${words[11]}
size=$(stat -c %s "$image" 2> /dev/null || stat -f %z "$image")
[ "$size" -le "$zeros" ] || { echo "error: $1 has more bytes than its descriptor says" >&2; exit 1; }

# The file may end before its zeros do.
head -c "$zeros" /dev/zero > "$work/image"
dd if="$image" of="$work/image" conv=notrunc status=none

base=0x200000000
cat > "$work/image.s" <<EOF
  .section __RATTLE0,__image
  .incbin "$work/image", 0, $text
  .section __RATTLE1,__text,regular,pure_instructions
  .incbin "$work/image", $text, $((variables - text))
  .section __RATTLE2,__data
  .incbin "$work/image", $variables, $((zeros - variables))
  .zerofill __RATTLE2,__zeros,_rattle_zeros,$((end - zeros)),14
EOF

clang -O2 -arch arm64 -mmacosx-version-min=14.4 -c "$here/start.c" -o "$work/start.o"
clang -O2 -arch arm64 -mmacosx-version-min=14.4 -c "$here/sys.c" -o "$work/sys.o"
clang -arch arm64 -mmacosx-version-min=14.4 -c "$work/image.s" -o "$work/image.o"
# The linker's UUID depends on the output's name as given, so the program is linked under one name
# everywhere, and the same image always gives the same program.
(cd "$work" && clang -arch arm64 -mmacosx-version-min=14.4 start.o sys.o image.o -o program \
  -Wl,-segaddr,__RATTLE0,$base \
  -Wl,-segaddr,__RATTLE1,$(printf '0x%x' $((base + text))) \
  -Wl,-segaddr,__RATTLE2,$(printf '0x%x' $((base + variables))) \
  -Wl,-segprot,__RATTLE0,r,r -Wl,-segprot,__RATTLE1,rx,rx -Wl,-segprot,__RATTLE2,rw,rw)
# A new file, since macOS keeps the signature of a program it has run with the file.
rm -f "$output"
mv "$work/program" "$output"
