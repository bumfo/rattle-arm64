# The claim about an executable for macOS

`IsCompiledForMac` in [`specs/Executable.antt`](specs/Executable.antt) says what a compiler for the Mac is to prove of each file that it writes. It is upstream's `IsCompiledFrom` ([`../linux/specs/Executable.antt`](../linux/specs/Executable.antt)) for macOS on arm64, field by field, and holds or fails for any generator. At the baseline, `mac_program::compile` is proved to keep it for each file that it returns ([below](#what-a-user-may-take-from-it)).

| Folder | |
|---|---|
| [`specs`](specs) | The claim. A user has to read these files |
| [`lemmas`](lemmas/src) | What a proof about generated code can start from. It holds for every program and every model of memory |
| [`tests`](tests/src) | Examples, and wrong statements that are refused |
| [`order`](order/src) | That the claim holds with Arm's memory if it holds with store buffers and the code keeps two rules. [`order/tests`](order/tests/src) applies it to a file |
| [`whole`](whole/src) | That each run of a file from the baseline follows the machine on which upstream's theorem about threads stands |
| [`file`](file/src) | That a file which the linker's crate `macho` writes is one of the model's plain files |

It uses upstream's semantics of MIR and upstream's `Behavior`, not copies. The process is the one of [`a64-model/macos`](../../../../../a64-model/macos/README.md). `Behavior.antt` names its target in one line, so `check.py` builds the same library with `lp64 16384` in place of `x86_64` and leaves everything else as it is.

## Each field

| Upstream | Here | Difference |
|---|---|---|
| **`IsCompiledFrom`** | `IsCompiledForMac` | It takes the model of memory as an argument. The claim about a real Mac is the one with `arm` of [`a64-model/order/macos`](../../../../../a64-model/order/macos/MacOSOrder/Model.antt). A proof about code uses `buffers`, see below |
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
| `follows_table` | `follows_table` | The model has no table, but the set of open descriptors at the start. It is proved for all programs, see below |
| `is_explained` | `is_explained` | The memory that the start maps for itself isn't counted, see below |
| `is_allowed` | `is_allowed` | The same. And a call that asks for the size of a page can't be one that hangs |
| **`launched`** | `launched` | The size of a stack doesn't depend on `ulimit -s` |

What a snapshot shows differs in these points ([`specs/Observe.antt`](specs/Observe.antt)):

- The runtime's own calls are left out of the trace, as on Linux: memory, threads, waiting, `sigaction` for SIGPIPE, the address of `errno`, and `sysconf` for the size of a page.
- The ledger counts what `mmap` was asked for. It leaves out the stack that `pthread_create` maps for a thread by itself, whose size Apple doesn't promise. Of `mprotect` it has only the refusals: each excuses one refused thread, since the runtime starts no thread whose stack has no page below it that no one may touch.
- Before `main` begins, the start may map a region for the first thread: a stack of 4 GiB, the overhead of a thread, and a copy of the strings (`start_takes` in [`specs/Settings.antt`](specs/Settings.antt)). `without_start` takes these bytes off the ledger, so at any time a process may have asked for that much more than its MIR. On Linux the kernel makes the first stack, and upstream doesn't count it either.
- `darwin_calls` ([`logic/darwin/calls`](../../../../logic/darwin/calls)) makes each call's meaning from the row of the model's table, so MIR expects no more than the model allows. `fcntl` has a name for each command. The size of each path follows the arguments, since MIR has no strings that end with a zero.

## What `main` promises

[`specs/Claim.antt`](specs/Claim.antt) and [`specs/Built.antt`](specs/Built.antt) are upstream's `Claim.antt` and `IsBuiltFrom` for a Mac.

