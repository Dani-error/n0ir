/* The part of iOS's C interface that n0ir's own programs use, for building them without Apple's SDK.
 * Written for n0ir from the public documentation of these functions; nothing is copied from Apple's headers.
 * tests/test_sdk.py compiles every program with this and with the real SDK and compares the machine code.
 * SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_DARWIN_H
#define N0IR_DARWIN_H
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

/* types */
typedef long ssize_t, time_t;
typedef int64_t off_t, blkcnt_t;
typedef uint64_t ino_t;
typedef uint32_t uid_t, gid_t, socklen_t, in_addr_t;
typedef int32_t pid_t, dev_t, blksize_t, suseconds_t;
typedef uint16_t mode_t, nlink_t, in_port_t;
typedef uint8_t sa_family_t;
struct timespec { time_t tv_sec; long tv_nsec; };
struct timeval { time_t tv_sec; suseconds_t tv_usec; };
struct timezone { int tz_minuteswest, tz_dsttime; };

/* errors */
int *__error(void);
#define errno (*__error())
enum { ENOENT = 2, EINTR = 4, EIO = 5, EEXIST = 17, EINVAL = 22, EPIPE = 32, ENOTSUP = 45, ENAMETOOLONG = 63, EILSEQ = 92 };

/* memory and text */
void *malloc(size_t), *calloc(size_t, size_t), free(void *);
void *memcpy(void *, const void *, size_t), *memset(void *, int, size_t);
int memcmp(const void *, const void *, size_t);
size_t strlen(const char *), strcspn(const char *, const char *);
int strcmp(const char *, const char *), strncmp(const char *, const char *, size_t);
char *strchr(const char *, int), *strrchr(const char *, int), *strstr(const char *, const char *), *strcasestr(const char *, const char *);
char *strerror(int);
int atoi(const char *);
long long atoll(const char *);
unsigned long long strtoull(const char *, char **, int);
char *getenv(const char *);
int setenv(const char *, const char *, int), unsetenv(const char *);

/* printing */
typedef struct n0ir_file FILE;
extern FILE *__stderrp;
#define stderr __stderrp
int fprintf(FILE *, const char *, ...) __attribute__((format(printf, 2, 3)));
int snprintf(char *, size_t, const char *, ...) __attribute__((format(printf, 3, 4)));
int vsnprintf(char *, size_t, const char *, va_list), vfprintf(FILE *, const char *, va_list);
int fputc(int, FILE *);
void perror(const char *);

/* files */
enum { O_RDONLY = 0, O_WRONLY = 1, O_RDWR = 2, O_NONBLOCK = 4, O_APPEND = 8, O_NOFOLLOW = 0x100, O_CREAT = 0x200, O_TRUNC = 0x400,
       O_EXCL = 0x800, O_EVTONLY = 0x8000 };
enum { F_SETFD = 2, F_SETFL = 4, F_FULLFSYNC = 51, FD_CLOEXEC = 1 };
enum { F_OK = 0, X_OK = 1, SEEK_SET = 0 };
int open(const char *, int, ...), fcntl(int, int, ...), close(int), dup2(int, int), pipe(int *), fsync(int), access(const char *, int);
ssize_t read(int, void *, size_t), write(int, const void *, size_t), pread(int, void *, size_t, off_t), pwrite(int, const void *, size_t, off_t);
off_t lseek(int, off_t, int);
int unlink(const char *), rename(const char *, const char *), rmdir(const char *), symlink(const char *, const char *), getdtablesize(void);
void sync(void);
struct stat {
    dev_t st_dev; mode_t st_mode; nlink_t st_nlink; ino_t st_ino; uid_t st_uid; gid_t st_gid; dev_t st_rdev;
    struct timespec st_atimespec, st_mtimespec, st_ctimespec, st_birthtimespec;
    off_t st_size; blkcnt_t st_blocks; blksize_t st_blksize; uint32_t st_flags, st_gen; int32_t n0ir_spare; int64_t n0ir_more[2];
};
#define st_mtime st_mtimespec.tv_sec
#define S_ISDIR(m) (((m) & 0170000) == 0040000)
#define S_ISREG(m) (((m) & 0170000) == 0100000)
int stat(const char *, struct stat *), lstat(const char *, struct stat *), fstat(int, struct stat *);
int mkdir(const char *, mode_t), chmod(const char *, mode_t), fchmod(int, mode_t);
int chown(const char *, uid_t, gid_t), lchown(const char *, uid_t, gid_t), fchown(int, uid_t, gid_t);
int futimes(int, const struct timeval *);
int mount(const char *, const char *, int, void *), unmount(const char *, int);
struct dirent { uint64_t d_ino, d_seekoff; uint16_t d_reclen, d_namlen; uint8_t d_type; char d_name[1024]; };
typedef struct n0ir_dir DIR;
DIR *opendir(const char *);
struct dirent *readdir(DIR *);
int closedir(DIR *);
int ioctl(int, unsigned long, ...);
#define _IOR(group, n, type) (0x40000000u | (uint32_t)(sizeof(type) & 0x1fff) << 16 | (group) << 8 | (n))

