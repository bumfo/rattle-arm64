// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

//! The sines, logarithms and so on of Rattle's own library, for programs that would otherwise get those of macOS.
//! Those are other algorithms, and differ in some last bits, which can change what a program does.
//!
//! `to-rust.py` makes the modules below from library/core/src/num/elementary, and `x.sin()` of a program becomes
//! `x.rattle_sin()`, which is a method of the traits here. Rattle has more functions than these.

#![allow(dead_code, unused_imports)]

mod arc;
mod common;
mod double;
mod exact;
mod log;
mod powi;
mod quarter_turns;
mod tables {
    pub(super) mod arc;
    pub(super) mod log;
    pub(super) mod sine;
}
mod trig;

/// Rattle has a type for floats that may be a NaN. Its operators are those of the floats.
pub type MaybeNan<T> = T;

/// `MaybeNan::new`
#[inline(always)]
fn number(value: f64) -> f64 {
    value
}

pub trait Trig: Sized {
    fn rattle_sin(self) -> Self;
    fn rattle_cos(self) -> Self;
    fn rattle_sin_cos(self) -> (Self, Self);
    fn rattle_tan(self) -> Self;
}

pub trait Arc: Sized {
    fn rattle_asin(self) -> Self;
    fn rattle_acos(self) -> Self;
    fn rattle_atan(self) -> Self;
    fn rattle_atan2(self, other: Self) -> Self;
}

pub trait Log: Sized {
    fn rattle_ln(self) -> Self;
    fn rattle_log(self, base: Self) -> Self;
    fn rattle_log2(self) -> Self;
    fn rattle_log10(self) -> Self;
    fn rattle_ln_1p(self) -> Self;
    fn rattle_asinh(self) -> Self;
    fn rattle_acosh(self) -> Self;
    fn rattle_atanh(self) -> Self;
}

pub trait Powi: Sized {
    fn rattle_powi(self, exponent: i32) -> Self;
}

/// Each function of `f32` gives what that of `f64` does, rounded once more, as library/core proves. Rattle has shorter
/// ways to the same results, so these are slower than Rattle's.
macro_rules! narrow {
    ($($name:ident($($other:ident)?))*) => {$(
        #[inline]
        fn $name(self $(, $other: f32)?) -> f32 {
            (self as f64).$name($($other as f64)?) as f32
        }
    )*};
}

impl Trig for f32 {
    narrow! { rattle_sin() rattle_cos() rattle_tan() }

    #[inline]
    fn rattle_sin_cos(self) -> (f32, f32) {
        let (sine, cosine) = (self as f64).rattle_sin_cos();
        (sine as f32, cosine as f32)
    }
}

impl Arc for f32 {
    narrow! { rattle_asin() rattle_acos() rattle_atan() rattle_atan2(other) }
}

impl Log for f32 {
    narrow! {
        rattle_ln() rattle_log2() rattle_log10() rattle_ln_1p() rattle_asinh() rattle_acosh() rattle_atanh()
    }

    #[inline]
    fn rattle_log(self, base: f32) -> f32 {
        self.rattle_ln() / base.rattle_ln()
    }
}

/// What the modules use of library/core/src/intrinsics.rt
mod intrinsics {
    pub trait Cast<To> {
        fn cast(self) -> To;
    }

    macro_rules! casts {
        ($($From:ty => $To:ty),*) => {$(
            impl Cast<$To> for $From {
                #[inline(always)]
                fn cast(self) -> $To {
                    self as $To
                }
            }
        )*};
    }

    casts! {
        f32 => f32, f64 => f64, f32 => f64, f64 => f32, u32 => f64, i64 => f64, u64 => f64, u64 => u32, u128 => u64,
        u128 => i128
    }

    #[inline(always)]
    pub fn rounding_cast<From: Cast<To>, To>(value: From) -> To {
        value.cast()
    }

    #[inline(always)]
    pub fn truncating_cast<From: Cast<To>, To>(value: From) -> To {
        value.cast()
    }

    pub trait Same<T> {
        fn same(self) -> T;
    }

    impl<T> Same<T> for T {
        #[inline(always)]
        fn same(self) -> T {
            self
        }
    }

    #[inline(always)]
    pub fn choose_bits<From: Same<To>, To>(value: From) -> To {
        value.same()
    }

    #[inline(always)]
    pub fn abs(value: f64) -> f64 {
        value.abs()
    }

    pub trait Whole {
        fn add(self, other: Self) -> Self;
        fn sub(self, other: Self) -> Self;
        fn mul(self, other: Self) -> Self;
    }

    macro_rules! whole {
        ($($T:ident)*) => {$(
            impl Whole for $T {
                #[inline(always)]
                fn add(self, other: $T) -> $T {
                    self.wrapping_add(other)
                }

                #[inline(always)]
                fn sub(self, other: $T) -> $T {
                    self.wrapping_sub(other)
                }

                #[inline(always)]
                fn mul(self, other: $T) -> $T {
                    self.wrapping_mul(other)
                }
            }
        )*};
    }

    whole! { u32 u64 u128 }

    #[inline(always)]
    pub fn wrapping_add<T: Whole>(left: T, right: T) -> T {
        left.add(right)
    }

    #[inline(always)]
    pub fn wrapping_sub<T: Whole>(left: T, right: T) -> T {
        left.sub(right)
    }

    #[inline(always)]
    pub fn wrapping_mul<T: Whole>(left: T, right: T) -> T {
        left.mul(right)
    }
}
