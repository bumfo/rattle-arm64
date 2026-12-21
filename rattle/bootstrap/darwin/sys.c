// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Linux system calls, by their x86-64 numbers, carried out with macOS's own. Rattle's standard
// library and its runtime speak Linux: this file turns their flags, structures and errors into
// macOS's and back. A call that isn't here fails with ENOSYS, and says so on stderr once.

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

// renameatx_np's flags, from <stdio.h> on recent SDKs.
#ifndef RENAME_SWAP
#define RENAME_SWAP 0x2
#endif
#ifndef RENAME_EXCL
#define RENAME_EXCL 0x4
#endif
int renameatx_np(int, const char *, int, const char *, unsigned int);

enum {
    L_EPERM = 1, L_ENOENT = 2, L_EBADF = 9, L_EAGAIN = 11, L_EFAULT = 14, L_EINVAL = 22, L_ERANGE = 34,
    L_ENAMETOOLONG = 36, L_ENOLCK = 37, L_ENOSYS = 38, L_ENOTEMPTY = 39, L_ELOOP = 40,
    L_ENOMSG = 42, L_EIDRM = 43, L_EOVERFLOW = 75, L_EILSEQ = 84, L_EUSERS = 87, L_ENOTSOCK = 88,
    L_EDESTADDRREQ = 89, L_EMSGSIZE = 90, L_EPROTOTYPE = 91, L_ENOPROTOOPT = 92,
    L_EPROTONOSUPPORT = 93, L_ESOCKTNOSUPPORT = 94, L_EOPNOTSUPP = 95, L_EPFNOSUPPORT = 96,
    L_EAFNOSUPPORT = 97, L_EADDRINUSE = 98, L_EADDRNOTAVAIL = 99, L_ENETDOWN = 100,
    L_ENETUNREACH = 101, L_ENETRESET = 102, L_ECONNABORTED = 103, L_ECONNRESET = 104,
    L_ENOBUFS = 105, L_EISCONN = 106, L_ENOTCONN = 107, L_ESHUTDOWN = 108, L_ETOOMANYREFS = 109,
    L_ETIMEDOUT = 110, L_ECONNREFUSED = 111, L_EHOSTDOWN = 112, L_EHOSTUNREACH = 113,
    L_EALREADY = 114, L_EINPROGRESS = 115, L_ESTALE = 116, L_EDQUOT = 122, L_ECANCELED = 125,
    L_EOWNERDEAD = 130, L_ENOTRECOVERABLE = 131,
};

// macOS and Linux agree on the numbers up to ERANGE.
static long linux_errno(int e) {
    if (e > 0 && e <= ERANGE) {
        return e;
    }
    switch (e) {
    case EAGAIN: return L_EAGAIN;
    case EINPROGRESS: return L_EINPROGRESS;
    case EALREADY: return L_EALREADY;
    case ENOTSOCK: return L_ENOTSOCK;
    case EDESTADDRREQ: return L_EDESTADDRREQ;
    case EMSGSIZE: return L_EMSGSIZE;
    case EPROTOTYPE: return L_EPROTOTYPE;
    case ENOPROTOOPT: return L_ENOPROTOOPT;
    case EPROTONOSUPPORT: return L_EPROTONOSUPPORT;
    case ESOCKTNOSUPPORT: return L_ESOCKTNOSUPPORT;
    case ENOTSUP: return L_EOPNOTSUPP;
    case EOPNOTSUPP: return L_EOPNOTSUPP;
    case EPFNOSUPPORT: return L_EPFNOSUPPORT;
    case EAFNOSUPPORT: return L_EAFNOSUPPORT;
    case EADDRINUSE: return L_EADDRINUSE;
    case EADDRNOTAVAIL: return L_EADDRNOTAVAIL;
    case ENETDOWN: return L_ENETDOWN;
    case ENETUNREACH: return L_ENETUNREACH;
    case ENETRESET: return L_ENETRESET;
    case ECONNABORTED: return L_ECONNABORTED;
    case ECONNRESET: return L_ECONNRESET;
    case ENOBUFS: return L_ENOBUFS;
    case EISCONN: return L_EISCONN;
    case ENOTCONN: return L_ENOTCONN;
    case ESHUTDOWN: return L_ESHUTDOWN;
    case ETOOMANYREFS: return L_ETOOMANYREFS;
    case ETIMEDOUT: return L_ETIMEDOUT;
    case ECONNREFUSED: return L_ECONNREFUSED;
    case ELOOP: return L_ELOOP;
    case ENAMETOOLONG: return L_ENAMETOOLONG;
    case EHOSTDOWN: return L_EHOSTDOWN;
    case EHOSTUNREACH: return L_EHOSTUNREACH;
    case ENOTEMPTY: return L_ENOTEMPTY;
    case EUSERS: return L_EUSERS;
    case EDQUOT: return L_EDQUOT;
    case ESTALE: return L_ESTALE;
    case ENOLCK: return L_ENOLCK;
    case ENOSYS: return L_ENOSYS;
    case EOVERFLOW: return L_EOVERFLOW;
    case ECANCELED: return L_ECANCELED;
    case EIDRM: return L_EIDRM;
    case ENOMSG: return L_ENOMSG;
    case EILSEQ: return L_EILSEQ;
    case ENOTRECOVERABLE: return L_ENOTRECOVERABLE;
    case EOWNERDEAD: return L_EOWNERDEAD;
    default: return L_EINVAL;
    }
}

