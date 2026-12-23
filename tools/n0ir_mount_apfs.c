/*
 * n0ir_mount_apfs.c -- armv7 APFS mount helper for the iOS 6 userland.
 *
 * iOS 6 predates APFS, so its root fs ships no apfs.fs mount helper. But the
 * host kernel is iOS 10's arm64 xnu, whose APFS VFS mounts fine (it already
 * mounts our root volume at boot). This tiny helper lets iOS 6's armv7
 * MobileStorageMounter bring up the APFS data volume / remount root by calling
 * the kernel's mount(2) syscall directly with the exact args struct that iOS
 * 10's /System/Library/Filesystems/apfs.fs/mount_apfs builds.
 *
 * The args struct is APFS's fixed arm64 layout (0x128 bytes) -- APFS is
 * arm64-only, so the kernel copyin's that layout regardless of the caller's
 * bitness. An armv7 process reproduces it by zero-extending its 32-bit
 * pointers into the 64-bit slots (little-endian: low word = addr, high = 0).
 *
 * Built fully static (no libSystem, no dyld): raw svc #0x80 syscalls and a
 * hand-written entry point, so it runs on the arm64 kernel as a 32-bit process
 * without any shared cache or dylib. Logs its argv + result to fd 2 (the boot
 * console during verbose boot) so the invocation is visible on-device.
 *
 * usage (as mount(8) execs a helper):  mount_apfs [-o opts] [-u] <device> <dir>
 */

typedef unsigned int        u32;
typedef unsigned long long  u64;

/* ---- Darwin syscall numbers (BSD, unix class; arm uses r12 + svc #0x80) ---- */
#define SYS_exit    1
#define SYS_write   4
#define SYS_mount   167

static int sys_mount(const char *type, const char *dir, int flags, void *data)
{
    register int r0 asm("r0")  = (int)type;
    register int r1 asm("r1")  = (int)dir;
    register int r2 asm("r2")  = flags;
    register int r3 asm("r3")  = (int)data;
    register int r12 asm("r12") = SYS_mount;
    register int ret asm("r0");
    asm volatile("svc #0x80\n\t"
                 "mov %0, r0\n\t"
                 : "=r"(ret)
                 : "r"(r0), "r"(r1), "r"(r2), "r"(r3), "r"(r12)
                 : "memory", "cc");
    return ret;   /* on error: carry set, r0 = errno */
}

static void sys_write(int fd, const char *buf, int n)
{
    register int r0 asm("r0")  = fd;
    register int r1 asm("r1")  = (int)buf;
    register int r2 asm("r2")  = n;
    register int r12 asm("r12") = SYS_write;
    asm volatile("svc #0x80" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r12) : "memory", "cc");
}

__attribute__((noreturn))
static void sys_exit(int code)
{
    register int r0 asm("r0")  = code;
    register int r12 asm("r12") = SYS_exit;
    asm volatile("svc #0x80" :: "r"(r0), "r"(r12) : "memory");
    for (;;) {}
}

/* ---- freestanding libc shims (clang lowers loops/struct-init to these) ---- */
void *memset(void *d, int c, unsigned long n)
{
    char *p = (char *)d;
    for (unsigned long i = 0; i < n; i++) p[i] = (char)c;
    return d;
}
unsigned long strlen(const char *s){ unsigned long n = 0; while (s && s[n]) n++; return n; }

/* ---- freestanding string helpers ---- */
static int slen(const char *s){ return (int)strlen(s); }
static void sput(const char *s){ sys_write(2, s, slen(s)); }

static int has(const char *hay, const char *needle)
{
    for (int i = 0; hay[i]; i++) {
        int j = 0;
        while (needle[j] && hay[i + j] == needle[j]) j++;
        if (!needle[j]) return 1;
    }
    return 0;
}

/* write a small unsigned int in decimal to fd 2 */
static void sputi(int v)
{
    char b[16]; int i = 15; b[15] = 0;
    unsigned u = (v < 0) ? (unsigned)(-v) : (unsigned)v;
    if (v < 0) sput("-");
    if (!u) { sput("0"); return; }
    /* divide by 10 via subtraction -- armv7 has no hw divide, avoid __udivsi3 */
    while (u && i > 0) {
        unsigned q = 0, r = u;
        while (r >= 10) { r -= 10; q++; }
        b[--i] = '0' + (char)r;
        u = q;
    }
    sput(&b[i]);
}

