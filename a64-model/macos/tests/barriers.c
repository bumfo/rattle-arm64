// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0
//
// Which functions of libSystem are barriers for the thread that calls them, alone and between two `dmb ish`.
// The model with Arm's memory (`arm` in ../../order/macos) takes each for a barrier. Some aren't, so a program
// needs the two `dmb ish`. All functions of the model are here but `_exit` and `pthread_create`.
//
//     clang -O2 -Wall -Wextra -o barriers barriers.c && ./barriers [ROUNDS]
//
// Stores: two threads each store a word, call the function, and load the other's word. If both find the old
// number, the function let the load pass the store. Loads: one thread stores a word, and after `dmb ish` a
// second one. The other loads the second, calls the function, and loads the first. If it finds the new number
// and then the old one, the function let the loads pass each other. Made: the same, but the function stands
// between the two stores, and `dmb ish` between the loads. Then it let the stores pass each other.
//
// The last three columns have the same with a `dmb ish` before and after the function. There none may be seen.
//
// Two controls: with `dmb ish` in place of a function none may be seen, and with nothing in its place the
// first must be. The other two are rare then, and not seen in each run, so a 0 in their columns says little.
// So does a 0 for a function alone, since a slow one hides what would be seen in a fast one.
//
// What the test can't show: that two `dmb ish` are needed. Arm lets a load pass an earlier store in spite of
// `dmb ishld`, but with it nothing is seen on an M1 Max or an M5 Max either. With `dmb ishst` it is. And
// nothing here looks at the order of a function's effect outside of the two threads.
//
// Ends with 1 if a control fails, or if anything is seen between two `dmb ish`.

#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <os/os_sync_wait_on_address.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/uio.h>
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

enum { FENCE, FENCE_LOADS, FENCE_STORES, CLOCK_UP, CLOCK_REAL, GETPID, GETUID, SYSCONF, PATH, ERRNO, ATTRIBUTE, DETACHED, ENTROPY, ISATTY,
    WRITE, READ, LSEEK, FCNTL, FSTAT, YIELD, WAIT, WAKE, MAP, PREAD, PWRITE, READV, WRITEV, PREADV, PWRITEV,
    OPENAT, CLOSE, FSTATAT, FSYNC, FTRUNCATE, RENAMEAT, UNLINKAT, MKDIRAT, GETDIRENTRIES, RECVMSG, SENDMSG, RMDIR,
    LINKAT, SYMLINK, READLINK, CHMOD, FCHMOD, CHOWN, FCHOWN, LCHOWN, FLOCK, FUTIMENS, GETCWD, CHDIR, PIPE, NANOSLEEP,
    TIMEOUT, WAKE_ALL, SIGACTION, NOTHING, COUNT };

static const char *const names[] = {"dmb ish", "dmb ishld", "dmb ishst", "clock_gettime, monotonic",
    "clock_gettime, realtime", "getpid", "getuid", "sysconf", "_NSGetExecutablePath", "__error", "pthread_attr_init", "pthread_attr_setdetachstate",
    "getentropy", "isatty", "write", "read", "lseek", "fcntl", "fstat", "sched_yield",
    "os_sync_wait, another value", "os_sync_wake, nobody", "mmap, mprotect, munmap", "pread", "pwrite", "readv",
    "writev", "preadv", "pwritev", "openat, no file", "close, no file", "fstatat", "fsync, no file",
    "ftruncate, no file", "renameat, no file", "unlinkat, no file", "mkdirat, there already",
    "getdirentries, no file", "recvmsg, no file", "sendmsg, no file", "rmdir, no file", "linkat, no file",
    "symlink, there already", "readlink, no link", "chmod, no file", "fchmod, no file", "chown, no file",
    "fchown, no file", "lchown, no file", "flock, no file", "futimens, no file", "getcwd", "chdir", "pipe, close",
    "nanosleep, 1 ns", "os_sync_wait, with a limit", "os_sync_wake_all, nobody", "sigaction, asks only",
    "nothing"};

// For the functions that change files. Each fails, but it has entered the kernel then.
#define NO_FILE "/dev/null/none"

ssize_t __getdirentries64(int, void *, size_t, off_t *);

static Word x, y, met[2];
static Own own[2];
static unsigned *found[2];
static unsigned rounds = 300000, passed;
static volatile long sink;