- `MeetsClaim` says what `main`'s contract means for the process: it hasn't crashed, a status it ends with is one that `ensures` allows, it panics only if it may, its trace keeps `always` and the limit, and a fair run ends if the claim says so. It differs from upstream's as `RunsAs` does, and has no `loads`.
- `IsBuiltForMac` is what a build is to ensure: the file meets each claim that is verified of the program for `lp64 16384` and `darwin_calls`, and is compiled from the program if that is closed. `IsClosed` is a parameter, since upstream's lies in the generator's library. Whoever uses it has to name upstream's. With one that no program meets the second part would say nothing.
- [`verdicts`](verdicts/src/Lib.antt) proves that what `rattle verdict --target aarch64-darwin` states of a program is the premise of the first part. Both take the table of calls from [`logic/darwin/calls`](../../../../logic/darwin/calls): `RattleDarwin.Calls` is that module. The compiler's logic doesn't have the machine, so that library knows of the model only `MacOSTable`, the names and rows of the functions.
- `lemmas/src/Claim.antt` proves, as upstream does, that the executable of a correct program meets its claim (`correct_meets_claim`). By `is_built` the proof of a generator has two things to show: a verified program is closed, and the file of a closed program is one that `IsCompiledForMac` allows.
- The program's inputs are statics as on Linux, so the loader is upstream's `linux_loader`.

## Every reply is one that MIR allows

[`lemmas/src/Replies.antt`](lemmas/src/Replies.antt) has three theorems, for every plain file, launch, model of memory and state that a process can reach, whatever its code does:

| | |
|---|---|
| `next_reply_is_right` | If a thread is about to show the reply of a call that MIR sees, `darwin_calls` has a row for that call, the row allows the reply after every trace, the result fits an `i64`, and the bytes fit the buffers |
| `replies_are_right` | So does each reply in the trace |
| `follows_table` | The trace is one that the table of descriptors allows. This is the field of `RunsAs` |

They rest on a lemma for each row. The plain ones share one (`Rows`), and lists of buffers, messages, `fcntl` and `write` with a panic's report have their own. `Kernel` has what upstream's `KernelStep` asks for `mmap`, `munmap`, `pthread_create`, waits and wakes, and `Signals` that an ignored SIGPIPE stays ignored. Some premises are left to the caller, since only the model of memory or the generator can give them:

- that the two memories agree, and that a new block of MIR lies where the pages do. The model shows a mapping only after it has mapped, so MIR reserves and maps in one go at that moment. Until then `Page.opened_by` keeps the pages apart from all others;
- that the store buffer is empty at a wait, a wake, a new thread and a `munmap`;
- `wake_any` wakes one thread. MIR's `wake (some n)` with a larger `n` needs a loop, or `wake_all`.

The same threads sleep at each address on both sides (`Agree` in `Kernel`), and a wake, a wait's start and its end keep that. It rests on `sleeps_once` in [`Sleepers`](lemmas/src/Sleepers.antt): in no state that a process can reach is a thread twice among the sleepers.

A refused `munmap` isn't in the ledger, nor is the stack that libpthread maps.

`munmap` is the other way round than `mmap`: the pages are gone at the model's `unmap`, and another thread may get them, before the unmapping shows in the ledger. So MIR has to unmap at the first of the two steps. Its ledger is one ahead until the second, which `MayAsk` allows.

## The linker's file

`written-is-plain` in [`file/src/Plain.antt`](file/src/Plain.antt) says that a file which meets `IsWritten` of the crate [`macho`](../../link/macho/specs/File.antt) is `encode` of a plain file that meets `is_valid`, if its imports are the symbols of listed functions. The contract of the crate's `write` promises `IsWritten` of each file that it gives, whatever places, stack, imports and body it is asked for, and the crate's own theorem proves that. The definitions of the crate name no part of the model, so they can't have been fitted to it: this library loads them beside the model and proves them equal, SHA-256 among them (`digest-is-sha256`). `Example` has a file that meets the premises.

`written-maps-body` in [`Loads.antt`](file/src/Loads.antt) says what a process has of such a file at its first instruction (`Image`; `loaded-is-image` says that each process that the model starts has it, for every launch and model of memory): from 32 KiB after the file's start on, the body and then zeros, with each segment's rights; from 16 KiB on, a slot for each import with the address of its function; and `pc` at the entry. `MapsBody` is what the linker's lemmas ask of Linux under the same name. By `written-can-be-loaded` there is such a process for each file and launch, so the premise is never empty.

Which items the body holds is the linker's part. [`link/a64`](../../link/a64/tree.py) makes the linker's crate for a compiler that only writes A64 code, from the shared files and a few of its own, in the tree of `bootstrap/proof-a64/tree.sh`. The contract of `link` there promises `IsProgram` of each file that it gives:

- the file is a plain one, and `can-start` gives a process of it for each launch and model of memory;
- each process that `IsImage` describes has `HasProgram`, as upstream states it for Linux: each item of the objects at its own place, with its bytes after relocation, its alignment and the rights that its kind has; the caches and thread locals zero; the list of pointers; `pc` at `Runtime::Start`;
- besides, a slot for each function that the runtime lists, if the model has them all, and the end of the file's memory within `image_size`.

`link/a64/check.py` proves this and refuses 23 wrong statements and lines of code. It holds of the source in that tree. There the branches for Linux and for the runtime that is made into a program by clang are left out, as `tree.py` shows. It doesn't say that `link` gives a file for each list of objects that `CanLink` allows, as upstream's contract does for Linux: the file may be too large for `macho`, an item may want more alignment than a page, or the runtime's list may be missing.

The runtime's `darwin::listed` writes such a list of names as `IsList` in [`runtime/specs/Names.antt`](../../runtime/specs/Names.antt) says, and by `reads_list` in [`link/lemmas/Bound.antt`](../../link/lemmas/Bound.antt) the linker reads the same names back, if none is empty or holds a zero. The contract of `macos::object` in [`runtime`](../../runtime/src/macos.rt) says that the runtime's object has the list (`IsMacRuntime`).

## Arm's memory

A proof about a generator's code needs to know nothing of Arm's order. It proves `IsCompiledForMac buffers`, for processes whose threads have store buffers ([`Buffers.antt`](../../../../../a64-model/order/macos/MacOSOrder/Buffers.antt)), and `OrderIsHidden` for each start of the file. `is_compiled_for_mac` in [`order/src/Compiled.antt`](order/src/Compiled.antt) then gives `IsCompiledForMac arm`, for the same file and with every field of `RunsAs`. `OrderIsHidden` has two parts:

- `is_race_free`: in each state that the process with store buffers reaches, no other thread is about to load a byte for which a plain store waits in a buffer, or has a store to it in its own, and nobody's next step changes a byte that another may load plainly next. What a function reads for a call counts as plain loads. Upstream's proof for x86-64 has the like among its invariants.
- `waits`: later stores wait for what a CASAL compares, for what a jump's target rests on, and for `sp`. This is a property of the code.

[`whole`](whole/src) proves both for the files of the baseline: `is_race_free` from upstream's invariant of the machine with store buffers, and `waits` by `waits_on_arm` in `File/Waits`. `runs_as` in [`Runs.antt`](order/src/Runs.antt) says the same of one start.

The fields that are asked of a state with all promised stores made come from a state with store buffers that is the same in all but the buffers (`Defined`, `Transfers`). `is_explained` is asked of any state, and there a snapshot is the same (`Looks`, `Explained`). For `is_allowed` a fair run on Arm has a fair run with store buffers beside it that shows the same at each time (`Endless`).

What `is_allowed`, `has_cause` and `ends` say, they say of fair runs. By `is_on_fair_run` in [`Fair.antt`](order/src/Fair.antt) each state that a process can reach with Arm's memory, and in which nobody has killed it, is one of a fair run on which nobody does. So none of these states is left out, and no file can meet the claim because it has too few fair runs. It is upstream's `FairRunExists` for a Mac. [`Turns`](order/tests/src/Turns.antt) in the tests applies it to the end of the file of `Meets`, and shows that it is false for a state in which the process was killed.

[`OnArm`](order/tests/src/OnArm.antt) takes the file of `Meets` in the tests:

- With store buffers it is compiled from `fn main() -> u8 { 42 }` (`tiny_is_compiled_with_buffers`), and no start of it leads to a race (`tiny_has_no_races`).
- Each start meets `waits` (`tiny_waits` in `Examples/Ordered.antt` of the order model). The file loads the address of `_exit` and calls it between two `dmb ish`, as the compiler's runtime does. The barrier before the call is what makes later stores wait for the load.
- So with Arm's memory it is compiled from that program (`tiny_is_compiled_on_arm`), with nothing left to assume about the file. It has one thread, which stores nothing.
- With Arm's memory it isn't compiled from the program that returns 41 (`tiny_is_not_compiled_from_41_on_arm`). For that a run on Arm up to the exit is written down (`Examples/Tiny.antt` of the order model).

