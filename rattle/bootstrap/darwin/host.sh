# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# Sourced at the end of ../steps.sh on macOS: replaces the variables and steps that only Linux can run.
# ../../bootstrap-darwin.sh puts the GNU tools first on PATH before any of this runs.

# Upstream's name for the Rust target. Here it is the Mac's own.
musl=aarch64-apple-darwin
image=build/cargo/$musl/release/examples/libimage.a

# Cargo uses the Mac's own linker, through clang. for-musl.sh would force musl and rust-lld.
unset RUSTC_WRAPPER

# Free, inactive, speculative and purgeable pages: what the system gives back without swapping.
available_kib() {
  vm_stat | awk -v page="$(sysctl -n hw.pagesize)" '
    /^Pages (free|inactive|speculative|purgeable):/ { gsub(/\./, "", $NF); pages += $NF }
    END { print int(pages * page / 1024) }'
}

# std for macOS, and the compiler's crate `aarch64` with the version of its choice that can say yes. The one
# in compiler/ always says no, which the proofs of x86-64's code need.
generate_sources_for_mac() {
  local folder=build/compiler/backend/aarch64
  library/darwin/make-std.sh
  rm -rf $folder
  mkdir -p $folder
  cp -R compiler/backend/aarch64/src $folder/src
  cp bootstrap/darwin/choice.rt $folder/src/choice.rt
}

# enter_linux_sources FOLDER: makes a folder with links to all the sources, where the generated crates are those of the
# compiler for x86-64 Linux, and goes there. The proofs are about that compiler. It needs antt, which stage 0 builds.
enter_linux_sources() {
  local own=$PWD top=$PWD/$1 it
  rm -rf "$top"
  mkdir -p "$top/rattle/build/cargo"
  ln -s "$(realpath ../antt)" "$(realpath ../x86-model)" "$top"
  for it in *; do [ "$it" = build ] || ln -s "$own/$it" "$top/rattle/$it"; done
  ln -s "$own/build/cargo/release" "$top/rattle/build/cargo/release"
  cd "$top/rattle"
  # Only this shell's functions ask it, to choose the sources.
  uname() { echo Linux; }
  generate_sources
}

# antt's own lock file and allocator. Linux's build swaps mimalloc for the image's allocator, which is
# written for x86-64 Linux (bootstrap/image/allocator.rs, memory.rs).
build_antt() {
  env -C ../antt cargo build --release --package antt --target $musl "$@"
  install -D build/cargo/$musl/release/antt build/cargo/release/antt
}

# Apple's linker finds the shims by the names in the compiler's image, so there is no file of imports.
compile_with_prover() {
  compile "$@" compiler/cli/rattle
  source_step "$@" compiler/antt shims
}

lay_out_image() {
  mkdir -p $workspace
  install -m 644 bootstrap/darwin/image/* ../antt/Cargo.lock $workspace
  ln -sfn ../../../../antt $workspace/antt
  ln -sfn ../../../compiler/antt-facade $workspace/facade
}

# Without the caller's variables, as in ../steps.sh.
build_image() {
  lay_out_image
  require_plain_files build/stage2/antt.shims
  cp build/stage2/antt.shims $workspace
  env -i -C ../antt PATH="$PATH" HOME="$HOME" ${CARGO_HOME:+"CARGO_HOME=$CARGO_HOME"} ${RUSTUP_HOME:+"RUSTUP_HOME=$RUSTUP_HOME"} \
    RUSTFLAGS="$RUSTFLAGS" MACOSX_DEPLOYMENT_TARGET=14.4 \
    cargo rustc --release --offline --target $musl --target-dir "$CARGO_TARGET_DIR" \
    --manifest-path "$PWD/$workspace/Cargo.toml" --example image
  require_same_crates $workspace/Cargo.lock
}
