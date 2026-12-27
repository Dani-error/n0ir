/* n0ir installer: the program the install ramdisk runs instead of Apple's restored_external.
 *
 * It draws the n0ir screen, brings up USB and does what the computer asks: read or write raw
 * blocks, run a tool of the ramdisk, mount HFS+, unpack a tar stream. All decisions (and all
 * checks before anything is erased) are made on the computer, in n0ir/install.py.
 *
 * Protocol, on TCP port 1337 through usbmux: one request per line, fields separated by tabs.
 * Every answer starts with a line "ok ..." or "err ...".
 *   hello                          version, model, board, colours, block size and count
 *   screen <percent> <title> <detail> <hint>        percent -1: busy, -2: failed
 *   read <dev> <offset> <length>   answer: "ok <length>", then the bytes
 *   write <dev> <offset> <length>  then the bytes
 *   blocks <dev>                   size of a device in blocks (err: no such device)
 *   probe                          look at the partition table again
 *   run <path> [arg...]            answer: "ok <exit status> <length>", then the output
 *   mount <dev> <dir>   umount <dir>   sync   reboot
 *   cat <path>                     answer: "ok <length>", then the bytes; "ok -1" if there is no such file
 *   untar <dir> <total>            then chunks (u32 little-endian length, bytes), 0 ends
 *
 * Build: tools/scripts/build_installer.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <CoreFoundation/CoreFoundation.h>
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>
#include "screen.h"

#define PORT               1337
#define VERSION            1
#define DKIOCGETBLOCKSIZE  _IOR('d', 24, uint32_t)
#define DKIOCGETBLOCKCOUNT _IOR('d', 25, uint64_t)

static void say(const char *f, ...) {
    va_list a;
    va_start(a, f);
    vfprintf(stderr, f, a);
    va_end(a);
    fputc('\n', stderr);
}

/* ------------------------------------------------------------------ private frameworks */
typedef uint32_t io_object;
static io_object (*IOServiceGetMatchingService_)(uint32_t, CFDictionaryRef);
static CFMutableDictionaryRef (*IOServiceMatching_)(const char *);
static CFMutableDictionaryRef (*IOBSDNameMatching_)(uint32_t, uint32_t, const char *);
static io_object (*IORegistryEntryFromPath_)(uint32_t, const char *);
static CFTypeRef (*IORegistryEntryCreateCFProperty_)(io_object, CFStringRef, CFAllocatorRef, uint32_t);
static int (*IORegistryEntrySetCFProperties_)(io_object, CFTypeRef);
static int (*IORegistryEntryGetChildIterator_)(io_object, const char *, io_object *);
static io_object (*IOIteratorNext_)(io_object);
static int (*IOServiceRequestProbe_)(io_object, uint32_t);
static int (*IOObjectRelease_)(io_object);
static void *iokit;
#define LOAD(lib, name) (*(void **)&name##_ = dlsym(lib, #name))

static void load_iokit(void) {
    iokit = dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", RTLD_NOW);
    LOAD(iokit, IOServiceGetMatchingService);
    LOAD(iokit, IOServiceMatching);
    LOAD(iokit, IOBSDNameMatching);
    LOAD(iokit, IORegistryEntryFromPath);
    LOAD(iokit, IORegistryEntryCreateCFProperty);
    LOAD(iokit, IORegistryEntrySetCFProperties);
    LOAD(iokit, IORegistryEntryGetChildIterator);
    LOAD(iokit, IOIteratorNext);
    LOAD(iokit, IOServiceRequestProbe);
    LOAD(iokit, IOObjectRelease);
}

/* ------------------------------------------------------------------ screen */
static uint32_t body_colour = 0xffb9b7ba, glass_colour = 0xff000000;

/* /device-tree/product device-colors: version (00 02 00 00), body, glass, each 0x00RRGGBB. */
static void read_colours(void) {
    io_object e = IORegistryEntryFromPath_(0, "IODeviceTree:/product");
    if (!e) {
        return;
    }
    CFDataRef d = IORegistryEntryCreateCFProperty_(e, CFSTR("device-colors"), NULL, 0);
    if (d && CFGetTypeID(d) == CFDataGetTypeID() && CFDataGetLength(d) >= 12) {
        uint32_t v[3];
        memcpy(v, CFDataGetBytePtr(d), 12);
        if (v[1]) {
            body_colour = v[1] | 0xff000000u;
            glass_colour = v[2] | 0xff000000u;
        }
    }
    if (d) {
        CFRelease(d);
    }
    IOObjectRelease_(e);
}

