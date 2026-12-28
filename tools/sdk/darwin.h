/* The part of iOS's C interface that n0ir's programs, x264 and FFmpeg use, for building them without Apple's SDK.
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

struct timespec {
    time_t tv_sec;
    long tv_nsec;
};

struct timeval {
    time_t tv_sec;
    suseconds_t tv_usec;
};

struct timezone {
    int tz_minuteswest, tz_dsttime;
};

/* errors */
int *__error(void);
#define errno        (*__error())
#define EPERM        1
#define ENOENT       2
#define EINTR        4
#define EIO          5
#define EBADF        9
#define EDEADLK      11
#define ENOMEM       12
#define EACCES       13
#define EFAULT       14
#define EBUSY        16
#define EEXIST       17
#define ENODEV       19
#define EINVAL       22
#define ENOSPC       28
#define EPIPE        32
#define EDOM         33
#define ERANGE       34
#define EAGAIN       35
#define ENOTSUP      45
#define ENAMETOOLONG 63
#define ENOSYS       78
#define EILSEQ       92
void __assert_rtn(const char *, const char *, int, const char *) __attribute__((noreturn));

/* memory and text */
void *malloc(size_t), *calloc(size_t, size_t), *realloc(void *, size_t), free(void *);
int posix_memalign(void **, size_t, size_t);
void *memcpy(void *, const void *, size_t), *memmove(void *, const void *, size_t), *memset(void *, int, size_t),
    *memchr(const void *, int, size_t);
int memcmp(const void *, const void *, size_t);
size_t strlen(const char *), strcspn(const char *, const char *), strspn(const char *, const char *);
int strcmp(const char *, const char *), strncmp(const char *, const char *, size_t);
int strcasecmp(const char *, const char *), strncasecmp(const char *, const char *, size_t),
    strerror_r(int, char *, size_t);
char *strchr(const char *, int), *strrchr(const char *, int), *strstr(const char *, const char *),
    *strcasestr(const char *, const char *);
char *strcpy(char *, const char *), *strncpy(char *, const char *, size_t), *strcat(char *, const char *),
    *strdup(const char *);
char *strpbrk(const char *, const char *), *strtok_r(char *, const char *, char **);
char *strerror(int);
int atoi(const char *);
double atof(const char *), strtod(const char *, char **);
long strtol(const char *, char **, int);
unsigned long strtoul(const char *, char **, int);
long long strtoll(const char *, char **, int);
long long atoll(const char *);
unsigned long long strtoull(const char *, char **, int);
char *getenv(const char *);
int isalnum(int), isalpha(int), isdigit(int), islower(int), isprint(int), isspace(int), isupper(int), isxdigit(int),
    tolower(int), toupper(int);
int abs(int);
long labs(long);
long long llabs(long long);
void *bsearch(const void *, const void *, size_t, size_t, int (*)(const void *, const void *));
void qsort(void *, size_t, size_t, int (*)(const void *, const void *));
uint32_t arc4random(void);
void arc4random_buf(void *, size_t), abort(void) __attribute__((noreturn));
int setenv(const char *, const char *, int), unsetenv(const char *);

/* printing */
typedef struct n0ir_file FILE;
extern FILE *__stderrp;
#define stderr __stderrp
int fprintf(FILE *, const char *, ...) __attribute__((format(printf, 2, 3)));
int snprintf(char *, size_t, const char *, ...) __attribute__((format(printf, 3, 4)));
int vsnprintf(char *, size_t, const char *, va_list), vfprintf(FILE *, const char *, va_list);
int fputc(int, FILE *), fputs(const char *, FILE *);
int printf(const char *, ...) __attribute__((format(printf, 1, 2))),
    sprintf(char *, const char *, ...) __attribute__((format(printf, 2, 3)));
int sscanf(const char *, const char *, ...) __attribute__((format(scanf, 2, 3)));
void perror(const char *);