## One file at a time

[`Simulates`](lemmas/src/Simulates.antt) is a relation between states of MIR and of the process that is enough for `RunsAs`. In it each step of a thread lowers a number, so it serves programs whose runs all end or wait for ever. `tests/src/Fine` gives such a relation for a process with one thread: `Fine left here mir` says that the thread runs well from here on and ends in fewer than `left` steps, whatever the outside answers and wherever new pages lie. `Rules` has a rule for each kind of step.

For the file with two threads, `Threads` says what a step of any thread may lead to. In `Crew`, `RunsWith` says that a thread runs well for every state that the other may have left, and which bytes each may use, so that neither disturbs a call of the other. `Together` shows that two such threads make a process that runs as its MIR says: every step, that no use of memory is undefined, and that one of them is always awake. `Pair` names the stages of the two and what holds of the shared memory in each, `Turns` and `Slots` have the rules, and `BothRun` follows both threads. `Pair`, `Turns` and `Crew` are written for this one file. A proof about generated code needs the same with an invariant of its own.

## What a user may take from it

`mac_program::compile` in [`bootstrap/proof-a64`](../../../../bootstrap/proof-a64/mac_program), which `rattle verdict --target aarch64-darwin --baseline` calls, promises `IsFileOf` of each file that it returns: `IsBuiltForMac` with Arm's memory, upstream's `IsClosed`, and the sizes that it was called with. Without `--stack-size` these are a stack of 8 MiB and the reserve of our runtime, and it refuses a stack of more than 2^46 bytes. So each claim that is verified of a program holds of its file. [ARM64-PROOF.md](../../../../../ARM64-PROOF.md) has the sentence that may be said, with what is assumed in fifteen lines.

What the claim doesn't say:

| One may believe | The claim |
|---|---|
| A file that meets it does something | A stack overflow is allowed at each call of a function whose frame MIR reserves, at the first too. `Stops` in [`trial`](trial/src/Stops.antt) proves it of a file that only traps. A file that macOS never starts meets it as well. The same holds of upstream's, but for the start |
| A process that is killed has done nothing wrong, and nothing is known of it | Each of its states has the first five fields, `is_explained`, and `always` and the limit of `main`. Only `is_allowed`, `has_cause` and `ensures` say nothing |
| A total program ends | Each fair run does, if the calls that the claim names return. An end by overflow counts |
| The claim could hold because some states are on no fair run | No: with Arm's memory each state that can be reached, and in which nobody has killed the process, is one of a fair run (`is_on_fair_run`, see above) |
| A rule asked only of settled states leaves a gap | No. `is_defined`, `keeps_to_subset`, `has_rights` and `waits_for_return` are asked when each promised store is made. From each real state steps lead to such a state with the same environment and trace (`can_settle` in the order model), and what a process shows is asked of every state |
| The trace is what happens in the world | It has the calls, the bytes that are handed over and the answers. A failed call shows `-errno`, and the bytes that it had filled before |
| All output is the program's | With variables such as `OBJC_HELP=YES` libobjc writes before `main`, and no trace has it |
| A program that can fault is covered in part | No: without `IsSafe`, nothing is said of any run |

## Where each assumption stands

`M` is `a64-model/macos/antt/MacOS`.

