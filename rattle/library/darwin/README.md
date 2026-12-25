# std for macOS

`make-std.sh` makes std for macOS on Apple silicon from upstream's [`../std`](../std): it copies those sources with their specs and proofs, applies `std.patch`, adds the files of `std/`, and writes the result to `build/library/darwin/std`. The Linux sources stay as they are, with their proofs, since `.rt` files can't choose by operating system: they only allow `cfg(test)`. `bootstrap-darwin.sh` runs the script, and so does [`programs.py`](../../bootstrap/darwin/tests/programs.py).

To change std for macOS, run `make-std.sh`, edit `build/library/darwin/std`, and run `make-std.sh --save`, which writes `std.patch` and `std/` again. Save before the next run of any of these scripts, since each makes the folder anew. After a change to `../std` the patch has to apply exactly, or the script fails.

## What its contracts say

[`prove.py`](../../bootstrap/darwin/prove.py)` --target aarch64-darwin //library/std` proves them for pages of 16 KiB and the functions that [`RattleDarwinCalls`](../../logic/darwin/calls) describes. That description is taken from the [model of macOS](../../../a64-model/macos), and is an assumption about Apple's code. The [statement about executables](../../compiler/backend/refinement/darwin) has the same table, and its `verdicts/check.py` compares the two. The crates below std have the same sources on both systems, and `prove.py` proves them for the Mac too.

A contract has the words of upstream's, such as `specs.linux.Made (specs.linux.request "openat" ..)`. The name and the numbers are those of a function of libSystem, called with macOS's flags, and an error's number is macOS's. A program that claims something in Linux's numbers, such as the flags of an `openat`, needs others for the Mac.

`specs/Allows.antt` names macOS's functions. A program's own limit has to use `call_named` and `calls_named` of `RattleDarwinGlue.Names` for a function that Linux has no system call for, such as `fcntl_fullfsync`: those of the prelude check a name against Linux's list.

[`unproved.txt`](std/unproved.txt) lists the modules without proofs, beside upstream's own. It has `io::messages`: `send_message` and `receive_message` have no contracts here, and a program that uses one gets no verdict.

## How it calls macOS

[`os/macos/calls.rt`](std/src/os/macos/calls.rt) has a function for each of those of libSystem. [`generate-linux.sh`](../std/generate-linux.sh)` darwin` writes it, with the proofs in `proofs/System/Macos/Wrappers.antt`, from the signatures in [`logic/darwin/signatures`](../../logic/darwin/signatures). The compiler makes a routine for each one that a program uses, which calls the C function and gives minus `errno` if it failed, and the linker has dyld find them. [`system_library.rt`](../../compiler/backend/runtime/src/system_library.rt) lists the functions that can be named, so a new one goes there too. `fcntl` has a name for each command, such as `fcntl_setfd`.

## What differs from std for Linux

- `std::net` has only addresses and their parsing. There are no sockets and no `os::unix::net`, `os::linux` or `signal`. `os::macos::fs::MetadataExt` is as `os::linux::fs::MetadataExt`.
- Error numbers are macOS's, with the texts of its `strerror`, and so are the flags that `custom_flags`, `send_message` and `receive_message` take.
- `sync_all` and `sync_data` both empty the drive's cache (`F_FULLFSYNC`), as Rust's std does. Where a file system can't do that they call `fsync`. `Logged`'s make one call, `F_FULLFSYNC`, and give its error.
- One call reads or writes at most 2^31 - 1 bytes, since macOS refuses more. `io::read` and `io::write` don't cut what they are given, and nor do the calls for a list of buffers. The streams and `write_all` do.
- `io::read_vectored`, `io::write_vectored` and those with an offset give `EINVAL` for a list with no buffers. The methods of the streams give 0.
- `read_vectored_with` and `write_vectored_with` give `ENOTSUP` for any flag, since macOS has none for a single call.
- `io::pipe` marks its ends close-on-exec in a second step, because macOS 14 has no `pipe2`. A program that another thread starts between the two gets them.
- `thread::sleep` waits on a word that nobody wakes, and not with `nanosleep`.
- `fs::copy` copies by reading and writing. It doesn't clone.
- `env::current_exe` gives the path that the program was started by, which may be relative or go through symbolic links. `env::home_dir` gives only what `HOME` has.
- `available_parallelism` is the number of processors that are on.
- `Instant` is `CLOCK_UPTIME_RAW`, which stops while the Mac sleeps, as `CLOCK_MONOTONIC` does on Linux.
- A path has at most 1023 bytes, and APFS refuses a name that isn't UTF-8.