static inline __attribute__((always_inline)) void call(int which, Own *it) {
    struct timespec time;
    struct stat about;
    struct iovec vector = {it->bytes, 1};
    struct msghdr message = {0};
    struct sigaction action;
    off_t position = 0;
    int ends[2];
    uint32_t size = sizeof it->bytes;
    switch (which) {
    case FENCE: atomic_thread_fence(memory_order_seq_cst); break;
    case FENCE_LOADS: __asm__ volatile("dmb ishld" ::: "memory"); break;
    case FENCE_STORES: __asm__ volatile("dmb ishst" ::: "memory"); break;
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
    case PREAD: pread(it->descriptor, it->bytes, 1, 0); break;
    case PWRITE: pwrite(it->descriptor, it->bytes, 1, 0); break;
    case READV: readv(it->descriptor, &vector, 1); break;
    case WRITEV: writev(it->descriptor, &vector, 1); break;
    case PREADV: preadv(it->descriptor, &vector, 1, 0); break;
    case PWRITEV: pwritev(it->descriptor, &vector, 1, 0); break;
    case OPENAT: openat(AT_FDCWD, NO_FILE, O_RDONLY); break;
    case CLOSE: close(-1); break;
    case FSTATAT: fstatat(AT_FDCWD, "/dev/null", &about, 0); break;
    case FSYNC: fsync(-1); break;
    case FTRUNCATE: ftruncate(-1, 0); break;
    case RENAMEAT: renameat(AT_FDCWD, NO_FILE, AT_FDCWD, NO_FILE); break;
    case UNLINKAT: unlinkat(AT_FDCWD, NO_FILE, 0); break;
    case MKDIRAT: mkdirat(AT_FDCWD, "/", 0777); break;
    case GETDIRENTRIES: __getdirentries64(-1, it->bytes, sizeof it->bytes, &position); break;
    case RECVMSG: recvmsg(-1, &message, 0); break;
    case SENDMSG: sendmsg(-1, &message, 0); break;
    case RMDIR: rmdir(NO_FILE); break;
    case LINKAT: linkat(AT_FDCWD, NO_FILE, AT_FDCWD, NO_FILE, 0); break;
    case SYMLINK: symlink("none", "/"); break;
    case READLINK: readlink("/dev/null", it->bytes, sizeof it->bytes); break;
    case CHMOD: chmod(NO_FILE, 0600); break;
    case FCHMOD: fchmod(-1, 0600); break;
    case CHOWN: chown(NO_FILE, -1, -1); break;
    case FCHOWN: fchown(-1, -1, -1); break;
    case LCHOWN: lchown(NO_FILE, -1, -1); break;
    case FLOCK: flock(-1, LOCK_UN); break;
    case FUTIMENS: futimens(-1, 0); break;
    case GETCWD: getcwd(it->bytes, sizeof it->bytes); break;
    case CHDIR: chdir("."); break;
    case PIPE:
        if (!pipe(ends)) {
            close(ends[0]);
            close(ends[1]);
        }
        break;
    case NANOSLEEP: nanosleep(&(struct timespec){0, 1}, 0); break;
    case TIMEOUT:
        os_sync_wait_on_address_with_timeout(&it->word, 1, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE,
            OS_CLOCK_MACH_ABSOLUTE_TIME, 1000);
        break;
    case WAKE_ALL: os_sync_wake_by_address_all(&it->word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE); break;
    case SIGACTION: sigaction(SIGPIPE, 0, &action); break;
    default: break;
    }
}

static inline __attribute__((always_inline)) void call_between(int which, Own *it, int fenced) {
    if (fenced) __asm__ volatile("dmb ish" ::: "memory");
    call(which, it);
    if (fenced) __asm__ volatile("dmb ish" ::: "memory");
}

static void meet(int me, unsigned round) {
    atomic_store(&met[me].number, round);
    while (atomic_load(&met[1 - me].number) < round) {
    }
}

static inline __attribute__((always_inline)) void stores(int which, int me, int fenced) {
    Word *mine = me ? &y : &x, *other = me ? &x : &y;
    for (unsigned round = 1; round <= rounds; round++) {
        meet(me, round);
        atomic_store_explicit(&mine->number, round, memory_order_relaxed);
        call_between(which, &own[me], fenced);
        found[me][round - 1] = atomic_load_explicit(&other->number, memory_order_relaxed);
    }
}

