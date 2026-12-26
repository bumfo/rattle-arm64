// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0
//
// Whether a thread that learns something from the kernel also finds what the other thread stored before it told
// the kernel. One thread stores eight words and calls a function that sends a byte. Another thread calls the
// function that takes the byte, and loads the words. If it has the byte and finds an old word, then the call's
// effect was seen before an earlier store of the same thread, or the loads were made before the call.
//
//     clang -O2 -Wall -Wextra -o effects effects.c && ./effects [SECONDS]
//
// The columns: with no barrier, with `dmb ish` before the call that sends, with one after the call that takes,
// and with both, as in compiled programs. The model's `arm` has both of these orders only by the barriers.
//
// The control sends by a store and takes by a load. There old words have to be seen with no barrier, and never
// with both. It takes about a minute.
//
// What the test can't show: that macOS promises the order where no old word is seen. Its text says nothing of it.
//
// Ends with 1 if the control fails, or if an old word is seen with both barriers.

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

enum { WORDS = 8 };

typedef struct {
    _Alignas(128) atomic_uint number;
} Word;

enum { BY_STORE, BY_PIPE, BY_SOCKET, BY_FILE, WAYS };

static const char *const names[] = {"control: a store, a load", "write, read of a pipe",
    "sendmsg, recvmsg of a socket", "pwrite, pread of a file"};

static Word words[WORDS], flag, met[2];
static int ends[2];
static int way, before, after;
static atomic_int is_over;
static unsigned long rounds, old;
static double seconds = 3.5;

static double now(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return time.tv_sec + time.tv_nsec / 1e9;
}

static inline __attribute__((always_inline)) void barrier(int is_there) {
    if (is_there) __asm__ volatile("dmb ish" ::: "memory");
}

static void fail(const char *what) {
    perror(what);
    exit(2);
}

static inline __attribute__((always_inline)) void sends(int how, unsigned round) {
    unsigned char byte = round;
    struct iovec vector = {&byte, 1};
    struct msghdr message = {.msg_iov = &vector, .msg_iovlen = 1};
    switch (how) {
    case BY_STORE: atomic_store_explicit(&flag.number, round, memory_order_relaxed); break;
    case BY_PIPE:
        if (write(ends[1], &byte, 1) != 1) fail("write");
        break;
    case BY_SOCKET:
        if (sendmsg(ends[1], &message, 0) != 1) fail("sendmsg");
        break;
    case BY_FILE:
        if (pwrite(ends[1], &byte, 1, 0) != 1) fail("pwrite");
        break;
    }
}

// Whether the byte of this round was there. The descriptors don't wait, so the thread runs all the time.
static inline __attribute__((always_inline)) int takes(int how, unsigned round) {
    unsigned char byte = round + 1;
    struct iovec vector = {&byte, 1};
    struct msghdr message = {.msg_iov = &vector, .msg_iovlen = 1};
    ssize_t size = 1;
    switch (how) {
    case BY_STORE: return atomic_load_explicit(&flag.number, memory_order_relaxed) == round;
    case BY_PIPE: size = read(ends[0], &byte, 1); break;
    case BY_SOCKET: size = recvmsg(ends[0], &message, 0); break;
    case BY_FILE: size = pread(ends[0], &byte, 1, 0); break;
    }
    if (size < 0 && errno != EAGAIN) fail("read");
    return size == 1 && byte == (unsigned char)round;
}

static inline __attribute__((always_inline)) void tell(int how, int first) {
    unsigned random = 12345;
    double end = now() + seconds;
    for (unsigned round = 1;; round++) {
        int is_last = round % 1024 == 0 && now() > end;
        if (is_last) atomic_store(&is_over, 1);
        atomic_store(&met[0].number, round);
        while (atomic_load(&met[1].number) < round) {
        }
        if (is_last) return;
        random = random * 1103515245 + 12345;
        for (volatile unsigned wait = (random >> 16) % 60; wait; wait--) {
        }
        for (int i = 0; i < WORDS; i++) atomic_store_explicit(&words[i].number, round, memory_order_relaxed);
        barrier(first);
        sends(how, round);
    }
}

static inline __attribute__((always_inline)) void hear(int how, int second) {
    for (unsigned round = 1;; round++) {
        // So the words are near this thread, and the other's stores take a while.
        for (int i = 0; i < WORDS; i++) (void)atomic_load_explicit(&words[i].number, memory_order_relaxed);
        atomic_store(&met[1].number, round);
        while (atomic_load(&met[0].number) < round) {
        }
        if (atomic_load(&is_over)) return;
        while (!takes(how, round)) {
        }
        barrier(second);
        unsigned different = 0;
        for (int i = WORDS - 1; i >= 0; i--) different |= atomic_load_explicit(&words[i].number, memory_order_relaxed) ^ round;
        old += different != 0;
        rounds++;
    }
}

// One copy of the loop for each way, so that no jump through a table comes between the accesses.
#define CASE(how) \
    case how: \
        if (is_hearer) after ? hear(how, 1) : hear(how, 0); \
        else before ? tell(how, 1) : tell(how, 0); \
        break;

static void *run(void *is_hearer) {
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
    switch (way) { CASE(BY_STORE) CASE(BY_PIPE) CASE(BY_SOCKET) CASE(BY_FILE) }
    return 0;
}

static void opens(void) {
    char name[] = "/tmp/effects.XXXXXX";
    if (way == BY_PIPE && pipe(ends)) fail("pipe");
    if (way == BY_SOCKET && socketpair(AF_UNIX, SOCK_STREAM, 0, ends)) fail("socketpair");
    if (way == BY_FILE) {
        ends[1] = mkstemp(name);
        ends[0] = open(name, O_RDONLY);
        if (ends[0] < 0 || ends[1] < 0 || pwrite(ends[1], "", 1, 0) != 1) fail("mkstemp");
        unlink(name);
    }
    if (way != BY_STORE && fcntl(ends[0], F_SETFL, O_NONBLOCK)) fail("fcntl");
}

int main(int count, char **arguments) {
    int is_wrong = 0;
    if (count > 1) seconds = atof(arguments[1]);
    printf("%-30s %26s %26s %26s %26s\n", "rounds with an old word", "no barrier", "before the first call", "after the second", "both");
    for (way = 0; way < WAYS; way++) {
        printf("%-30s", names[way]);
        for (int which = 0; which < 4; which++) {
            pthread_t other;
            before = which & 1;
            after = which >> 1;
            rounds = old = 0;
            memset(words, 0, sizeof words);
            memset(&flag, 0, sizeof flag);
            memset(met, 0, sizeof met);
            atomic_store(&is_over, 0);
            opens();
            if (pthread_create(&other, 0, run, words)) fail("pthread_create");
            run(0);
            pthread_join(other, 0);
            if (way != BY_STORE) {
                close(ends[0]);
                close(ends[1]);
            }
            printf(" %12lu of %10lu", old, rounds);
            fflush(stdout);
            if (which == 3 && old) is_wrong = 1;
            if (way == BY_STORE && which == 0 && !old) is_wrong = 1;
        }
        printf("\n");
    }
    printf(is_wrong ? "wrong\n" : "as expected\n");
    return is_wrong;
}