static pthread_mutex_t state_lock = PTHREAD_MUTEX_INITIALIZER;
static screen_state state = {
    .title = "Starting", .detail = "Waiting for your computer", .hint = "Keep the cable plugged in", .percent = -1};
static char display_note[80] = "not opened";

typedef struct {
    double x, y, w, h;
} rect;

static struct {
    void *fb, *surface[2];
    canvas c[2];
    int (*begin)(void *, int *), (*end)(void *);
    int (*layer)(void *, int, void *, rect, rect, int);
    int (*lock)(void *, uint32_t, void *), (*unlock)(void *, uint32_t, void *);
} display;

static void set_num(CFMutableDictionaryRef d, void *lib, const char *key, int64_t v) {
    CFStringRef *k = dlsym(lib, key);
    CFNumberRef n = CFNumberCreate(NULL, kCFNumberSInt64Type, &v);
    if (k) {
        CFDictionarySetValue(d, *k, n);
    }
    CFRelease(n);
}

/* The same steps as Apple's own restore program. */
static int open_display(void) {
    void *f = dlopen("/System/Library/PrivateFrameworks/IOMobileFramebuffer.framework/IOMobileFramebuffer", RTLD_NOW);
    void *s = dlopen("/System/Library/PrivateFrameworks/IOSurface.framework/IOSurface", RTLD_NOW);
    if (!f || !s) {
        snprintf(display_note, sizeof display_note, "no framebuffer library");
        return 0;
    }
    int (*get_main)(void **) = dlsym(f, "IOMobileFramebufferGetMainDisplay");
    int (*get_size)(void *, double *) = dlsym(f, "IOMobileFramebufferGetDisplaySize");
    int (*power)(void *, int) = dlsym(f, "IOMobileFramebufferRequestPowerChange");
    void *(*create)(CFDictionaryRef) = dlsym(s, "IOSurfaceCreate");
    void *(*base)(void *) = dlsym(s, "IOSurfaceGetBaseAddress");
    size_t (*row)(void *) = dlsym(s, "IOSurfaceGetBytesPerRow");
    *(void **)&display.lock = dlsym(s, "IOSurfaceLock");
    *(void **)&display.unlock = dlsym(s, "IOSurfaceUnlock");
    *(void **)&display.begin = dlsym(f, "IOMobileFramebufferSwapBegin");
    *(void **)&display.layer = dlsym(f, "IOMobileFramebufferSwapSetLayer");
    *(void **)&display.end = dlsym(f, "IOMobileFramebufferSwapEnd");
    if (!get_main || !get_size || !create || !base || !row || !display.lock || !display.unlock || !display.begin ||
        !display.layer || !display.end) {
        snprintf(display_note, sizeof display_note, "framebuffer library lacks a function");
        return 0;
    }
    double size[2] = {0, 0};
    int e = get_main(&display.fb);
    if (e || !display.fb) {
        snprintf(display_note, sizeof display_note, "open failed %x", e);
        return 0;
    }
    e = get_size(display.fb, size);
    int w = (int)size[0], h = (int)size[1];
    if (e || w < 320 || h < 480) {
        snprintf(display_note, sizeof display_note, "size failed %x %dx%d", e, w, h);
        return 0;
    }
    for (int i = 0; i < 2; i++) {
        CFMutableDictionaryRef d =
            CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
        set_num(d, s, "kIOSurfaceBytesPerRow", (w * 4 + 63) & ~63);
        set_num(d, s, "kIOSurfaceWidth", w);
        set_num(d, s, "kIOSurfaceHeight", h);
        set_num(d, s, "kIOSurfacePixelFormat", 0x42475241); /* 'BGRA' */
        set_num(d, s, "kIOSurfaceBytesPerElement", 4);
        set_num(d, s, "kIOSurfaceCacheMode", 0x400); /* write-combined, so no flushing */
        void *surf = display.surface[i] = create(d);
        CFRelease(d);
        if (!surf || display.lock(surf, 0, NULL)) {
            snprintf(display_note, sizeof display_note, "no surface");
            return 0;
        }
        display.c[i] = (canvas){base(surf), (int)(row(surf) / 4), w, h};
    }
    if (power) {
        power(display.fb, 1);
    }
    snprintf(display_note, sizeof display_note, "%dx%d", w, h);
    return 1;
}

