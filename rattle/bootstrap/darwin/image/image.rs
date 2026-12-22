// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

//! Gathers what the compiler calls. Stage 1 writes `antt.shims`.

#[path = "antt.shims"]
mod shims;

// The allocator of antt's own program. The one of ../../image can't run here: its locks are those of Rust's
// standard library, which on macOS allocate the first time that they are taken.
#[global_allocator]
static ALLOCATOR: mimalloc::MiMalloc = mimalloc::MiMalloc;
