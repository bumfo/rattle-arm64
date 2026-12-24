#!/usr/bin/env bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# link-image.sh FILE OUTPUT [ARGUMENT..]: makes a macOS program of what `rattle` or the A64 backend of the bootstrap
# linked. Usually that is a program already, which this only copies to OUTPUT, and ignores the further arguments. If the
# program calls foreign code, or bootstrap/backend-a64 wrote it, it is an image, which needs clang and Apple's linker.
#
# The image is laid out from address 0 in pages of 16 KiB, and its code finds everything by distances,
# so the program keeps its parts at the same distances: its first page, pointers and constants in the
# segment __RATTLE0, its code in __RATTLE1 and its variables and zeros in __RATTLE2. macOS moves the
# three together. start.c finds them and runs the image. Apple's linker finds the C functions that the image
# names, in libSystem or in what the further arguments name: files to link with, or options for clang.

set -euo pipefail

# names IMAGE OFFSET: the names that start there, up to an empty one.
names() {
  local name
  while IFS= read -r -d '' name && [ "$name" ]; do
    [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_.$]*$ ]] || { echo "error: $1 names the C function '$name'" >&2; exit 1; }
    echo "$name"
  done < <(tail -c +$(($2 + 1)) "$1")
}

# A Mach-O file for 64 bits starts with these bytes.
if [ "$(od -An -v -t x1 -N 4 "$1" | tr -d ' ')" = cffaedfe ]; then
  # A new file, since macOS keeps the signature of a program it has run with the file.
  rm -f "$2"
  cp "$1" "$2"
  chmod +x "$2"
  exit
fi

here=$(dirname "$(realpath "$0")")
image=$(realpath "$1") output=$2
more=()
for argument in "${@:3}"; do
  [ ! -e "$argument" ] || argument=$(realpath "$argument")
  more+=("$argument")
done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# The descriptor's words: kind, version, start, settings, inputs, pointers, their size, text,
# variables, zeros, locals, end, and from version 2 on, the names of the C functions and their slots,
# and the same for the functions that the program imports.
words=($(od -An -v -t u8 -N 128 "$image"))
[ "${#words[@]}" = 16 ] && [ "${words[0]}" = 3762266334802755922 ] && [[ "${words[1]}" = [12] ]] ||
  { echo "error: $1 is no image of the A64 backend" >&2; exit 1; }
text=${words[7]} variables=${words[8]} zeros=${words[9]} end=${words[11]}
size=$(stat -c %s "$image" 2> /dev/null || stat -f %z "$image")
[ "$size" -le "$zeros" ] || { echo "error: $1 has more bytes than its descriptor says" >&2; exit 1; }

# The code isn't marked as instructions: ld would then give it a place in the table for unwinding, where its
# distance from the C and Rust code doesn't fit. The segment's protection is what lets it run.
# The file may end before its zeros do.
head -c "$zeros" /dev/zero > "$work/image"
dd if="$image" of="$work/image" conv=notrunc status=none

base=0x200000000
cat > "$work/image.s" <<EOF
  .section __RATTLE0,__image
  .incbin "$work/image", 0, $text
  .section __RATTLE1,__text,regular
  .incbin "$work/image", $text, $((variables - text))
  .section __RATTLE2,__data
  .incbin "$work/image", $variables, $((zeros - variables))
  .zerofill __RATTLE2,__zeros,_rattle_zeros,$((end - zeros)),14
EOF

objects=(start.o image.o)
if [ "${words[1]}" = 1 ]; then
  # An image of ../backend-a64, which makes Linux system calls.
  clang -O2 -arch arm64 -mmacosx-version-min=14.4 -DLINUX_CALLS -c "$here/start.c" -o "$work/start.o"
  clang -O2 -arch arm64 -mmacosx-version-min=14.4 -c "$here/sys.c" -o "$work/sys.o"
  objects+=(sys.o)
else
  clang -O2 -arch arm64 -mmacosx-version-min=14.4 -c "$here/start.c" -o "$work/start.o"
  {
    echo '  .section __DATA,__const'
    echo '  .p2align 3'
    echo '  .globl _rattle_imports, _rattle_imports_end'
    echo '_rattle_imports:'
    names "$image" "${words[12]}" | sed 's/.*/  .quad "_&"/'
    echo '_rattle_imports_end:'
    echo '  .globl _rattle_foreign, _rattle_foreign_end'
    echo '_rattle_foreign:'
    [ "${words[14]}" = 0 ] || names "$image" "${words[14]}" | sed 's/.*/  .quad "_&"/'
    echo '_rattle_foreign_end:'
  } >> "$work/image.s"
fi
clang -arch arm64 -mmacosx-version-min=14.4 -c "$work/image.s" -o "$work/image.o"
# The linker's UUID depends on the output's name as given, so the program is linked under one name
# everywhere, and the same image always gives the same program.
(cd "$work" && clang -arch arm64 -mmacosx-version-min=14.4 "${objects[@]}" ${more[@]+"${more[@]}"} -o program \
  -Wl,-segaddr,__RATTLE0,$base \
  -Wl,-segaddr,__RATTLE1,$(printf '0x%x' $((base + text))) \
  -Wl,-segaddr,__RATTLE2,$(printf '0x%x' $((base + variables))) \
  -Wl,-segprot,__RATTLE0,r,r -Wl,-segprot,__RATTLE1,rx,rx -Wl,-segprot,__RATTLE2,rw,rw)
# A new file, since macOS keeps the signature of a program it has run with the file.
rm -f "$output"
mv "$work/program" "$output"