static void *draw_loop(void *arg) {
    (void)arg;
    palette pal = palette_for(body_colour, glass_colour);
    palette bad = palette_for(0xffe0404a, glass_colour);
    screen_state shown = {.percent = -99};
    static uint32_t *back; /* drawing on the surface itself is slow */
    canvas b = display.c[0];
    b.stride = b.w;
    back = malloc((size_t)b.w * b.h * 4);
    b.px = back;
    for (int n = 0; back;) {
        pthread_mutex_lock(&state_lock);
        if (state.percent < 0 && !state.failed) {
            state.tick++;
        }
        screen_state now = state;
        pthread_mutex_unlock(&state_lock);
        if (memcmp(&now, &shown, sizeof now)) {
            canvas *c = &display.c[n];
            draw_screen(&b, now.failed ? &bad : &pal, &now);
            for (int y = 0; y < b.h; y++) {
                memcpy(c->px + y * c->stride, back + y * b.w, (size_t)b.w * 4);
            }
            int token = 0;
            rect r = {0, 0, b.w, b.h};
            int e = display.begin(display.fb, &token);
            if (!e) {
                display.layer(display.fb, 1, display.surface[n], r, r, 0);
                e = display.end(display.fb);
            }
            if (e) {
                snprintf(display_note, sizeof display_note, "swap failed %x", e);
            }
            shown = now;
            n ^= 1;
        }
        usleep(100000);
    }
    return NULL;
}

/* ------------------------------------------------------------------ USB */
static int start_usb(void) {
    CFTypeRef (*describe)(CFAllocatorRef, CFStringRef) = dlsym(iokit, "IOUSBDeviceDescriptionCreateWithType");
    void (*serial)(CFTypeRef, CFStringRef) = dlsym(iokit, "IOUSBDeviceDescriptionSetSerialString");
    int (*controller)(CFAllocatorRef, CFTypeRef *) = dlsym(iokit, "IOUSBDeviceControllerCreate");
    int (*apply)(CFTypeRef, CFTypeRef) = dlsym(iokit, "IOUSBDeviceControllerSetDescription");
    if (!describe || !serial || !controller || !apply) {
        return 0;
    }
    CFTypeRef d = describe(NULL, CFSTR("standardMuxOnly")), c = NULL;
    if (!d) {
        return 0;
    }
    serial(d, CFSTR("n0ir installer"));
    while (controller(NULL, &c)) {
        say("no USB device controller yet");
        sleep(1);
    }
    apply(c, d);
    CFRelease(d);
    CFRelease(c);
    for (int i = 0; i < 20; i++) {
        io_object s = IOServiceGetMatchingService_(0, IOServiceMatching_("AppleUSBDeviceMux"));
        if (s) {
            IOObjectRelease_(s);
            return 1;
        }
        sleep(1);
    }
    return 0;
}

/* Without this the watchdog resets the device, as nobody checks in. */
static void stop_watchdog(void) {
    io_object s = IOServiceGetMatchingService_(0, IOServiceMatching_("IOWatchDogTimer"));
    if (!s) {
        return;
    }
    int zero = 0;
    CFNumberRef n = CFNumberCreate(NULL, kCFNumberIntType, &zero);
    IORegistryEntrySetCFProperties_(s, n);
    CFRelease(n);
    IOObjectRelease_(s);
}

/* ------------------------------------------------------------------ connection */
static int conn = -1;

static int get(void *buf, size_t n) {
    for (size_t got = 0; got < n;) {
        ssize_t r = read(conn, (char *)buf + got, n - got);
        if (r < 0 && errno == EINTR) {
            continue;
        }
        if (r <= 0) {
            return 0;
        }
        got += (size_t)r;
    }
    return 1;
}

static int put(int fd, const void *buf, size_t n) {
    for (size_t done = 0; done < n;) {
        ssize_t r = write(fd, (const char *)buf + done, n - done);
        if (r < 0 && errno == EINTR) {
            continue;
        }
        if (r <= 0) {
            return 0;
        }
        done += (size_t)r;
    }
    return 1;
}

static void answer(const char *f, ...) {
    char b[700];
    va_list a;
    va_start(a, f);
    int n = vsnprintf(b, sizeof b - 1, f, a);
    va_end(a);
    if (n > (int)sizeof b - 2) {
        n = sizeof b - 2;
    }
    b[n++] = '\n';
    put(conn, b, (size_t)n);
}