| Assumption | Stated by |
|---|---|
| The processor acts as the A64 model | `start`, `access` and `commit` of `RawStep` in `M/Machine/Step` run `step` of `a64-model/a64`. That a real one does so is said nowhere |
| Its features | `Host.Feature` and `IsMacHost.has_features` |
| Order of memory | `arm` in `a64-model/order/macos`, given for the parameter `M` of `IsCompiledForMac` |
| What the system reads and fills for a call are plain loads and stores of the calling thread, and each of its steps on what threads share has a place in the order of memory | `Reads`, `Fills` and `Calls` of `arm` |
| With a `dmb ish` before and after it, a call of libSystem has the place in the order of memory that `arm` gives it | `Calls` of `arm`. That each call has the two barriers is no assumption: `IsCallDefined` in `M/Machine/Process` asks for them, so a file without them doesn't meet the claim (`tests/src/NoBarrier.antt`). See [Calls that order nothing](../../../../../a64-model/README.md#calls-that-order-nothing) |
| Each store reaches the other threads in finite time | `IsFair` of `arm`, which the same three fields use |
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
| Descriptors 0 to 2 are open when the program begins | `IsLaunch.has_standard_files` |
| libSystem closes no descriptor that the parent left open or that the program opened | `Loaded.descriptors`, and `are_new` of `MayAnswer` in `M/Machine/Step`: no new descriptor has the number of one that `is_open` has. It may lack those that libSystem opens for itself, since nothing else in the model or the claim depends on it. A program that closes a number which it wasn't given may close libSystem's |
| No sandbox profile adds other failures | `Allowed.allows`: a row allows every error's number, so only a failure of a function that has none in the model would be one: `sigaction` for SIGPIPE, a wake with a sleeper, and the address of `errno`. A profile that denies `sysctl-read` makes `sysconf` say that a page has -1 bytes, which the row allows. The program then ends at its start as after an overflow, before `main` |
| Signals | `kill` of `RawStep` with `Environment.is_deadly`, `Loaded.signals` and `ends_by_default` in `M/Numbers`. SIGPIPE is one of them until `sigaction` ignores it. The signals of faults, such as SIGSEGV, aren't: nobody may send one. That none comes with a handler or stops the process for good is said nowhere |
| The parent has neither blocked nor ignored SIGTRAP and SIGILL | `IsLaunch.lets_faults_in`. Else a stack overflow or a panic doesn't end the process: its thread runs the same instruction for ever, and the others go on (`launches.py` in the tests of the model) |
| New memory is used after the call returned | Not assumed: `RunsAs.waits_for_return` demands it |
| The first stack | `HasFirstThread.has_stack`: 256 KiB below the first `sp` |
| The clock | The row of `clock_gettime`: any 16 bytes |
| Threads go on, waits with a limit end, a stopped process continues, stores arrive | `IsFair` in `M/Machine/Run`, which only `is_allowed` uses, and in `MeetsClaim` `has_cause` and `ends` |

These weren't in the plan, and are assumed too:

| Assumption | Stated by |
|---|---|
| `RLIMIT_STACK` is at least 2 MiB | `IsLaunch.has_stack`. It is why `HasFirstThread.has_stack` holds on a real Mac for a file that leaves the size of its stack to macOS. The compiler's files ask for 8 MiB and got it with a limit of 512 KiB too (`first.py launches` in the tests of the model). No proof uses it |
| The arguments and variables have less than 2 GiB together | `IsLaunch.are_short`. macOS allows 1 MiB |
| A new thread has 256 KiB of stack, and its `errno` lies above its first `sp` in the same new pages | `Birth.has_stack`, `Birth.has_errno` |
| `sigaction` can't fail if it ignores SIGPIPE | `ignore_signal` in `M/Contracts/Contract` |
| Nothing is ever mapped below 4 GiB, and none of the program's pages lies above 2^47 | `refuses_byte` and `IsFree` in `M/Machine/Environment`, `Loaded.are_low` and `are_high` |
| A wait compares and falls asleep in one step, as to wakes at its address, and sees what those threads had done that woke others there before | `sleep` of `Serves` in `M/Machine/Step` |
| A wake fails only if nobody sleeps there | `wake_there` in `M/Contracts/Contract` |
| What libSystem writes or opens by itself isn't in the trace | Said nowhere. With a variable such as `OBJC_HELP=YES` libobjc writes to descriptor 2 before the program's first instruction, whatever `main` promises. With one such as `MallocScribble=1` libmalloc opens a socket to the system's log then, and keeps it, and with `MallocStackLoggingNoCompact=1` also a file in `/tmp`. Seen on the M5 Max outside of a sandbox. What libSystem opens later wasn't looked for |
| An access to a page that is there never fails, and the file stays readable | `access` of `RawStep` in `M/Machine/Step` always gives an answer. On a Mac a page of the file is read when it is first used, so a disk that is gone ends the process |
| The program can't read libSystem's code | `HasFile.are_outside`. A read there is undefined, so this only takes programs away |
| No listed function ends the process by itself, as libpthread does if it can't allocate a port for a new thread | `contract` in `M/Contracts/Contract`: only `_exit` has an `exit` |
| The first thread's function doesn't return | Not assumed: `IsNextDefined` demands it |

