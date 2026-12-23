/*
 * n0ir_mount_apfs.c -- armv7(s) APFS mount helper for the iOS 6 userland.
 *
 * iOS 6 predates APFS, so its root fs ships no apfs.fs mount helper and its
 * armv7 MobileStorageMounter can't bring up our APFS data volume / remount
 * root (boot drops to recovery: "exec .../apfs.fs/.../mount_apfs: No such
 * file or directory"). But the host kernel is iOS 10's arm64 xnu, whose APFS
 * VFS mounts fine (it already mounts our root volume at boot).
 *
 * This helper calls mount(2) with the exact args struct iOS 10's own
 * /System/Library/Filesystems/apfs.fs/mount_apfs builds (RE'd from that
 * binary): APFS's fixed arm64 layout, 0x128 bytes. APFS is arm64-only, so the
 * kernel copyin's that layout regardless of the caller's bitness; an armv7
 * process reproduces it by zero-extending its 32-bit pointers into the 64-bit
 * slots (little-endian: low word = addr, high = 0).
 *
 * Built as a normal DYNAMIC iOS 6 binary (dyld + libSystem from the armv7
 * shared cache) and ad-hoc signed -- the same recipe Skeuse uses for its
 * injected armv7s tools. An earlier fully-static build was SIGKILL'd at exec
 * (iOS requires a dynamic linker + a code-signature blob). Links against a
 * compat libSystem.tbd (modern SDKs drop armv7 libSystem).
 *
 * usage (as mount(8) execs a helper):  mount_apfs [-o opts] [-u] <device> <dir>
 */

typedef unsigned int        u32;
typedef unsigned long long  u64;

/* libSystem (resolved from the iOS 6 armv7 shared cache at runtime) */
extern int  mount(const char *type, const char *dir, int flags, void *data);
extern long write(int fd, const void *buf, unsigned long n);
extern unsigned long strlen(const char *s);
extern void *memset(void *d, int c, unsigned long n);
extern int *__error(void);          /* &errno */

static void sput(const char *s){ if (s) write(2, s, strlen(s)); }

/* decimal, no division (armv7 has no hw divide -> avoid __udivsi3) */
static void sputi(int v)
{
    char b[16]; int i = 15; b[15] = 0;
    unsigned u = (v < 0) ? (unsigned)(-v) : (unsigned)v;
    if (v < 0) sput("-");
    if (!u) { sput("0"); return; }
    while (u && i > 0) {
        unsigned q = 0, r = u;
        while (r >= 10) { r -= 10; q++; }
        b[--i] = '0' + (char)r;
        u = q;
    }
    sput(&b[i]);
}

static int has(const char *hay, const char *needle)
{
    for (int i = 0; hay[i]; i++) {
        int j = 0;
        while (needle[j] && hay[i + j] == needle[j]) j++;
        if (!needle[j]) return 1;
    }
    return 0;
}

/* mount flags (sys/mount.h) */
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

/* dyld (LC_MAIN) calls this as main(argc, argv, ...) and exits with the ret */
int amain(int argc, char **argv)
{
    const char *dev = 0, *dir = 0;
    int flags = 0;

    sput("n0ir_mount_apfs:");
    for (int i = 0; i < argc; i++) { sput(" "); sput(argv[i]); }
    sput("\n");

    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (a[1] == 'u') flags |= MNT_UPDATE;
            else if (a[1] == 'r') flags |= MNT_RDONLY;
            else if (a[1] == 'o') {
                const char *o = a[2] ? a + 2 : (i + 1 < argc ? argv[++i] : "");
                if (has(o, "rdonly") || has(o, "ro")) flags |= MNT_RDONLY;
                if (has(o, "nosuid"))                 flags |= MNT_NOSUID;
                if (has(o, "nodev"))                  flags |= MNT_NODEV;
                if (has(o, "update"))                 flags |= MNT_UPDATE;
            }
            /* ignore -g/-u UID/GID etc. */
        } else if (!dev) dev = a;
        else if (!dir) dir = a;
    }

    if (!dir && dev) { dir = dev; dev = 0; }
    if (!dir) { sput("n0ir_mount_apfs: no mountpoint\n"); return 1; }

    struct apfs_mount_args args;
    memset(&args, 0, sizeof(args));
    args.specdev = dev ? (u64)(u32)(unsigned long)dev : 0;
    args.flags   = (u64)(u32)flags;
    args.mode    = 1;                 /* block-device mount */
    args.snap_a  = 0xffffffffu;
    args.snap_b  = 0xffffffffu;

    int r = mount("apfs", dir, flags, &args);
    if (r != 0) {
        int e = *__error();
        sput("n0ir_mount_apfs: mount(");
        sput(dev ? dev : "(null)"); sput(" -> "); sput(dir);
        sput(") FAILED errno="); sputi(e); sput("\n");
        return e ? e : 1;
    }
    sput("n0ir_mount_apfs: mounted "); sput(dir); sput(" OK\n");
    return 0;
}