/* ------------------------------------------------------------------ requests */
static char buffer[1 << 20];

static const char *dev_path(const char *name, char *out, size_t n) {
    if (strncmp(name, "disk0", 5) || strchr(name, '/')) {
        return NULL; /* never anything but the storage */
    }
    snprintf(out, n, "/dev/r%s", name);
    return out;
}

static void do_blocks(const char *name) {
    char p[64];
    uint32_t size = 0;
    uint64_t count = 0;
    int fd = dev_path(name, p, sizeof p) ? open(p, O_RDONLY) : -1;
    if (fd < 0 || ioctl(fd, DKIOCGETBLOCKSIZE, &size) || ioctl(fd, DKIOCGETBLOCKCOUNT, &count)) {
        answer("err %s: %s", name, strerror(errno));
    } else {
        answer("ok %u %llu", size, count);
    }
    if (fd >= 0) {
        close(fd);
    }
}

static void do_hello(void) {
    char model[64] = "", board[64] = "";
    size_t n = sizeof model;
    sysctlbyname("hw.machine", model, &n, NULL, 0);
    n = sizeof board;
    sysctlbyname("hw.model", board, &n, NULL, 0);
    answer("ok %d\t%s\t%s\t%06x\t%06x\t%s", VERSION, model, board, body_colour & 0xffffff, glass_colour & 0xffffff,
           display_note);
}

static void do_block_io(int writing, const char *name, long long off, long long len) {
    char p[64];
    int ok = len > 0 && len <= (long long)sizeof buffer, e = EINVAL;
    if (writing && ok && !get(buffer, (size_t)len)) {
        return;
    }
    if (ok && dev_path(name, p, sizeof p)) {
        int fd = open(p, writing ? O_RDWR : O_RDONLY);
        if (fd >= 0) {
            ssize_t r = writing ? pwrite(fd, buffer, (size_t)len, off) : pread(fd, buffer, (size_t)len, off);
            e = r == len ? 0 : r < 0 ? errno : EIO;
            if (close(fd) && !e) {
                e = errno;
            }
        } else {
            e = errno;
        }
    }
    if (e) {
        answer("err %s: %s", name, strerror(e));
        return;
    }
    answer("ok %lld", len);
    if (!writing) {
        put(conn, buffer, (size_t)len);
    }
}

/* A file of a mounted volume, so that settings can be added to instead of replaced. */
static void do_cat(const char *path) {
    struct stat st;
    int fd =
        strncmp(path, "/mnt", 4) || strstr(path, "/../") ? (errno = EINVAL, -1) : open(path, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) {
        if (errno == ENOENT) {
            answer("ok -1");
        } else {
            answer("err %s: %s", path, strerror(errno));
        }
        return;
    }
    if (fstat(fd, &st) || !S_ISREG(st.st_mode)) {
        answer("err %s: not a file", path);
        close(fd);
        return;
    }
    answer("ok %lld", (long long)st.st_size);
    for (long long left = st.st_size; left > 0;) {
        size_t k = left < (long long)sizeof buffer ? (size_t)left : sizeof buffer;
        ssize_t r = read(fd, buffer, k);
        if (r <= 0) {
            shutdown(conn, SHUT_RDWR);
            break;
        } /* the length is promised already */
        if (!put(conn, buffer, (size_t)r)) {
            break;
        }
        left -= r;
    }
    close(fd);
}

/* Ask the partition scheme to read the new table, so the partitions appear without a reboot. */
static void do_probe(void) {
    io_object disk = IOServiceGetMatchingService_(0, IOBSDNameMatching_(0, 0, "disk0")), it = 0, s;
    int n = 0, e = -1;
    if (disk && !IORegistryEntryGetChildIterator_(disk, "IOService", &it)) {
        while ((s = IOIteratorNext_(it))) {
            int r = IOServiceRequestProbe_(s, 0);
            if (!r) {
                e = 0;
                n++;
            } else if (e) {
                e = r;
            }
            IOObjectRelease_(s);
        }
    }
    if (it) {
        IOObjectRelease_(it);
    }
    if (disk) {
        IOObjectRelease_(disk);
    }
    if (e) {
        answer("err probe: %x", e);
    } else {
        answer("ok %d", n);
    }
}

