#!/bin/bash
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# harness.sh setup: installs Lima under ~/opt/lima if it is missing, creates and starts the VM of
# lima.yaml, and gets the VM ready to build upstream's toolchain: rustup, the toolchain that antt
# names with the musl target, and a clone of this repository at the Mac's commit.
#
# harness.sh bootstrap: runs upstream's ./bootstrap.sh in the VM, which takes hours. Its log is
# ~/misc/harness-share/bootstrap.log on the Mac, and the compiler ends up in the VM at ~/rattle/rattle/build/rattle.
#
# The VM clones the repository from the Mac's remote `origin`, so the Mac's commit has to be pushed there.
#
# harness.sh shell: a shell in the VM.

set -euo pipefail

lima_version=2.3.1
name=rattle-x86
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../../.." && pwd)
export PATH=$HOME/opt/lima/bin:$PATH

in_vm() {
  limactl shell --workdir / "$name" bash -lc "$1"
}

setup() {
  if ! command -v limactl > /dev/null; then
    mkdir -p "$HOME/opt/lima"
    curl -fsSL "https://github.com/lima-vm/lima/releases/download/v$lima_version/lima-$lima_version-Darwin-arm64.tar.gz" |
      tar -xz -C "$HOME/opt/lima"
  fi
  mkdir -p "$HOME/misc/harness-share"
  limactl list -q | grep -qx "$name" || limactl create --tty=false --name "$name" "$here/lima.yaml"
  limactl list "$name" --format '{{.Status}}' | grep -qx Running || limactl start --tty=false "$name"

  local commit origin toolchain
  commit=$(git -C "$repo" rev-parse HEAD)
  origin=$(git -C "$repo" remote get-url origin)
  toolchain=$(sed -n 's/^channel = "\(.*\)"/\1/p' "$repo/antt/rust-toolchain.toml")
  in_vm "
    set -euo pipefail
    [ -x ~/.cargo/bin/rustup ] || curl -fsSL https://sh.rustup.rs | sh -s -- -y --default-toolchain none --profile minimal
    source ~/.cargo/env
    rustup toolchain install $toolchain --profile minimal --target x86_64-unknown-linux-musl
    [ -d ~/rattle ] || git clone -q $origin ~/rattle
    git -C ~/rattle fetch -q origin
    git -C ~/rattle checkout -q $commit
    uname -m; ls /proc/sys/fs/binfmt_misc | grep -i rosetta
  "
}

bootstrap() {
  # The shared folder has the Mac's path in the VM too.
  in_vm "source ~/.cargo/env && cd ~/rattle/rattle && (time ./bootstrap.sh) > $HOME/misc/harness-share/bootstrap.log 2>&1"
}

case ${1:-} in
  setup) setup ;;
  bootstrap) bootstrap ;;
  shell) limactl shell "$name" ;;
  *) echo "usage: harness.sh setup|bootstrap|shell" >&2; exit 2 ;;
esac
