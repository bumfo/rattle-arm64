// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// What first.py puts into the free part of a file's first segment. The entry leads here, and all else is as it was. It says what the
// process is like then, puts a function into each slot that notes the call and makes it, and goes on at the file's own entry with the
// first eight registers, `sp` and x30 as they were.

#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <dlfcn.h>

typedef uint64_t word;

enum { FILE_AT = 97, TEXT_AT = 98, NOTES_AT = 99 };

struct first {
  word x[31], sp, fpcr, fpsr, nzcv, unused;
  __uint128_t v[32];
};

// Of a call: what `wrap` stores.
struct frame {
  word stack[8], x29, x30, x[8], which, rest[13];
  word above[4];
};

struct note {
  word kind, which, thread, x[8], sp, x30, stack, words, below_words, below_at, below_size, below_rights, error, time, more;
};

struct shared {
  struct note *notes;
  word next;
  word own[64];
  word started;
  struct { word start, argument; } threads[256];
};

extern uint8_t stubs[] __asm__("_stubs");
extern uint8_t begins[] __asm__("_begins");
static uint8_t *base(void) { uint8_t *here; __asm__("adr %0, ." : "=r"(here)); return (uint8_t *)((word)here & ~(word)0x3fff); }
#define SLOT(i) (((word *)(base() + SLOTS_AT))[i])
#define SHARED ((struct shared *)(base() + SLOTS_AT + 8192))
// The control of the count of threads: with -1 every look at a program with one thread has to be a fault.
#ifndef EXTRA
#define EXTRA 0
#endif
#define USE(name, type) ((type)SLOT(OWN + name))
enum { DPRINTF, REGION, TASK, THREADS, DLADDR, FCNTL, FSTAT, SIGACTION, SIGMASK, RLIMIT, IMAGES, IMAGE, ERROR, MMAP, PREAD, TIME, STACKADDR, STACKSIZE, SELF, EXIT };
#define say(...) USE(DPRINTF, int (*)(int, const char *, ...))(TEXT_AT, __VA_ARGS__)

__asm__(".text\n.globl _entry\n.p2align 2\n_entry:\n"
        "sub sp, sp, #816\n"
        "stp x0, x1, [sp]\n stp x2, x3, [sp, #16]\n stp x4, x5, [sp, #32]\n stp x6, x7, [sp, #48]\n stp x8, x9, [sp, #64]\n"
        "stp x10, x11, [sp, #80]\n stp x12, x13, [sp, #96]\n stp x14, x15, [sp, #112]\n stp x16, x17, [sp, #128]\n stp x18, x19, [sp, #144]\n"
        "stp x20, x21, [sp, #160]\n stp x22, x23, [sp, #176]\n stp x24, x25, [sp, #192]\n stp x26, x27, [sp, #208]\n stp x28, x29, [sp, #224]\n"
        "add x9, sp, #816\n stp x30, x9, [sp, #240]\n mrs x9, fpcr\n mrs x10, fpsr\n stp x9, x10, [sp, #256]\n mrs x9, nzcv\n str x9, [sp, #272]\n"
        "add x9, sp, #288\n st1 {v0.2d-v3.2d}, [x9], #64\n st1 {v4.2d-v7.2d}, [x9], #64\n st1 {v8.2d-v11.2d}, [x9], #64\n st1 {v12.2d-v15.2d}, [x9], #64\n"
        "st1 {v16.2d-v19.2d}, [x9], #64\n st1 {v20.2d-v23.2d}, [x9], #64\n st1 {v24.2d-v27.2d}, [x9], #64\n st1 {v28.2d-v31.2d}, [x9], #64\n"
        "mov x0, sp\n bl _look\n mov x16, x0\n"
        "ldp x0, x1, [sp]\n ldp x2, x3, [sp, #16]\n ldp x4, x5, [sp, #32]\n ldp x6, x7, [sp, #48]\n ldr x30, [sp, #240]\n"
        "add sp, sp, #816\n br x16\n"
        // The one of slot i is at 8 * i.
        "_stubs:\n .set i, 0\n .rept 64\n mov x16, #i\n b _wrap\n .set i, i + 1\n .endr\n"
        "_wrap:\n sub sp, sp, #256\n stp x29, x30, [sp, #64]\n add x29, sp, #64\n"
        "stp x0, x1, [sp, #80]\n stp x2, x3, [sp, #96]\n stp x4, x5, [sp, #112]\n stp x6, x7, [sp, #128]\n str x16, [sp, #144]\n"
        "ldp x9, x10, [sp, #256]\n stp x9, x10, [sp]\n ldp x9, x10, [sp, #272]\n stp x9, x10, [sp, #16]\n"
        "mov x0, sp\n bl _before\n mov x16, x0\n"
        "ldp x0, x1, [sp, #80]\n ldp x2, x3, [sp, #96]\n ldp x4, x5, [sp, #112]\n ldp x6, x7, [sp, #128]\n blr x16\n"
        "str x0, [sp, #80]\n mov x0, sp\n bl _after\n ldr x0, [sp, #80]\n ldp x29, x30, [sp, #64]\n add sp, sp, #256\n ret\n"
        // A new thread, whose argument is where its own start and argument are.
        "_begins:\n sub sp, sp, #64\n stp x0, x30, [sp]\n add x9, sp, #64\n mrs x10, fpcr\n stp x9, x10, [sp, #16]\n mov x0, sp\n bl _born\n"
        "ldp x9, x30, [sp]\n ldp x16, x0, [x9]\n add sp, sp, #64\n br x16\n");

