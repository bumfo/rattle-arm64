# The claim about an executable for macOS

`IsCompiledForMac` in [`specs/Executable.antt`](specs/Executable.antt) says what a compiler for the Mac is to prove of each file that it writes. It is upstream's `IsCompiledFrom` ([`../linux/specs/Executable.antt`](../linux/specs/Executable.antt)) for macOS on arm64, field by field, and holds or fails for any generator. The claim is written down. No compiler is proved to meet it.

It uses upstream's semantics of MIR and upstream's `Behavior`, not copies. The process is the one of [`a64-model/macos`](../../../../../a64-model/macos/README.md). `Behavior.antt` names its target in one line, so `check.py` builds the same library with `lp64 16384` in place of `x86_64` and leaves everything else as it is.

## Each field

| Upstream | Here | Difference |
|---|---|---|
| **`IsCompiledFrom`** | `IsCompiledForMac` | It takes the model of memory as an argument, until `a64-model/order` has Arm's |
| `is_for_linux` | `is_for_mac` | The target is `lp64 16384`, and the calls are `darwin_calls` |
| `has_signature` | `has_signature` | None |
| `is_executable` | `is_executable` | None |
| **`IsExecutableOf`** | `IsExecutableOf` | |
| `loads` | None | Upstream proves that Linux loads the file for each launch. Here the kernel and dyld aren't modelled: a start that fails is no start. `MacOS/Proofs/Loading` shows that each plain file has a start in the model |
| `no_writable_code` | `form` | More: the whole form of the file, its imports, its signature, and that no segment is writable and executable |
| `locals_size`, `locals_need_it` | The same | None |
| `runs`: `IsSafe` | `IsSafe` | None |
| `runs`: `IsHost`, `Launch-valid` | `IsMacHost` | macOS 14.4 or later, pages of 16 KiB, seven processor features, and a launch that meets `IsLaunch`. There are no filters of calls and no vDSO |
| `runs`: `IsStart` | `Loaded` | The state after dyld, not after `execve` |
| `runs`: every `Allocator` | None | The contract of `mmap` allows any free pages at each call |
| **`RunsAs`** | `RunsAs` | |
| `is_defined` | `is_defined` | Also that `sp` has 64 KiB below it at each call, that no buffer of a call has a byte there, that none is in use elsewhere, and that a thread's stack isn't in use when it ends |
| `keeps_to_subset` | `keeps_to_subset` | An instruction of the A64 model, a listed function, or a thread's end. It doesn't name processor features: the model has no instruction that needs others than `IsMacHost` promises |
| `has_rights` | `has_rights` | None |
| `waits_for_return` | `waits_for_return` | It is about each state and in terms of our own contracts, so no step is left that isn't checked |
| `follows_table` | `follows_table` | The model has no table, but the set of open descriptors at the start |
| `is_explained` | `is_explained` | None |
| `is_allowed` | `is_allowed` | A call that asks for the size of a page can't be one that hangs |
| **`launched`** | `launched` | The size of a stack doesn't depend on `ulimit -s` |

What a snapshot shows differs in these points ([`specs/Observe.antt`](specs/Observe.antt)):

- The runtime's own calls are left out of the trace, as on Linux: memory, threads, waiting, `sigaction` for SIGPIPE, the address of `errno`, and `sysconf` for the size of a page.
- The ledger counts what `mmap` was asked for. It leaves out `mprotect`, and the stack that `pthread_create` maps for a thread by itself, whose size Apple doesn't promise.
- `darwin_calls` ([`specs/Calls.antt`](specs/Calls.antt)) makes each call's meaning from the row of the model's table, so MIR expects no more than the model allows. `fcntl` has a name for each command. The size of each path follows the arguments, since MIR has no strings that end with a zero.

Not here yet: the counterparts of upstream's `Claim.antt` (what `main`'s contract means for the process) and of `IsBuiltFrom`.

## Where each assumption stands

`M` is `a64-model/macos/antt/MacOS`.

