#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Installs what ../../bootstrap-darwin.sh needs on macOS, without sudo:
# GNU tools under $GNU (default ~/opt/gnu) and rustup under ~/.cargo and ~/.rustup.
# Running it again skips what is already there.
#
# The scripts get the tools by putting $GNU/bin first on their PATH; nothing else on the system changes.

set -euo pipefail

GNU=${GNU:-$HOME/opt/gnu}
work=${TMPDIR:-/tmp}/rattle-host-setup
jobs=$(sysctl -n hw.ncpu)

tools=(
  bash-5.3.tar.gz
  coreutils-9.12.tar.xz
  findutils-4.11.0.tar.xz
  sed-4.10.tar.xz
  gawk-5.4.2.tar.xz
  grep-3.12.tar.xz
  diffutils-3.12.tar.xz
)

# The program that shows a tool is installed.
installed_as() {
  case $1 in
    bash-*) echo bash ;; coreutils-*) echo sha256sum ;; findutils-*) echo find ;;
    sed-*) echo sed ;; gawk-*) echo gawk ;; grep-*) echo grep ;; diffutils-*) echo diff ;;
  esac
}

mkdir -p "$work" "$GNU"
for tarball in "${tools[@]}"; do
  name=${tarball%.tar.*}
  if [ -x "$GNU/bin/$(installed_as "$name")" ]; then
    echo "have $name"
    continue
  fi
  echo "building $name"
  package=${name%-*}
  curl -fsSL -o "$work/$tarball" "https://ftp.gnu.org/gnu/$package/$tarball"
  rm -rf "${work:?}/$name"
  tar -xf "$work/$tarball" -C "$work"
  (
    cd "$work/$name"
    ./configure --prefix="$GNU" --disable-nls --quiet > "$work/$name.configure.log" 2>&1
    make -j"$jobs" > "$work/$name.make.log" 2>&1
    make install > "$work/$name.install.log" 2>&1
  ) || { echo "error: $name failed; see $work/$name.*.log" >&2; exit 1; }
done

# gawk installs as gawk and awk; the scripts say awk.
[ -e "$GNU/bin/awk" ] || ln -s gawk "$GNU/bin/awk"

if ! [ -x "$HOME/.cargo/bin/rustup" ]; then
  echo "installing rustup"
  curl -fsSL https://sh.rustup.rs | sh -s -- -y --no-modify-path --default-toolchain none --profile minimal
fi

# antt's rust-toolchain.toml names the toolchain; rustup installs it on first use.
(cd "$(dirname "$0")/../../../antt" && "$HOME/.cargo/bin/rustup" show active-toolchain > /dev/null 2>&1 ||
  "$HOME/.cargo/bin/rustup" toolchain install "$(sed -n 's/^channel = "\(.*\)"/\1/p' rust-toolchain.toml)" \
    --profile minimal --component clippy,rustfmt)

PATH=$GNU/bin:$HOME/.cargo/bin:$PATH
bash --version | head -1
sha256sum --version | head -1
find --version | head -1
sed --version | head -1
awk --version | head -1
(cd "$(dirname "$0")/../../../antt" && rustc --version)
