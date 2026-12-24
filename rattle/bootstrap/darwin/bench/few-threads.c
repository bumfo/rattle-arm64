// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Lets at most THREADS_AT_ONCE threads of a program run at a time, by default 1, without changing the program.
// macOS has no way to give a process fewer cores.
//
//   clang -O2 -dynamiclib few-threads.c -o few-threads.dylib
//   THREADS_AT_ONCE=1 DYLD_INSERT_LIBRARIES=few-threads.dylib PROGRAM ..
//
// While fewer run, a new thread starts as usual. Otherwise it runs to its end before the call that starts it returns,
// so it takes the place of the thread that calls. With 1, the program's threads run one after the other.
// This is right only for a program whose threads never wait for what the thread that started them does later, such as
// one that only forks and joins. Rattle's threads (start.c) and Rust's both come from pthread_create.

#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>

struct thread {
    void *(*work)(void *);
    void *argument;
    dispatch_semaphore_t is_done;
};

static atomic_int free_places;

__attribute__((constructor)) static void count_places(void) {
    const char *count = getenv("THREADS_AT_ONCE");
    free_places = count ? atoi(count) - 1 : 0;
}

static void *run_beside(void *it) {
    struct thread thread = *(struct thread *)it;
    free(it);
    void *result = thread.work(thread.argument);
    atomic_fetch_add(&free_places, 1);
    return result;
}

static void *run_instead(void *it) {
    struct thread *thread = it;
    void *result = thread->work(thread->argument);
    dispatch_semaphore_signal(thread->is_done);
    return result;
}

static int create(pthread_t *id, const pthread_attr_t *attributes, void *(*work)(void *), void *argument) {
    if (atomic_fetch_sub(&free_places, 1) > 0) {
        struct thread *thread = malloc(sizeof *thread);
        if (thread == NULL) {
            abort();
        }
        *thread = (struct thread){ work, argument, NULL };
        int refused = pthread_create(id, attributes, run_beside, thread);
        if (refused) {
            free(thread);
            atomic_fetch_add(&free_places, 1);
        }
        return refused;
    }
    atomic_fetch_add(&free_places, 1);
    struct thread thread = { work, argument, dispatch_semaphore_create(0) };
    int refused = pthread_create(id, attributes, run_instead, &thread);
    if (!refused) {
        dispatch_semaphore_wait(thread.is_done, DISPATCH_TIME_FOREVER);
    }
    dispatch_release(thread.is_done);
    return refused;
}

__attribute__((used, section("__DATA,__interpose"))) static const struct {
    const void *new, *old;
} interposed = { (const void *)create, (const void *)pthread_create };