static void do_run(char **argv) {
    int out[2];
    if (pipe(out)) {
        answer("err pipe: %s", strerror(errno));
        return;
    }
    pid_t pid = fork();
    if (!pid) {
        int null = open("/dev/null", O_RDONLY);
        dup2(null, 0);
        dup2(out[1], 1);
        dup2(out[1], 2);
        for (int i = 3; i < 64; i++) {
            close(i);
        }
        execv(argv[0], argv);
        _exit(127);
    }
    close(out[1]);
    size_t len = 0;
    char spill[4096];
    for (;;) {
        int full = len >= sizeof buffer;
        ssize_t r = read(out[0], full ? spill : buffer + len, full ? sizeof spill : sizeof buffer - len);
        if (r < 0 && errno == EINTR) {
            continue;
        }
        if (r <= 0) {
            break;
        }
        if (!full) {
            len += (size_t)r;
        }
    }
    close(out[0]);
    int st = -1;
    if (pid < 0) {
        answer("err fork: %s", strerror(errno));
        return;
    }
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR)
        ;
    answer("ok %d %zu", WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st), len);
    put(conn, buffer, len);
}

/* bsd/hfs/hfs_mount.h. mount_hfs itself refuses to run in a restore ramdisk: it looks for a
 * "re-key environment" that is not there. The kernel does not mind. */
struct hfs_mount_args {
    char *fspec;
    uint32_t uid, gid;
    uint16_t mask;
    uint32_t encoding;
    struct timezone tz;
    int flags, journal_tbuffer_size, journal_flags, journal_disable;
};

static void do_mount(const char *name, const char *dir) {
    char dev[64];
    snprintf(dev, sizeof dev, "/dev/%s", name);
    struct hfs_mount_args a = {.fspec = dev, .uid = 99, .gid = 99};
    if (mount("hfs", dir, 0, &a)) {
        answer("err mount %s: %s", name, strerror(errno));
    } else {
        answer("ok");
    }
}

/* ---- tar ---- */
static uint32_t chunk_left;
static int chunk_end, lost;
static unsigned long long tar_done, tar_total;

/* 1: got all of it, 0: the stream ended or broke */
static int tar_get(char *p, size_t n) {
    while (n) {
        if (!chunk_left) {
            if (chunk_end) {
                return 0;
            }
            if (!get(&chunk_left, 4)) {
                lost = chunk_end = 1;
                return 0;
            }
            if (!chunk_left) {
                chunk_end = 1;
                return 0;
            }
        }
        size_t k = n < chunk_left ? n : chunk_left;
        if (!get(p, k)) {
            lost = chunk_end = 1;
            return 0;
        }
        p += k;
        n -= k;
        chunk_left -= (uint32_t)k;
        tar_done += k;
        if (tar_total) {
            pthread_mutex_lock(&state_lock);
            int pc = (int)(tar_done * 100 / tar_total);
            state.percent = pc > 100 ? 100 : pc;
            pthread_mutex_unlock(&state_lock);
        }
    }
    return 1;
}

static unsigned long long number(const char *p, int w) { /* octal, or base-256 for big values */
    unsigned long long v = 0;
    if (*p & 0x80) {
        for (int i = 1; i < w; i++) {
            v = v << 8 | (uint8_t)p[i];
        }
        return v;
    }
    for (int i = 0; i < w && p[i]; i++) {
        if (p[i] >= '0' && p[i] <= '7') {
            v = v << 3 | (unsigned)(p[i] - '0');
        }
    }
    return v;
}

static void make_parents(char *path) {
    for (char *p = path + 1; (p = strchr(p, '/')); p++) {
        *p = 0;
        mkdir(path, 0755);
        *p = '/';
    }
}

