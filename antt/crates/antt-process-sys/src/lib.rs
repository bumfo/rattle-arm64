// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
// Modified by the rattle-arm64 authors, 2026-12-20

//! The process-level system calls that std does not offer safely: an exit status in place of an abort where memory runs out
//! ([`exit_where_memory_ran_out`]), no huge pages ([`no_huge_pages`]), an exit that runs nothing more ([`exit_now`]), and two
//! questions about processes. Each unsafe block carries its safety argument; nothing here touches antt's own data.
#![allow(unsafe_code)]
#![deny(unsafe_op_in_unsafe_fn, clippy::undocumented_unsafe_blocks)]

/// End this process NOW with `code`: no destructors, no atexit handlers, no flushing beyond what
/// the caller did. For a thread that must end the whole process (the watcher of what the process holds).
pub fn exit_now(code: u8) -> ! {
    // SAFETY: _exit never returns and touches no Rust state.
    unsafe { libc::_exit(i32::from(code)) }
}

/// Install `handler` for `sig` (SIG_IGN, SIG_DFL or a function), asserting in debug builds that the
/// kernel accepted it.
fn set_signal(sig: libc::c_int, handler: libc::sighandler_t) {
    // SAFETY: signal(2) with a valid disposition; installing one has no memory preconditions
    // (what a HANDLER may do is argued where the handler is defined).
    let previous = unsafe { libc::signal(sig, handler) };
    debug_assert_ne!(previous, libc::SIG_ERR, "signal({sig}) refused");
}