/* waiting for changes */
struct kevent { uintptr_t ident; int16_t filter; uint16_t flags; uint32_t fflags; intptr_t data; void *udata; };
enum { EVFILT_VNODE = -4, EV_ADD = 1, EV_CLEAR = 0x20, NOTE_DELETE = 1, NOTE_WRITE = 2, NOTE_EXTEND = 4, NOTE_RENAME = 0x20 };
#define EV_SET(event, a, b, c, d, e, f) do { struct kevent *n0ir_e = (event); n0ir_e->ident = (a); n0ir_e->filter = (b); \
    n0ir_e->flags = (c); n0ir_e->fflags = (d); n0ir_e->data = (e); n0ir_e->udata = (f); } while (0)
int kqueue(void), kevent(int, const struct kevent *, int, struct kevent *, int, const struct timespec *);

/* programs */
enum { SIGKILL = 9, SIGPIPE = 13, SIGALRM = 14, SIGTERM = 15, WNOHANG = 1 };
#define SIG_IGN ((void (*)(int))1)
#define SIG_DFL ((void (*)(int))0)
void (*signal(int, void (*)(int)))(int);
int kill(pid_t, int), execv(const char *, char *const *), setuid(uid_t), setgid(gid_t);
pid_t fork(void), getpid(void), waitpid(pid_t, int *, int);
uid_t getuid(void);
unsigned sleep(unsigned), alarm(unsigned);
int usleep(unsigned);
time_t time(time_t *);
void _exit(int) __attribute__((noreturn)), exit(int) __attribute__((noreturn));
#define WIFEXITED(s) (((s) & 0177) == 0)
#define WEXITSTATUS(s) ((s) >> 8 & 0xff)
#define WTERMSIG(s) ((s) & 0177)
int sysctlbyname(const char *, void *, size_t *, void *, size_t);

/* network */
enum { AF_UNIX = 1, AF_INET = 2, SOCK_STREAM = 1, SOL_SOCKET = 0xffff, SO_REUSEADDR = 4, SO_SNDTIMEO = 0x1005, SO_RCVTIMEO = 0x1006,
       MSG_WAITALL = 0x40, SHUT_RDWR = 2 };
#define INADDR_ANY 0u
struct in_addr { in_addr_t s_addr; };
struct sockaddr { uint8_t sa_len; sa_family_t sa_family; char sa_data[14]; };
struct sockaddr_in { uint8_t sin_len; sa_family_t sin_family; in_port_t sin_port; struct in_addr sin_addr; char sin_zero[8]; };
struct sockaddr_un { uint8_t sun_len; sa_family_t sun_family; char sun_path[104]; };
int socket(int, int, int), bind(int, const struct sockaddr *, socklen_t), listen(int, int), accept(int, struct sockaddr *, socklen_t *);
int setsockopt(int, int, int, const void *, socklen_t), shutdown(int, int);
ssize_t recv(int, void *, size_t, int);
#define htons(x) __builtin_bswap16(x)
#define htonl(x) __builtin_bswap32(x)
#define ntohl(x) __builtin_bswap32(x)

/* threads */
typedef struct n0ir_thread *pthread_t;
typedef struct n0ir_thread_attr pthread_attr_t;
typedef struct { long n0ir_kind; char n0ir_data[sizeof(long) == 8 ? 56 : 40]; } pthread_mutex_t;
typedef struct { long n0ir_kind; char n0ir_data[sizeof(long)]; } pthread_once_t;
#define PTHREAD_MUTEX_INITIALIZER { 0x32AAABA7, { 0 } }
#define PTHREAD_ONCE_INIT { 0x30B1BCBA, { 0 } }
int pthread_create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *), pthread_once(pthread_once_t *, void (*)(void));
int pthread_mutex_lock(pthread_mutex_t *), pthread_mutex_unlock(pthread_mutex_t *);

/* libraries */
enum { RTLD_LAZY = 1, RTLD_NOW = 2 };
#define RTLD_DEFAULT ((void *)-2)
typedef struct { const char *dli_fname; void *dli_fbase; const char *dli_sname; void *dli_saddr; } Dl_info;
void *dlopen(const char *, int), *dlsym(void *, const char *);
char *dlerror(void);
int dladdr(const void *, Dl_info *);

/* notifications */
uint32_t notify_post(const char *), notify_register_check(const char *, int *), notify_get_state(int, uint64_t *), notify_set_state(int, uint64_t);
#endif
