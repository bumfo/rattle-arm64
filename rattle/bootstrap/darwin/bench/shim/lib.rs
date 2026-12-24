// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

//! What the show cases use of Rattle's library and Rust's lacks, for the code that `to-rust.py` writes.
//! With `cfg(checks = "rattle")`, what has a `requires` in Rattle's library checks nothing here either.

#![feature(portable_simd)]
#![allow(unexpected_cfgs)]

/// The converted modules in `elementary` import `::shim::prelude`.
extern crate self as shim;

pub mod elementary;

use std::ops::{Index, IndexMut, Range, RangeFrom, RangeFull, RangeInclusive, RangeTo, RangeToInclusive};

pub mod prelude {
    pub use crate::elementary::{Arc as _, Log as _, Powi as _, Trig as _};
    pub use crate::{CutAt, CutTextAt, DestroyEmpty, ExtendFromCopies, ExtendZeroed, Ix, Zeroed};
    pub use std::simd::prelude::*;
    pub use std::simd::{Select, StdFloat, ToBytes};
}

/// `items[Ix(i)]` is `items[i]` with no check, as `items[i]` is in plain Rattle.
#[derive(Clone, Copy)]
#[repr(transparent)]
pub struct Ix<I>(pub I);

macro_rules! unchecked {
    ($($index:ty => $output:ty;)*) => {$(
        impl<T> Index<Ix<$index>> for [T] {
            type Output = $output;

            #[inline(always)]
            fn index(&self, index: Ix<$index>) -> &$output {
                unsafe { self.get_unchecked(index.0) }
            }
        }

        impl<T> IndexMut<Ix<$index>> for [T] {
            #[inline(always)]
            fn index_mut(&mut self, index: Ix<$index>) -> &mut $output {
                unsafe { self.get_unchecked_mut(index.0) }
            }
        }

        impl<T> Index<Ix<$index>> for Vec<T> {
            type Output = $output;

            #[inline(always)]
            fn index(&self, index: Ix<$index>) -> &$output {
                &self.as_slice()[index]
            }
        }

        impl<T> IndexMut<Ix<$index>> for Vec<T> {
            #[inline(always)]
            fn index_mut(&mut self, index: Ix<$index>) -> &mut $output {
                &mut self.as_mut_slice()[index]
            }
        }
    )*};
}

unchecked! {
    usize => T;
    Range<usize> => [T];
    RangeFrom<usize> => [T];
    RangeFull => [T];
    RangeInclusive<usize> => [T];
    RangeTo<usize> => [T];
    RangeToInclusive<usize> => [T];
}

/// `split_at` and `split_at_mut` with no check.
pub trait CutAt<T> {
    fn cut_at(&self, middle: usize) -> (&[T], &[T]);
    fn cut_at_mut(&mut self, middle: usize) -> (&mut [T], &mut [T]);
}

impl<T> CutAt<T> for [T] {
    #[inline(always)]
    fn cut_at(&self, middle: usize) -> (&[T], &[T]) {
        unsafe { self.split_at_unchecked(middle) }
    }

    #[inline(always)]
    fn cut_at_mut(&mut self, middle: usize) -> (&mut [T], &mut [T]) {
        unsafe { self.split_at_mut_unchecked(middle) }
    }
}

/// The same of a text, in which a range has to be at characters' bounds.
macro_rules! unchecked_text {
    ($($range:ty)*) => {$(
        impl Index<Ix<$range>> for str {
            type Output = str;

            #[inline(always)]
            fn index(&self, range: Ix<$range>) -> &str {
                unsafe { self.get_unchecked(range.0) }
            }
        }

        impl Index<Ix<$range>> for String {
            type Output = str;

            #[inline(always)]
            fn index(&self, range: Ix<$range>) -> &str {
                &self.as_str()[range]
            }
        }
    )*};
}

unchecked_text! { Range<usize> RangeFrom<usize> RangeFull RangeInclusive<usize> RangeTo<usize> RangeToInclusive<usize> }

pub trait CutTextAt {
    fn cut_at(&self, middle: usize) -> (&str, &str);
}

impl CutTextAt for str {
    #[inline(always)]
    fn cut_at(&self, middle: usize) -> (&str, &str) {
        unsafe { (self.get_unchecked(..middle), self.get_unchecked(middle..)) }
    }
}

