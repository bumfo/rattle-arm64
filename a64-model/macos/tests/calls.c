// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Calls the functions of libSystem that MacOS.Function lists, in ordinary and in failing ways, and
// prints what each call was given and gave. check.py compares that with the contracts.
//
// A line is a JSON object. One with "call" has a call: the registers x0 to x7, what is on the stack, the
// memory that the call may use, and the same afterwards. If the outside answers the call, "arguments"
// has what the arguments are meant to be. One with "holds" has a property that isn't about one call. It
// writes nothing outside the new folder that its argument names, and uses at most 9 threads.

#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <os/os_sync_wait_on_address.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <sys/uio.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

ssize_t __getdirentries64(int, void *, size_t, long *);

// ---- One call, with all registers under control

struct state {
    uint64_t x[8];         // 0: arguments, and x0 afterwards
    uint64_t on_stack;     // 64: at `sp`
    uint64_t function;     // 72
    uint64_t sp;           // 80: the stack to call it on
    uint64_t kept[11];     // 88: x19 to x29
    uint64_t vectors[8];   // 176: d8 to d15
    uint64_t sp_after;     // 240
    uint64_t fpcr;         // 248
};

void call_with_state(struct state *it);

__asm__(
    ".text\n.p2align 2\n.globl _call_with_state\n_call_with_state:\n"
    "stp x29, x30, [sp, #-176]!\n"
    "stp x19, x20, [sp, #16]\nstp x21, x22, [sp, #32]\nstp x23, x24, [sp, #48]\nstp x25, x26, [sp, #64]\n"
    "stp x27, x28, [sp, #80]\nstp d8, d9, [sp, #96]\nstp d10, d11, [sp, #112]\nstp d12, d13, [sp, #128]\n"
    "stp d14, d15, [sp, #144]\n"
    // The other stack has this one's address and the state's, above the argument on it.
    "ldr x9, [x0, #80]\nmov x10, sp\nstp x10, x0, [x9, #16]\n"
    "ldr x10, [x0, #64]\nstr x10, [x9]\nmov sp, x9\n"
    "ldp x19, x20, [x0, #88]\nldp x21, x22, [x0, #104]\nldp x23, x24, [x0, #120]\nldp x25, x26, [x0, #136]\n"
    "ldp x27, x28, [x0, #152]\nldr x29, [x0, #168]\n"
    "ldp d8, d9, [x0, #176]\nldp d10, d11, [x0, #192]\nldp d12, d13, [x0, #208]\nldp d14, d15, [x0, #224]\n"
    "ldr x16, [x0, #72]\n"
    "ldp x6, x7, [x0, #48]\nldp x4, x5, [x0, #32]\nldp x2, x3, [x0, #16]\nldp x0, x1, [x0]\n"
    "blr x16\n"
    // `sp` should be as it was. If it isn't, this most likely crashes, and that's seen too.
    "mov x9, sp\nldr x10, [x9, #24]\n"
    "stp x0, x1, [x10]\nstr x9, [x10, #240]\n"
    "stp x19, x20, [x10, #88]\nstp x21, x22, [x10, #104]\nstp x23, x24, [x10, #120]\n"
    "stp x25, x26, [x10, #136]\nstp x27, x28, [x10, #152]\nstr x29, [x10, #168]\n"
    "stp d8, d9, [x10, #176]\nstp d10, d11, [x10, #192]\nstp d12, d13, [x10, #208]\nstp d14, d15, [x10, #224]\n"
    "mrs x11, fpcr\nstr x11, [x10, #248]\n"
    "ldr x9, [x9, #16]\nmov sp, x9\n"
    "ldp x19, x20, [sp, #16]\nldp x21, x22, [sp, #32]\nldp x23, x24, [sp, #48]\nldp x25, x26, [sp, #64]\n"
    "ldp x27, x28, [sp, #80]\nldp d8, d9, [sp, #96]\nldp d10, d11, [sp, #112]\nldp d12, d13, [sp, #128]\n"
    "ldp d14, d15, [sp, #144]\n"
    "ldp x29, x30, [sp], #176\nret\n");

enum { STACK = 1 << 20, ROOM = 64 << 10 };

static uint8_t *stack_of_calls;
static int calls, failures;

static void property(const char *name, int holds, const char *format, ...) __attribute__((format(printf, 3, 4)));
static void property(const char *name, int holds, const char *format, ...) {
    char text[512];
    va_list list;
    va_start(list, format);
    vsnprintf(text, sizeof text, format, list);
    va_end(list);
    printf("{\"holds\": %s, \"property\": \"%s\", \"seen\": \"%s\"}\n", holds ? "true" : "false", name, text);
    failures += !holds;
}

// A sandbox may refuse what the test needs to prepare a call.
static void skipped(const char *what) {
    printf("{\"skipped\": \"%s\", \"errno\": %d}\n", what, errno);
}

// Calls it, and says how far below `sp` it wrote. `errno` is 0 before.
static uint64_t call(void *function, const uint64_t x[8], uint64_t on_stack, int *error, long *used, int *keeps) {
    struct state it;
    memset(&it, 0, sizeof it);
    memcpy(it.x, x, sizeof it.x);
    for (int i = 0; i < 11; i++) it.kept[i] = 0x1111111111111111ull * (unsigned)(i + 1);
    for (int i = 0; i < 8; i++) it.vectors[i] = 0x0102030405060708ull * (unsigned)(i + 1);
    struct state before = it;
    memset(stack_of_calls, 0xa5, STACK);
    before.sp = it.sp = (uint64_t)(stack_of_calls + STACK - 64);
    it.function = (uint64_t)function;
    it.on_stack = on_stack;
    errno = 0;
    call_with_state(&it);
    *error = errno;
    long low = 0;
    while (stack_of_calls[low] == 0xa5) low++;
    *used = STACK - 64 - low;
    *keeps = memcmp(before.kept, it.kept, sizeof it.kept) == 0
        && memcmp(before.vectors, it.vectors, sizeof it.vectors) == 0 && it.sp_after == before.sp && it.fpcr == 0;
    calls++;
    return it.x[0];
}

// ---- The memory of a call

enum { GUARD = 16, AREAS = 2100 };

struct area { uint8_t *start; long size; uint8_t *before; };

static struct area areas[AREAS];
static int area_count;

// A call may use these bytes. The ones after them are recorded too, and it shouldn't change those.
static void area(const void *start, long size) {
    if (area_count < AREAS) areas[area_count++] = (struct area){ (uint8_t *)start, size + GUARD, NULL };
}

static int by_start(const void *a, const void *b) {
    const uint8_t *x = ((const struct area *)a)->start, *y = ((const struct area *)b)->start;
    return (x > y) - (x < y);
}