static void do_untar(const char *dir, unsigned long long total) {
    char h[512], path[3000], error[400] = "";
    static char name[2048], link_[2048];
    long files = 0, dirs = 0, links = 0;
    chunk_left = 0;
    chunk_end = lost = 0;
    tar_done = 0;
    tar_total = total;
    name[0] = link_[0] = 0;
#define FAIL(what)                                                                                                     \
    do {                                                                                                               \
        if (!error[0])                                                                                                 \
            snprintf(error, sizeof error, "%s %.200s: %s", what, path, strerror(errno));                               \
    } while (0)
    path[0] = 0;
    while (tar_get(h, 512)) {
        unsigned sum = 0;
        for (int i = 0; i < 512; i++) {
            sum += i >= 148 && i < 156 ? ' ' : (uint8_t)h[i];
        }
        if (sum == 8 * ' ') {
            continue; /* end-of-archive block */
        }
        if (sum != number(h + 148, 8)) {
            errno = EILSEQ;
            FAIL("bad tar header after");
            break;
        }
        unsigned long long size = number(h + 124, 12), pad = (512 - size % 512) % 512;
        char type = h[156];
        if (type == 'L' || type == 'K') {
            char *to = type == 'L' ? name : link_;
            if (size >= sizeof name) {
                errno = ENAMETOOLONG;
                FAIL("name after");
                break;
            }
            if (!tar_get(to, (size_t)size) || (pad && !tar_get(h, (size_t)pad))) {
                break;
            }
            to[size] = 0;
            continue;
        }
        if (!name[0]) {
            snprintf(name, sizeof name, "%.100s", h);
        }
        if (!link_[0]) {
            snprintf(link_, sizeof link_, "%.100s", h + 157);
        }
        const char *rel = strncmp(name, "./", 2) ? name : name + 2;
        snprintf(path, sizeof path, "%s/%s", dir, rel);
        size_t l = strlen(path);
        while (l > 1 && path[l - 1] == '/') {
            path[--l] = 0;
        }
        mode_t mode = (mode_t)number(h + 100, 8) & 07777;
        uid_t uid = (uid_t)number(h + 108, 8);
        gid_t gid = (gid_t)number(h + 116, 8);
        struct timeval when[2] = {{(time_t)number(h + 136, 12), 0}, {(time_t)number(h + 136, 12), 0}};
        if (strstr(path, "/../")) {
            errno = EINVAL;
            FAIL("path");
            break;
        }
        make_parents(path);
        if (type == '5') {
            if (mkdir(path, 0755) && errno != EEXIST) {
                FAIL("directory");
            }
            if (chown(path, uid, gid) || chmod(path, mode)) {
                FAIL("owner of");
            }
            dirs++;
        } else if (type == '2') {
            unlink(path);
            if (symlink(link_, path) || lchown(path, uid, gid)) {
                FAIL("link");
            }
            links++;
        } else if (type == '0' || !type) {
            unlink(path); /* it could be a link, and that would be followed into the ramdisk */
            int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
            if (fd < 0) {
                FAIL("file");
            }
            unsigned long long left = size;
            while (left) {
                size_t k = left < sizeof buffer ? (size_t)left : sizeof buffer;
                if (!tar_get(buffer, k)) {
                    break;
                }
                if (fd >= 0 && !put(fd, buffer, k)) {
                    FAIL("file");
                    close(fd);
                    fd = -1;
                }
                left -= k;
            }
            if (left) {
                errno = EPIPE;
                FAIL("incomplete");
            }
            if (pad && !left) {
                tar_get(h, (size_t)pad);
            }
            /* chown clears the set-user-id bit, so the mode comes after it */
            if (fd >= 0 && (fchown(fd, uid, gid) || fchmod(fd, mode))) {
                FAIL("owner of");
            }
            if (fd >= 0) {
                futimes(fd, when);
                if (close(fd)) {
                    FAIL("file");
                }
            }
            files++;
        } else {
            errno = ENOTSUP;
            FAIL("entry type of");
            break;
        }
        name[0] = link_[0] = 0;
    }
    while (!chunk_end && tar_get(buffer, chunk_left && chunk_left < sizeof buffer ? chunk_left : 1))
        ;
    if (lost) {
        return;
    }
    if (error[0]) {
        answer("err %s", error);
    } else {
        answer("ok %ld %ld %ld", files, dirs, links);
    }
}

