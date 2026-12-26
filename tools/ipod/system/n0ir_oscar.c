/* n0ir_oscar: start the A8's M8 motion chip ("Oscar") by giving the iOS 10 kernel its firmware, as iOS 10's oscard does.
 * The driver publishes an AppleOscarFirmware service that names the file each time the chip needs one; this sends
 * /usr/standalone/firmware/oscar/<name> to it (external method 0, the whole file). Without it there is no accelerometer
 * or gyroscope, so iOS 6 never rotates. Stays running, for the times the driver restarts the chip.
 * Build: tools/scripts/build_ipod.sh */
typedef unsigned int u32; typedef unsigned long ulong; typedef long long i64;
extern void *dlopen(const char *, int); extern void *dlsym(void *, const char *); extern int snprintf(char *, ulong, const char *, ...);
extern int open(const char *, int, ...); extern long read(int, void *, ulong); extern int close(int); extern void *malloc(ulong); extern void free(void *);
extern i64 lseek(int, i64, int); extern long write(int, const void *, ulong); extern u32 mach_task_self_;
#define P(...) do { char b_[300]; int n_ = snprintf(b_, sizeof b_, __VA_ARGS__); write(1, b_, n_ < 300 ? n_ : 299); } while (0)
#define F(ret, name, args) static ret (*name) args;
#define L(name) if (!(name = dlsym((void *)-2, #name))) { P("n0ir_oscar: missing %s\n", #name); return 1; }
F(void *, IOServiceMatching, (const char *)) F(void *, IONotificationPortCreate, (u32)) F(void *, IONotificationPortGetRunLoopSource, (void *))
F(int, IOServiceAddMatchingNotification, (void *, const char *, void *, void (*)(void *, u32), void *, u32 *)) F(u32, IOIteratorNext, (u32))
F(int, IOServiceOpen, (u32, u32, u32, u32 *)) F(int, IOServiceClose, (u32)) F(int, IOObjectRelease, (u32))
F(int, IOConnectCallStructMethod, (u32, u32, const void *, ulong, void *, ulong *)) F(void *, IORegistryEntryCreateCFProperty, (u32, void *, void *, u32))
F(void *, CFStringCreateWithCString, (void *, const char *, u32)) F(unsigned char, CFStringGetCString, (void *, char *, long, u32)) F(void, CFRelease, (void *))
F(void *, CFRunLoopGetCurrent, (void)) F(void, CFRunLoopAddSource, (void *, void *, void *)) F(void, CFRunLoopRun, (void))

static void load(u32 svc) {
    char name[128] = "CoreMotionOscarFirmware.image", path[256];     /* oscard's default */
    void *key = CFStringCreateWithCString(0, "firmware-image", 0x08000100), *v = IORegistryEntryCreateCFProperty(svc, key, 0, 0);
    if (v) { CFStringGetCString(v, name, sizeof name, 0x08000100); CFRelease(v); }
    CFRelease(key);
    snprintf(path, sizeof path, "/usr/standalone/firmware/oscar/%s", name);
    int fd = open(path, 0); if (fd < 0) { P("n0ir_oscar: no %s\n", path); return; }
    long n = (long)lseek(fd, 0, 2), got = 0, r; lseek(fd, 0, 0);
    char *b = malloc(n);
    while (b && got < n && (r = read(fd, b + got, n - got)) > 0) got += r;
    close(fd);
    u32 c = 0; int e = got == n ? IOServiceOpen(svc, mach_task_self_, 0, &c) : -1, e2 = -1;
    if (!e) { e2 = IOConnectCallStructMethod(c, 0, b, n, 0, 0); IOServiceClose(c); }
    P("n0ir_oscar: %s, %ld bytes: open %x, load %x\n", name, n, e, e2);
    free(b);
}
static void matched(void *ctx, u32 it) { u32 s; while ((s = IOIteratorNext(it))) { load(s); IOObjectRelease(s); } }

int main(void) {
    dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", 2); dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 2);
    L(IOServiceMatching) L(IONotificationPortCreate) L(IONotificationPortGetRunLoopSource) L(IOServiceAddMatchingNotification) L(IOIteratorNext)
    L(IOServiceOpen) L(IOServiceClose) L(IOObjectRelease) L(IOConnectCallStructMethod) L(IORegistryEntryCreateCFProperty)
    L(CFStringCreateWithCString) L(CFStringGetCString) L(CFRelease) L(CFRunLoopGetCurrent) L(CFRunLoopAddSource) L(CFRunLoopRun)
    void **mode = dlsym((void *)-2, "kCFRunLoopDefaultMode"), *port = IONotificationPortCreate(0); u32 it = 0;
    if (!mode || !port) return 1;
    CFRunLoopAddSource(CFRunLoopGetCurrent(), IONotificationPortGetRunLoopSource(port), *mode);
    int e = IOServiceAddMatchingNotification(port, "IOServiceFirstMatch", IOServiceMatching("AppleOscarFirmware"), matched, 0, &it);
    if (e) { P("n0ir_oscar: notification %x\n", e); return 1; }
    matched(0, it); CFRunLoopRun(); return 0;
}