// A result of -1 means that errno says why.
static long result(long r) {
    return r == -1 ? -linux_errno(errno) : r;
}

// ---- Flags

static int directory_of(long fd) {
    return (int)fd == -100 ? AT_FDCWD : (int)fd;
}

static int open_flags(long linux) {
    int flags = (int)(linux & 3);
    if (linux & 0x40) flags |= O_CREAT;
    if (linux & 0x80) flags |= O_EXCL;
    if (linux & 0x100) flags |= O_NOCTTY;
    if (linux & 0x200) flags |= O_TRUNC;
    if (linux & 0x400) flags |= O_APPEND;
    if (linux & 0x800) flags |= O_NONBLOCK;
    if (linux & 0x1000) flags |= O_DSYNC;
    if (linux & 0x10000) flags |= O_DIRECTORY;
    if (linux & 0x20000) flags |= O_NOFOLLOW;
    if (linux & 0x80000) flags |= O_CLOEXEC;
    if (linux & 0x100000) flags |= O_SYNC;
    return flags;
}

static long linux_open_flags(int flags) {
    long linux = flags & 3;
    if (flags & O_APPEND) linux |= 0x400;
    if (flags & O_NONBLOCK) linux |= 0x800;
    return linux;
}

static int at_flags(long linux) {
    int flags = 0;
    if (linux & 0x100) flags |= AT_SYMLINK_NOFOLLOW;
    if (linux & 0x200) flags |= AT_REMOVEDIR;
    if (linux & 0x400) flags |= AT_SYMLINK_FOLLOW;
    return flags;
}

// Linux marks a time to leave or to take from the clock by its nanoseconds, with other numbers.
static struct timespec darwin_time(struct timespec it) {
    if (it.tv_nsec == (1l << 30) - 1) it.tv_nsec = UTIME_NOW;
    else if (it.tv_nsec == (1l << 30) - 2) it.tv_nsec = UTIME_OMIT;
    return it;
}

// With no path, or an empty one and AT_EMPTY_PATH, it sets the times of the descriptor itself.
static long do_utimensat(long dirfd, const char *path, const struct timespec *linux, long flags) {
    struct timespec times[2];
    if (linux) {
        times[0] = darwin_time(linux[0]);
        times[1] = darwin_time(linux[1]);
    }
    if (path == NULL || (path[0] == 0 && (flags & 0x1000))) {
        return result(futimens((int)dirfd, linux ? times : NULL));
    }
    return result(utimensat(directory_of(dirfd), path, linux ? times : NULL, at_flags(flags)));
}

// ---- Structures

struct linux_stat {
    uint64_t dev, ino, nlink;
    uint32_t mode, uid, gid, pad;
    uint64_t rdev;
    int64_t size, blksize, blocks;
    int64_t atime, atime_nsec, mtime, mtime_nsec, ctime, ctime_nsec;
    int64_t reserved[3];
};

