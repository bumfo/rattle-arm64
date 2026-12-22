# std for macOS

`make-std.sh` makes std for macOS on Apple silicon from upstream's [`../std`](../std): it copies those sources, applies `std.patch`, adds the files of `std/`, and writes the result to `build/library/darwin/std/src`. The Linux sources stay as they are, with their proofs, since `.rt` files can't choose by operating system: they only allow `cfg(test)`. `bootstrap-darwin.sh` runs the script, and so does [`programs.py`](../../bootstrap/darwin/tests/programs.py).

To change std for macOS, run `make-std.sh`, edit `build/library/darwin/std/src`, and run `make-std.sh --save`, which writes `std.patch` and `std/` again. After a change to `../std` the patch has to apply exactly, or the script fails.

**No contract here is proved.** The files that the patch leaves alone keep their contracts, which describe Linux's system calls, and the functions of `os::macos` have none. No theorem can be built with this std.

## How it calls macOS

[`os/macos/calls.rt`](std/src/os/macos/calls.rt) declares functions of macOS's libSystem with `#[system_call = "name"]`. The compiler makes a routine for each one that a program uses, which calls the C function and gives minus `errno` if it failed, and [`link-image.sh`](../../bootstrap/darwin/link-image.sh) has Apple's linker find them. [`system_library.rt`](../../compiler/backend/runtime/src/system_library.rt) lists the functions that can be named, so a new one goes there too. [`os/macos/system.rt`](std/src/os/macos/system.rt) has the same calls for slices, by the names that the rest of std uses on Linux.

## What differs from std for Linux

- `std::net` has only addresses and their parsing. There are no sockets and no `os::unix::net`, `os::linux` or `signal`. `os::macos::fs::MetadataExt` is as `os::linux::fs::MetadataExt`.
- Error numbers are macOS's, with the texts of its `strerror`, and so are the flags that `custom_flags`, `send_message` and `receive_message` take.
- `sync_all` and `sync_data` both empty the drive's cache (`F_FULLFSYNC`), as Rust's std does. Where a file system can't do that they call `fsync`.
- `read_vectored_with` and `write_vectored_with` give `ENOTSUP` for any flag, since macOS has none for a single call.
- `io::pipe` marks its ends close-on-exec in a second step, because macOS 14 has no `pipe2`. A program that another thread starts between the two gets them.
- `fs::copy` copies by reading and writing. It doesn't clone.
- `env::current_exe` gives the path that the program was started by, which may be relative or go through symbolic links.
- `available_parallelism` is the number of processors that are on.
- `Instant` is `CLOCK_UPTIME_RAW`, which stops while the Mac sleeps, as `CLOCK_MONOTONIC` does on Linux.
- A path has at most 1023 bytes, and APFS refuses a name that isn't UTF-8.
