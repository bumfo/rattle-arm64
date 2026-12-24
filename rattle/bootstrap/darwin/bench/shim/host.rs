// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

//! What Rattle's heap (library/heap) uses of `core`, for the copy of it that `to-rust.py` makes, and the program's
//! allocator, which is that heap. The mappings are those of `start.c`, which Rattle's programs get on macOS.

use std::alloc::{GlobalAlloc, Layout};
use std::ffi::c_void;
use std::sync::atomic::{AtomicPtr, AtomicUsize, Ordering::{AcqRel, Acquire, Release}};

pub struct AllocError;

/// The methods that library/heap implements. It has no default ones here.
pub unsafe trait Allocator {
    fn allocate(&self, size: usize, align: usize) -> Result<*mut u8, AllocError>;
    unsafe fn deallocate(&self, block: *mut u8, size: usize, align: usize);
    fn allocate_zeroed(&self, size: usize, align: usize) -> Result<*mut u8, AllocError>;
    unsafe fn reallocate(&self, block: *mut u8, size: usize, new_size: usize, align: usize) -> Result<*mut u8, AllocError>;
}

struct Program;

unsafe impl GlobalAlloc for Program {
    #[inline]
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        crate::Heap.allocate(layout.size(), layout.align()).unwrap_or(std::ptr::null_mut())
    }

    #[inline]
    unsafe fn dealloc(&self, block: *mut u8, layout: Layout) {
        unsafe { crate::Heap.deallocate(block, layout.size(), layout.align()) }
    }

    #[inline]
    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        crate::Heap.allocate_zeroed(layout.size(), layout.align()).unwrap_or(std::ptr::null_mut())
    }

    #[inline]
    unsafe fn realloc(&self, block: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        unsafe { crate::Heap.reallocate(block, layout.size(), new_size, layout.align()) }.unwrap_or(std::ptr::null_mut())
    }
}

#[global_allocator]
static PROGRAM: Program = Program;

pub unsafe fn write_zeros(start: *mut u8, size: usize) {
    unsafe { start.write_bytes(0, size) }
}

/// As `core::operations`: counts are in bytes, and atomic operations acquire and release.
pub mod operations {
    use super::*;

    pub use std::mem::size_of;

    #[inline(always)]
    pub unsafe fn addr<T>(pointer: *const T) -> usize {
        pointer.addr()
    }

    #[inline(always)]
    pub unsafe fn with_addr<T>(pointer: *const T, address: usize) -> *mut T {
        pointer.with_addr(address).cast_mut()
    }

    #[inline(always)]
    pub unsafe fn load<T>(source: *const T) -> T {
        unsafe { source.read() }
    }

    #[inline(always)]
    pub unsafe fn store<T>(target: *mut T, value: T) {
        unsafe { target.write(value) }
    }

    #[inline(always)]
    pub unsafe fn copy_nonoverlapping(target: *mut u8, source: *const u8, bytes: usize) {
        unsafe { std::ptr::copy_nonoverlapping(source, target, bytes) }
    }

    #[inline(always)]
    pub unsafe fn copy_bytes(target: *mut u8, source: *const u8, bytes: usize) {
        unsafe { std::ptr::copy(source, target, bytes) }
    }

    /// The heap's atomic words are pointers and `usize`s.
    pub trait Word: Copy {
        unsafe fn load(at: *const Self) -> Self;
        unsafe fn store(at: *mut Self, value: Self);
        unsafe fn swap(at: *mut Self, value: Self) -> Self;
        unsafe fn exchange(at: *mut Self, expected: Self, new: Self) -> Self;
    }

    macro_rules! word {
        ($Atomic:ty) => {
            #[inline(always)]
            unsafe fn load(at: *const Self) -> Self {
                unsafe { <$Atomic>::from_ptr(at.cast_mut()) }.load(Acquire)
            }

            #[inline(always)]
            unsafe fn store(at: *mut Self, value: Self) {
                unsafe { <$Atomic>::from_ptr(at) }.store(value, Release)
            }

            #[inline(always)]
            unsafe fn swap(at: *mut Self, value: Self) -> Self {
                unsafe { <$Atomic>::from_ptr(at) }.swap(value, AcqRel)
            }

            #[inline(always)]
            unsafe fn exchange(at: *mut Self, expected: Self, new: Self) -> Self {
                unsafe { <$Atomic>::from_ptr(at) }.compare_exchange(expected, new, AcqRel, Acquire).unwrap_or_else(|it| it)
            }
        };
    }