static void to_linux_stat(const struct stat *from, struct linux_stat *to) {
    memset(to, 0, sizeof *to);
    to->dev = (uint64_t)(uint32_t)from->st_dev;
    to->ino = from->st_ino;
    to->nlink = from->st_nlink;
    to->mode = from->st_mode;
    to->uid = from->st_uid;
    to->gid = from->st_gid;
    to->rdev = (uint64_t)(uint32_t)from->st_rdev;
    to->size = from->st_size;
    to->blksize = from->st_blksize;
    to->blocks = from->st_blocks;
    to->atime = from->st_atimespec.tv_sec;
    to->atime_nsec = from->st_atimespec.tv_nsec;
    to->mtime = from->st_mtimespec.tv_sec;
    to->mtime_nsec = from->st_mtimespec.tv_nsec;
    to->ctime = from->st_ctimespec.tv_sec;
    to->ctime_nsec = from->st_ctimespec.tv_nsec;
}

static long do_fstat(long fd, struct linux_stat *out) {
    struct stat it;
    if (fstat((int)fd, &it) == -1) {
        return result(-1);
    }
    to_linux_stat(&it, out);
    return 0;
}

static long do_fstatat(long dirfd, const char *path, struct linux_stat *out, long flags) {
    if ((flags & 0x1000) && path[0] == 0) {
        return do_fstat(dirfd, out);
    }
    struct stat it;
    if (fstatat(directory_of(dirfd), path, &it, at_flags(flags)) == -1) {
        return result(-1);
    }
    to_linux_stat(&it, out);
    return 0;
}

// Linux's `struct statx`, of 256 bytes. Its timestamps have a 64-bit second and a 32-bit nanosecond.
struct linux_statx_time {
    int64_t sec;
    uint32_t nsec;
    int32_t reserved;
};

struct linux_statx {
    uint32_t mask, blksize;
    uint64_t attributes;
    uint32_t nlink, uid, gid;
    uint16_t mode, spare0;
    uint64_t ino, size, blocks, attributes_mask;
    struct linux_statx_time atime, btime, ctime, mtime;
    uint32_t rdev_major, rdev_minor, dev_major, dev_minor;
    uint64_t spare[14];
};

_Static_assert(sizeof(struct linux_statx) == 256, "struct statx has 256 bytes");

static struct linux_statx_time statx_time(struct timespec it) {
    return (struct linux_statx_time){ .sec = it.tv_sec, .nsec = (uint32_t)it.tv_nsec };
}

// The flags AT_EMPTY_PATH and AT_SYMLINK_NOFOLLOW count; the ones that ask for a sync don't.
static long do_statx(long dirfd, const char *path, long flags, struct linux_statx *out) {
    struct stat it;
    int r = (flags & 0x1000) && path[0] == 0 ? fstat((int)dirfd, &it)
                                             : fstatat(directory_of(dirfd), path, &it, at_flags(flags & 0x100));
    if (r == -1) {
        return result(-1);
    }
    memset(out, 0, sizeof *out);
    out->mask = 0xfff;  // STATX_BASIC_STATS and STATX_BTIME
    out->blksize = (uint32_t)it.st_blksize;
    out->nlink = it.st_nlink;
    out->uid = it.st_uid;
    out->gid = it.st_gid;
    out->mode = it.st_mode;
    out->ino = it.st_ino;
    out->size = (uint64_t)it.st_size;
    out->blocks = (uint64_t)it.st_blocks;
    out->atime = statx_time(it.st_atimespec);
    out->btime = statx_time(it.st_birthtimespec);
    out->ctime = statx_time(it.st_ctimespec);
    out->mtime = statx_time(it.st_mtimespec);
    out->rdev_major = major(it.st_rdev);
    out->rdev_minor = minor(it.st_rdev);
    out->dev_major = major(it.st_dev);
    out->dev_minor = minor(it.st_dev);
    return 0;
}

// ---- Directories, which Linux reads by getdents64. Each descriptor read so keeps a DIR of its own.

enum { most_directories = 4096 };
static DIR *directories[most_directories];