static void print_bytes(const void *start, long size) {
    printf("[");
    for (long i = 0; i < size; i++) printf(i ? ",%d" : "%d", ((const uint8_t *)start)[i]);
    printf("]");
}

// Joins those that overlap, and keeps what they hold.
static void take_areas(void) {
    qsort(areas, (size_t)area_count, sizeof areas[0], by_start);
    int kept = 0;
    for (int i = 0; i < area_count; i++) {
        struct area it = areas[i];
        if (kept > 0 && it.start <= areas[kept - 1].start + areas[kept - 1].size) {
            long end = it.start + it.size - areas[kept - 1].start;
            if (end > areas[kept - 1].size) areas[kept - 1].size = end;
        } else areas[kept++] = it;
    }
    area_count = kept;
    for (int i = 0; i < kept; i++) {
        areas[i].before = malloc((size_t)areas[i].size);
        memcpy(areas[i].before, areas[i].start, (size_t)areas[i].size);
    }
}

static void print_areas(void) {
    printf(",\"memory\":[");
    for (int i = 0; i < area_count; i++) {
        printf("%s{\"start\":%llu,\"before\":", i ? "," : "", (uint64_t)areas[i].start);
        print_bytes(areas[i].before, areas[i].size);
        if (memcmp(areas[i].before, areas[i].start, (size_t)areas[i].size)) printf(",\"after\":"), print_bytes(areas[i].start, areas[i].size);
        printf("}");
        free(areas[i].before);
    }
    printf("]");
    area_count = 0;
}

static void print_registers(const uint64_t x[8], uint64_t on_stack) {
    printf(",\"x\":[");
    for (int i = 0; i < 8; i++) printf(i ? ",%llu" : "%llu", x[i]);
    printf("],\"stack\":%llu", on_stack);
}

// ---- Calls that the outside answers

enum kind { VALUE, NOTHING, STRING, INPUT, OUTPUT, UPDATE, INPUTS, OUTPUTS };

struct arg {
    enum kind kind;
    uint64_t value;       // as it goes in the register, or on the stack
    void *start;          // of a buffer or list
    long size;            // of it, or the length of a list
};

#define V(it) ((struct arg){ .kind = VALUE, .value = (uint64_t)(it) })
#define N() ((struct arg){ .kind = NOTHING })
#define S(it) ((struct arg){ .kind = STRING, .start = (void *)(it), .size = (long)strlen(it) })
#define I(it, bytes) ((struct arg){ .kind = INPUT, .start = (void *)(it), .size = (long)(bytes) })
#define O(it, bytes) ((struct arg){ .kind = OUTPUT, .start = (void *)(it), .size = (long)(bytes) })
#define U(it, bytes) ((struct arg){ .kind = UPDATE, .start = (void *)(it), .size = (long)(bytes) })
#define IS(it, length) ((struct arg){ .kind = INPUTS, .start = (void *)(it), .size = (long)(length) })
#define OS(it, length) ((struct arg){ .kind = OUTPUTS, .start = (void *)(it), .size = (long)(length) })

static void print_list(const struct iovec *list, long length, int as_sizes) {
    printf("[");
    for (long i = 0; i < length; i++) {
        if (i) printf(",");
        if (as_sizes) printf("%zu", list[i].iov_len);
        else print_bytes(list[i].iov_base, (long)list[i].iov_len);
    }
    printf("]");
}

// The arguments that aren't an `int`.
static const struct { const char *name; int first, second; } longs[] = {
    { "read", 2, 2 }, { "write", 2, 2 }, { "pread", 2, 3 }, { "pwrite", 2, 3 }, { "preadv", 3, 3 }, { "pwritev", 3, 3 },
    { "ftruncate", 1, 1 }, { "lseek", 1, 1 }, { "readlink", 2, 2 }, { "getcwd", 1, 1 }, { "getentropy", 1, 1 },
    { "__getdirentries64", 2, 2 },
};

static int is_long(const char *name, int argument) {
    for (unsigned i = 0; i < sizeof longs / sizeof longs[0]; i++)
        if (strcmp(longs[i].name, name) == 0) return argument == longs[i].first || argument == longs[i].second;
    return 0;
}

static void area_of(const struct arg *it) {
    if (it->kind == VALUE || it->kind == NOTHING) return;
    if (it->kind != INPUTS && it->kind != OUTPUTS) { area(it->start, it->size + (it->kind == STRING)); return; }
    const struct iovec *list = it->start;
    if (it->size) area(list, it->size * 16);
    for (long i = 0; i < it->size; i++)
        if (list[i].iov_len) area(list[i].iov_base, (long)list[i].iov_len);
}

static void print_arg(const struct arg *it, int as_long) {
    switch (it->kind) {
    case VALUE: printf("{\"value\":%llu}", as_long ? it->value : it->value & 0xffffffff); break;
    case NOTHING: printf("{\"null\":0}"); break;
    case STRING: printf("{\"string\":"), print_bytes(it->start, it->size), printf("}"); break;
    case INPUT: printf("{\"input\":"), print_bytes(it->start, it->size), printf("}"); break;
    case OUTPUT: printf("{\"output\":%ld}", it->size); break;
    case UPDATE: printf("{\"update\":"), print_bytes(it->start, it->size), printf("}"); break;
    case INPUTS: printf("{\"inputs\":"), print_list(it->start, it->size, 0), printf("}"); break;
    case OUTPUTS: printf("{\"outputs\":"), print_list(it->start, it->size, 1), printf("}"); break;
    }
}

static uint64_t word_for(const struct arg *it) {
    return it->kind == VALUE ? it->value : it->kind == NOTHING ? 0 : (uint64_t)it->start;
}

// `words` are the registers, if they aren't the arguments in order. `stacked` is the number of an argument on the
// stack, or 0.
static uint64_t record_call(const char *name, void *function, const struct arg *args, int count, int stacked,
        const uint64_t *words) {
    uint64_t x[8] = { 0 }, on_stack = 0;
    printf("{\"call\":\"%s\",\"arguments\":[", name);
    for (int i = 0; i < count; i++) {
        if (i) printf(",");
        print_arg(&args[i], is_long(name, i));
        area_of(&args[i]);
        if (stacked && i == stacked) on_stack = word_for(&args[i]);
        else if (!words) x[i] = word_for(&args[i]);
    }
    printf("]");
    if (words) memcpy(x, words, sizeof x);
    print_registers(x, on_stack);
    fflush(stdout);
    take_areas();
    int error, keeps;
    long used;
    uint64_t result = call(function, x, on_stack, &error, &used, &keeps);
    printf(",\"result\":%llu,\"error\":%d,\"outputs\":[", result, error);
    int is_first = 1;
    for (int i = 0; i < count; i++) {
        const struct arg *it = &args[i];
        if (it->kind == OUTPUT || it->kind == UPDATE) {
            if (!is_first) printf(",");
            is_first = 0;
            print_bytes(it->start, it->size);
        } else if (it->kind == OUTPUTS) {
            for (long j = 0; j < it->size; j++) {
                const struct iovec *item = (struct iovec *)it->start + j;
                if (!is_first) printf(",");
                is_first = 0;
                print_bytes(item->iov_base, (long)item->iov_len);
            }
        }
    }
    printf("]");
    print_areas();
    printf(",\"keeps\":%s,\"used\":%ld}\n", keeps ? "true" : "false", used);
    failures += !(keeps && used <= ROOM);
    errno = error;
    return result;
}