static int region(word address, word *start, word *size, vm_region_submap_info_data_64_t *info) {
  mach_msg_type_number_t count = VM_REGION_SUBMAP_INFO_COUNT_64;
  natural_t depth = 99;
  *start = address;
  return USE(REGION, kern_return_t (*)(vm_map_t, word *, word *, natural_t *, vm_region_recurse_info_t, mach_msg_type_number_t *))(
      *(mach_port_t *)SLOT(OWN + TASK), start, size, &depth, (vm_region_recurse_info_t)info, &count);
}

static void regions(const char *name) {
  word at = 0, start, size;
  vm_region_submap_info_data_64_t info;
  while (!region(at, &start, &size, &info)) {
    say("%s %llx %llx %d %d %d %d %d\n", name, start, start + size, info.protection, info.max_protection, info.user_tag, info.share_mode, info.is_submap);
    at = start + size;
  }
}

static void strings(const char *name, word list) {
  char **it = (char **)list;
  say("list %s %llx\n", name, list);
  for (int i = 0; ; i++) {
    say("item %s %llx ", name, (word)it[i]);
    if (!it[i]) break;
    for (uint8_t *c = (uint8_t *)it[i]; *c; c++) say("%02x", *c);
    say("\n");
  }
  say("end\n");
}

static struct note *note(word which) {
  word n = __atomic_fetch_add(&SHARED->next, 1, __ATOMIC_SEQ_CST), last = NOTES_SIZE / sizeof(struct note) - 1;
  struct note *it = SHARED->notes + (n < last ? n : last);  // all that come too late share one, which isn't read
  it->which = which;
  __asm__("mrs %0, tpidrro_el0" : "=r"(it->thread));
  it->time = USE(TIME, word (*)(void))();
  return it;
}

// The process may end while another thread writes a note. That has no kind yet.
static void end(struct note *it, word kind) { __atomic_store_n(&it->kind, kind, __ATOMIC_RELEASE); }

static void below(struct note *it, word sp) {
  word start, size;
  vm_region_submap_info_data_64_t info;
  it->sp = sp;
  if (!region(sp - 65536, &start, &size, &info)) it->below_at = start, it->below_size = size, it->below_rights = info.protection;
}

__attribute__((used)) word before(struct frame *f) {
  int own = *USE(ERROR, int *(*)(void))();
  struct note *it = note(f->which);
  for (int i = 0; i < 8; i++) it->x[i] = f->x[i];
  it->x30 = f->x30;
  it->stack = f->above[0];
  it->words = *(word *)(f->x30 - 4);         // blr, and what stands behind it
  it->below_words = *(word *)(f->x30 - 12);  // dmb ish; cbz x8
  below(it, (word)f->above);
  end(it, 1);
  if (f->which == CREATE) {
    word n = __atomic_fetch_add(&SHARED->started, 1, __ATOMIC_SEQ_CST) % 256;
    SHARED->threads[n].start = f->x[2], SHARED->threads[n].argument = f->x[3];
    f->x[2] = (word)begins, f->x[3] = (word)&SHARED->threads[n];
  }
  *USE(ERROR, int *(*)(void))() = own;
  return SHARED->own[f->which];
}

__attribute__((used)) void after(struct frame *f) {
  int own = *USE(ERROR, int *(*)(void))();
  struct note *it = note(f->which);
  it->x[0] = f->x[0];
  // How many threads there are, and how many there can be if libSystem has started none. Each look costs a page.
  if (it < SHARED->notes + 4096) {
    thread_act_array_t list;
    mach_msg_type_number_t count = 0;
    USE(THREADS, kern_return_t (*)(task_inspect_t, thread_act_array_t *, mach_msg_type_number_t *))(*(mach_port_t *)SLOT(OWN + TASK), &list, &count);
    it->x[1] = count, it->x[2] = 1 + __atomic_load_n(&SHARED->started, __ATOMIC_SEQ_CST) + EXTRA;
  }
  it->error = own;
  end(it, 2);
}

