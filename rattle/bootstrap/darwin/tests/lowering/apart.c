// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// For lowering-encodings.py: lets a program go on after a panic, by trying each call in a process of its own.

#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

// With a handler the system writes no report of a crash.
static void stop(int signal) { _exit(128 + signal); }

// Gives 1 in a new process, which says nothing about its panic, and 0 in this one, after that has ended.
int apart(void) {
  pid_t child = fork();
  if (child < 0) {
    perror("fork");
    exit(1);
  }
  if (child == 0) {
    signal(SIGILL, stop);
    signal(SIGTRAP, stop);
    dup2(open("/dev/null", O_WRONLY), 2);
    return 1;
  }
  int status;
  waitpid(child, &status, 0);
  // A panic is an undefined instruction, and an overflow a breakpoint.
  if (status != 0 && status != (128 + SIGILL) << 8 && status != (128 + SIGTRAP) << 8) {
    printf("status %d\n", status);
    fflush(stdout);
  }
  return 0;
}
