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
  # No copy may stay of a crate that needs none any more. generate_sources writes the rest of the folder again.
  rm -rf build/compiler
  lay_overlay
}

# The modules in compiler/ that have code for AArch64 or macOS alone. x86-64's proofs don't cover it, and those of
# bootstrap/proof-a64 cover only what the baseline uses. Plain Rattle tests neither indices nor overflow at run time. So a
# compiler that is built on a Mac has these modules in the Rust dialect, where both panic. The proofs are about the files
# as they are. darwin/overlay and library/darwin have the line themselves, but for compiler/cli/mac: bootstrap/proof-a64 proves
# that code as it stands.
checked_modules=(
  compiler/backend/aarch64/src/lib.rt
  compiler/backend/abi/ffi/adapters/src/a64.rt
  compiler/backend/link/src/image.rt
  compiler/backend/link/src/section.rt
  compiler/backend/object/src/relocation.rt
  compiler/backend/runtime/src/darwin.rt
  compiler/backend/runtime/src/foreign.rt
  compiler/backend/runtime/src/macos.rt
  compiler/backend/runtime/src/system_library.rt
  compiler/backend/x86/assembler/src/a64.rt
  compiler/backend/x86/assembler/src/a64/floats.rt
  compiler/backend/x86/assembler/src/assembler.rt
  compiler/cli/src/macos.rt
)

# lay_overlay [FOLDER [OVERLAY]]: copies each crate that has files in overlay/ or checked modules to a folder, by default
# build/, and puts the former over its own. The files in compiler/ that they replace are for the proofs of x86-64's code,
# and refuse to write AArch64 code or have none. A second folder like overlay/ goes over the first.
lay_overlay() {
  local folder=${1:-build} tops=(bootstrap/darwin/overlay ${2:+"$2"}) top crate module
  for crate in $(printf '%s\n' "${checked_modules[@]%%/src/*}" $(overlaid_crates "${tops[@]}") | sort -u); do
    rm -rf "$folder/$crate/src"
    mkdir -p "$folder/$crate"
    # Some files are links, into third_party or to a file that two crates have.
    cp -RL "$crate/src" "$folder/$crate"
    for top in "${tops[@]}"; do
      [ ! -d "$top/$crate/src" ] || cp -RL "$top/$crate/src" "$folder/$crate"
    done
  done
  for module in "${checked_modules[@]}"; do check_module "$folder/$module"; done
}

# overlaid_crates FOLDER..: the crates that have files in folders like overlay/.
overlaid_crates() {
  local top
  for top; do (cd "$top" && find * -type d -name src -prune -printf '%h\n'); done
}

# check_module FILE: puts the module in the Rust dialect, with a line after the comments that it starts with. The types
# that it derives comparisons for keep plain Rattle's, which other modules need.
check_module() {
  local lines='#![dialect(Rust)]'
  ! grep -q '^#!\[dialect' "$1" || { echo "error: $1 names a dialect already" >&2; exit 1; }
  ! grep -q '^#\[derive(.*PartialEq' "$1" || lines+='\nuse core::lang::rust::native::{Eq, PartialEq};'
  sed -i "0,/^[^/]/s/^[^/]/$lines\n&/" "$1"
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

# write_library COMPILER FOLDER: what programs at dev and O3 read of the library, beside the files at baseline that `compile`
# wrote there: each crate's bodies, those that it exports, and its O3 object, which upstream ships for dev builds too.
# Stage 1 wrote those at baseline, and this compiler has to write the same.
write_library() {
  local crate own file below=()
  mkdir "$2/baseline" "$2/o3"
  compile "$1" "$2/baseline" library/std
  for file in "$2"/baseline/*; do cmp "$file" "$2/${file##*/}"; done
  rm -r "$2/baseline"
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
