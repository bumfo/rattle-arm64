// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// The code of a program that files.py puts into a file made by `encode` of ../antt/MacOS/File/Plain.antt.
// It looks at what ../antt/MacOS/Start.antt says of a process at its first instruction, and ends with status
// 42, or else with the number of the first line that fails, counted from 1. It has no data and calls
// nothing but what the file's slots give.

#include <stdint.h>

typedef uint64_t word;

struct first {
  word x[4], x30, sp, fpcr;
};

// files.py sets these, by -D: where the entry is in the file, how large the head and the segments are, and
// which slots are whose, and whether the zeros after the last segment may be written.
#define CALL(slot, type) ((type)slots[slot])

__asm__(".globl _entry\n_entry:\n"
        "mov x9, sp\n mrs x10, fpcr\n sub sp, sp, #64\n"
        "stp x0, x1, [sp]\n stp x2, x3, [sp, #16]\n stp x30, x9, [sp, #32]\n str x10, [sp, #48]\n"
        "mov x0, sp\n adr x1, _entry\n b _look\n");

__attribute__((noreturn)) void look(struct first *first, uint8_t *entry) {
  uint8_t *base = entry - ENTRY;
  word *slots = (word *)(base + SLOTS_AT);
  uint8_t *zeros = base + END;
  int status = 0, line = 0;
#define HOLDS(what) (line++, status = status ? status : (what) ? 0 : line)
  HOLDS((word)base % 16384 == 0 && (word)base >> 32 && (word)(zeros + ZERO_BYTES) >> 47 == 0); // 1
  HOLDS(first->sp % 16 == 0 && first->sp >> 32 && first->sp >> 47 == 0 && first->fpcr == 0);
  // The strings, and the null after them.
  char **arguments = (char **)first->x[1], **environment = (char **)first->x[2];
  HOLDS((uint32_t)first->x[0] == 3 && !arguments[3]); // 3
  HOLDS(arguments[1][0] == 'o' && !arguments[1][1] && !arguments[2][0]);
  HOLDS(environment[0] && environment[0][0] == 'A' && environment[0][1] == '=' && !environment[0][2] && !environment[1]);
  // Each slot has an address outside of the file.
  int filled = 1;
  for (int i = 0; i < IMPORTS; i++)
    filled &= slots[i] >> 32 && !(slots[i] >= (word)base && slots[i] < (word)zeros + ZERO_BYTES);
  HOLDS(filled); // 6
  // What the slots don't use of their segment is as in the file, and so are the zeros after the last.
  int same = 1;
  for (int i = 8 * IMPORTS; i < 32768; i++)
    same &= base[SLOTS_AT + i] == 7;
  HOLDS(same);
  int none = 1;
  for (int i = 0; i < ZERO_BYTES; i++) {
    none &= !zeros[i];
    if (MAY_WRITE)
      zeros[i] = 1;
  }
  HOLDS(none); // 8
  HOLDS(first->x30 && !(first->x30 >= (word)base && first->x30 < (word)zeros + ZERO_BYTES));
  // `errno` lies above the stack that is left, or below it.
  word error = (word)CALL(ERRNO, int *(*)(void))();
  HOLDS(error % 4 == 0 && error >> 32 && (error >= first->sp || error + 4 <= first->sp - (1 << 20))); // 10
  // 1 MiB of stack is there.
  volatile uint8_t *stack = (volatile uint8_t *)(first->sp - (1 << 20));
  int left = 1;
  for (int i = 0; i < (1 << 20) - 32768; i += 4096)
    stack[i] = 9, left &= stack[i] == 9;
  HOLDS(left);
  HOLDS(CALL(SYSCONF, long (*)(int))(29) == 16384); // 12
  // The rest of the file is in memory as it is on the disk. x3 has what dyld adds, which the model leaves out.
  char name[1024];
  uint32_t size = sizeof name;
  HOLDS(CALL(PATH, int (*)(char *, uint32_t *))(name, &size) == 0);
  int file = CALL(OPENAT, int (*)(int, const char *, int, ...))(-2, name, 0);
  HOLDS(file >= 0); // 14
  uint8_t part[4096];
  int equal = 1;
  for (int at = 0; at < END; at += 4096) {
    equal &= CALL(PREAD, long (*)(int, void *, word, long))(file, part, 4096, at) == 4096;
    for (int i = 0; i < 4096; i++)
      equal &= part[i] == base[at + i] || (at + i >= SLOTS_AT && at + i < SLOTS_AT + 8 * IMPORTS);
  }
  HOLDS(equal);
  CALL(EXIT, void (*)(int))(status ? status : 42);
  __builtin_trap();
}