// The function stands between the loads or between the stores.
static inline __attribute__((always_inline)) void message(int which, int me, int fenced, int in_loads) {
    unsigned random = 12345 + me;
    for (unsigned round = 1; round <= 10 * rounds; round++) {
        // So the first word is near the thread that loads it, or the second near the one that stores it.
        if (me && in_loads) (void)atomic_load_explicit(&x.number, memory_order_relaxed);
        if (!me && !in_loads) (void)atomic_load_explicit(&y.number, memory_order_relaxed);
        meet(me, round);
        random = random * 1103515245 + 12345;
        for (volatile unsigned wait = (random >> 16) % 40; wait; wait--) {
        }
        if (me) {
            unsigned second = atomic_load_explicit(&y.number, memory_order_relaxed);
            if (in_loads) call_between(which, &own[1], fenced);
            else atomic_thread_fence(memory_order_seq_cst);
            unsigned first = atomic_load_explicit(&x.number, memory_order_relaxed);
            passed += second == round && first != round;
        } else {
            atomic_store_explicit(&x.number, round, memory_order_relaxed);
            if (in_loads) atomic_thread_fence(memory_order_seq_cst);
            else call_between(which, &own[0], fenced);
            atomic_store_explicit(&y.number, round, memory_order_relaxed);
        }
    }
}

static int kind;
static int test, is_fenced;

// One copy of the loop for each function, so that no jump through a table comes between the accesses.
#define CASE(which) \
    case which: \
        if (!test && is_fenced) stores(which, me, 1); \
        else if (!test) stores(which, me, 0); \
        else if (test == 1 && is_fenced) message(which, me, 1, 1); \
        else if (test == 1) message(which, me, 0, 1); \
        else if (is_fenced) message(which, me, 1, 0); \
        else message(which, me, 0, 0); \
        break;

static void *run(void *argument) {
    int me = argument != 0;
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
    switch (kind) {
        CASE(FENCE) CASE(FENCE_LOADS) CASE(FENCE_STORES)
        CASE(CLOCK_UP) CASE(CLOCK_REAL) CASE(GETPID) CASE(GETUID) CASE(SYSCONF) CASE(PATH) CASE(ERRNO)
        CASE(ATTRIBUTE) CASE(DETACHED) CASE(ENTROPY) CASE(ISATTY) CASE(WRITE) CASE(READ) CASE(LSEEK) CASE(FCNTL)
        CASE(FSTAT) CASE(YIELD) CASE(WAIT) CASE(WAKE) CASE(MAP) CASE(PREAD) CASE(PWRITE)
        CASE(READV) CASE(WRITEV) CASE(PREADV) CASE(PWRITEV) CASE(OPENAT) CASE(CLOSE) CASE(FSTATAT) CASE(FSYNC)
        CASE(FTRUNCATE) CASE(RENAMEAT) CASE(UNLINKAT) CASE(MKDIRAT) CASE(GETDIRENTRIES) CASE(RECVMSG) CASE(SENDMSG)
        CASE(RMDIR) CASE(LINKAT) CASE(SYMLINK) CASE(READLINK) CASE(CHMOD) CASE(FCHMOD) CASE(CHOWN) CASE(FCHOWN)
        CASE(LCHOWN) CASE(FLOCK) CASE(FUTIMENS) CASE(GETCWD) CASE(CHDIR) CASE(PIPE) CASE(NANOSLEEP) CASE(TIMEOUT)
        CASE(WAKE_ALL) CASE(SIGACTION) CASE(NOTHING)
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
    printf("%-32s %27s   %27s\n", "", "alone", "between dmb ish");
    printf("%-32s", "");
    for (int i = 0; i < 2; i++) printf(" %9s %8s %8s  ", "stores", "loads", "made");
    printf(" of %u and twice %u rounds\n", rounds, 10 * rounds);
    for (kind = 0; kind < COUNT; kind++) {
        // Functions that enter the kernel are too slow for the other two tests to show anything.
        int tests = kind <= DETACHED || kind == NOTHING ? 3 : 1;
        printf("%-32s", names[kind]);
        for (is_fenced = 0; is_fenced < 2; is_fenced++) {
            for (test = 0; test < 3; test++) {
                passed = 0;
                if (test < tests) both();
                for (unsigned i = 0; !test && i < rounds; i++) passed += found[0][i] <= i && found[1][i] <= i;
                if (test < tests) printf(" %*u", test ? 8 : 9, passed);
                else printf(" %8s", "");
                if ((kind == FENCE || is_fenced) && passed) is_wrong = 1;
                if (kind == NOTHING && !is_fenced && !test && !passed) is_wrong = 1;
            }
            printf("  ");
        }
        printf("\n");
        fflush(stdout);
    }
    return is_wrong;
}
