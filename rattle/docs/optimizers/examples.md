# 9. Worked examples

Part of [How the optimizers work](README.md), which explains the terms, the prefixes of paths, and the marks *our reading* and *tried*.

## 9.1 How we made them

The source of examples 9.2 to 9.6 is in the Rust dialect, so `+` panics on overflow. Each function is `#[inline(never)]`. In `rattle/`, with `RATTLE` as the compiler:

```bash
L=library
build() {  # build OUTPUT OPTION...
  "$RATTLE" build --unproved --library-crates core,os,access,heap,global,alloc,std \
    --crate-name app "${@:2}" --output "$1" \
    core=$L/core/src/lib.rt os=$L/os/src/lib.rt,core access=$L/access/src/lib.rt,core,os \
    heap=$L/heap/src/lib.rt,core,access,os global=$L/global/src/lib.rt,core \
    alloc=$L/alloc/src/lib.rt,core,global std=$L/std/src/lib.rt,core,access,os,heap,global,alloc \
    app=examples.rs,core,access,os,heap,global,alloc,std
}
build ex.base --baseline
build ex.dev
build ex.o3 -O3
objdump -d --no-show-raw-insn --x86-asm-syntax=intel --disassemble-symbols=app::sum ex.o3
```

We built on a Mac for x86-64 Linux, with this fork's compiler, so we read the programs but didn't run them. The library was compiled from source at the same level, not linked from prebuilt objects. The listings are shortened: `...` marks what we cut, and we replaced addresses by names.

To see which pass did what, we built a copy of the compiler that prints the number of blocks and instructions after each step, and that can leave a step out. With nothing left out, it writes the same instructions for these functions as the original. "The trace" below means its output.

**Sizes in bytes:**

| Function | Baseline | Dev | O3 |
|---|---|---|---|
| `sum` | 454 | 93 | 129 |
| `count_byte` | 507 | 111 | 832 |
| `step` | 338 | 152 | 108 |
| `count_if` for one closure | 672, shared by all types | 97 | 1136 |
| `mul_add_mod` | 291 | 191 | 160 |

**The same at O3, with one part left out:**

| Left out | `sum` | `count_byte` | `count_if` | `mul_add_mod` |
|---|---|---|---|---|
| Nothing | 129 | 832 | 1136 | 160 |
| MIR pass `promote` | 100 | 112 | 182 | 160 |
| `simplify` | 100 | 123 | 119 | 793 |
| Loop versions (`Optional::Prepare`) | 129 | 177 | 330 | 160 |
| Vectorizer (`Options::vectorizes`) | 129 | 284 | 340 | 160 |
| Partial unrolling (`Optional::UnrollPartly`) | 68 | 400 | 496 | 160 |
| Doubling to 256 bits (`Options::doubles`) | 129 | 928 | 1248 | 160 |
| Tail sharing (`Options::shares_tails`) | 129 | 864 | 1168 | 183 |

## 9.2 A sum with overflow checks

```rust
pub fn sum(values: &[u32]) -> u32 {
    let mut total = 0;
    for value in values { total += *value; }
    total
}
```

**Baseline** translates each statement of MIR on its own. Locals live in the frame. The iterator's methods are calls to shared code, which gets its type arguments through a table:

```
  lea  rax, [rbp - 0xe0]
  cmp  rax, r15                 ; r15 is the stack's limit
  jl   _overflow
  ...
loop:
  call core::slice::iter::impl-Iterator-for-Iter-a-T::next
  ...
  xor  rax, -0x1                ; the largest number that can be added
  mov  eax, eax
  ...
  cmp  rax, qword ptr [rbp - 0x80]
```

**Dev** leaves one loop with everything in registers:

```
  sub  rsp, 0x8
  xor  ecx, ecx
  xor  edx, edx
  mov  r8, rdx
  cmp  r8, rsi
  jae  end
loop:
  lea  rdx, [r8 + 0x1]
  mov  r8d, dword ptr [rdi + 4*r8]
  mov  r9d, r8d
  xor  r9d, -0x1
  cmp  ecx, r9d                 ; the overflow test, as MIR has it
  ja   fail
  add  ecx, r8d
  mov  r8, rdx
  cmp  r8, rsi
  jb   loop
end:
  mov  rax, rcx
  add  rsp, 0x8
  ret
```

- The specializer inlined `into_iter`, `next` and the iterator's drop.
- The emitter repeats the loop's test at the bottom ([`Q/emit/turns.rt`]), so a turn has one taken jump.
- `fail` was moved behind the function ([`Q/encode/outline.rt`]), with the stack test that only its call needs.

**O3:**