| Assumption | Stated by |
|---|---|
| The processor acts as the A64 model | `start`, `access` and `commit` of `RawStep` in `M/Machine/Step` run `step` of `a64-model/a64`. That a real one does so is said nowhere |
| Its features | `Host.Feature` and `IsMacHost.has_features` |
| Order of memory | The parameter `M` of `IsCompiledForMac`, a `MemoryModel` |
| FPCR is 0 at the start and in new threads, and functions keep it | `HasFirstThread.fpcr` in `M/Start`, `Birth.fpcr` in `M/Machine/Step`, `IsKept.fpcr` in `M/Machine/Process` |
| Pages of 16 KiB | `IsMacHost.has_pages` |
| macOS 14.4 or later | `IsMacHost.is_new_enough` |
| Each listed function meets its contract | `contract` in `M/Contracts/Contract`, `row_of` in `M/Contracts/Table` |
| A function uses at most 64 KiB below `sp` | `room` in `M/Numbers`, and `leave` of `RawStep`, which spoils no more |
| The loader, dyld and libSystem's start reach the described state, or fail | `Loaded` in `M/Start` |
| The file doesn't change | `Loaded.code` with `HasFile.has_bytes`. `Environment.code` has no step that changes it |
| Whether macOS lets the file start | Nothing: a file that doesn't start has no `Loaded` state |
| No other code acts on the process's memory | No constructor of `RawStep` does so but `memory`, which is the model of memory's own. Of libSystem's own threads nothing else is said |
| The program doesn't open its own memory, or special files | Nothing. An answer never changes other memory than the call's buffers, so the model is wrong for a program that does |
| Descriptors 0 to 2 are open | `IsLaunch.has_standard_files` |
| No sandbox profile adds other failures | `Allowed.allows`: a row allows every error's number, so only a failure of a function that has none in the model would be one: `sigaction` for SIGPIPE, a wake with a sleeper, and the address of `errno` |
| Signals | `kill` of `RawStep` with `Environment.is_deadly`, `Loaded.signals` and `ends_by_default` in `M/Numbers`. SIGPIPE is one of them until `sigaction` ignores it. The signals of faults, such as SIGSEGV, aren't: nobody may send one. That none comes with a handler or stops the process for good is said nowhere |
| New memory is used after the call returned | Not assumed: `RunsAs.waits_for_return` demands it |
| The first stack | `HasFirstThread.has_stack`: 256 KiB below the first `sp` |
| The clock | The row of `clock_gettime`: any 16 bytes |
| Threads go on, waits with a limit end, stores arrive | `IsFair` in `M/Machine/Run`, which only `is_allowed` uses |

These weren't in the plan, and are assumed too:

| Assumption | Stated by |
|---|---|
| `RLIMIT_STACK` is at least 2 MiB | `IsLaunch.has_stack`. It is why `HasFirstThread.has_stack` holds on a real Mac. No proof uses it |
| The arguments and variables have less than 2 GiB together | `IsLaunch.are_short`. macOS allows 1 MiB |
| A new thread has 256 KiB of stack, and its `errno` lies above its first `sp` in the same new pages | `Birth.has_stack`, `Birth.has_errno` |
| `sigaction` can't fail if it ignores SIGPIPE | `ignore_signal` in `M/Contracts/Contract` |
| Nothing is ever mapped below 4 GiB, and none of the program's pages lies above 2^47 | `refuses_byte` and `IsFree` in `M/Machine/Environment`, `Loaded.are_low` |
| A wait compares and falls asleep in one step, as to wakes at its address, and sees what those threads had done that woke others there before | `sleep` of `Serves` in `M/Machine/Step` |
| A wake fails only if nobody sleeps there | `wake_there` in `M/Contracts/Contract` |
| The program can't read libSystem's code | `HasFile.are_outside`. A read there is undefined, so this only takes programs away |
| No listed function ends the process by itself, as libpthread does if it can't allocate a port for a new thread | `contract` in `M/Contracts/Contract`: only `_exit` has an `exit` |
| The first thread's function doesn't return | Not assumed: `IsNextDefined` demands it |

## Attacks

[`tests/src`](tests/src) is a library of examples. Its model of memory is a simple one, in which all threads see each store at once.

- `Meets`: `tiny_is_compiled`. The claim can be met. A file of 33,280 bytes, which no compiler wrote and which both Macs run, is compiled in this sense from `fn main() -> u8 { 42 }`: for every launch, wherever it lies, and for every choice of the calls that may hang.
- `Examples`: `tiny_is_not_compiled_from_41`. The same file isn't compiled from the program that returns 41, although no premise fails.
- `Shown`: what a snapshot has of calls, failures, panics, memory, threads, waits and ways to end, none of which the tiny file has.
- `Starts`: a run of MIR to compare with exists for every launch.

`Meets` found a fault: nothing said how high the first stack may lie, and with one above 2^56 no call would have been defined, so no compiler could have met the claim. `Loaded.are_low` is the result.

## Checking

```
ANTT=.../antt python3 check.py
ANTT=.../antt python3 check.py --calls CALLS 30
ANTT=.../antt python3 tests/refused.py FOLDER
```

The first checks the definitions and the examples. The second takes a file of real calls that `a64-model/macos/tests/check.py` wrote, and compares what `darwin_calls` and `Observe` make of each. Of 162 calls recorded on an M5 Max, 157 agree. MIR can't make the other 5: three give a count of buffers that is negative or above 1,024, one gives `_NSGetExecutablePath` a buffer of 3 bytes, and one is the runtime's `sysconf`. It also makes 30 random replies to each call: the model allows 1,554 of the 4,860, and MIR allows all of these. That this holds for every reply isn't proved. The third makes 40 mistakes in the statement, one after another, and an example fails for each.
