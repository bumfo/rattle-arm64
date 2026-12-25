// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0
//
// Shows that close(2) frees its number before it returns: another thread gets that number while the
// `close` still waits. So the model lets a call change the descriptors in a step before its reply.
//
//     clang -Wall -o late late.c && ./late
//
// The last `close` of a terminal waits until somebody has read what was written to it.

#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <unistd.h>
#include <util.h>

static atomic_int is_back;
static int closed;

static void *closer(void *descriptor) {
    closed = close(*(int *)descriptor);
    atomic_store(&is_back, 1);
    return 0;
}

int main(void) {
    int reader, writer;
    char bytes[16];
    if (openpty(&reader, &writer, 0, 0, 0) || write(writer, "text", 4) != 4) {
        perror("openpty");
        return 2;
    }
    pthread_t thread;
    pthread_create(&thread, 0, closer, &writer);
    usleep(100000);
    int got = dup(reader), was_back = atomic_load(&is_back);
    ssize_t size = read(reader, bytes, sizeof bytes);
    pthread_join(thread, 0);
    printf("close(%d) gave %d. While it %s, dup gave %d. Then %zd bytes were read.\n", writer, closed,
           was_back ? "was back" : "still waited", got, size);
    return was_back || got != writer;
}