```
  xor  eax, eax
  test rsi, rsi
  je   ret
  xor  ecx, ecx
  cmp  rsi, 0x1c
  jae  fast
one:
  mov  edx, dword ptr [rdi + 4*rcx]
  add  eax, edx
  jb   fail                     ; the carry
  inc  rcx
  cmp  rcx, rsi
  jb   one
ret:
  ret
...
four:                           ; four turns for one test of the counter
  mov  edx, dword ptr [rdi + 4*rcx]
  add  eax, edx
  jb   fail
  mov  edx, dword ptr [rdi + 4*rcx + 0x4]
  add  eax, edx
  jb   fail
  ...
fail:
  lea  rsp, [rsp - 0x18]        ; the frame is made only here
  ...
  cmp  rsp, r15
  jl   _overflow
  call core::panicking::failed_operator_at
```

- **The overflow test** became the carry of the addition itself ([6.3](o3-back.md#63-instruction-selection)).
- **Unrolling.** The trace shows `unroll_partly` as the step that grows the function, from 6 blocks to 19. It takes 4 turns at once if there are at least 28 ([5.8](o3-mid.md#58-loops)).
- **Late frame.** The path without a panic has no frame and no stack test ([6.9](o3-back.md#69-emission)).
- **No vectors.** A partial sum may overflow at any turn, and the program must panic then. [`S/motion/versions/sums.rt`] could make a version of the loop for turns that can't overflow. But one `u32` may already fill the sum, so it finds no such turns, and it wants at least `LEAST_TURNS` = 1024 ([`S/motion/versions/sums/parts.rt`]).

*Tried:* with `total: u64` and `*value as u64`, the same loop is vectorized. The version takes 0x80000000 turns: while the sum is below 2^63, that many `u32` values can't overflow it. With `wrapping_add` on `u32` it is vectorized too. So it is in the Rattle dialect, where `+` has no test.

## 9.3 A loop over bytes

```rust
pub fn count_byte(bytes: &[u8], wanted: u8) -> usize {
    let mut count = 0;
    for byte in bytes { count += (*byte == wanted) as usize; }
    count
}
```

Dev has the same loop as before, with `cmp r9d, edx` and `sete r9b` for the comparison. For 16 bytes or more, O3 first takes a number of turns that can't overflow, at most `HALF` = 2^32 − 1 ([`S/motion/versions/check/room.rt`]). Its wide loop reads 128 bytes a turn:

```
  mov  eax, 0xffffffff
  cmp  rsi, rax
  mov  r9d, 0xffffffff
  cmovb r9, rsi                 ; r9 = min(length, 2^32 - 1)
  ...
wide:
  vmovups  ymm3, ymmword ptr [rdi + rax]
  vpcmpeqb ymm3, ymm3, ymm1     ; ymm1 has the wanted byte in each lane
  vandps   ymm3, ymm3, ymm0     ; ymm0 has 1 in each lane
  vpsadbw  ymm4, ymm3, ymm2     ; ymm2 is 0: adds the bytes in groups of 8
  ...                           ; the same for the next 3 * 32 bytes
  vpaddq   ymm5, ymm5, ymm3
  add  rax, 0x80
  cmp  rax, r8
  jb   wide
```

The trace gives the order of the steps:

1. `rotate_loops` puts the loop's test at the end.
2. `version_loops` (stage `Prepare`) makes the version for turns that can't overflow, from 6 blocks to 13. Its check decides the overflow tests in that version, and the next walk drops them. Without this stage there is no vector code.
3. `fuse_chains` (stage `Fuse`) makes one block of the loop's path, on which every test left is of a counter. Without it there is no vector code either.
4. `vectorize` finds that each turn adds 0 or 1, so the comparison stays in lanes of one byte, 32 turns at once.
5. `unroll_partly` takes four wide turns at a time.
6. In the back end, doubling joins pairs of 128-bit instructions, which leaves 351 instructions of 389.

The old loop stays for the bytes that are left, and with its overflow test for anything after the first 2^32 − 1 turns. That is why the function has 832 bytes.

## 9.4 A match with a jump table

```rust
pub fn step(op: u8, x: u32) -> u32 {
    match op {
        0 => x.wrapping_add(1),
        1 => x.wrapping_mul(3),
        2 => x ^ 0x55,
        ...
        7 => x | 0x100,
        _ => 0,
    }
}
```

| Dev | O3 |
|---|---|
| `mov r11d, 0x8` | `movzx ecx, dil` |
| `cmp rax, r11` | `cmp rcx, 0x7` |
| `cmovae rax, r11` | `ja other` |
| `lea rax, [rax + 4*rax]` | `lea rdi, [rip + table]` |
| `lea r11, [rip + 0x5]` | `movsxd rdx, dword ptr [rdi + 4*rcx]` |
| `add rax, r11` | `add rdx, rdi` |
| `jmp rax` | `jmp rdx` |

- **Dev.** MIR has a chain of tests, and [`Q/dispatch.rt`] puts a table before it. The table is code, a row of jumps of 5 bytes each, so the index is multiplied by 5. A key that is out of range takes the last jump. With [`Q/dispatch.rt`] left out, the chain of `cmp` and `jne` stays (121 bytes).
- **O3.** `expand` makes the table. Its entries are distances of 4 bytes, after the function's code.
- **Arms.** Baseline calls `wrapping_add` and the others. Dev and O3 inline them: arm 1 is `lea ecx, [rsi + 2*rsi]` in dev, and `lea esi, [rsi + 2*rsi]` in O3. The rotation is `rol ecx, 0x7` in dev and `rorx esi, esi, 0x19` in O3. Dev ends each arm with its own `ret`. In O3 the arms jump to one `mov rax, rsi; ret`. That isn't tail sharing, since the size is the same without it.

## 9.5 A generic function with a closure

```rust
pub fn count_if<T, F: Fn(&T) -> bool>(values: &[T], test: F) -> usize {
    let mut count = 0;
    for value in values { if test(value) { count += 1; } }
    count
}
pub fn above(values: &[i32], least: i32) -> usize {
    count_if(values, |value| *value > least)
}
```

**Baseline** has one `count_if` for all types. It reads sizes and functions from a table in `r10`, copies the closure by `rattle_copy`, and calls it through a pointer. **Dev and O3** make an instance for this closure, with the closure inlined. In O3 its name is `count_if#` and a hash. `above` stays a small function that stores `least` in its frame and passes the address.

Dev's loop:

```
loop:
  lea    r8, [r9 + 0x1]
  movsxd r9, dword ptr [rdi + 4*r9]
  movsxd r10, dword ptr [rdx]   ; least, at each turn
  cmp    r9d, r10d
  jle    next
  cmp    rcx, -0x2
  ja     fail
  lea    rcx, [rcx + 0x1]
next:
  ...
```

Dev loads `least` at each turn, because it moves nothing out of loops. O3 loads it once. Its first rounds peel a turn (`peel_still_loops`), and `flatten_found` replaces the branch around `count += 1` with a select. Then come the same steps as in `count_byte`: a version, `fuse_chains`, `vectorize` and `unroll_partly`. The wide loop takes 24 values a turn: three wide turns and not four, since longer turns get fewer copies (`copies_of` in [`S/unroll/counted.rt`]). Each looks like this:

```
  vmovups  ymm0, ymmword ptr [rdi + 4*rcx + 0x4]
  vpcmpgtd ymm0, ymm0, ymm3     ; ymm3 has least in each lane
  vandps   ymm0, ymm0, ymm2
  vandps   ymm4, ymm0, ymm1     ; the even lanes, as 64 bits
  vpsrlq   ymm0, ymm0, 0x20     ; the odd lanes
  vpaddq   ymm5, ymm4, ymm0
```

## 9.6 Arithmetic on 128 bits

```rust
pub fn mul_add_mod(a: u64, b: u64, c: u64, m: u64) -> u64 {
    ((a as u128 * b as u128 + c as u128) % m as u128) as u64
}
```

Baseline calls the operators as functions. Dev and O3 write them on pairs of words. In O3, `%` arrives in Mid as "lines with no branch" for any divisor of 128 bits ([`OPT/lowering/src/operator/long/division.rt`]), and the function has 234 instructions. The first walk and sweep leave 20.

```
  mov  rdx, rdi
  mulx rsi, rdi, rsi
  add  rdi, rax
  adc  rsi, 0x0
  test rcx, rcx
  je   fail                     ; m == 0
  test rsi, rsi
  je   small                    ; the high word is 0
  ...
small:
  mov  rax, rcx
  or   rax, rdi
  shr  rax, 0x20
  je   smaller
  ...
smaller:
  mov  rax, rdi
  xor  edx, edx
  div  ecx                      ; both fit 32 bits
```

- **Overflow.** Dev tests whether the addition overflows 128 bits. O3 has no such test. The high word of a product is at most 2^64 − 2, so the carry fits, and the walk's ranges know that (`MulHigh` in [`S/values/known.rt`]; our reading that this rule is the cause).
- **A branch for small numbers.** [`S/branches/costly.rt`] turns selects that wait for a long division into a branch, so the short case runs one `div`.
- **32-bit division** comes from [`OPT/passes/expand/src/divide.rt`], since "a 32-bit division is faster".

## 9.7 A late frame

This one is in the Rattle dialect, at `-O3`. `helper` is `#[inline(never)]`.

```rattle
pub fn early(a: u64, b: u64, c: u64) -> u64 {
    if a == 0 { return b; }
    let x = helper(a, b);
    let y = helper(b, c);
    let z = helper(x, y);
    x ^ y ^ z ^ a ^ c
}
```

```
  test rdi, rdi
  jne  work
  mov  rax, rsi                 ; no frame, no stack test
  ret
work:
  lea  rsp, [rsp - 0x28]
  mov  [rsp + 0x10], rdx        ; spills of c, b, a
  mov  [rsp], rsi
  mov  [rsp + 0x18], rdi
  cmp  rsp, r15                 ; the late test
  jl   _overflow
  call helper
  ...
  xor  rcx, [rsp]               ; a slot as a memory operand
```

The arguments that live across calls went to slots, not to callee-saved registers: each is read once or twice, and saving a register costs a store and a load too (our reading).

## 9.8 Smaller examples at O3

These are in the Rattle dialect, where `+` and indexing have no run-time test, unless the row says otherwise. Several stages contributed to each result.

Built with `-O3 --whole-program`:

| Source | Machine code |
|---|---|
| `if n == 0 { 0 } else { 1u64.wrapping_add(count_down(n - 1)) }` | Returns `n`, with no call and no loop |
| `n.wrapping_mul(factorial(n - 1))` with a base case | A loop, with no call |
| `let shape: &dyn Shape = &square; shape.area()` | One `imul`: devirtualized and inlined |
| `fn unknown(shape: &dyn Shape)` | An indirect jump through the table |
| A `while` loop over `&[u64; 4]` | One load and three `add`s, with no loop |
| `apply(\|x\| x.wrapping_mul(k) ^ 1, n)`, where `apply` calls `f(f(n))` | An instance `apply#…` with both closure calls inlined |
| In the Rust dialect, `while i < 4 { last ^= values[i]; .. }` on `&[u64; 4]` | One load and three `xor`s, with no index check |
| In the Rust dialect, `a + b` on `u32` | The add, and a compare and branch to `failed_operator_at` |
| One `poll` of an `async fn` that awaits another one twice | Four arithmetic instructions and a return, with no frame |

Built with `-O3`:

| Source | Machine code |
|---|---|
| Sum of a `&[u32]` | From 8 elements a loop on one `ymm`, from 96 four `ymm` a turn. The four loads are added to each other first and to the sum once |
| Sum of a `&[f64]` | No vectors; four turns at a time from 28 elements, added in order |
| `a[i] += b[i]` on bytes | 128 bytes a turn from 384 bytes, 32 a turn from 32 bytes, behind a test that the slices are apart |
| `a[i] = b[i]` on bytes | The pieces and the loop of 64 bytes from `expand` |
| Search for a byte | No vectors; four turns at a time from 28 elements |
| `if f { +1 } else { ^5 }` in a loop, `f` fixed | Two loops, each vectorized |
| `b[0] \| b[1] << 8 \| …` | One `mov`; the opposite order adds `bswap` |
| `x / 7` on `u32` | One `mulx` |
| `x / 7` on `u64` | `mulx`, `sub`, `shr`, `add`, `shr` |
| `match` on 8 small numbers | Two constants, a `cmov` and a shift |
| `match` on 12 large numbers | One load from a column |
| Four adds to a `&mut [u32; 4]`, all loads first | One `vpaddd` on `xmm` |
| The same between two references, each stored before the next load | Scalar. Our reading: Mid has no types, so nothing says that the references don't overlap |

The 28 and 96 elements are `MIN_PARTIAL_TRIPS` + 4 turns, and `MIN_WIDE_TRIPS` + 4 wide turns of 8 ([5.8](o3-mid.md#58-loops)).

[`OPT/lowering/src/operator/long/division.rt`]: ../../compiler/backend/codegen/optimizing/lowering/src/operator/long/division.rt
[`OPT/passes/expand/src/divide.rt`]: ../../compiler/backend/codegen/optimizing/passes/expand/src/divide.rt
[`Q/dispatch.rt`]: ../../compiler/backend/codegen/quick/src/dispatch.rt
[`Q/emit/turns.rt`]: ../../compiler/backend/codegen/quick/src/emit/turns.rt
[`Q/encode/outline.rt`]: ../../compiler/backend/codegen/quick/src/encode/outline.rt
[`S/branches/costly.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/branches/costly.rt
[`S/motion/versions/check/room.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/check/room.rt
[`S/motion/versions/sums.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/sums.rt
[`S/motion/versions/sums/parts.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/motion/versions/sums/parts.rt
[`S/unroll/counted.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/unroll/counted.rt
[`S/values/known.rt`]: ../../compiler/backend/codegen/optimizing/passes/simplify/src/values/known.rt