/// From now on, a thread that aborts the process while its `errno` says "out of memory" writes `says` to standard error
/// and ends the process with status `code`, where the process would die of SIGABRT (a shell shows that as 134).
///
/// Where code that cannot go on without memory is refused it (a `Vec` that grows, a `Box`, a `String`), Rust prints
/// "memory allocation of N bytes failed" and aborts. Stable Rust offers no hook there, so the abort's signal is caught.
/// `abort(3)` raises it on the thread that calls it. What tells this abort from another is that thread's `errno`: the
/// system call that refused the allocator memory left ENOMEM there, and between the refusal and the abort Rust as a
/// rule only writes its line. To look at each allocation's result instead can be made exact, and was measured: about one
/// instruction in a hundred more, in every run.
///
/// Any other abort kills the process by the signal, as before: a bug in the program, a SIGABRT sent from outside.
///
/// The test is not exact, either way. It can miss: if Rust's line cannot be written (standard error is closed, or its
/// reader has gone), or Rust prints a backtrace after it (RUST_BACKTRACE is set), or the allocator refuses a size without asking the system, `errno` says something else, and the
/// process dies of the signal as before. And it can take too much: `errno` keeps its value until something else on the
/// thread sets it, so an abort after a refusal that the thread recovered from (a `try_reserve` that failed) is taken
/// for want of memory if nothing has set it in between. Rust's own line above `says`, or its absence, still tells the
/// two apart.
///
/// Forked children inherit the handler, and the forking thread's `errno`. Call it once; a second call changes nothing.
pub fn exit_where_memory_ran_out(code: u8, says: &'static str) {
    static ENDS: std::sync::OnceLock<(u8, &'static str)> = std::sync::OnceLock::new();
    if ENDS.set((code, says)).is_err() {
        return;
    }
    extern "C" fn on_abort(_: libc::c_int) {
        // (it reads the calling thread's errno and allocates nothing)
        let refused = std::io::Error::last_os_error().raw_os_error() == Some(libc::ENOMEM);
        if refused && let Some((code, says)) = ENDS.get() {
            // SAFETY: write and _exit are async-signal-safe (OnceLock::get is an acquire load of an initialized
            // cell); `says` is a static string, read for its own length; _exit never returns.
            unsafe {
                libc::write(2, says.as_ptr().cast(), says.len());
                libc::_exit(i32::from(*code));
            }
        }
        // SAFETY: signal and raise are async-signal-safe. The signal takes its default course.
        unsafe {
            libc::signal(libc::SIGABRT, libc::SIG_DFL);
            libc::raise(libc::SIGABRT);
        }
    }
    set_signal(
        libc::SIGABRT,
        on_abort as extern "C" fn(libc::c_int) as libc::sighandler_t,
    );
}

/// From now on the system gives this process no transparent huge pages, even where its allocator asks for them.
/// Children inherit this. Where the system refuses the call, or is not Linux, nothing changes.
pub fn no_huge_pages() {
    #[cfg(target_os = "linux")]
    {
        let (on, unused): (libc::c_ulong, libc::c_ulong) = (1, 0);
        // SAFETY: the call takes and returns plain numbers and touches no memory of ours.
        unsafe { libc::prctl(libc::PR_SET_THP_DISABLE, on, unused, unused, unused) };
    }
}

/// Whether another process group is in the foreground of standard error's terminal.
pub fn is_a_background_job() -> bool {
    // SAFETY: both calls take and return plain numbers and touch no memory of ours.
    let (in_front, own) = unsafe { (libc::tcgetpgrp(libc::STDERR_FILENO), libc::getpgrp()) };
    in_front != -1 && in_front != own
}

/// Whether a process with this id exists right now (`kill(pid, 0)`: no signal is sent). A process
/// of another user's counts as existing (EPERM).
pub fn pid_alive(pid: u32) -> bool {
    let Ok(pid) = libc::pid_t::try_from(pid) else {
        return false;
    };
    if pid <= 0 {
        return false;
    }
    // SAFETY: kill with signal 0 performs only the existence and permission check.
    let r = unsafe { libc::kill(pid, 0) };
    r == 0 || std::io::Error::last_os_error().raw_os_error() == Some(libc::EPERM)
}

/// What macOS says of memory, where Linux has `/proc` (which antt-meter reads): this process's resident
/// bytes and the most it has held, the machine's bytes, and the bytes the machine could give without swapping.
/// Mach's own declarations, so that nothing rests on the `libc` crate's deprecated copies of them.
#[cfg(target_os = "macos")]
pub mod memory {
    use std::mem::{MaybeUninit, size_of};

    /// `struct task_vm_info` of `<mach/task_info.h>`, to its third revision.
    #[repr(C)]
    #[derive(Default)]
    struct TaskVmInfo {
        virtual_size: u64,
        region_count: i32,
        page_size: i32,
        resident_size: u64,
        resident_size_peak: u64,
        device: u64,
        device_peak: u64,
        internal: u64,
        internal_peak: u64,
        external: u64,
        external_peak: u64,
        reusable: u64,
        reusable_peak: u64,
        purgeable_volatile_pmap: u64,
        purgeable_volatile_resident: u64,
        purgeable_volatile_virtual: u64,
        compressed: u64,
        compressed_peak: u64,
        compressed_lifetime: u64,
        phys_footprint: u64,
        min_address: u64,
        max_address: u64,
        ledger_phys_footprint_peak: i64,
    }

    /// `struct vm_statistics64` of `<mach/vm_statistics.h>`.
    #[repr(C, align(8))]
    struct VmStatistics {
        free_count: u32,
        active_count: u32,
        inactive_count: u32,
        wire_count: u32,
        zero_fill_count: u64,
        reactivations: u64,
        pageins: u64,
        pageouts: u64,
        faults: u64,
        cow_faults: u64,
        lookups: u64,
        hits: u64,
        purges: u64,
        purgeable_count: u32,
        speculative_count: u32,
        decompressions: u64,
        compressions: u64,
        swapins: u64,
        swapouts: u64,
        compressor_page_count: u32,
        throttled_count: u32,
        external_page_count: u32,
        internal_page_count: u32,
        total_uncompressed_pages_in_compressor: u64,
    }

    const TASK_VM_INFO: u32 = 22;
    /// The words of [`TaskVmInfo`] up to `phys_footprint`'s end: what the first revision has.
    const REVISION_1: u32 = 38;
    const HOST_VM_INFO64: i32 = 4;
    const KERN_SUCCESS: i32 = 0;

    unsafe extern "C" {
        /// What the macro `mach_task_self()` reads.
        static mach_task_self_: u32;
        fn task_info(task: u32, flavor: u32, info: *mut i32, count: *mut u32) -> i32;
        fn mach_host_self() -> u32;
        fn host_statistics64(host: u32, flavor: i32, info: *mut i32, count: *mut u32) -> i32;
    }

    /// What the kernel says of this task's memory, and how many words of it it filled.
    fn task() -> Option<(TaskVmInfo, u32)> {
        let mut info = TaskVmInfo::default();
        let mut count = (size_of::<TaskVmInfo>() / 4) as u32;
        // SAFETY: task_info writes at most `count` 32-bit words into `info`, which has room for them,
        // and the port is this task's own, which never goes away.
        let r = unsafe {
            task_info(
                mach_task_self_,
                TASK_VM_INFO,
                (&raw mut info).cast(),
                &mut count,
            )
        };
        (r == KERN_SUCCESS && count >= REVISION_1).then_some((info, count))
    }

    /// The bytes of memory that this process holds: its physical footprint, which is what macOS counts
    /// against a process's limit. Unlike the resident size it leaves out pages that the allocator has
    /// freed but the system has not yet taken back.
    pub fn resident() -> Option<u64> {
        task().map(|(it, _)| it.phys_footprint)
    }

    /// The most bytes this process has held, by the same count where the kernel keeps it, else by the resident size.
    pub fn resident_peak() -> Option<u64> {
        let (it, count) = task()?;
        let peak = u64::try_from(it.ledger_phys_footprint_peak).ok();
        Some(
            peak.filter(|_| count as usize >= size_of::<TaskVmInfo>() / 4)
                .unwrap_or(it.resident_size_peak),
        )
    }

    /// The bytes of memory the machine has (`hw.memsize`).
    pub fn of_the_machine() -> Option<u64> {
        let mut bytes = 0u64;
        let mut size = size_of::<u64>();
        // SAFETY: the name is a C string, and sysctlbyname writes at most `size` bytes into `bytes`.
        let r = unsafe {
            libc::sysctlbyname(
                c"hw.memsize".as_ptr(),
                (&raw mut bytes).cast(),
                &mut size,
                std::ptr::null_mut(),
                0,
            )
        };
        (r == 0 && size == size_of::<u64>()).then_some(bytes)
    }

    /// The bytes the machine could give now without swapping: its free, inactive, speculative and purgeable pages.
    pub fn available() -> Option<u64> {
        let mut stats = MaybeUninit::<VmStatistics>::uninit();
        let mut count = (size_of::<VmStatistics>() / 4) as u32;
        // SAFETY: host_statistics64 writes at most `count` 32-bit words into `stats`, which has room for
        // them; the host port is the caller's own.
        let r = unsafe {
            host_statistics64(
                mach_host_self(),
                HOST_VM_INFO64,
                stats.as_mut_ptr().cast(),
                &mut count,
            )
        };
        if r != KERN_SUCCESS {
            return None;
        }
        // SAFETY: on success the kernel filled the structure up to the count we passed, which is all of it.
        let stats = unsafe { stats.assume_init() };
        // SAFETY: sysconf takes and returns plain numbers.
        let page = u64::try_from(unsafe { libc::sysconf(libc::_SC_PAGESIZE) }).ok()?;
        let pages = u64::from(stats.free_count)
            + u64::from(stats.inactive_count)
            + u64::from(stats.speculative_count)
            + u64::from(stats.purgeable_count);
        pages.checked_mul(page)
    }

    #[cfg(test)]
    mod tests {
        #[test]
        fn the_numbers_are_there_and_in_order() {
            let (resident, peak) = (super::resident().unwrap(), super::resident_peak().unwrap());
            let (machine, available) = (
                super::of_the_machine().unwrap(),
                super::available().unwrap(),
            );
            assert!(
                0 < resident && resident <= peak && peak < machine,
                "{resident} {peak} {machine}"
            );
            assert!(available < machine, "{available} {machine}");
        }
    }
}
