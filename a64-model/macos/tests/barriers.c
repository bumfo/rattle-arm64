// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0
//
// Which functions of libSystem are barriers for the thread that calls them. The model with Arm's memory
// (`arm` in ../../order/macos) assumes it of each, and macOS doesn't keep to it in all.
//
//     clang -O2 -Wall -Wextra -o barriers barriers.c && ./barriers [ROUNDS]
//
// Stores: two threads each store a word, call the function, and load the other's word. If both find the old
// number, the function let the load pass the store. Loads: one thread stores a word, and after `dmb ish` a
// second one. The other loads the second, calls the function, and loads the first. If it finds the new number
// and then the old one, the function let the loads pass each other.
//
// Two controls: with `dmb ish` neither may be seen, and without a function the first must be. The second then
// isn't seen on every chip, and its column says nothing there. A 0 for a function shows little, since a slow
// one hides what would be seen in a fast one. Ends with 1 if a control fails.

#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <os/os_sync_wait_on_address.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    _Alignas(128) atomic_uint number;
} Word;

typedef struct {
    int descriptor;
    unsigned word;
    void *page;
    pthread_attr_t attribute;
    char bytes[1024];
} Own;

enum { FENCE, CLOCK_UP, CLOCK_REAL, GETPID, GETUID, SYSCONF, PATH, ERRNO, ATTRIBUTE, DETACHED, ENTROPY, ISATTY,
    WRITE, READ, LSEEK, FCNTL, FSTAT, YIELD, WAIT, WAKE, MAP, NOTHING, COUNT };

static const char *const names[] = {"dmb ish", "clock_gettime, monotonic", "clock_gettime, realtime", "getpid",
    "getuid", "sysconf", "_NSGetExecutablePath", "__error", "pthread_attr_init", "pthread_attr_setdetachstate",
    "getentropy", "isatty", "write", "read", "lseek", "fcntl", "fstat", "sched_yield",
    "os_sync_wait, another value", "os_sync_wake, nobody", "mmap, mprotect, munmap", "nothing"};

static Word x, y, met[2];
static Own own[2];
static unsigned *found[2];
static unsigned rounds = 300000, passed_loads;
static volatile long sink;