__attribute__((used)) void born(word *at) {
  struct note *it = note(0);
  it->x30 = at[1];
  it->x[1] = at[3];
  below(it, at[2]);
  it->error = (word)USE(ERROR, int *(*)(void))();
  it->x[2] = (word)USE(STACKADDR, void *(*)(pthread_t))(USE(SELF, pthread_t (*)(void))());
  it->x[3] = USE(STACKSIZE, size_t (*)(pthread_t))(USE(SELF, pthread_t (*)(void))());
  word start, size;
  vm_region_submap_info_data_64_t info;
  if (!region(it->error, &start, &size, &info)) it->x[4] = start, it->x[5] = start + size, it->x[6] = info.protection;
  end(it, 3);
}

__attribute__((used)) word look(struct first *f) {
  uint8_t *at = base();
  say("base %llx\n", (word)at);
  for (int i = 0; i < 31; i++) say("x%d %llx\n", i, f->x[i]);
  for (int i = 0; i < 32; i++) say("v%d %016llx%016llx\n", i, (word)(f->v[i] >> 64), (word)f->v[i]);
  say("sp %llx\nfpcr %llx\nfpsr %llx\nnzcv %llx\n", f->sp, f->fpcr, f->fpsr, f->nzcv);
  int *error = USE(ERROR, int *(*)(void))();
  say("errno_at %llx %d\n", (word)error, *error);
  regions("region");
  strings("arguments", f->x[1]);
  strings("environment", f->x[2]);
  strings("apple", f->x[3]);
  for (int i = 0; i < OWN; i++) {
    Dl_info it = {0};
    USE(DLADDR, int (*)(const void *, Dl_info *))((void *)SLOT(i), &it);
    say("slot %d %llx %s %s %llx\n", i, SLOT(i), it.dli_sname, it.dli_fname, (word)it.dli_saddr);
  }
  Dl_info it = {0};
  USE(DLADDR, int (*)(const void *, Dl_info *))((void *)f->x[30], &it);
  say("caller %s %s\n", it.dli_sname, it.dli_fname);
  for (int i = 0; i < 256; i++) {
    struct stat its;
    its.st_mode = 0;
    if (USE(FCNTL, int (*)(int, int, ...))(i, 1 /* F_GETFD */) < 0) continue;
    USE(FSTAT, int (*)(int, struct stat *))(i, &its);
    say("open %d %o\n", i, its.st_mode);
  }
  sigset_t blocked = 0;
  USE(SIGMASK, int (*)(int, const sigset_t *, sigset_t *))(1, 0, &blocked);
  say("blocked %x\n", blocked);
  for (int i = 1; i < 32; i++) {
    struct sigaction now = {0};
    USE(SIGACTION, int (*)(int, const struct sigaction *, struct sigaction *))(i, 0, &now);
    if (now.sa_handler) say("signal %d %llx\n", i, (word)now.sa_handler);
  }
  struct rlimit limit;
  for (int i = 0; i < 9; i++) USE(RLIMIT, int (*)(int, struct rlimit *))(i, &limit), say("limit %d %llx %llx\n", i, limit.rlim_cur, limit.rlim_max);
  thread_act_array_t list;
  mach_msg_type_number_t count = 0;
  USE(THREADS, kern_return_t (*)(task_inspect_t, thread_act_array_t *, mach_msg_type_number_t *))(*(mach_port_t *)SLOT(OWN + TASK), &list, &count);
  say("threads %x\n", count);
  count = USE(IMAGES, uint32_t (*)(void))();
  say("images %x\n", count);
  for (unsigned i = 0; i < count; i++) say("image %s\n", USE(IMAGE, const char *(*)(uint32_t))(i));
  // Memory beside the file, and the zeros behind it.
  uint8_t part[4096];
  word wrong = 0, zeros = 0;
  for (word i = 0; i < END; i += 4096) {
    long got = USE(PREAD, long (*)(int, void *, size_t, off_t))(FILE_AT, part, 4096, i);
    for (int k = 0; k < 4096; k++) wrong += got != 4096 || (part[k] != at[i + k] && !(i + k >= SLOTS_AT && i + k < SLOTS_AT + 8 * (OWN + EXIT + 1)));
  }
  for (word *z = (word *)(at + END); z < (word *)(at + END + ZERO_BYTES); z++) zeros += *z != 0;
  say("differ %llx\nzeros %llx\n", wrong, zeros);
  SHARED->notes = USE(MMAP, void *(*)(void *, size_t, int, int, int, off_t))(0, NOTES_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, NOTES_AT, 0);
  if (SHARED->notes == MAP_FAILED) say("no notes\n");
  else
    for (int i = 0; i < OWN; i++) SHARED->own[i] = SLOT(i), SLOT(i) = (word)(stubs + 8 * i);
  *error = 0;
  return (word)at + GO_ON;
}
