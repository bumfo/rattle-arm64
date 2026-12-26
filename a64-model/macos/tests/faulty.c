// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Whether `brk` and `udf`, which end a program at a stack overflow and a panic, still end it if its parent has
// blocked or ignored the signal. It prints a line for each case, and takes 3 seconds.

#include <signal.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int count, char **arguments) {
    if (count == 2) {
        if (arguments[1][0] == 'b') __asm__("brk #1");
        __asm__("udf #0");
    }
    static const struct { char *name; int signal; } faults[] = { { "brk", SIGTRAP }, { "udf", SIGILL } };
    static const char *ways[] = { "let in", "blocked", "ignored" };
    int wrong = 0;
    for (int i = 0; i < 6; i++) {
        int number = faults[i / 3].signal, status = 0, ended = 0;
        pid_t id = fork();
        if (id == 0) {
            sigset_t set;
            sigemptyset(&set), sigaddset(&set, number);
            if (i % 3 == 1) sigprocmask(SIG_BLOCK, &set, NULL);
            if (i % 3 == 2) signal(number, SIG_IGN);
            execl(arguments[0], arguments[0], faults[i / 3].name, NULL);
            _exit(99);
        }
        for (int j = 0; j < 70 && !(ended = waitpid(id, &status, WNOHANG) == id); j++) usleep(10000);
        if (!ended) kill(id, SIGKILL), waitpid(id, NULL, 0);
        int is_right = ended && WIFSIGNALED(status) && WTERMSIG(status) == number;
        printf("%s, signal %d %s: %s\n", faults[i / 3].name, number, ways[i % 3], is_right ? "ends by the signal" : ended ? "ends otherwise" : "runs on");
        wrong |= i % 3 == 0 && !is_right;
    }
    return wrong;
}
