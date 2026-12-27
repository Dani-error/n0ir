/* n0ir_keywrap: gives iOS 6's securityd the key wrapping the device's SEP-less keystore cannot do.
 *
 * securityd encrypts every keychain item with its own random key and asks AppleKeyStore to wrap
 * that key (selector 10) or unwrap it (11). `applekeystore_sepless` answers both with BadArgument, so
 * nothing can be saved. This library, inserted into securityd, does it with AES key wrap (RFC 3394,
 * integrity checked) and a random 256-bit key made on the device at first use.
 *
 * WEAKER THAN STOCK iOS: the key is a file next to the keychain, readable by root and _securityd.
 * Anyone who can read the whole disk can read the keychain; a copy of the keychain alone is useless.
 * Accessibility classes are not enforced either (this port has no passcode). Losing the file loses
 * every saved password. */
typedef unsigned int u32;
typedef unsigned long ulong;
typedef unsigned char u8;
typedef unsigned long long u64;
extern int open(const char *, int, ...);
extern long read(int, void *, ulong);
extern long write(int, const void *, ulong);
extern int close(int);
extern int fsync(int);
extern int rename(const char *, const char *);
extern int unlink(const char *);
extern int *__error(void);
extern void syslog(int, const char *, ...);
extern int pthread_mutex_lock(void *);
extern int pthread_mutex_unlock(void *);
extern int CCSymmetricKeyWrap(u32, const u8 *, ulong, const u8 *, ulong, const u8 *, ulong, u8 *, ulong *);
extern int CCSymmetricKeyUnwrap(u32, const u8 *, ulong, const u8 *, ulong, const u8 *, ulong, u8 *, ulong *);
extern int IOConnectCallMethod(u32, u32, const u64 *, u32, const void *, ulong, u64 *, u32 *, void *, ulong *);

#ifndef KEY_FILE
#define KEY_FILE "/var/Keychains/n0ir_keywrap.key"
#endif
enum {
    O_RDONLY_ = 0,
    O_NEW_ = 0x1 | 0x200 | 0x800 /* WRONLY|CREAT|EXCL */,
    ENOENT_ = 2,
    WRAP = 10,
    UNWRAP = 11,
    E_NOT_READY = 0xe00002d8,
    E_BAD_ARG = 0xe00002c2
};

static const u8 IV[8] = {0xa6, 0xa6, 0xa6, 0xa6, 0xa6, 0xa6, 0xa6, 0xa6};

static struct {
    long sig;
    char opaque[56];
} lock = {0x32AAABA7}; /* PTHREAD_MUTEX_INITIALIZER */

static u8 key[32];
static int have_key;

/* 0 = read, 1 = no such file, -1 = there but unusable (never overwrite it: it may be recoverable) */
static int read_key(void) {
    u8 extra;
    int fd = open(KEY_FILE, O_RDONLY_);
    if (fd < 0) {
        return *__error() == ENOENT_ ? 1 : -1;
    }
    int ok = read(fd, key, 32) == 32 && read(fd, &extra, 1) == 0;
    close(fd);
    return ok ? 0 : -1;
}

static int make_key(void) {
    int fd = open("/dev/random", O_RDONLY_), ok = fd >= 0 && read(fd, key, 32) == 32;
    if (fd >= 0) {
        close(fd);
    }
    if (!ok) {
        return -1;
    }
    unlink(KEY_FILE ".new"); /* left by an interrupted run */
    if ((fd = open(KEY_FILE ".new", O_NEW_, 0600)) < 0) {
        return -1;
    }
    ok = write(fd, key, 32) == 32 && fsync(fd) == 0;
    close(fd);
    return ok && rename(KEY_FILE ".new", KEY_FILE) == 0 ? 0 : -1;
}

static int load_key(void) {
    pthread_mutex_lock(&lock);
    if (!have_key) {
        int r = read_key();
        if (r == 1) {
            r = make_key();
        }
        have_key = r == 0;
        if (r) {
            syslog(3, "n0ir_keywrap: no usable key in " KEY_FILE);
        }
    }
    pthread_mutex_unlock(&lock);
    return have_key;
}

int n0ir_IOConnectCallMethod(u32 conn, u32 sel, const u64 *in, u32 nin, const void *sin, ulong nsin, u64 *out,
                             u32 *nout, void *sout, ulong *nsout) {
    if (sel != WRAP && sel != UNWRAP) {
        return IOConnectCallMethod(conn, sel, in, nin, sin, nsin, out, nout, sout, nsout);
    }
    /* RFC 3394 works on 8-byte blocks, two or more; the wrapped form is one block longer. */
    if (!sin || !sout || !nsout || nsin % 8 || nsin < (sel == WRAP ? 16 : 24)) {
        return E_BAD_ARG;
    }
    ulong need = sel == WRAP ? nsin + 8 : nsin - 8;
    if (*nsout < need) {
        return E_BAD_ARG;
    }
    if (!load_key()) {
        return E_NOT_READY;
    }
    ulong got = need;
    int r = (sel == WRAP ? CCSymmetricKeyWrap : CCSymmetricKeyUnwrap)(1, IV, 8, key, 32, sin, nsin, sout, &got);
    if (r || got != need) {
        return E_BAD_ARG;
    }
    *nsout = need;
    return 0;
}

#ifndef N0IR_HOST_TEST
__attribute__((used, section("__DATA,__interpose"))) static const void *const interpose[] = {n0ir_IOConnectCallMethod,
                                                                                             IOConnectCallMethod};
#endif
