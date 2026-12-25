// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Runs an image of the A64 backend (bootstrap/backend-a64) as a macOS program. link-image.sh puts the
// image's first page, pointers and constants in the segment __RATTLE0, its code in __RATTLE1 and its
// variables and zeros in __RATTLE2, at the distances the image was laid out for. This file finds the
// image, fills in what it needs from the host, and calls its `Start`.
//
// The image's code calls the functions here for pages, threads and futexes. For the rest it calls
// libSystem's functions, whose names it lists, and which link-image.sh links. An image of
// bootstrap/backend-a64 makes Linux system calls instead, which sys.c carries out.

#include <errno.h>
#include <mach-o/getsect.h>
#include <mach-o/ldsyms.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <os/os_sync_wait_on_address.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/ucontext.h>
#include <unistd.h>

#ifdef LINUX_CALLS
long rattle_system_call(long number, long a, long b, long c, long d, long e, long f);
#else
// link-image.sh writes these lists, of the addresses of the functions that the image names.
extern void *const rattle_imports[], *const rattle_imports_end[];
extern void *const rattle_foreign[], *const rattle_foreign_end[];
#endif

// The image's first page. Each field is an offset from the image's first byte, but the first two.
struct descriptor {
    uint64_t kind;
    uint64_t version;
    uint64_t start;
    uint64_t settings;
    uint64_t inputs;
    uint64_t pointers;
    uint64_t pointers_bytes;
    uint64_t text;
    uint64_t variables;
    uint64_t zeros;
    uint64_t locals;
    uint64_t end;
    // Version 1 lacks these.
    uint64_t names;
    uint64_t imports;
    uint64_t foreign_names;
    uint64_t foreign;
};

#ifdef LINUX_CALLS
#define VERSION 1
#else
#define VERSION 2
#endif

static uint8_t *image;
static const struct descriptor *about;

// Rattle code checks its stack against a limit, and the runtime's routines and the C functions that the
// program calls may go this far below it.
static const uint64_t reserve = 128 * 1024;

// The main thread's stack, which nothing commits until it is used.
static const uint64_t main_stack_bytes = 4ull << 30;

static void fail(const char *why) {
    fprintf(stderr, "rattle: %s\n", why);
    _exit(127);
}