### In a file that `rattle verdict` writes

`rattle verdict --target aarch64-darwin --baseline` makes the file with `mac_file::write` ([its source](../../../../bootstrap/darwin/overlay/compiler/cli/mac/src/lib.rt)). Its contract, [`IsWrittenFor`](../../../../bootstrap/proof-a64/tree/compiler/cli/mac/specs/Written.antt), says that the file is built for the Mac from the crates, `main` and limits of the verdict. That is proved in the tree of [`tree.sh`](../../../../bootstrap/proof-a64/tree.sh). It calls `mac_program::compile`, which takes all that lies between the MIR and the bytes. [`mac_verified`](../../../../bootstrap/proof-a64/mac_program/verified/BUILD.a64) is a program around that function, and its verdict checks it together with the crates below it. From there to the file that a user has, this is trusted:

| Trusted | Why, and what tests it |
|---|---|
| What AnTT accepted for the verdict makes its MIR meet the contract of `main`, if the axioms that the verdict lists hold | As for x86-64 (`compiler/cli/rattle/src/proved.rt`, [the threat model](../../../../docs/THREAT_MODEL.md)) |
| The compiler that runs does what its MIR says | No theorem is about its own file, which has AnTT and code of clang in it |
| Its MIR is the proved one | [`same_code.py`](../../../../bootstrap/proof-a64/same_code.py) compares the two, function by function, for all that `mac_file::write` reaches. [`same_code.txt`](../../../../bootstrap/proof-a64/same_code.txt) lists the 17 items that differ and two that only the compiler on a Mac has, with the reasons. Nine are of std, which is Linux's in the proof. `mac_program::compile` reaches none of them. They belong to writing the file, and [`sparse_file.py`](../../../../bootstrap/darwin/tests/sparse_file.py) proves that part with the std of macOS |
| The lines around `mac_file::write`, which open the file and give it its name | `write_for_the_mac` in `compiler/cli/rattle/src/proved.rt`. [`verdicts.py`](../../../../bootstrap/darwin/tests/verdicts.py) compares files with those that the proved code makes on its own |

Another file has no theorem: one of `rattle build` or `rattle link`, at any level, and one with foreign code.

## Attacks

[`tests/src`](tests/src) is a library of examples. Its model of memory is a simple one, in which all threads see each store at once.

- `Meets`: `tiny_is_compiled`. The claim can be met. A file of 33,280 bytes, which no compiler wrote and which both Macs run, is compiled in this sense from `fn main() -> u8 { 42 }`: for every launch, wherever it lies, and for every choice of the calls that may hang.
- `Writes`: `hello_is_compiled`. A second file writes `hi!` and a line's end to descriptor 1, and ends with the count of bytes that were written, or with 255 after a failure. It holds for each count and error that `write` may give, and whether or not `write` may hang.
- `GetsPage`: `maps_is_compiled`. A third file maps 0x4000 bytes, stores 42 there, loads it again and ends with it, or ends with 255 if it gets no memory.
- `StartsThread`: `threaded_is_compiled`. A fourth file makes a detached thread and waits until that has stored 1 at an address. The thread wakes it and returns, and the file ends with 42. It ends with 255 if there is no thread, and traps if `pthread_attr_init` fails. It holds however the steps of the two threads mix, and for waits that end early.
- `Keeps`: `tiny_meets_claim`. The program that returns 42 is verified, by hand, so its file meets the claim that it returns 42 and asks the system nothing. `tiny_meets_no_other`: it doesn't meet the same with 43.
- `Examples`: `tiny_is_not_compiled_from_41`. The same file isn't compiled from the program that returns 41, although no premise fails.
- `NoBarrier`: `no_program_does_this`. The second file with a wrong call of `write` isn't compiled from any program with a run: without the `dmb ish` before the branch, with a load between the two, or without the one to which the call returns. Each comes to a call that isn't defined.
- `Shown`: what a snapshot has of calls, failures, panics, memory, threads, waits and ways to end, and which flags a message may have.
- `FirstRegion`: `region_is_shown`. A process may show the region that its start maps, though its program asks for nothing. `start_takes_no_more`: it may ask for no more than that.
- `KernelSteps`: the premises of the lemmas in `Kernel` can be met. One thread sleeps, and another wakes it, sleeps there too, or gets a page.
- `ShowsReply`: so can those of `Replies`. The second file reaches the reply of its `write`, a failure with EINTR, and MIR allows it.
- `Starts`: a run of MIR to compare with exists for every launch.

