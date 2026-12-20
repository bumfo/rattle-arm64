# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Sourced at the end of ../steps.sh on macOS: replaces the variables and steps that only Linux can run.
# ../../bootstrap-darwin.sh puts the GNU tools first on PATH before any of this runs.

# Upstream's name for the Rust target. Here it is the Mac's own.
musl=aarch64-apple-darwin
image=build/cargo/$musl/release/image

# Cargo uses the Mac's own linker, through clang. for-musl.sh would force musl and rust-lld.
unset RUSTC_WRAPPER

# Free, inactive, speculative and purgeable pages: what the system gives back without swapping.
available_kib() {
  vm_stat | awk -v page="$(sysctl -n hw.pagesize)" '
    /^Pages (free|inactive|speculative|purgeable):/ { gsub(/\./, "", $NF); pages += $NF }
    END { print int(pages * page / 1024) }'
}

# antt's own lock file and allocator. Linux's build swaps mimalloc for the image's allocator, which is
# written for x86-64 Linux (bootstrap/image/allocator.rs, memory.rs).
build_antt() {
  env -C ../antt cargo build --release --package antt --target $musl "$@"
  install -D build/cargo/$musl/release/antt build/cargo/release/antt
}