#define COUNT(...) (int)(sizeof((struct arg[]){ __VA_ARGS__ }) / sizeof(struct arg))
#define CALL(f, ...) record_call(#f, (void *)f, (struct arg[]){ __VA_ARGS__ }, COUNT(__VA_ARGS__), 0, NULL)
#define CALL0(f) record_call(#f, (void *)f, NULL, 0, 0, NULL)
// The last of the arguments is a variable one.
#define CALL_STACKED(f, ...) \
    record_call(#f, (void *)f, (struct arg[]){ __VA_ARGS__ }, COUNT(__VA_ARGS__), COUNT(__VA_ARGS__) - 1, NULL)

// An empty buffer in a list is at address 1, as in our programs.
static uint8_t buffer[4096], other[4096], small[64];

static void fresh(void) {
    memset(buffer, 0x5a, sizeof buffer);
    memset(other, 0x5b, sizeof other);
    memset(small, 0x5c, sizeof small);
}

static void message(const char *name, void *function, int socket, int flags, struct sockaddr_un *address,
        uint32_t address_size, struct iovec *list, int length) {
    struct { void *name; uint32_t name_size, gap1; void *list; uint32_t count, gap2; void *control; uint32_t control_size, flags; } header =
        { address, address_size, 0x11223344, list, (uint32_t)length, 0x55667788, NULL, 0, 0x99aabbcc };
    _Static_assert(sizeof header == sizeof(struct msghdr) && sizeof header == 48, "struct msghdr");
    int fills = function == (void *)recvmsg;
    struct arg there = fills ? O(address, address_size) : I(address, address_size);
    struct arg args[] = { V((uint32_t)socket), V(flags), fills ? OS(list, length) : IS(list, length), address ? there : N(),
        O(&header.name_size, 8), O(&header.count, 8), O(&header.control_size, 8) };
    area(&header, sizeof header);
    uint64_t words[8] = { (uint64_t)socket, (uint64_t)&header, (uint64_t)flags };
    record_call(name, function, args, fills ? 7 : 4, 0, words);
    property(fills ? "recvmsg leaves the header's gaps and pointers" : "sendmsg leaves the header",
        header.gap1 == 0x11223344 && header.gap2 == 0x55667788 && header.name == address && header.list == list
            && header.count == (uint32_t)length && header.control == NULL && (fills || header.flags == 0x99aabbcc),
        "gaps %#x and %#x, count %u, flags %#x", header.gap1, header.gap2, header.count, header.flags);
}

static void files(void) {
    fresh();
    int f = (int)CALL_STACKED(openat, V(AT_FDCWD), S("one"), V(O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC), V(0640));
    CALL_STACKED(openat, V(AT_FDCWD), S("one"), V(O_RDWR | O_CREAT | O_EXCL), V(0640));  // exists
    CALL(openat, V(AT_FDCWD), S("none"), V(O_RDONLY), N());
    CALL(openat, V(AT_FDCWD), S("one/two"), V(O_RDONLY), N());
    CALL(openat, V(99), S("one"), V(O_RDONLY), N());
    char far[1100];
    memset(far, 'a', sizeof far), far[sizeof far - 1] = 0;
    CALL(openat, V(AT_FDCWD), S(far), V(O_RDONLY), N());
    far[300] = 0;
    CALL(openat, V(AT_FDCWD), S(far), V(O_RDONLY), N());
    CALL(openat, V(AT_FDCWD), S(""), V(O_RDONLY), N());

    CALL(write, V(f), I("hello, world", 12), V(12));
    CALL(write, V(f), I("", 0), V(0));
    CALL(write, V(99), I("abc", 3), V(3));
    CALL(write, V(0x100000000ull | (unsigned)f), I("abc", 3), V(3));  // the upper half doesn't count
    CALL(pwrite, V(f), I("HELLO", 5), V(5), V(0));
    CALL(pwrite, V(f), I("HELLO", 5), V(5), V(-1));
    CALL(pwrite, V(99), I("HELLO", 5), V(5), V(0));
    struct iovec sent[] = { { "ab", 2 }, { (void *)1, 0 }, { "cdefg", 5 } };
    CALL(writev, V(f), IS(sent, 3), V(3));
    CALL(writev, V(99), IS(sent, 3), V(3));
    CALL(writev, V(f), IS(sent, 0), V(0));
    CALL(pwritev, V(f), IS(sent, 3), V(3), V(2));
    CALL(pwritev, V(f), IS(sent, 3), V(3), V(-1));
    CALL(pwritev, V(f), IS(sent, 3), V(3), V(-5));

    CALL(lseek, V(f), V(0), V(SEEK_SET));
    CALL(lseek, V(f), V(-1), V(SEEK_SET));
    CALL(lseek, V(f), V(4), V(SEEK_CUR));
    CALL(lseek, V(f), V(0), V(77));
    CALL(lseek, V(99), V(0), V(SEEK_SET));
    CALL(lseek, V(f), V(1ull << 40), V(SEEK_SET));
    CALL(lseek, V(f), V(0), V(SEEK_SET));

    fresh(), CALL(read, V(f), O(buffer, 8), V(8));
    fresh(), CALL(read, V(f), O(buffer, 100), V(100));
    fresh(), CALL(read, V(f), O(buffer, 100), V(100));  // the end
    CALL(read, V(f), O(buffer, 0), V(0));
    CALL(read, V(99), O(buffer, 10), V(10));
    int folder = open(".", O_RDONLY | O_CLOEXEC);
    fresh(), CALL(read, V(folder), O(buffer, 10), V(10));
    fresh(), CALL(pread, V(f), O(buffer, 5), V(5), V(3));
    fresh(), CALL(pread, V(f), O(buffer, 5), V(5), V(1000));
    fresh(), CALL(pread, V(f), O(buffer, 5), V(5), V(-1));
    fresh();
    struct iovec filled[] = { { buffer, 4 }, { (void *)1, 0 }, { buffer + 200, 7 }, { other, 60 } };
    lseek(f, 0, SEEK_SET);
    CALL(readv, V(f), OS(filled, 4), V(4));
    CALL(readv, V(f), OS(filled, 4), V(4));
    CALL(readv, V(99), OS(filled, 4), V(4));
    CALL(readv, V(f), OS(filled, 0), V(0));
    fresh(), CALL(preadv, V(f), OS(filled, 3), V(3), V(1));
    CALL(preadv, V(f), OS(filled, 3), V(3), V(-1));
    CALL(preadv, V(f), OS(filled, 3), V(3), V(500));
    // A list that is too long isn't read, and shows as an empty one.
    static struct iovec many[1025];
    record_call("writev", (void *)writev, (struct arg[]){ V(f), IS(many, 0), V(1025) }, 3, 0,
        (uint64_t[8]){ (uint64_t)f, (uint64_t)many, 1025 });
    record_call("readv", (void *)readv, (struct arg[]){ V(f), OS(many, 0), V(0xffffffff) }, 3, 0,
        (uint64_t[8]){ (uint64_t)f, (uint64_t)many, 0xffffffff });
    record_call("writev", (void *)writev, (struct arg[]){ V(f), IS(many, 0), V(1025) }, 3, 0,
        (uint64_t[8]){ (uint64_t)f, 0x10, 1025 });
    for (int i = 0; i < 1024; i++) many[i] = i % 300 == 0 ? (struct iovec){ "x", 1 } : (struct iovec){ (void *)1, 0 };
    CALL(writev, V(f), IS(many, 1024), V(1024));

    fresh(), CALL(fstat, V(f), O(buffer, 144));
    fresh(), CALL(fstat, V(99), O(buffer, 144));
    fresh(), CALL(fstatat, V(AT_FDCWD), S("one"), O(buffer, 144), V(0));
    fresh(), CALL(fstatat, V(AT_FDCWD), S("none"), O(buffer, 144), V(AT_SYMLINK_NOFOLLOW));
    fresh(), CALL(fstatat, V(AT_FDCWD), S("one"), O(buffer, 144), V(0x7fff0000));
    CALL(fsync, V(f)), CALL(fsync, V(99));
    CALL(ftruncate, V(f), V(6)), CALL(ftruncate, V(f), V(-1)), CALL(ftruncate, V(99), V(1)), CALL(ftruncate, V(folder), V(1));

    CALL(fcntl, V(f), V(F_GETFD), N()), CALL(fcntl, V(f), V(F_GETFL), N()), CALL(fcntl, V(99), V(F_GETFD), N());
    CALL_STACKED(fcntl, V(f), V(F_SETFD), V(FD_CLOEXEC));
    CALL_STACKED(fcntl, V(f), V(F_SETFL), V(O_APPEND));
    CALL(fcntl, V(f), V(F_GETFL), N());
    CALL(fcntl, V(f), V(F_FULLFSYNC), N());
    int second = (int)CALL_STACKED(fcntl, V(f), V(F_DUPFD_CLOEXEC), V(20));
    property("fcntl gives a new descriptor", second >= 20 && second != f, "%d", second);
    CALL_STACKED(fcntl, V(f), V(F_DUPFD_CLOEXEC), V(-1));
    CALL_STACKED(fcntl, V(99), V(F_DUPFD_CLOEXEC), V(0));
    CALL(close, V(second)), CALL(close, V(second)), CALL(close, V(99)), CALL(close, V(-1));

    CALL(flock, V(f), V(LOCK_EX | LOCK_NB));
    int third = open("one", O_RDONLY);
    CALL(flock, V(third), V(LOCK_EX | LOCK_NB)), CALL(flock, V(f), V(LOCK_UN)), CALL(flock, V(99), V(LOCK_SH));
    CALL(fchmod, V(f), V(0600)), CALL(fchmod, V(99), V(0600));
    CALL(chmod, S("one"), V(0644)), CALL(chmod, S("none"), V(0644));
    CALL(fchown, V(f), V(-1), V(-1)), CALL(fchown, V(99), V(-1), V(-1)), CALL(fchown, V(f), V(0), V(0));
    CALL(chown, S("one"), V(-1), V(-1)), CALL(chown, S("none"), V(-1), V(-1)), CALL(lchown, S("one"), V(-1), V(-1));
    CALL(lchown, S("none"), V(-1), V(-1));
    struct timespec times[2] = { { 1000, 5 }, { 2000, 7 } };
    CALL(futimens, V(f), I(times, 32)), CALL(futimens, V(f), N()), CALL(futimens, V(99), I(times, 32));
    times[0].tv_nsec = 1 << 30;
    CALL(futimens, V(f), I(times, 32));

    CALL(symlink, S("one"), S("link")), CALL(symlink, S("one"), S("link"));
    fresh(), CALL(readlink, S("link"), O(buffer, 100), V(100));
    fresh(), CALL(readlink, S("link"), O(buffer, 2), V(2));
    fresh(), CALL(readlink, S("one"), O(buffer, 100), V(100)), CALL(readlink, S("link"), O(buffer, 0), V(0));
    CALL(linkat, V(AT_FDCWD), S("one"), V(AT_FDCWD), S("two"), V(0)), CALL(linkat, V(AT_FDCWD), S("one"), V(AT_FDCWD), S("two"), V(0));
    CALL(renameat, V(AT_FDCWD), S("two"), V(folder), S("three")), CALL(renameat, V(AT_FDCWD), S("two"), V(folder), S("three"));
    CALL(mkdirat, V(AT_FDCWD), S("sub"), V(0700)), CALL(mkdirat, V(AT_FDCWD), S("sub"), V(0700));
    CALL(chdir, S("sub"));
    fresh(), CALL(getcwd, O(buffer, 1024), V(1024));
    fresh(), CALL(getcwd, O(buffer, 5), V(5));
    fresh(), CALL(getcwd, O(buffer, 0), V(0));
    CALL(chdir, S("..")), CALL(chdir, S("none"));
    CALL(unlinkat, V(AT_FDCWD), S("sub"), V(0)), CALL(unlinkat, V(AT_FDCWD), S("sub"), V(AT_REMOVEDIR));
    CALL(mkdirat, V(AT_FDCWD), S("sub"), V(0700)), CALL(rmdir, S("sub")), CALL(rmdir, S("sub")), CALL(rmdir, S("one"));

    // Small buffers have to be asked for anew until the folder ends.
    fresh();
    for (int i = 0; i < 4; i++) CALL(__getdirentries64, V(folder), O(buffer, 1024), V(1024), O(small, 8));
    CALL(__getdirentries64, V(folder), O(buffer, 8), V(8), O(small, 8));
    CALL(__getdirentries64, V(f), O(buffer, 1024), V(1024), O(small, 8)), CALL(__getdirentries64, V(99), O(buffer, 1024), V(1024), O(small, 8));
    CALL(isatty, V(f)), CALL(isatty, V(99));
    int terminal = open("/dev/ptmx", O_RDWR | O_NOCTTY);
    if (terminal >= 0) CALL(isatty, V(terminal)), close(terminal);
    else skipped("isatty of a terminal");
    CALL(unlinkat, V(AT_FDCWD), S("one"), V(0)), CALL(unlinkat, V(AT_FDCWD), S("one"), V(0));
    unlink("three"), unlink("link");
    close(third), close(folder), close(f);
}

static void pipes_and_messages(void) {
    fresh();
    CALL(pipe, O(small, 8));
    int ends[2];
    memcpy(ends, small, 8);
    property("pipe gives two new descriptors", ends[0] != ends[1] && ends[0] > 2 && ends[1] > 2, "%d and %d", ends[0], ends[1]);
    CALL(write, V(ends[1]), I("through", 7), V(7));
    fresh(), CALL(read, V(ends[0]), O(buffer, 100), V(100));
    fcntl(ends[0], F_SETFL, O_NONBLOCK);
    CALL(read, V(ends[0]), O(buffer, 100), V(100));  // empty
    CALL(lseek, V(ends[0]), V(0), V(SEEK_SET));
    close(ends[0]);
    CALL(write, V(ends[1]), I("nobody", 6), V(6));  // EPIPE, since SIGPIPE is ignored
    close(ends[1]);

    int pair[2];
    if (socketpair(AF_UNIX, SOCK_DGRAM, 0, pair)) { skipped("all messages"); return; }
    struct iovec sent[] = { { "one ", 4 }, { "message", 7 } }, filled[] = { { buffer, 5 }, { other, 20 } };
    message("sendmsg", (void *)sendmsg, pair[0], 0, NULL, 0, sent, 2);
    fresh(), message("recvmsg", (void *)recvmsg, pair[1], 0, NULL, 0, filled, 2);
    fresh(), message("recvmsg", (void *)recvmsg, pair[1], MSG_DONTWAIT, NULL, 0, filled, 2);  // none is there
    message("sendmsg", (void *)sendmsg, 99, 0, NULL, 0, sent, 2);
    message("sendmsg", (void *)sendmsg, pair[0], MSG_NOSIGNAL, NULL, 0, sent, 2);
    fresh(), message("recvmsg", (void *)recvmsg, pair[1], MSG_PEEK | MSG_DONTWAIT, NULL, 0, filled, 2);
    fresh(), message("recvmsg", (void *)recvmsg, pair[1], MSG_WAITALL, NULL, 0, filled, 1);  // the rest is lost
    close(pair[0]), close(pair[1]);

    // With addresses, between two sockets in the folder.
    int a = socket(AF_UNIX, SOCK_DGRAM, 0), b = socket(AF_UNIX, SOCK_DGRAM, 0);
    struct sockaddr_un at_a = { sizeof at_a, AF_UNIX, "a" }, at_b = { sizeof at_b, AF_UNIX, "b" }, from;
    if (bind(a, (void *)&at_a, sizeof at_a) || bind(b, (void *)&at_b, sizeof at_b)) {
        skipped("messages with addresses");
        close(a), close(b), unlink("a"), unlink("b");
        return;
    }
    message("sendmsg", (void *)sendmsg, a, 0, &at_b, sizeof at_b, sent, 2);
    fresh(), memset(&from, 0x5d, sizeof from);
    message("recvmsg", (void *)recvmsg, b, 0, &from, sizeof from, filled, 2);
    message("sendmsg", (void *)sendmsg, a, 0, &at_b, sizeof at_b, sent, 1);
    memset(&from, 0x5d, sizeof from);
    message("recvmsg", (void *)recvmsg, b, 0, &from, 4, filled, 2);  // too small for the address
    close(a), close(b), unlink("a"), unlink("b");
}

static void other_calls(void) {
    fresh(), CALL(clock_gettime, V(CLOCK_REALTIME), O(small, 16));
    fresh(), CALL(clock_gettime, V(CLOCK_MONOTONIC), O(small, 16));
    fresh(), CALL(clock_gettime, V(CLOCK_UPTIME_RAW), O(small, 16));
    fresh(), CALL(clock_gettime, V(1234), O(small, 16));
    struct timespec shortly = { 0, 1000000 }, wrong = { 0, -5 };
    fresh(), CALL(nanosleep, I(&shortly, 16), O(small, 16)), CALL(nanosleep, I(&shortly, 16), N());
    CALL(nanosleep, I(&wrong, 16), O(small, 16));
    fresh(), CALL(getentropy, O(buffer, 256), V(256)), CALL(getentropy, O(buffer, 257), V(257)), CALL(getentropy, O(buffer, 0), V(0));
    CALL(sysconf, V(_SC_NPROCESSORS_ONLN)), CALL(sysconf, V(_SC_PAGESIZE)), CALL(sysconf, V(-7)), CALL(sysconf, V(_SC_STREAM_MAX));
    CALL0(getpid), CALL0(getuid);
    property("getpid's result is this process", (int)getpid() > 0, "positive");
    fresh();
    uint32_t size = 1024;
    CALL(_NSGetExecutablePath, O(buffer, 1024), U(&size, 4));
    size = 3;
    fresh(), CALL(_NSGetExecutablePath, O(buffer, 3), U(&size, 4));
    property("_NSGetExecutablePath says what it needs", size > 3 && size < 1024, "%u", size);
}

// ---- Calls that the model answers

// What the model has to know for such a call.
static struct { const void *attribute; int is_detached, has_sleeper; } known;

static uint64_t own_call(const char *name, void *function, const uint64_t x[8], int *error) {
    int keeps;
    long used;
    uint8_t attribute[64];
    if (known.attribute) memcpy(attribute, known.attribute, 64);
    printf("{\"call\":\"%s\"", name);
    print_registers(x, 0);
    fflush(stdout);
    take_areas();
    uint64_t result = call(function, x, 0, error, &used, &keeps);
    printf(",\"result\":%llu,\"error\":%d,\"errno_at\":%llu,\"has_sleeper\":%s", result, *error, (uint64_t)&errno, known.has_sleeper ? "true" : "false");
    if (known.attribute) {
        printf(",\"attribute\":{\"start\":%llu,\"bytes\":", (uint64_t)known.attribute);
        print_bytes(attribute, 64);
        printf(",\"is_detached\":%s}", known.is_detached ? "true" : "false");
    }
    print_areas();
    printf(",\"keeps\":%s,\"used\":%ld}\n", keeps ? "true" : "false", used);
    failures += !(keeps && used <= ROOM);
    memset(&known, 0, sizeof known);
    return result;
}
#define PLAIN(f, a, b, c, d, e, g) \
    own_call(#f, (void *)f, (uint64_t[8]){ (uint64_t)(a), (uint64_t)(b), (uint64_t)(c), (uint64_t)(d), (uint64_t)(e), (uint64_t)(g) }, &error)

// The signal that ends a child which does this, or its status.
static int child(void (*act)(void *), void *it, int *status) {
    fflush(stdout);
    pid_t id = fork();
    if (id == 0) act(it), _exit(99);
    waitpid(id, status, 0);
    return WIFSIGNALED(*status) ? WTERMSIG(*status) : 0;
}

static void load(void *it) { (void)*(volatile char *)it; }
static void store(void *it) { *(volatile char *)it = 1; }
static void swap(void *it) { atomic_fetch_add((_Atomic uint64_t *)it, 1); }
static void jump(void *it) { ((void (*)(void))it)(); }
static void trap(void *it) { (void)it; __asm__("brk #1"); }
static void illegal(void *it) { (void)it; __asm__("udf #0"); }
static void leave_with(void *it) { _exit((int)(intptr_t)it); }

static int is_fault(int signal) { return signal == SIGSEGV || signal == SIGBUS; }

static void memory(void) {
    int error, status;
    const long page = 16384;
    property("a page has 16,384 bytes", getpagesize() == page, "%d", getpagesize());
    int flags = MAP_PRIVATE | MAP_ANON, both = PROT_READ | PROT_WRITE;
    uint8_t *maps[8];
    for (int i = 0; i < 8; i++) {
        uint64_t size = (uint64_t[]){ 1, 16384, 16385, 100000, 1 << 20, 5, 1 << 22, 3 << 20 }[i];
        maps[i] = (void *)PLAIN(mmap, 0, size, both, i % 2 ? flags : flags | MAP_NORESERVE, 0xffffffff, 0);
        uint64_t at = (uint64_t)maps[i], zeros = 1, apart = 1;
        for (uint64_t j = 0; j < (size + page - 1) / page * page; j++) zeros &= maps[i][j] == 0;
        for (int j = 0; j < i; j++) apart &= maps[j] != maps[i];
        maps[i][0] = 7, maps[i][size - 1] = 7;
        property("mmap gives whole pages of zeros above 4 GiB and below 2^47",
            at % page == 0 && at >= 1ull << 32 && at + size <= 1ull << 47 && zeros && apart, "size %llu", size);
    }
    uint8_t *wish = (uint8_t *)((uint64_t)maps[4] + (64ull << 20));
    void *got = (void *)PLAIN(mmap, wish, 16384, both, flags, -1, 0);
    property("mmap takes a wish", (uint64_t)got % page == 0 && got != MAP_FAILED, "%s", got == wish ? "gave it" : "gave another place");
    munmap(got, 16384);
    uint64_t failed = PLAIN(mmap, 0, 1ull << 47, both, flags, -1, 0);
    property("mmap refuses with -1", failed == UINT64_MAX && error >= 1 && error <= 4095, "%#llx, errno %d", failed, error);
    uint64_t result = PLAIN(mprotect, maps[4], 16384, PROT_NONE, 0, 0, 0);
    property("mprotect gives 0", (uint32_t)result == 0, "%#llx", result);
    int s1 = child(load, maps[4], &status), s2 = child(store, maps[4] + 16383, &status);
    property("a page without rights can't be used", is_fault(s1) && is_fault(s2), "signals %d and %d", s1, s2);
    s1 = child(load, maps[4] + 16384, &status);
    property("the next page still can", s1 == 0, "signal %d", s1);
    s1 = child(jump, maps[6], &status);
    property("a page without execute rights has no code", is_fault(s1), "signal %d", s1);
    result = PLAIN(munmap, maps[4], 1 << 20, 0, 0, 0, 0);
    property("munmap gives 0", (uint32_t)result == 0, "%#llx", result);
    // The middle of a mapping.
    result = PLAIN(munmap, maps[6] + 2 * page, page, 0, 0, 0, 0);
    s1 = child(load, maps[6] + 2 * page, &status), s2 = child(store, maps[6] + 3 * page, &status);
    property("munmap takes single pages", (uint32_t)result == 0 && is_fault(s1) && s2 == 0, "signals %d and %d", s1, s2);
    int s[] = { child(load, (void *)8, &status), child(store, (void *)0xffff0000, &status), child(jump, (void *)0x1000, &status) };
    property("nothing is mapped below 4 GiB", is_fault(s[0]) && is_fault(s[1]) && is_fault(s[2]), "signals %d, %d, %d", s[0], s[1], s[2]);
    int c[] = { child(store, (void *)memory, &status), child(swap, (void *)((uint64_t)memory & ~7ull), &status) };
    property("code can't be written", is_fault(c[0]) && is_fault(c[1]), "signals %d and %d", c[0], c[1]);
    property("brk is SIGTRAP", child(trap, 0, &status) == SIGTRAP, "%d", WTERMSIG(status));
    property("udf is SIGILL", child(illegal, 0, &status) == SIGILL, "%d", WTERMSIG(status));
    for (int i = 0; i < 4; i++) {
        intptr_t code = (intptr_t[]){ 0, 42, 255, 0x7fffff03 }[i];
        child(leave_with, (void *)code, &status);
        if (WIFEXITED(status)) printf("{\"call\":\"_exit\",\"x\":[%lu,0,0,0,0,0,0,0],\"stack\":0,\"exited\":%d,\"memory\":[]}\n", code, WEXITSTATUS(status));
    }
}

// ---- Threads

struct birth { uint64_t x0, sp, fpcr, x30, error_at, top, size; _Atomic int is_there; };

void *first_code(void *);
__asm__(".text\n.p2align 2\n.globl _first_code\n_first_code:\n"
    "mov x9, sp\nstp x0, x9, [x0]\nmrs x9, fpcr\nstp x9, x30, [x0, #16]\nb _rest_of_thread\n");

__attribute__((used)) void *rest_of_thread(void *it) {
    struct birth *seen = it;
    seen->error_at = (uint64_t)&errno;
    seen->top = (uint64_t)pthread_get_stackaddr_np(pthread_self());
    seen->size = pthread_get_stacksize_np(pthread_self());
    // All of the room that the model promises can be used.
    volatile uint8_t *low = (uint8_t *)(seen->sp - 262144);
    for (long i = 0; i < 262144 - 8192; i += 4096) low[i] = 1;
    atomic_store(&seen->is_there, 1);
    return (void *)0x1234;
}

static _Atomic uint32_t word;
static _Atomic int woken, asleep;

static void *sleeper(void *it) {
    (void)it;
    atomic_fetch_add(&asleep, 1);
    while (atomic_load(&word) == 0) {
        int r = os_sync_wait_on_address((void *)&word, 0, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE);
        if (r < 0 && errno != EINTR && errno != EFAULT) atomic_fetch_add(&woken, 100);
    }
    atomic_fetch_add(&woken, 1);
    return NULL;
}

static void *one_wait(void *it) {
    atomic_fetch_add(&asleep, 1);
    *(int *)it = os_sync_wait_on_address((void *)&word, 0, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE);
    atomic_fetch_add(&woken, 1);
    return NULL;
}

static void a_while(void) { nanosleep(&(struct timespec){ 0, 50000000 }, NULL); }

static void *late_waker(void *it) {
    a_while();
    // Until there was one to wake.
    while (os_sync_wake_by_address_any((void *)&word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE) != 0) sched_yield();
    return it;
}

static void threads(void) {
    int error;
    uint8_t attribute[64 + 16], thread[8 + 8];
    memset(attribute, 0x77, sizeof attribute), memset(thread, 0x77, sizeof thread);
    area(attribute, 64);
    uint64_t r1 = PLAIN(pthread_attr_init, attribute, 0, 0, 0, 0, 0);
    area(attribute, 64), known.attribute = attribute;
    uint64_t r2 = PLAIN(pthread_attr_setdetachstate, attribute, PTHREAD_CREATE_DETACHED, 0, 0, 0, 0);
    int beyond = 0;
    for (int i = 64; i < 80; i++) beyond |= attribute[i] != 0x77;
    property("an attribute has 64 bytes", (int)r1 == 0 && (int)r2 == 0 && !beyond && sizeof(pthread_attr_t) == 64, "%zu", sizeof(pthread_attr_t));
    static struct birth births[4];
    for (int i = 0; i < 4; i++) {
        area(attribute, 64), area(thread, 8), known.attribute = attribute, known.is_detached = 1;
        uint64_t r = PLAIN(pthread_create, thread, attribute, first_code, &births[i], 0, 0);
        if ((int)r != 0) { property("pthread_create's refusal is an error's number", (int)r > 0 && (int)r <= 4095, "%d", (int)r); continue; }
        while (!atomic_load(&births[i].is_there)) sched_yield();
        struct birth *it = &births[i];
        property("a new thread has its argument in x0, FPCR 0, and an aligned sp with 256 KiB",
            it->x0 == (uint64_t)it && it->fpcr == 0 && it->sp % 16 == 0 && it->sp - (it->top - it->size) >= 262144,
            "%llu bytes", it->sp - (it->top - it->size));
        property("its errno is in the same mapping above its stack",
            it->error_at % 4 == 0 && it->error_at >= it->sp && it->error_at - it->sp < 65536, "%lld above sp", (long long)(it->error_at - it->sp));
    }
    property("pthread_create writes 8 bytes", memcmp(thread + 8, "\x77\x77\x77\x77\x77\x77\x77\x77", 8) == 0, "no more");
    int e1, e2;
    uint64_t a1 = PLAIN(__error, 0, 0, 0, 0, 0, 0), a2 = PLAIN(__error, 0, 0, 0, 0, 0, 0);
    e1 = a1 == (uint64_t)&errno, e2 = a2 == a1;
    property("__error gives one address", e1 && e2 && a1 % 4 == 0, "aligned");
    // `call` sets errno to 0, so this one is asked directly.
    errno = 77;
    int *same = __error();
    property("__error leaves errno", *same == 77 && errno == 77, "%d", errno);
    PLAIN(sched_yield, 0, 0, 0, 0, 0, 0);

    area(&word, 4);
    uint64_t r = PLAIN(os_sync_wait_on_address, &word, 5, 4, 0, 0, 0);
    property("a wait for another value returns at once", (int)r >= 0, "%d", (int)r);
    r = PLAIN(os_sync_wake_by_address_any, &word, 4, 0, 0, 0, 0);
    property("a wake with nobody asleep fails with ENOENT", (int)r == -1 && error == ENOENT, "%d, errno %d", (int)r, error);
    r = PLAIN(os_sync_wake_by_address_all, &word, 4, 0, 0, 0, 0);
    property("and so does a wake of all", (int)r == -1 && error == ENOENT, "%d, errno %d", (int)r, error);
    struct timespec before, after;
    clock_gettime(CLOCK_MONOTONIC, &before);
    area(&word, 4);
    r = PLAIN(os_sync_wait_on_address_with_timeout, &word, 0, 4, 0, OS_CLOCK_MACH_ABSOLUTE_TIME, 20000000);
    clock_gettime(CLOCK_MONOTONIC, &after);
    long took = (after.tv_sec - before.tv_sec) * 1000000000 + after.tv_nsec - before.tv_nsec;
    property("a wait with a limit ends", (int)r == -1 && error == ETIMEDOUT && took >= 19000000, "%d, errno %d, %ld us", (int)r, error, took / 1000);

    pthread_t ids[8];
    int results[8];
    pthread_create(&ids[0], NULL, late_waker, NULL);
    area(&word, 4);
    r = PLAIN(os_sync_wait_on_address, &word, 0, 4, 0, 0, 0);
    property("a woken wait gives how many are left", (int)r == 0, "%d, errno %d", (int)r, error);
    pthread_join(ids[0], NULL);
    atomic_store(&asleep, 0), atomic_store(&woken, 0);
    for (int i = 0; i < 4; i++) pthread_create(&ids[i], NULL, one_wait, &results[i]);
    while (atomic_load(&asleep) < 4) sched_yield();
    a_while();
    // The results may differ if one ended early, which the model allows.
    int seen[6];
    for (int i = 0; i < 4; i++) {
        known.has_sleeper = 1;
        r = PLAIN(os_sync_wake_by_address_any, &word, 4, 0, 0, 0, 0);
        a_while(), seen[i] = atomic_load(&woken);
        property("a wake of one gives 0 and wakes one", (int)r == 0 && seen[i] == i + 1, "%d, %d woken", (int)r, seen[i]);
    }
    r = PLAIN(os_sync_wake_by_address_any, &word, 4, 0, 0, 0, 0);
    property("then nobody is asleep", (int)r == -1 && error == ENOENT, "%d, errno %d", (int)r, error);
    for (int i = 0; i < 4; i++) {
        pthread_join(ids[i], NULL);
        property("a woken wait gives no failure", results[i] >= 0, "%d", results[i]);
    }
    atomic_store(&asleep, 0), atomic_store(&woken, 0);
    for (int i = 0; i < 8; i++) pthread_create(&ids[i], NULL, sleeper, NULL);
    while (atomic_load(&asleep) < 8) sched_yield();
    a_while();
    atomic_store(&word, 1);
    known.has_sleeper = 1;
    r = PLAIN(os_sync_wake_by_address_all, &word, 4, 0, 0, 0, 0);
    for (int i = 0; i < 8; i++) pthread_join(ids[i], NULL);
    property("a wake of all wakes all", (int)r == 0 && atomic_load(&woken) == 8, "%d, %d woken", (int)r, atomic_load(&woken));
    // The store and the wake against the compare and the sleep, many times: no wake is lost.
    int lost = 0;
    for (int i = 0; i < 2000; i++) {
        atomic_store(&word, 0), atomic_store(&asleep, 0);
        pthread_create(&ids[0], NULL, sleeper, NULL);
        for (int j = 0; j < i % 50; j++) __asm__("isb");
        atomic_store_explicit(&word, 1, memory_order_relaxed);
        os_sync_wake_by_address_any((void *)&word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE);
        lost += pthread_join(ids[0], NULL) != 0;
    }
    property("no wake is lost in 2,000 races", lost == 0, "%d", lost);
}

// ---- Calls that wait until a second thread, or the time, ends them

static struct helper { int number, descriptor, peer; } helper;
static _Atomic int is_done;

static void *ends_the_wait(void *it) {
    (void)it;
    nanosleep(&(struct timespec){ 0, 4000000 }, NULL);
    static uint8_t drained[1 << 17];
    switch (helper.number) {
    case 0: case 1: while (write(helper.descriptor, "late", 4) < 0) continue; break;
    case 2: while (!atomic_load(&is_done)) read(helper.descriptor, drained, sizeof drained), sched_yield(); break;
    case 3: while (send(helper.descriptor, "late", 4, 0) < 0) continue; break;
    case 4: while (flock(helper.descriptor, LOCK_UN)) continue; break;
    case 5: while ((helper.peer = open("fifo", O_WRONLY | O_NONBLOCK)) < 0 && !atomic_load(&is_done)) sched_yield(); break;
    // Until the wait has ended, for whatever reason.
    default: while (!atomic_load(&is_done)) os_sync_wake_by_address_any((void *)&word, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE), sched_yield();
    }
    return NULL;
}

static void waits(void) {
    int ends[2], pair[2], full[2], error;
    if (pipe(ends) || pipe(full) || socketpair(AF_UNIX, SOCK_DGRAM, 0, pair) || mkfifo("fifo", 0600)) { skipped("all waits"); return; }
    int holder = open("lock", O_RDWR | O_CREAT, 0600), other_holder = open("lock", O_RDWR);
    fcntl(full[0], F_SETFL, O_NONBLOCK), fcntl(full[1], F_SETFL, O_NONBLOCK);
    struct iovec filled[] = { { buffer, 3 }, { other, 20 } };
    struct timespec shortly = { 0, 5000000 };
    atomic_store(&word, 0);
    for (int i = 0; i < 80; i++) {
        pthread_t id;
        helper.number = i % 8, helper.peer = -1;
        helper.descriptor = i % 8 < 2 ? ends[1] : i % 8 == 2 ? full[0] : i % 8 == 3 ? pair[1] : other_holder;
        if (i % 8 == 2) {
            static uint8_t much[4096];
            fcntl(full[1], F_SETFL, O_NONBLOCK);
            while (write(full[1], much, sizeof much) > 0) continue;
            fcntl(full[1], F_SETFL, 0);
        }
        if (i % 8 == 4) flock(other_holder, LOCK_EX);
        atomic_store(&is_done, 0);
        fresh();
        pthread_create(&id, NULL, ends_the_wait, NULL);
        uint64_t r = 0;
        switch (i % 8) {
        case 0: r = CALL(read, V(ends[0]), O(buffer, 100), V(100)); break;
        case 1: r = CALL(readv, V(ends[0]), OS(filled, 2), V(2)); break;
        case 2: r = CALL(write, V(full[1]), I(other, 1000), V(1000)); break;
        case 3: message("recvmsg", (void *)recvmsg, pair[0], 0, NULL, 0, filled, 2); break;
        case 4: r = CALL(flock, V(holder), V(LOCK_EX)); break;
        case 5: r = CALL(openat, V(AT_FDCWD), S("fifo"), V(O_RDONLY), N()); break;
        case 6: CALL(nanosleep, I(&shortly, 16), O(small, 16)), CALL(nanosleep, I(&shortly, 16), N()); break;
        default:
            area(&word, 4), PLAIN(os_sync_wait_on_address, &word, 0, 4, 0, 0, 0);
            area(&word, 4), PLAIN(os_sync_wait_on_address_with_timeout, &word, 0, 4, 0, OS_CLOCK_MACH_ABSOLUTE_TIME, 3000000);
        }
        atomic_store(&is_done, 1);
        pthread_join(id, NULL);
        if (i % 8 == 4) flock(holder, LOCK_UN);
        if (i % 8 == 5) {
            if ((int)r >= 0) close((int)r);
            if (helper.peer >= 0) close(helper.peer);
        }
        // A read that ended early has left its bytes.
        fcntl(ends[0], F_SETFL, O_NONBLOCK);
        while (read(ends[0], other, sizeof other) > 0) continue;
        fcntl(ends[0], F_SETFL, 0);
        while (recv(pair[0], other, sizeof other, MSG_DONTWAIT) > 0) continue;
    }
    for (int i = 0; i < 2; i++) close(ends[i]), close(full[i]), close(pair[i]);
    close(holder), close(other_holder), unlink("lock"), unlink("fifo");
}

static void write_to_nobody(void *it) {
    int ends[2], error;
    if (it) signal(SIGPIPE, SIG_DFL);
    if (pipe(ends)) _exit(1);
    close(ends[0]);
    ssize_t r = write(ends[1], "x", 1);
    error = errno;
    _exit(r == -1 && error == EPIPE ? 5 : 6);
}

static void signals(void) {
    int error, status;
    struct { uint64_t handler; uint32_t mask, flags; } action = { 1, 0, 0 };
    _Static_assert(sizeof action == sizeof(struct sigaction), "struct sigaction");
    area(&action, 16);
    uint64_t r = PLAIN(sigaction, SIGPIPE, &action, 0, 0, 0, 0);
    int ended = child(write_to_nobody, NULL, &status);
    property("SIGPIPE can be ignored", (int)r == 0 && ended == 0 && WEXITSTATUS(status) == 5, "status %d", WEXITSTATUS(status));
    ended = child(write_to_nobody, (void *)1, &status);
    property("it ends a process that doesn't ignore it", ended == SIGPIPE, "signal %d", ended);
}

int main(int count, char **arguments) {
    if (count != 2 || mkdir(arguments[1], 0700) || chdir(arguments[1])) return fprintf(stderr, "usage: calls NEW-FOLDER\n"), 2;
    char folder[1024];
    if (!getcwd(folder, sizeof folder)) return 2;
    setvbuf(stdout, NULL, _IOFBF, 1 << 16);
    alarm(120);
    stack_of_calls = mmap(NULL, STACK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    signals();
    signal(SIGPIPE, SIG_IGN);
    files();
    pipes_and_messages();
    other_calls();
    memory();
    threads();
    waits();
    printf("{\"calls\": %d, \"failures\": %d}\n", calls, failures);
    if (rmdir(folder)) return fprintf(stderr, "the folder isn't empty\n"), 1;
    return failures != 0;
}