static long getdents64(long fd, uint8_t *buffer, long size) {
    if (fd < 0 || fd >= most_directories) {
        return -L_EINVAL;
    }
    if (directories[fd] == NULL) {
        int copy = dup((int)fd);
        if (copy == -1) {
            return result(-1);
        }
        directories[fd] = fdopendir(copy);
        if (directories[fd] == NULL) {
            close(copy);
            return result(-1);
        }
    }
    DIR *dir = directories[fd];
    long used = 0;
    for (;;) {
        long before = telldir(dir);
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (entry == NULL) {
            return errno ? result(-1) : used;
        }
        size_t name = strlen(entry->d_name);
        long length = (long)((19 + name + 1 + 7) / 8 * 8);
        if (used + length > size) {
            seekdir(dir, before);
            return used ? used : -L_EINVAL;
        }
        uint8_t *at = buffer + used;
        uint64_t ino = entry->d_ino;
        int64_t next = telldir(dir);
        uint16_t reclen = (uint16_t)length;
        memcpy(at, &ino, 8);
        memcpy(at + 8, &next, 8);
        memcpy(at + 16, &reclen, 2);
        at[18] = entry->d_type;
        memcpy(at + 19, entry->d_name, name + 1);
        memset(at + 19 + name + 1, 0, (size_t)length - 19 - name - 1);
        used += length;
    }
}

static long do_close(long fd) {
    if (fd >= 0 && fd < most_directories && directories[fd] != NULL) {
        closedir(directories[fd]);
        directories[fd] = NULL;
    }
    return result(close((int)fd));
}

// ---- Clocks

static long do_clock_gettime(long clock, struct timespec *out) {
    clockid_t id;
    switch (clock) {
    case 0: case 5: id = CLOCK_REALTIME; break;
    case 1: case 6: case 7: id = CLOCK_MONOTONIC; break;
    case 2: id = CLOCK_PROCESS_CPUTIME_ID; break;
    case 3: id = CLOCK_THREAD_CPUTIME_ID; break;
    case 4: id = CLOCK_MONOTONIC_RAW; break;
    default: return -L_EINVAL;
    }
    return result(clock_gettime(id, out));
}

// With TIMER_ABSTIME (1), it sleeps until the clock reads `until`. It doesn't say what is left.
static long do_clock_nanosleep(long clock, long flags, const struct timespec *until, struct timespec *left) {
    if (until == NULL) {
        return -L_EFAULT;
    }
    if (!(flags & 1)) {
        return result(nanosleep(until, left));
    }
    struct timespec now;
    long checked = do_clock_gettime(clock, &now);
    if (checked != 0) {
        return checked;
    }
    if (now.tv_sec > until->tv_sec || (now.tv_sec == until->tv_sec && now.tv_nsec >= until->tv_nsec)) {
        return 0;
    }
    struct timespec gap = { until->tv_sec - now.tv_sec, until->tv_nsec - now.tv_nsec };
    if (gap.tv_nsec < 0) {
        gap.tv_sec -= 1;
        gap.tv_nsec += 1000000000;
    }
    return result(nanosleep(&gap, NULL));
}

static long do_uname(char *out) {
    struct utsname it;
    if (uname(&it) == -1) {
        return result(-1);
    }
    memset(out, 0, 6 * 65);
    strncpy(out, "Linux", 64);
    strncpy(out + 65, it.nodename, 64);
    strncpy(out + 130, "6.8.0", 64);
    strncpy(out + 195, it.version, 64);
    strncpy(out + 260, "x86_64", 64);
    return 0;
}

static long do_getcwd(char *buffer, long size) {
    if (getcwd(buffer, (size_t)size) == NULL) {
        return result(-1);
    }
    return (long)strlen(buffer) + 1;
}

static long do_lseek(long fd, long offset, long whence) {
    int how = whence == 3 ? SEEK_DATA : whence == 4 ? SEEK_HOLE : (int)whence;
    return result(lseek((int)fd, offset, how));
}