// A stack with a page that no one may touch below it, and the reserve above that, so that Rattle code
// has at least `bytes` above its limit, as on Linux. Gives its top, and its lowest usable address.
static int new_stack(uint64_t bytes, uint64_t *top, uint64_t *limit) {
    uint64_t page = (uint64_t)getpagesize();
    // A size that no mapping could have is refused, as mmap refuses it on Linux.
    if (bytes > (1ULL << 47) - reserve - 2 * page) {
        return 0;
    }
    bytes = (bytes + reserve + page - 1) / page * page;
    uint8_t *low = mmap(NULL, bytes + page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    if (low == MAP_FAILED) {
        return 0;
    }
    mprotect(low, page, PROT_NONE);
    *top = (uint64_t)(low + page + bytes);
    *limit = (uint64_t)(low + page + reserve);
    return 1;
}

// ---- What the image's routines call. Each slot of `Settings` holds one, in this order.

// The routines of the Linux runtime do the same with mmap, munmap and mremap; their results are the same.
// The heap wants segments of 2 MiB aligned to that, and Linux gives the next one beside the last. macOS
// wouldn't, so a mapping that large is aligned here, which saves the heap from asking again.
static void *map_pages(uint64_t size) {
    const uint64_t segment = 2 << 20, page = (uint64_t)getpagesize();
    if (size > segment - page) {
        mach_vm_address_t start = 0;
        kern_return_t refused = size > UINT64_MAX - page ? KERN_NO_SPACE
                : mach_vm_map(mach_task_self(), &start, (size + page - 1) / page * page, segment - 1, VM_FLAGS_ANYWHERE,
                        MEMORY_OBJECT_NULL, 0, FALSE, VM_PROT_DEFAULT, VM_PROT_ALL, VM_INHERIT_DEFAULT);
        return refused ? NULL : (void *)start;
    }
    void *it = mmap(NULL, size ? size : 1, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    return it == MAP_FAILED ? NULL : it;
}

static long unmap_pages(void *start, uint64_t size) {
    if (size == 0) {
        return 0;
    }
    return munmap(start, size) == 0 ? 0 : -errno;
}

// Only grows a mapping. Like Linux's mremap, it grows the mapping where it is if the pages after it
// are free. macOS has no mremap, so otherwise it takes a new mapping and a copy.
static void *remap_pages(uint8_t *start, uint64_t size, uint64_t new_size) {
    if (size == 0 || size > new_size) {
        return NULL;
    }
    uint64_t page = (uint64_t)getpagesize();
    uint64_t old_pages = (size + page - 1) / page * page;
    if (new_size <= old_pages) {
        return start;
    }
    // Without MAP_FIXED, the address is a hint, which macOS takes if that room is free.
    uint64_t more = (new_size + page - 1) / page * page - old_pages;
    void *after = mmap(start + old_pages, more, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (after == start + old_pages) {
        return start;
    }
    if (after != MAP_FAILED) {
        munmap(after, more);
    }
    uint8_t *moved = map_pages(new_size);
    if (moved == NULL) {
        return NULL;
    }
    memcpy(moved, start, size);
    munmap(start, old_pages);
    return moved;
}

struct thread {
    void *trampoline;
    void *entry;
    void *argument;
    uint64_t top;
    uint64_t limit;
    uint64_t pointer;
    // Null if the image has no thread locals.
    void *locals;
};

typedef void trampoline_fn(uint64_t top, uint64_t limit, uint64_t pointer, void *entry, void *argument);

static int reports_crashes;

// A fault may be that the stack is full, so its report needs another.
static void take_crash_stack(uint8_t *room, size_t size) {
    stack_t alternate = { .ss_sp = room, .ss_size = size, .ss_flags = 0 };
    sigaltstack(&alternate, NULL);
}

static void unmap_stack(uint64_t top, uint64_t limit) {
    uint64_t low = limit - reserve - (uint64_t)getpagesize();
    munmap((void *)low, top - low);
}

static void unmap_locals(void *locals) {
    if (locals) {
        munmap(locals, about->end - about->locals);
    }
}

// This runs on the stack that pthread_create made, so the thread's own can go once its code has returned.
static void *run_thread(void *it) {
    struct thread thread = *(struct thread *)it;
    free(it);
    uint8_t *room = reports_crashes ? malloc(64 * 1024) : NULL;
    if (room) {
        take_crash_stack(room, 64 * 1024);
    }
    ((trampoline_fn *)thread.trampoline)(thread.top, thread.limit, thread.pointer, thread.entry, thread.argument);
    if (room) {
        stack_t none = { .ss_flags = SS_DISABLE };
        sigaltstack(&none, NULL);
        free(room);
    }
    unmap_stack(thread.top, thread.limit);
    unmap_locals(thread.locals);
    return NULL;
}

// What all threads are made with, set once before the program's code runs.
static pthread_attr_t detached;

// A thread with a stack of its own and zeroed thread locals. Its thread pointer is the distance from
// the image's thread locals to its own copy of them.
static long spawn(void *entry, void *argument, uint64_t stack_bytes, void *trampoline) {
    struct thread *thread = malloc(sizeof *thread);
    if (thread == NULL) {
        return 0;
    }
    uint64_t locals_bytes = about->end - about->locals;
    thread->locals = locals_bytes ? map_pages(locals_bytes) : NULL;
    if (locals_bytes && thread->locals == NULL) {
        free(thread);
        return 0;
    }
    if (!new_stack(stack_bytes ? stack_bytes : 8 << 20, &thread->top, &thread->limit)) {
        unmap_locals(thread->locals);
        free(thread);
        return 0;
    }
    uint8_t *locals = thread->locals ? thread->locals : image + about->locals;
    thread->trampoline = trampoline;
    thread->entry = entry;
    thread->argument = argument;
    thread->pointer = (uint64_t)locals - (uint64_t)(image + about->locals);
    pthread_t id;
    if (pthread_create(&id, &detached, run_thread, thread)) {
        unmap_stack(thread->top, thread->limit);
        unmap_locals(thread->locals);
        free(thread);
        return 0;
    }
    return 1;
}

// Sleeps while the word holds `expected`, for at most `nanoseconds` if the low byte of `has_limit` is
// set. A limit of 0 only yields.
static long wait_on(uint32_t *word, uint32_t expected, uint64_t has_limit, uint64_t nanoseconds) {
    int r;
    if (has_limit & 0xff) {
        if (nanoseconds == 0) {
            sched_yield();
            return 0;
        }
        r = os_sync_wait_on_address_with_timeout(word, expected, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE,
                OS_CLOCK_MACH_ABSOLUTE_TIME, nanoseconds);
    } else {
        r = os_sync_wait_on_address(word, expected, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE);
    }
    return r < 0 ? -errno : r;
}

// Wakes one waiter, or all of them for a count above 1, as a waiter must check its word anyway.
static long wake(uint32_t *word, uint32_t count) {
    if (count == 0) {
        return 0;
    }
    int r = count == 1 ? os_sync_wake_by_address_any(word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE)
                       : os_sync_wake_by_address_all(word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE);
    return r < 0 && errno != ENOENT ? -errno : 0;
}

static long report(const char *text, uint64_t size) {
    return write(2, text, size);
}

// ---- The program's inputs: its arguments' and variables' strings, one after another, then `argv` and
// `envp`, each ending with null. The six bounds go in the image's static of inputs.

static void record_inputs(int count, char **arguments, char **variables) {
    size_t strings = 0, pointers = 0;
    for (int i = 0; i < count; i++) {
        strings += strlen(arguments[i]) + 1;
    }
    size_t variables_count = 0;
    for (char **it = variables; *it; it++) {
        strings += strlen(*it) + 1;
        variables_count++;
    }
    pointers = (size_t)count + 1 + variables_count + 1;
    size_t padded = (strings + 7) / 8 * 8;
    uint8_t *block = map_pages(padded + 8 * pointers);
    if (block == NULL) {
        fail("no memory for the program's inputs");
    }
    uint64_t *bounds = (uint64_t *)(image + about->inputs);
    uint8_t *at = block;
    uint64_t *argv = (uint64_t *)(block + padded), *envp = argv + count + 1;
    bounds[0] = (uint64_t)at;
    for (int i = 0; i < count; i++) {
        size_t n = strlen(arguments[i]) + 1;
        memcpy(at, arguments[i], n);
        argv[i] = (uint64_t)at;
        at += n;
    }
    argv[count] = 0;
    bounds[1] = (uint64_t)at;
    for (size_t i = 0; i < variables_count; i++) {
        size_t n = strlen(variables[i]) + 1;
        memcpy(at, variables[i], n);
        envp[i] = (uint64_t)at;
        at += n;
    }
    envp[variables_count] = 0;
    bounds[2] = (uint64_t)at;
    bounds[3] = (uint64_t)argv;
    bounds[4] = (uint64_t)envp;
    bounds[5] = (uint64_t)(envp + variables_count + 1);
}

// With RATTLE_CRASH_REPORT set, a fault prints the registers and where in the image it happened, and
// then kills the process with the same signal.
static void report_crash(int number, siginfo_t *info, void *context) {
    const _STRUCT_ARM_THREAD_STATE64 *state = &((ucontext_t *)context)->uc_mcontext->__ss;
    uint64_t pc = (uint64_t)__darwin_arm_thread_state64_get_pc(*state);
    uint64_t lr = (uint64_t)__darwin_arm_thread_state64_get_lr(*state);
    fprintf(stderr, "rattle: signal %d at pc %#llx (image + %#llx), lr image + %#llx, address %p\n", number,
            pc, pc - (uint64_t)image, lr - (uint64_t)image, info->si_addr);
    for (int i = 0; i < 29; i++) {
        fprintf(stderr, "x%-2d %016llx%s", i, state->__x[i], i % 4 == 3 ? "\n" : "  ");
    }
    fprintf(stderr, "fp  %016llx  sp  %016llx\n", (uint64_t)__darwin_arm_thread_state64_get_fp(*state),
            (uint64_t)__darwin_arm_thread_state64_get_sp(*state));
    signal(number, SIG_DFL);
    raise(number);
}

static void catch_crashes(void) {
    static uint8_t room[64 * 1024];
    take_crash_stack(room, sizeof room);
    reports_crashes = 1;
    struct sigaction action;
    memset(&action, 0, sizeof action);
    action.sa_sigaction = report_crash;
    action.sa_flags = SA_SIGINFO | SA_ONSTACK;
    int numbers[] = { SIGSEGV, SIGBUS, SIGILL, SIGTRAP, SIGFPE };
    for (size_t i = 0; i < sizeof numbers / sizeof *numbers; i++) {
        sigaction(numbers[i], &action, NULL);
    }
}

typedef long start_fn(uint64_t top, uint64_t limit);

extern char **environ;

int main(int count, char **arguments) {
    unsigned long size = 0;
    image = getsectiondata(&_mh_execute_header, "__RATTLE0", "__image", &size);
    if (image == NULL || size < sizeof(struct descriptor)) {
        fail("this program has no image");
    }
    about = (const struct descriptor *)image;
    if (memcmp(&about->kind, "RATTLA64", 8) != 0 || about->version != VERSION) {
        fail("this program's image is of another kind");
    }

    // Each pointer is an offset from the image, until the image's address is added.
    const uint64_t *pointer = (const uint64_t *)(image + about->pointers);
    for (uint64_t i = 0; i < about->pointers_bytes / 24; i++, pointer += 3) {
        *(uint64_t *)(image + pointer[0]) = (uint64_t)image + pointer[2];
    }

    uint64_t *settings = (uint64_t *)(image + about->settings);
#ifdef LINUX_CALLS
    settings[0] = (uint64_t)rattle_system_call;
#else
    memcpy(image + about->imports, rattle_imports, (uint8_t *)rattle_imports_end - (uint8_t *)rattle_imports);
    memcpy(image + about->foreign, rattle_foreign, (uint8_t *)rattle_foreign_end - (uint8_t *)rattle_foreign);
#endif
    settings[1] = (uint64_t)map_pages;
    settings[2] = (uint64_t)unmap_pages;
    settings[3] = (uint64_t)remap_pages;
    settings[4] = (uint64_t)spawn;
    settings[5] = (uint64_t)wait_on;
    settings[6] = (uint64_t)wake;
    settings[7] = (uint64_t)report;

    if (pthread_attr_init(&detached) || pthread_attr_setdetachstate(&detached, PTHREAD_CREATE_DETACHED)) {
        fail("no attributes for threads");
    }

    // Constructors in C may have changed the environment.
    static char *none[] = { NULL };
    record_inputs(count, arguments, environ ? environ : none);
    signal(SIGPIPE, SIG_IGN);
    if (getenv("RATTLE_CRASH_REPORT")) {
        catch_crashes();
    }

    uint64_t top, limit;
    if (!new_stack(main_stack_bytes, &top, &limit)) {
        fail("no memory for the stack");
    }
    long status = ((start_fn *)(image + about->start))(top, limit);
    exit((int)(status & 0xff));
}