/* files */
#define stdin    __stdinp
#define stdout   __stdoutp
#define EOF      (-1)
#define PATH_MAX 1024
#define SEEK_CUR 1
#define SEEK_END 2
extern FILE *__stdinp, *__stdoutp;
FILE *fopen(const char *, const char *), *fdopen(int, const char *);
int fclose(FILE *), fflush(FILE *), fileno(FILE *), fseek(FILE *, long, int), fseeko(FILE *, off_t, int),
    remove(const char *);
long ftell(FILE *);
#define _IONBF 2
int setvbuf(FILE *, char *, int, size_t);
off_t ftello(FILE *);
size_t fread(void *, size_t, size_t, FILE *), fwrite(const void *, size_t, size_t, FILE *);
int isatty(int), mkstemp(char *);
long sysconf(int);
#define _SC_NPROCESSORS_CONF 57
#define _SC_NPROCESSORS_ONLN 58
#define _SC_PAGESIZE         29
#define PROT_READ            1
#define PROT_WRITE           2
#define MAP_SHARED           1
#define MAP_PRIVATE          2
#define MAP_FAILED           ((void *)-1)
void *mmap(void *, size_t, int, int, int, off_t);
int munmap(void *, size_t);
#define O_RDONLY    0
#define O_WRONLY    1
#define O_RDWR      2
#define O_NONBLOCK  4
#define O_APPEND    8
#define O_NOFOLLOW  0x100
#define O_CREAT     0x200
#define O_TRUNC     0x400
#define O_EXCL      0x800
#define O_EVTONLY   0x8000
#define F_SETFD     2
#define F_SETFL     4
#define F_FULLFSYNC 51
#define FD_CLOEXEC  1
#define F_OK        0
#define X_OK        1
#define SEEK_SET    0
int open(const char *, int, ...), fcntl(int, int, ...), close(int), dup2(int, int), pipe(int *), fsync(int),
    access(const char *, int);
ssize_t read(int, void *, size_t), write(int, const void *, size_t), pread(int, void *, size_t, off_t),
    pwrite(int, const void *, size_t, off_t);
off_t lseek(int, off_t, int);
int unlink(const char *), rename(const char *, const char *), rmdir(const char *), symlink(const char *, const char *),
    getdtablesize(void);
void sync(void);

struct stat {
    dev_t st_dev;
    mode_t st_mode;
    nlink_t st_nlink;
    ino_t st_ino;
    uid_t st_uid;
    gid_t st_gid;
    dev_t st_rdev;
    struct timespec st_atimespec, st_mtimespec, st_ctimespec, st_birthtimespec;
    off_t st_size;
    blkcnt_t st_blocks;
    blksize_t st_blksize;
    uint32_t st_flags, st_gen;
    int32_t n0ir_spare;
    int64_t n0ir_more[2];
};

#define st_mtime   st_mtimespec.tv_sec
#define S_IFMT     0170000
#define S_IRUSR    0400
#define S_IWUSR    0200
#define S_IRGRP    040
#define S_IWGRP    020
#define S_IROTH    04
#define S_IWOTH    02
#define S_ISDIR(m) (((m) & 0170000) == 0040000)
#define S_ISREG(m) (((m) & 0170000) == 0100000)
int stat(const char *, struct stat *), lstat(const char *, struct stat *), fstat(int, struct stat *);
int mkdir(const char *, mode_t), chmod(const char *, mode_t), fchmod(int, mode_t);
int chown(const char *, uid_t, gid_t), lchown(const char *, uid_t, gid_t), fchown(int, uid_t, gid_t);
int futimes(int, const struct timeval *);
int mount(const char *, const char *, int, void *), unmount(const char *, int);

struct dirent {
    uint64_t d_ino, d_seekoff;
    uint16_t d_reclen, d_namlen;
    uint8_t d_type;
    char d_name[1024];
};
typedef struct n0ir_dir DIR;
DIR *opendir(const char *);
struct dirent *readdir(DIR *);
int closedir(DIR *);
int ioctl(int, unsigned long, ...);
#define _IOR(group, n, type) (0x40000000u | (sizeof(type) & 0x1fff) << 16 | (group) << 8 | (n))

/* waiting for changes */
struct kevent {
    uintptr_t ident;
    int16_t filter;
    uint16_t flags;
    uint32_t fflags;
    intptr_t data;
    void *udata;
};