static long do_fcntl(long fd, long command, long argument) {
    switch (command) {
    case 1: return result(fcntl((int)fd, F_GETFD));
    case 2: return result(fcntl((int)fd, F_SETFD, (int)argument));
    case 3: {
        int flags = fcntl((int)fd, F_GETFL);
        return flags == -1 ? result(-1) : linux_open_flags(flags);
    }
    case 4: return result(fcntl((int)fd, F_SETFL, open_flags(argument) & (O_APPEND | O_NONBLOCK)));
    case 0: return result(fcntl((int)fd, F_DUPFD, (int)argument));
    case 1030: return result(fcntl((int)fd, F_DUPFD_CLOEXEC, (int)argument));
    default: return -L_EINVAL;
    }
}

static long do_renameat2(long from_dir, const char *from, long to_dir, const char *to, long flags) {
    if (flags == 0) {
        return result(renameat(directory_of(from_dir), from, directory_of(to_dir), to));
    }
    unsigned int how = 0;
    if (flags & 1) how |= RENAME_EXCL;
    if (flags & 2) how |= RENAME_SWAP;
    return result(renameatx_np(directory_of(from_dir), from, directory_of(to_dir), to, how));
}

// An offset of -1 means the file's own position. Linux gives 0 for no buffers, where macOS refuses
// them, once it has checked the descriptor.
static long vectored(int is_write, long fd, const struct iovec *iov, long count, long offset) {
    if (count == 0) {
        return fcntl((int)fd, F_GETFL) == -1 ? result(-1) : 0;
    }
    if (offset == -1) {
        return result(is_write ? writev((int)fd, iov, (int)count) : readv((int)fd, iov, (int)count));
    }
    return result(is_write ? pwritev((int)fd, iov, (int)count, offset) : preadv((int)fd, iov, (int)count, offset));
}

// preadv2 and pwritev2. RWF_APPEND writes at the end of the file, whatever the offset, and moves the
// file's position only if the offset is -1; RWF_DSYNC and RWF_SYNC sync the file after a write.
static long vectored2(int is_write, long fd, const struct iovec *iov, long count, long offset, long flags) {
    if (flags & ~0x17L) {
        return -L_EOPNOTSUPP;  // RWF_NOWAIT, RWF_NOAPPEND and the unknown
    }
    if (is_write && (flags & 0x10)) {
        if (offset == -1) {
            if (lseek((int)fd, 0, SEEK_END) == -1) {
                return result(-1);
            }
        } else {
            struct stat status;
            if (fstat((int)fd, &status) == -1) {
                return result(-1);
            }
            offset = status.st_size;
        }
    }
    long done = vectored(is_write, fd, iov, count, offset);
    if (is_write && done >= 0 && (flags & 0x6) && fsync((int)fd) == -1) {
        return result(-1);
    }
    return done;
}

static long do_pipe2(int *fds, long flags) {
    if (pipe(fds) == -1) {
        return result(-1);
    }
    for (int i = 0; i < 2; i++) {
        if (flags & 0x80000) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
        if (flags & 0x800) fcntl(fds[i], F_SETFL, O_NONBLOCK);
    }
    return 0;
}

static long unknown(long number) {
    static uint8_t said[512];
    if (number >= 0 && number < 512 && !said[number]) {
        said[number] = 1;
        fprintf(stderr, "rattle: system call %ld isn't carried out on macOS\n", number);
    }
    return -L_ENOSYS;
}

