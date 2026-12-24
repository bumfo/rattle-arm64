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

# std for macOS, and the crates of overlay/.
generate_sources_for_mac() {
  library/darwin/make-std.sh
  # No copy may stay of a crate whose overlay is gone. generate_sources writes the rest of the folder again.
  rm -rf build/compiler
  lay_overlay
}

# Copies each crate that has files in overlay/, and puts those over its own. The files in compiler/ that they replace
# are for the proofs of x86-64's code, and refuse to write AArch64 code or have none.
lay_overlay() {
  local crate
  for crate in $(cd bootstrap/darwin/overlay && find * -type d -name src -prune -printf '%h\n'); do
    rm -rf "build/$crate/src"
    mkdir -p "build/$crate"
    # Some files are links into third_party.
    cp -RL "$crate/src" "build/$crate"
    cp -R "bootstrap/darwin/overlay/$crate/src" "build/$crate"
  done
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

# link_native COMPILER FOLDER NAME [LIBRARY]: links a macOS program, with what Cargo built if that is given.
link_native() {
  link "$1" "$2" "$3" --target "$TARGET"
  mv --no-target-directory "$2/$3" "$2/$3.image"
  bootstrap/darwin/link-image.sh "$2/$3.image" "$2/$3" "${@:4}"
}

# write_library COMPILER FOLDER: what programs at dev and O3 read of the library, beside the files that `compile` wrote
# there: each crate's bodies, those that it exports, and its O3 object, which upstream ships for dev builds too.
write_library() {
  local crate own below=()
  mkdir "$2/o3"
  for crate in $(crates library/std); do
    own=$2/$(name "$crate")
    source_step "$1" "$2" "$crate" bodies --export-output "$own.rtg"
    mv --no-target-directory "$own.rtg" "$own.export"
    step "$1" "$2/o3" "$crate" object -O3 --target "$TARGET" "$own.bodies" "${below[@]}"
    mv --no-target-directory "$2/o3/$(name "$crate").object" "$own.specialized"
    below+=("$own.bodies")
  done
  rmdir "$2/o3"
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