What these files show is small. The model of memory is the simple one, for which nothing is claimed about a real processor. The programs of `Writes`, `GetsPage` and `StartsThread` are trees of MIR's steps, not functions with a body. They have no source in Rattle, and `has_signature` says nothing of them: it speaks only of a `main` that is among the program's functions. Upstream's has the same form. None of the four proofs uses `IsSafe`.

What the file with a thread shows about the statement:

- What it says of a thread's end can be met: the registers are kept, no call of another uses the stack, and it isn't the first thread. A process whose last awake thread has ended shows as a deadlock (`ends_leave_a_deadlock` in `Shown`).
- The ledger has no refused `pthread_attr_init`. MIR can explain the trap only as a stack overflow, which it allows only where it reserves a frame. So a program has to make the attribute before `main` runs, and trap there if it gets none. `bootstrap/darwin/start.c` makes it at each new thread now and ignores a failure.
- A runtime may ask for no more than MIR's `map_pages` does: the size, in whole pages, and one unmapping. One that maps 2 MiB more to cut an aligned part out of it, and unmaps both ends, can't meet the claim (`cut_mappings_ask_for_more` in `Shown`). An address that is only a wish costs nothing, and so does `mach_vm_map` with a mask, but that needs a contract.
- In the proof MIR's second thread never moves, since MIR lets a wait end for no reason. So the statement can't tell from the trace whether a wake was done. A missing one shows only if the process then sleeps for ever, which is a deadlock that MIR's program doesn't have.
- MIR doesn't see the store of 1 either: nothing in a snapshot has the program's memory.

Faults that these proofs found in the statement or in the model, all repaired:

- Nothing said how high the first stack may lie, and with one above 2^56 no call would have been defined. So no compiler could have met the claim. `Loaded.are_low` is the result.
- A mapping could end at 2^47, which upstream's machine with threads refuses. Apple's last address is 0x7FFFFE000000 (`MACH_VM_MAX_ADDRESS`), and the model has that now.
- `close` freed its number only when it returned. A `close` that hangs may have freed it before, and another thread may get it. The model changes the descriptors with the outside's answer now, before the reply shows. `tests/late.c` of the model shows it on a Mac.
- The bytes that the start maps for the first thread's stack were counted as the program's. No program asks for any before its first step, so no file with a stack of its own could have met the claim, and the runtime of `bootstrap/darwin` makes one. The four files have none, so they didn't show it. `start_takes` is the result.
- A file could meet the claim without a `dmb ish` before and after its calls, though Arm's memory in the model gives each call the place of a full barrier, which functions such as `getpid` aren't on a Mac. The model asks for both now.
- A refused mapping of an impossible size counted as one of no bytes, and so could excuse a refused thread. The ledger leaves it out now.

## Checking

```
ANTT=.../antt python3 check.py
ANTT=.../antt python3 check.py --calls CALLS 30
ANTT=.../antt python3 tests/refused.py FOLDER
```

The first checks the definitions, the lemmas, the examples and `order`. The second takes a file of real calls that `a64-model/macos/tests/check.py` wrote, and compares what `darwin_calls` and `Observe` make of each. Of 162 calls recorded on an M5 Max, 157 agree. MIR can't make the other 5: three give a count of buffers that is negative or above 1,024, one gives `_NSGetExecutablePath` a buffer of 3 bytes, and one is the runtime's `sysconf`. It also makes 30 random replies to each call, and MIR allows all those that the model does. This tests the definitions that `Replies` is about.

The third makes mistakes, one after another, and expects a proof to fail for each: 57 in the statement or the model, which the examples find but for one that a lemma finds, 11 in the MIR of `Writes`, `GetsPage` and `StartsThread` or in how the model starts and ends a thread, and 17 in the statement or the model that would let the model give a reply, a step, a sleeper or a descriptor that MIR doesn't allow, which the lemmas find.
