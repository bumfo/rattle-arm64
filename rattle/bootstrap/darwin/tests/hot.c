// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// hot.py loads this into a program. It writes where the program's running threads are, some thousand times a second, to the
// file that HOT_SAMPLES names: the address of the program's header, the number of samples, and the samples.

#include <fcntl.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <mach/mach.h>
#include <pthread.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

enum { MOST_SAMPLES = 1 << 22, PAUSE_MICROSECONDS = 150 };

static unsigned long *file_words;

static void note(thread_act_t thread) {
  thread_basic_info_data_t info;
  mach_msg_type_number_t size = THREAD_BASIC_INFO_COUNT;
  if (thread_info(thread, THREAD_BASIC_INFO, (thread_info_t)&info, &size) || info.run_state != TH_STATE_RUNNING) return;
  arm_thread_state64_t state;
  size = ARM_THREAD_STATE64_COUNT;
  if (thread_get_state(thread, ARM_THREAD_STATE64, (thread_state_t)&state, &size)) return;
  if (file_words[1] < MOST_SAMPLES) file_words[2 + file_words[1]++] = state.__pc;
}

static void *watch(void *unused) {
  mach_port_t own = mach_thread_self(), task = mach_task_self();
  for (;;) {
    usleep(PAUSE_MICROSECONDS);
    thread_act_array_t threads;
    mach_msg_type_number_t count;
    if (task_threads(task, &threads, &count)) continue;
    for (unsigned i = 0; i < count; i++) {
      if (threads[i] != own) note(threads[i]);
      mach_port_deallocate(task, threads[i]);
    }
    vm_deallocate(task, (vm_address_t)threads, count * sizeof *threads);
  }
}

__attribute__((constructor)) static void start(void) {
  const char *name = getenv("HOT_SAMPLES");
  if (!name) return;
  size_t size = sizeof *file_words * (MOST_SAMPLES + 2);
  int file = open(name, O_RDWR | O_CREAT | O_TRUNC, 0644);
  if (file < 0 || ftruncate(file, size)) return;
  file_words = mmap(0, size, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
  close(file);
  if (file_words == MAP_FAILED) return;
  for (unsigned i = 0; i < _dyld_image_count(); i++)
    if (_dyld_get_image_header(i)->filetype == MH_EXECUTE) file_words[0] = (unsigned long)_dyld_get_image_header(i);
  // The programs that it starts are not looked at.
  unsetenv("DYLD_INSERT_LIBRARIES");
  pthread_t thread;
  pthread_create(&thread, 0, watch, 0);
}