#define EVFILT_VNODE (-4)
#define EV_ADD       1
#define EV_CLEAR     0x20
#define NOTE_DELETE  1
#define NOTE_WRITE   2
#define NOTE_EXTEND  4
#define NOTE_RENAME  0x20
#define EV_SET(event, a, b, c, d, e, f)                                                                                \
    do {                                                                                                               \
        struct kevent *n0ir_e = (event);                                                                               \
        n0ir_e->ident = (a);                                                                                           \
        n0ir_e->filter = (b);                                                                                          \
        n0ir_e->flags = (c);                                                                                           \
        n0ir_e->fflags = (d);                                                                                          \
        n0ir_e->data = (e);                                                                                            \
        n0ir_e->udata = (f);                                                                                           \
    } while (0)
int kqueue(void), kevent(int, const struct kevent *, int, struct kevent *, int, const struct timespec *);

/* programs */
#define SIGILL     4
#define SIGTRAP    5
#define SIGABRT    6
#define SIGFPE     8
#define SIGKILL    9
#define SIGBUS     10
#define SIGSEGV    11
#define SIGSYS     12
#define SIGPIPE    13
#define SIGALRM    14
#define SIGTERM    15
#define WNOHANG    1
#define SIG_IGN    ((void (*)(int))1)
#define SIG_DFL    ((void (*)(int))0)
#define SA_SIGINFO 0x40

union sigval {
    int sival_int;
    void *sival_ptr;
};

struct __siginfo {
    int si_signo, si_errno, si_code;
    pid_t si_pid;
    uid_t si_uid;
    int si_status;
    void *si_addr;
    union sigval si_value;
    long si_band;
    unsigned long __pad[7];
};

typedef struct __siginfo siginfo_t;

struct sigaction {
    union {
        void (*sa_handler)(int);
        void (*sa_sigaction)(int, siginfo_t *, void *);
    } __sigaction_u;

    uint32_t sa_mask;
    int sa_flags;
};

#define sa_sigaction __sigaction_u.sa_sigaction
int sigaction(int, const struct sigaction *restrict, struct sigaction *restrict);

int atexit(void (*)(void));
const char *getprogname(void);
void (*signal(int, void (*)(int)))(int);
int kill(pid_t, int), execv(const char *, char *const *), setuid(uid_t), setgid(gid_t);
pid_t fork(void), getpid(void), waitpid(pid_t, int *, int);
uid_t getuid(void);
unsigned sleep(unsigned), alarm(unsigned);
int usleep(unsigned);
time_t time(time_t *);
typedef unsigned long clock_t;
#define CLOCKS_PER_SEC ((clock_t)1000000)
clock_t clock(void);
int gettimeofday(struct timeval *, void *), nanosleep(const struct timespec *, struct timespec *);

struct tm {
    int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst;
    long tm_gmtoff;
    char *tm_zone;
};
struct tm *gmtime_r(const time_t *, struct tm *), *localtime_r(const time_t *, struct tm *);
time_t mktime(struct tm *);
size_t strftime(char *, size_t, const char *, const struct tm *);
void _exit(int) __attribute__((noreturn)), exit(int) __attribute__((noreturn));
#define WIFEXITED(s)   (((s) & 0177) == 0)
#define WEXITSTATUS(s) ((s) >> 8 & 0xff)
#define WTERMSIG(s)    ((s) & 0177)
#define CTL_HW         6
#define HW_NCPU        3
int sysctl(int *, unsigned, void *, size_t *, void *, size_t);
int sysctlbyname(const char *, void *, size_t *, void *, size_t);

/* network */
#define AF_UNIX      1
#define AF_INET      2
#define SOCK_STREAM  1
#define SOL_SOCKET   0xffff
#define SO_REUSEADDR 4
#define SO_SNDTIMEO  0x1005
#define SO_RCVTIMEO  0x1006
#define MSG_WAITALL  0x40
#define SHUT_RDWR    2
#define INADDR_ANY   0u

struct in_addr {
    in_addr_t s_addr;
};