long rattle_system_call(long number, long a, long b, long c, long d, long e, long f) {
    (void)f;
    switch (number) {
    case 0: return result(read((int)a, (void *)b, (size_t)c));
    case 1: return result(write((int)a, (const void *)b, (size_t)c));
    case 2: return result(open((const char *)a, open_flags(b), (int)c));
    case 3: return do_close(a);
    case 4: return do_fstatat(-100, (const char *)a, (struct linux_stat *)b, 0);
    case 5: return do_fstat(a, (struct linux_stat *)b);
    case 6: return do_fstatat(-100, (const char *)a, (struct linux_stat *)b, 0x100);
    case 7: return result(poll((struct pollfd *)a, (nfds_t)b, (int)c));
    case 8: return do_lseek(a, b, c);
    case 13: return 0;  // rt_sigaction: signals stay as macOS has them
    case 14: return 0;  // rt_sigprocmask
    case 17: return result(pread((int)a, (void *)b, (size_t)c, d));
    case 18: return result(pwrite((int)a, (const void *)b, (size_t)c, d));
    case 19: return vectored(0, a, (const struct iovec *)b, c, -1);
    case 20: return vectored(1, a, (const struct iovec *)b, c, -1);
    case 21: return result(access((const char *)a, (int)b));
    case 24: return result(sched_yield());
    case 32: return result(dup((int)a));
    case 22: return do_pipe2((int *)a, 0);
    case 35: return a ? result(nanosleep((const struct timespec *)a, (struct timespec *)b)) : -L_EFAULT;
    case 33: return result(dup2((int)a, (int)b));
    case 39: return getpid();
    case 60: case 231: _exit((int)a);
    case 63: return do_uname((char *)a);
    case 72: return do_fcntl(a, b, c);
    case 74: return result(fsync((int)a));
    case 75: return result(fsync((int)a));
    case 77: return result(ftruncate((int)a, b));
    case 79: return do_getcwd((char *)a, b);
    case 80: return result(chdir((const char *)a));
    case 82: return result(rename((const char *)a, (const char *)b));
    case 83: return result(mkdir((const char *)a, (mode_t)b));
    case 84: return result(rmdir((const char *)a));
    case 86: return result(link((const char *)a, (const char *)b));
    case 87: return result(unlink((const char *)a));
    case 88: return result(symlink((const char *)a, (const char *)b));
    case 90: return result(chmod((const char *)a, (mode_t)b));
    case 91: return result(fchmod((int)a, (mode_t)b));
    case 92: return result(chown((const char *)a, (uid_t)b, (gid_t)c));
    case 93: return result(fchown((int)a, (uid_t)b, (gid_t)c));
    case 94: return result(lchown((const char *)a, (uid_t)b, (gid_t)c));
    case 89: return result(readlink((const char *)a, (char *)b, (size_t)c));
    case 102: return getuid();
    case 104: return getgid();
    case 107: return geteuid();
    case 108: return getegid();
    case 110: return getppid();
    case 217: return getdents64(a, (uint8_t *)b, c);
    case 228: return do_clock_gettime(a, (struct timespec *)b);
    case 230: return do_clock_nanosleep(a, b, (const struct timespec *)c, (struct timespec *)d);
    case 257: return result(openat(directory_of(a), (const char *)b, open_flags(c), (int)d));
    case 258: return result(mkdirat(directory_of(a), (const char *)b, (mode_t)c));
    case 262: return do_fstatat(a, (const char *)b, (struct linux_stat *)c, d);
    case 263: return result(unlinkat(directory_of(a), (const char *)b, at_flags(c)));
    case 264: return do_renameat2(a, (const char *)b, c, (const char *)d, 0);
    case 260: return result(fchownat(directory_of(a), (const char *)b, (uid_t)c, (gid_t)d, at_flags(e)));
    case 265: return result(linkat(directory_of(a), (const char *)b, directory_of(c), (const char *)d, at_flags(e)));
    case 266: return result(symlinkat((const char *)a, directory_of(b), (const char *)c));
    case 268: return result(fchmodat(directory_of(a), (const char *)b, (mode_t)c, 0));
    case 280: return do_utimensat(a, (const char *)b, (const struct timespec *)c, d);
    case 267: return result(readlinkat(directory_of(a), (const char *)b, (char *)c, (size_t)d));
    case 269: return result(faccessat(directory_of(a), (const char *)b, (int)c, (d & 0x200) ? AT_EACCESS : 0));
    case 292: {
        long r = result(dup2((int)a, (int)b));
        if (r >= 0 && (c & 0x80000)) fcntl((int)b, F_SETFD, FD_CLOEXEC);
        return r;
    }
    case 293: return do_pipe2((int *)a, b);
    case 295: return vectored(0, a, (const struct iovec *)b, c, d);
    case 296: return vectored(1, a, (const struct iovec *)b, c, d);
    case 316: return do_renameat2(a, (const char *)b, c, (const char *)d, e);
    case 332: return do_statx(a, (const char *)b, c, (struct linux_statx *)e);
    case 318: arc4random_buf((void *)a, (size_t)b); return b;
    case 327: return vectored2(0, a, (const struct iovec *)b, c, d, f);
    case 328: return vectored2(1, a, (const struct iovec *)b, c, d, f);
    default: return unknown(number);
    }
}