static inline __attribute__((always_inline)) void call(int which, Own *it) {
    struct timespec time;
    struct stat about;
    uint32_t size = sizeof it->bytes;
    switch (which) {
    case FENCE: atomic_thread_fence(memory_order_seq_cst); break;
    case CLOCK_UP: clock_gettime(CLOCK_MONOTONIC, &time); break;
    case CLOCK_REAL: clock_gettime(CLOCK_REALTIME, &time); break;
    case GETPID: getpid(); break;
    case GETUID: getuid(); break;
    case SYSCONF: sysconf(_SC_PAGESIZE); break;
    case PATH: _NSGetExecutablePath(it->bytes, &size); break;
    case ERRNO: sink = (long)&errno; break;
    case ATTRIBUTE: pthread_attr_init(&it->attribute); break;
    case DETACHED: pthread_attr_setdetachstate(&it->attribute, PTHREAD_CREATE_DETACHED); break;
    case ENTROPY: getentropy(it->bytes, 8); break;
    case ISATTY: isatty(it->descriptor); break;
    case WRITE: write(it->descriptor, it->bytes, 1); break;
    case READ: read(it->descriptor, it->bytes, 1); break;
    case LSEEK: lseek(it->descriptor, 0, SEEK_CUR); break;
    case FCNTL: fcntl(it->descriptor, F_GETFL); break;
    case FSTAT: fstat(it->descriptor, &about); break;
    case YIELD: sched_yield(); break;
    case WAIT: os_sync_wait_on_address(&it->word, 1, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE); break;
    case WAKE: os_sync_wake_by_address_any(&it->word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE); break;
    case MAP:
        it->page = mmap(0, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        mprotect(it->page, 16384, PROT_NONE);
        munmap(it->page, 16384);
        break;
    default: break;
    }
}

static void meet(int me, unsigned round) {
    atomic_store(&met[me].number, round);
    while (atomic_load(&met[1 - me].number) < round) {
    }
}

static inline __attribute__((always_inline)) void stores(int which, int me) {
    Word *mine = me ? &y : &x, *other = me ? &x : &y;
    for (unsigned round = 1; round <= rounds; round++) {
        meet(me, round);
        atomic_store_explicit(&mine->number, round, memory_order_relaxed);
        call(which, &own[me]);
        found[me][round - 1] = atomic_load_explicit(&other->number, memory_order_relaxed);
    }
}

static inline __attribute__((always_inline)) void loads(int which, int me) {
    unsigned random = 12345 + me;
    for (unsigned round = 1; round <= 10 * rounds; round++) {
        // So the first word is near the thread that loads it, and the second isn't.
        if (me) (void)atomic_load_explicit(&x.number, memory_order_relaxed);
        meet(me, round);
        random = random * 1103515245 + 12345;
        for (volatile unsigned wait = (random >> 16) % 40; wait; wait--) {
        }
        if (me) {
            unsigned second = atomic_load_explicit(&y.number, memory_order_relaxed);
            call(which, &own[1]);
            unsigned first = atomic_load_explicit(&x.number, memory_order_relaxed);
            passed_loads += second == round && first != round;
        } else {
            atomic_store_explicit(&x.number, round, memory_order_relaxed);
            atomic_thread_fence(memory_order_seq_cst);
            atomic_store_explicit(&y.number, round, memory_order_relaxed);
        }
    }
}

static int kind;
static int test;

// One copy of the loop for each function, so that no jump through a table comes between the accesses.
#define CASE(which) case which: if (test) loads(which, me); else stores(which, me); break;

static void *run(void *argument) {
    int me = argument != 0;
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
    switch (kind) {
        CASE(FENCE) CASE(CLOCK_UP) CASE(CLOCK_REAL) CASE(GETPID) CASE(GETUID) CASE(SYSCONF) CASE(PATH) CASE(ERRNO)
        CASE(ATTRIBUTE) CASE(DETACHED) CASE(ENTROPY) CASE(ISATTY) CASE(WRITE) CASE(READ) CASE(LSEEK) CASE(FCNTL)
        CASE(FSTAT) CASE(YIELD) CASE(WAIT) CASE(WAKE) CASE(MAP) CASE(NOTHING)
    }
    return 0;
}

static void both(void) {
    pthread_t other;
    memset(&x, 0, sizeof x);
    memset(&y, 0, sizeof y);
    memset(met, 0, sizeof met);
    if (pthread_create(&other, 0, run, &x)) exit(2);
    run(0);
    pthread_join(other, 0);
}

int main(int count, char **arguments) {
    if (count > 1) rounds = (unsigned)atoi(arguments[1]);
    for (int i = 0; i < 2; i++) {
        found[i] = calloc(rounds, sizeof *found[i]);
        own[i].descriptor = open("/dev/null", O_RDWR);
        pthread_attr_init(&own[i].attribute);
        if (!found[i] || own[i].descriptor < 0) return 2;
    }
    int is_wrong = 0;
    printf("%-32s %10s %10s   of %u and %u rounds\n", "", "stores", "loads", rounds, 10 * rounds);
    for (kind = 0; kind < COUNT; kind++) {
        unsigned passed_stores = 0;
        test = 0;
        both();
        for (unsigned i = 0; i < rounds; i++) passed_stores += found[0][i] <= i && found[1][i] <= i;
        // Functions that enter the kernel are too slow for the second test to show anything.
        int is_fast = kind <= DETACHED || kind == NOTHING;
        passed_loads = 0;
        test = 1;
        if (is_fast) both();
        printf("%-32s %10u", names[kind], passed_stores);
        if (is_fast) printf(" %10u", passed_loads);
        printf("\n");
        fflush(stdout);
        if (kind == FENCE && (passed_stores || passed_loads)) is_wrong = 1;
        if (kind == NOTHING && !passed_stores) is_wrong = 1;
    }
    return is_wrong;
}