struct sockaddr {
    uint8_t sa_len;
    sa_family_t sa_family;
    char sa_data[14];
};

struct sockaddr_in {
    uint8_t sin_len;
    sa_family_t sin_family;
    in_port_t sin_port;
    struct in_addr sin_addr;
    char sin_zero[8];
};

struct sockaddr_un {
    uint8_t sun_len;
    sa_family_t sun_family;
    char sun_path[104];
};

int socket(int, int, int), bind(int, const struct sockaddr *, socklen_t), listen(int, int),
    accept(int, struct sockaddr *, socklen_t *);
int setsockopt(int, int, int, const void *, socklen_t), shutdown(int, int);
ssize_t recv(int, void *, size_t, int);
#define htons(x) __builtin_bswap16(x)
#define htonl(x) __builtin_bswap32(x)
#define ntohl(x) __builtin_bswap32(x)

/* threads */
typedef struct n0ir_thread *pthread_t;

typedef struct {
    long n0ir_kind;
    char n0ir_data[sizeof(long) == 8 ? 56 : 36];
} pthread_attr_t;

typedef struct {
    long n0ir_kind;
    char n0ir_data[8];
} pthread_mutexattr_t;

typedef struct {
    long n0ir_kind;
    char n0ir_data[sizeof(long)];
} pthread_condattr_t;

typedef struct {
    long n0ir_kind;
    char n0ir_data[sizeof(long) == 8 ? 40 : 24];
} pthread_cond_t;

typedef struct {
    long n0ir_kind;
    char n0ir_data[sizeof(long) == 8 ? 56 : 40];
} pthread_mutex_t;

typedef struct {
    long n0ir_kind;
    char n0ir_data[sizeof(long)];
} pthread_once_t;

#define PTHREAD_MUTEX_INITIALIZER {0x32AAABA7, {0}}
#define PTHREAD_COND_INITIALIZER  {0x3CB0B1BB, {0}}
#define PTHREAD_ONCE_INIT         {0x30B1BCBA, {0}}
int pthread_create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *),
    pthread_once(pthread_once_t *, void (*)(void));
int pthread_join(pthread_t, void **), pthread_setname_np(const char *);
int pthread_mutex_init(pthread_mutex_t *, const pthread_mutexattr_t *), pthread_mutex_destroy(pthread_mutex_t *);
#define PTHREAD_MUTEX_ERRORCHECK 1
#define PTHREAD_MUTEX_RECURSIVE  2
int pthread_mutexattr_init(pthread_mutexattr_t *), pthread_mutexattr_settype(pthread_mutexattr_t *, int);
int pthread_mutexattr_destroy(pthread_mutexattr_t *);
int pthread_cond_init(pthread_cond_t *, const pthread_condattr_t *), pthread_cond_destroy(pthread_cond_t *);
int pthread_cond_wait(pthread_cond_t *, pthread_mutex_t *),
    pthread_cond_timedwait(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
int pthread_cond_signal(pthread_cond_t *), pthread_cond_broadcast(pthread_cond_t *);

struct sched_param {
    int sched_priority;
    char n0ir_data[4];
};

#define SCHED_OTHER 1
#define SCHED_RR    2
#define SCHED_FIFO  4
int pthread_setschedparam(pthread_t, int, const struct sched_param *), sched_get_priority_max(int),
    sched_get_priority_min(int);
int pthread_mutex_lock(pthread_mutex_t *), pthread_mutex_unlock(pthread_mutex_t *);

/* libraries */
#define RTLD_LAZY    1
#define RTLD_NOW     2
#define RTLD_DEFAULT ((void *)-2)

typedef struct {
    const char *dli_fname;
    void *dli_fbase;
    const char *dli_sname;
    void *dli_saddr;
} Dl_info;

void *dlopen(const char *, int), *dlsym(void *, const char *);
char *dlerror(void);
int dladdr(const void *, Dl_info *);

/* notifications */
uint32_t notify_post(const char *), notify_register_check(const char *, int *), notify_get_state(int, uint64_t *),
    notify_set_state(int, uint64_t);
#endif