/* ---- mount flags (sys/mount.h) ---- */
#define MNT_RDONLY  0x00000001
#define MNT_NOSUID  0x00000008
#define MNT_NODEV   0x00000010
#define MNT_UPDATE  0x00010000

/* APFS mount args -- iOS 10 arm64 layout, 0x128 bytes (from mount_apfs RE). */
struct apfs_mount_args {
    u64  specdev;            /* 0x00  ptr to device path (zero-extended)      */
    u64  flags;              /* 0x08  copy of the mount flags                 */
    unsigned short mode;     /* 0x10  1 = block device, 2 = snapshot          */
    unsigned short _pad0;    /* 0x12                                          */
    u32  _pad1;              /* 0x14                                          */
    u32  snap_xid;           /* 0x18                                          */
    char snapname[0x100];    /* 0x1c  snapshot name                           */
    u32  snap_a;             /* 0x11c = -1 (snapshot xid default)             */
    u32  snap_b;             /* 0x120 = -1                                    */
    u32  _pad2;              /* 0x124                                         */
};                           /* sizeof == 0x128                               */

int amain(int argc, char **argv)
{
    const char *dev = 0, *dir = 0;
    int flags = 0, update = 0;

    /* log the real invocation to the boot console */
    sput("n0ir_mount_apfs:");
    for (int i = 0; i < argc; i++) { sput(" "); sput(argv[i]); }
    sput("\n");

    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (a[1] == 'u') { update = 1; flags |= MNT_UPDATE; }
            else if (a[1] == 'r') { flags |= MNT_RDONLY; }          /* -r */
            else if (a[1] == 'o') {
                const char *o = a[2] ? a + 2 : (i + 1 < argc ? argv[++i] : "");
                if (has(o, "rdonly") || has(o, "ro")) flags |= MNT_RDONLY;
                if (has(o, "nosuid"))                 flags |= MNT_NOSUID;
                if (has(o, "nodev"))                  flags |= MNT_NODEV;
                if (has(o, "update"))                 flags |= MNT_UPDATE, update = 1;
            }
            /* ignore -g/-u UID/GID etc. */
        } else if (!dev) dev = a;
        else if (!dir) dir = a;
    }

    /* mount(8) may pass only the directory for an update; tolerate it */
    if (!dir && dev) { dir = dev; dev = 0; }
    if (!dir) { sput("n0ir_mount_apfs: no mountpoint\n"); sys_exit(1); }

    struct apfs_mount_args args;
    char *p = (char *)&args;
    for (int i = 0; i < (int)sizeof(args); i++) p[i] = 0;
    args.specdev  = dev ? (u64)(u32)dev : 0;
    args.flags    = (u64)(u32)flags;
    args.mode     = 1;                 /* block-device mount */
    args.snap_a   = 0xffffffffu;
    args.snap_b   = 0xffffffffu;

    int r = sys_mount("apfs", dir, flags, &args);
    if (r != 0) {
        sput("n0ir_mount_apfs: mount(");
        sput(dev ? dev : "(null)"); sput(" -> "); sput(dir);
        sput(") FAILED errno="); sputi(r); sput("\n");
        sys_exit(r ? r : 1);
    }
    sput("n0ir_mount_apfs: mounted "); sput(dir); sput(" OK\n");
    sys_exit(0);
}

/* ---- static entry: kernel hands us [sp]=argc, [sp+4]=argv[], no crt ---- */
__attribute__((naked, noreturn))
void _start(void)
{
    asm volatile(
        "ldr r0, [sp]\n\t"        /* argc            */
        "add r1, sp, #4\n\t"      /* argv            */
        "bl  _amain\n\t"          /* amain(argc, argv) */
        "mov r12, #1\n\t"         /* SYS_exit        */
        "svc #0x80\n\t"
    );
}