    impl Word for usize {
        word! { AtomicUsize }
    }

    impl<T> Word for *mut T {
        word! { AtomicPtr<T> }
    }

    #[inline(always)]
    pub unsafe fn atomic_load<T: Word>(at: *const T) -> T {
        unsafe { T::load(at) }
    }

    #[inline(always)]
    pub unsafe fn atomic_store<T: Word>(at: *mut T, value: T) {
        unsafe { T::store(at, value) }
    }

    #[inline(always)]
    pub unsafe fn swap<T: Word>(at: *mut T, value: T) -> T {
        unsafe { T::swap(at, value) }
    }

    #[inline(always)]
    pub unsafe fn compare_exchange<T: Word>(at: *mut T, expected: T, new: T) -> T {
        unsafe { T::exchange(at, expected, new) }
    }

    #[inline(always)]
    pub unsafe fn fetch_add(at: *mut usize, amount: usize) -> usize {
        unsafe { AtomicUsize::from_ptr(at) }.fetch_add(amount, AcqRel)
    }

    unsafe extern "C" {
        fn getpagesize() -> i32;
        fn mmap(start: *mut c_void, size: usize, rights: i32, flags: i32, file: i32, offset: i64) -> *mut c_void;
        fn munmap(start: *mut c_void, size: usize) -> i32;
        fn mach_vm_map(
            task: u32, start: *mut u64, size: u64, mask: u64, flags: i32, object: u32, offset: u64, copy: i32, rights: i32,
            most: i32, inherit: u32,
        ) -> i32;
        static mach_task_self_: u32;
    }

    const READ_WRITE: i32 = 3;
    const PRIVATE_ANON: i32 = 0x1002;
    const FAILED: *mut c_void = !0 as *mut c_void;

    fn page() -> usize {
        unsafe { getpagesize() as usize }
    }

    pub unsafe fn map_pages(size: usize) -> *mut u8 {
        const SEGMENT: usize = 2 << 20;
        let page = page();
        if size > SEGMENT - page {
            if size > usize::MAX - page {
                return std::ptr::null_mut();
            }
            let mut start = 0;
            let refused = unsafe {
                mach_vm_map(mach_task_self_, &mut start, ((size + page - 1) / page * page) as u64, SEGMENT as u64 - 1, 1, 0, 0, 0,
                    3, 7, 1)
            };
            return if refused != 0 { std::ptr::null_mut() } else { start as *mut u8 };
        }
        let start = unsafe { mmap(std::ptr::null_mut(), size.max(1), READ_WRITE, PRIVATE_ANON, -1, 0) };
        if start == FAILED { std::ptr::null_mut() } else { start.cast() }
    }

    pub unsafe fn unmap_pages(start: *mut u8, size: usize) {
        if size != 0 {
            unsafe { munmap(start.cast(), size) };
        }
    }

    pub unsafe fn remap_pages(start: *mut u8, size: usize, new_size: usize) -> *mut u8 {
        if size == 0 || size > new_size {
            return std::ptr::null_mut();
        }
        let page = page();
        let old_pages = (size + page - 1) / page * page;
        if new_size <= old_pages {
            return start;
        }
        let more = (new_size + page - 1) / page * page - old_pages;
        unsafe {
            let wanted = start.add(old_pages).cast();
            let after = mmap(wanted, more, READ_WRITE, PRIVATE_ANON, -1, 0);
            if after == wanted {
                return start;
            }
            if after != FAILED {
                munmap(after, more);
            }
            let moved = map_pages(new_size);
            if !moved.is_null() {
                std::ptr::copy_nonoverlapping(start, moved, size);
                munmap(start.cast(), old_pages);
            }
            moved
        }
    }
}