static void serve(void) {
    char line[4096], *arg[64];
    for (;;) {
        size_t n = 0;
        while (n < sizeof line - 1 && get(line + n, 1) && line[n] != '\n') {
            n++;
        }
        if (n == sizeof line - 1 || line[n] != '\n') {
            return;
        }
        line[n] = 0;
        int c = 0;
        for (char *p = line; p && c < 63;) {
            arg[c++] = p;
            if ((p = strchr(p, '\t'))) {
                *p++ = 0;
            }
        }
        arg[c] = NULL;
        const char *cmd = arg[0];
        line[sizeof line - 1] = 0;
        if (!strcmp(cmd, "hello")) {
            do_hello();
        } else if (!strcmp(cmd, "screen") && c == 5) {
            pthread_mutex_lock(&state_lock);
            int pc = atoi(arg[1]);
            state.failed = pc == -2;
            state.percent = pc < 0 ? -1 : pc;
            snprintf(state.title, sizeof state.title, "%s", arg[2]);
            snprintf(state.detail, sizeof state.detail, "%s", arg[3]);
            snprintf(state.hint, sizeof state.hint, "%s", arg[4]);
            pthread_mutex_unlock(&state_lock);
            answer("ok");
        } else if (!strcmp(cmd, "read") && c == 4) {
            do_block_io(0, arg[1], atoll(arg[2]), atoll(arg[3]));
        } else if (!strcmp(cmd, "write") && c == 4) {
            do_block_io(1, arg[1], atoll(arg[2]), atoll(arg[3]));
        } else if (!strcmp(cmd, "blocks") && c == 2) {
            do_blocks(arg[1]);
        } else if (!strcmp(cmd, "probe")) {
            do_probe();
        } else if (!strcmp(cmd, "run") && c > 1) {
            do_run(arg + 1);
        } else if (!strcmp(cmd, "mount") && c == 3) {
            do_mount(arg[1], arg[2]);
        } else if (!strcmp(cmd, "umount") && c == 2) {
            if (unmount(arg[1], 0)) {
                answer("err umount %s: %s", arg[1], strerror(errno));
            } else {
                answer("ok");
            }
        } else if (!strcmp(cmd, "cat") && c == 2) {
            do_cat(arg[1]);
        } else if (!strcmp(cmd, "untar") && c == 3) {
            do_untar(arg[1], strtoull(arg[2], NULL, 10));
        } else if (!strcmp(cmd, "sync")) {
            sync();
            answer("ok");
        } else if (!strcmp(cmd, "reboot")) {
            answer("ok");
            sync();
            char *a[] = {"/sbin/reboot", NULL};
            if (!fork()) {
                execv(a[0], a);
                _exit(127);
            }
        } else {
            answer("err unknown request %.40s", cmd);
            return;
        }
    }
}

static int listen_on(int port) {
    int s = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_ANY)};
    fcntl(s, F_SETFD, FD_CLOEXEC);
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    while (bind(s, (struct sockaddr *)&a, sizeof a)) {
        sleep(1);
    }
    listen(s, 2);
    return s;
}

/* Linux's usbmuxd asks a new device what it is and hides it unless something answers. Say what Apple's restore program
 * would. Only to usbmuxd: a Mac would take us for a device that waits for a restore. */
static void *introduce(void *arg) {
    static const char reply[] =
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<plist version=\"1.0\"><dict><key>Request</key>"
        "<string>QueryType</string><key>Result</key><string>Success</string><key>Type</key>"
        "<string>com.apple.mobile.restored</string></dict></plist>\n";
    int s = (int)(intptr_t)arg;
    for (;;) {
        int c = accept(s, NULL, NULL);
        if (c < 0) {
            usleep(100000);
            continue;
        }
        fcntl(c, F_SETFD, FD_CLOEXEC);
        struct timeval limit = {5, 0};
        setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
        uint32_t n;
        char ask[4096];
        /* It can ask more than once before it hangs up. */
        while (recv(c, &n, 4, MSG_WAITALL) == 4 && (n = ntohl(n)) < sizeof ask &&
               recv(c, ask, n, MSG_WAITALL) == (ssize_t)n) {
            ask[n] = 0;
            if (!strstr(ask, "QueryType") || !strstr(ask, "<string>usbmuxd</string>")) {
                break;
            }
            n = htonl(sizeof reply - 1);
            write(c, &n, 4);
            write(c, reply, sizeof reply - 1);
        }
        close(c);
    }
}

int main(void) {
    signal(SIGPIPE, SIG_IGN);
    load_iokit();
    stop_watchdog();
    read_colours();
    pthread_t t;
    if (open_display()) {
        pthread_create(&t, NULL, draw_loop, NULL);
    }
    say("n0ir installer: display %s", display_note);
    int s = listen_on(PORT);
    pthread_create(&t, NULL, introduce, (void *)(intptr_t)listen_on(62078)); /* before USB: it is asked only once */
    if (!start_usb()) {
        say("n0ir installer: USB did not start");
    }
    for (;;) {
        conn = accept(s, NULL, NULL);
        if (conn < 0) {
            usleep(100000);
            continue;
        }
        fcntl(conn, F_SETFD, FD_CLOEXEC);
        serve();
        close(conn);
    }
}