/// The `N` elements from `start` on.
#[inline(always)]
pub fn chunk_at_mut<T, const N: usize>(items: &mut [T], start: usize) -> &mut [T; N] {
    #[cfg(checks = "rattle")]
    unsafe {
        &mut *items.as_mut_ptr().add(start).cast()
    }
    #[cfg(not(checks = "rattle"))]
    items[start..][..N].as_mut_array().unwrap()
}

/// A type that has a value whose bytes are all 0.
pub trait Zeroable: Copy {
    fn zeroed() -> Self;
    fn zeroed_vec(len: usize) -> Vec<Self>;
}

macro_rules! zeroable {
    ($($T:ty)*) => {$(
        impl Zeroable for $T {
            #[inline(always)]
            fn zeroed() -> $T {
                0 as $T
            }

            /// Only with a type that rustc knows does this ask the heap for zeros.
            #[inline]
            fn zeroed_vec(len: usize) -> Vec<$T> {
                vec![0 as $T; len]
            }
        }
    )*};
}

zeroable! { u8 u16 u32 u64 usize i8 i16 i32 i64 isize }

/// `Vec::zeroed(len)`
pub trait Zeroed {
    fn zeroed(len: usize) -> Self;
}

impl<T: Zeroable> Zeroed for Vec<T> {
    #[inline]
    fn zeroed(len: usize) -> Vec<T> {
        T::zeroed_vec(len)
    }
}

/// `all.extend_zeroed(additional)`
pub trait ExtendZeroed {
    fn extend_zeroed(&mut self, additional: usize);
}

impl<T: Zeroable> ExtendZeroed for Vec<T> {
    /// As in Rattle, an empty vector gets a block of zeros from the heap.
    #[inline]
    fn extend_zeroed(&mut self, additional: usize) {
        if self.capacity() == 0 {
            *self = T::zeroed_vec(additional);
        } else {
            self.resize(self.len() + additional, T::zeroed());
        }
    }
}

/// Frees the block of a vector that is known to be empty.
pub trait DestroyEmpty {
    fn destroy_empty(self);
}

impl<T> DestroyEmpty for Vec<T> {
    #[inline]
    fn destroy_empty(self) {}
}

/// `all.extend_from_copies(items)`
pub trait ExtendFromCopies<T> {
    fn extend_from_copies(&mut self, items: &[T]);
}

impl<T: Copy> ExtendFromCopies<T> for Vec<T> {
    #[inline]
    fn extend_from_copies(&mut self, items: &[T]) {
        self.extend_from_slice(items);
    }
}

/// Rust's name for it is `OnceLock`.
pub use std::sync::OnceLock as SetOnce;

#[cold]
pub fn out_of_memory() -> ! {
    std::process::abort()
}

/// `std::env::args`, but an argument that isn't UTF-8 is an error.
pub fn try_args() -> Result<std::vec::IntoIter<String>, std::ffi::OsString> {
    let arguments: Result<Vec<String>, _> = std::env::args_os().map(|it| it.into_string()).collect();
    arguments.map(Vec::into_iter)
}

/// Runs `first` on a new thread and `second` on this one, and waits for both.
pub fn join<A: Send, B>(first: impl FnOnce() -> A + Send, second: impl FnOnce() -> B) -> (A, B) {
    std::thread::scope(|scope| {
        let first = scope.spawn(first);
        let second = second();
        (first.join().unwrap(), second)
    })
}

/// The system's number for an error
#[derive(Clone, Copy, Debug)]
pub struct Errno(pub u16);

unsafe extern "C" {
    #[link_name = "read"]
    fn system_read(file: i32, buffer: *mut std::ffi::c_void, count: usize) -> isize;
    #[link_name = "write"]
    fn system_write(file: i32, bytes: *const std::ffi::c_void, count: usize) -> isize;
}

fn count_or_error(count: isize) -> Result<usize, Errno> {
    usize::try_from(count).map_err(|_| Errno(std::io::Error::last_os_error().raw_os_error().unwrap_or(0) as u16))
}

pub fn read(file: u32, buffer: &mut [u8]) -> Result<usize, Errno> {
    count_or_error(unsafe { system_read(file as i32, buffer.as_mut_ptr().cast(), buffer.len()) })
}

pub fn write(file: u32, bytes: &[u8]) -> Result<usize, Errno> {
    count_or_error(unsafe { system_write(file as i32, bytes.as_ptr().cast(), bytes.len()) })
}
