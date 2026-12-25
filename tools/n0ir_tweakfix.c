/* n0ir_tweakfix [--watch] [file or folder ...]: make old 32-bit libraries loadable on the A8's 16 KB pages.
 *
 * Libraries of iOS 6's time have 4 KB segments. __LINKEDIT then starts in the 16 KB page where __DATA ends, that page
 * becomes read-only and dyld dies writing to __DATA (SIGBUS). Moving only __LINKEDIT's address to the next 16 KB
 * boundary is enough (as realign_linkedit_16k in n0ir/ios6.py, method from Skeuse's patch_linkedit16k.py).
 *
 * Cydia Substrate refuses libraries with ANY segment off a 16 KB boundary. In SubstrateLoader.dylib that check is
 * narrowed to __LINKEDIT, so a library that was not converted yet is skipped and cannot crash the program loading it.
 *
 * Without arguments: the folders packages put libraries in. --watch: convert, then stay and convert again after every
 * change, once nothing has changed for two seconds. (launchd's WatchPaths never fires on this kernel.)
 * A file is replaced by rename, never written in place: the kernel keeps a signature per inode, and it may be in use.
 * Build: tools/build_ios6_helpers.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <CommonCrypto/CommonDigest.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/stat.h>
#include <unistd.h>

typedef unsigned char u8;
typedef unsigned int u32;
#define PAGE 0x4000u
#define SUFFIX ".n0irfix"

static const char *folders[] = { "/Library/MobileSubstrate/DynamicLibraries", "/Library/PreferenceBundles",
                                 "/Library/Frameworks", 0 };
static u32 le(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }
static u32 be(const u8 *p) { return p[3] | p[2] << 8 | p[1] << 16 | (u32)p[0] << 24; }
static void put(u8 *p, u32 v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static int inside(u32 off, u32 len, u32 size) { return off <= size && len <= size - off; }
static int failed;

static void say(const char *path, const char *what) {
    char b[1400];
    int n = snprintf(b, sizeof b, "%s: %s\n", path, what);
    write(1, b, n < (int)sizeof b ? n : (int)sizeof b - 1);
}

/* Redo the page hashes a changed range [at, at+len) belongs to, in one CodeDirectory. */
static int rehash(u8 *s, u32 size, u8 *cd, u32 room, u32 at, u32 len) {
    if (room < 44 || be(cd) != 0xfade0c02) return -1;
    u32 hashes = be(cd + 16), count = be(cd + 28), limit = be(cd + 32), hsize = cd[36], type = cd[37], shift = cd[39];
    if (limit > size || shift < 12 || shift > 16 || !((type == 1 && hsize == 20) || (type == 2 && hsize == 32))) return -1;
    if (count > room / hsize || !inside(hashes, count * hsize, room)) return -1;
    for (u32 i = at >> shift; i <= (at + len - 1) >> shift; i++) {
        u32 from = i << shift, n = 1u << shift;
        if (i >= count || from >= limit) return -1;
        if (n > limit - from) n = limit - from;
        if (type == 1) CC_SHA1(s + from, n, cd + hashes + i * hsize);
        else CC_SHA256(s + from, n, cd + hashes + i * hsize);
    }
    return 0;
}

/* One 32-bit little-endian Mach-O. Returns the number of changes, or -1 when it is not intact. */
static int thin(u8 *s, u32 size, int loader) {
    if (size < 28 || le(s) != 0xfeedface) return 0;                        /* 64-bit code never runs in iOS 6 */
    u32 type = le(s + 12), n = le(s + 16), off = 28, sig = 0, sigsize = 0, link = 0, code = 0, codesize = 0;
    if (type != 6 && type != 8) return 0;                                   /* only dylibs and bundles */
    if (le(s + 20) > size - 28) return -1;
    for (; n; n--) {
        if (!inside(off, 8, size)) return -1;
        u32 cmd = le(s + off), len = le(s + off + 4);
        if (len < 8 || (len & 3) || !inside(off, len, size)) return -1;
        if (cmd == 1) {
            if (len < 56 || !inside(le(s + off + 32), le(s + off + 36), size)) return -1;     /* still being copied */
            if (!strncmp((char *)s + off + 8, "__LINKEDIT", 16)) link = off;
            if (!strncmp((char *)s + off + 8, "__TEXT", 16)) { code = le(s + off + 32); codesize = le(s + off + 36); }
        } else if (cmd == 0x1d) {
            if (len < 16) return -1;
            sig = le(s + off + 8), sigsize = le(s + off + 12);
            if (!inside(sig, sigsize, size)) return -1;
        }
        off += len;
    }
    struct { u32 at, len; } change[2];
    int changes = 0;
    if (link && (le(s + link + 24) & (PAGE - 1))) {
        u32 va = le(s + link + 24);
        if (va > 0xffffc000u) return -1;
        put(s + link + 24, (va + PAGE - 1) & ~(PAGE - 1));
        change[changes].at = link + 24; change[changes++].len = 4;
    }
    if (loader) {
        /* cmp r5,#0x38; blo fail; cmp r4,#0; beq next; ldr r0,[r4,#0x18]; ldr r1,[sp]   ("% getpagesize()" follows)
         * ->  ldrb r0,[r4,#10]; cmp r0,#'L'; bne next; nop    only "__LINKEDIT" has an L there */
        static const u8 was[] = { 0x38,0x2d,0x0e,0xd3,0x00,0x2c,0x07,0xd0,0xa0,0x69,0x00,0x99 };
        static const u8 now[] = { 0xa0,0x7a,0x4c,0x28,0x08,0xd1,0xc0,0x46,0xa0,0x69,0x00,0x99 };
        u32 hit = 0, hits = 0, done = 0;
        for (u32 i = code; i + sizeof was <= code + codesize; i += 2) {
            if (!memcmp(s + i, was, sizeof was)) hit = i, hits++;
            if (!memcmp(s + i, now, sizeof now)) done++;
        }
        if (hits == 1 && !done) {
            memcpy(s + hit, now, sizeof now);
            change[changes].at = hit; change[changes++].len = sizeof now;
        } else if (hits || done != 1) return -2;
    }
    if (!changes || !sig) return changes;
    if (sigsize < 12) return -1;
    u8 *blob = s + sig;
    u32 blobs = be(blob + 8), redone = 0;
    if (be(blob) != 0xfade0cc0 || blobs > (sigsize - 12) / 8) return -1;
    for (u32 i = 0; i < blobs; i++) {
        u32 slot = be(blob + 12 + 8 * i), at = be(blob + 16 + 8 * i);
        if (slot != 0 && (slot < 0x1000 || slot > 0x1004)) continue;
        if (at >= sigsize) return -1;
        for (int c = 0; c < changes; c++)
            if (rehash(s, size, blob + at, sigsize - at, change[c].at, change[c].len)) return -1;
        redone++;
    }
    return redone ? changes : -1;
}

static int image(u8 *d, u32 size, int loader) {
    if (size < 8 || be(d) != 0xcafebabe) return thin(d, size, loader);
    u32 n = be(d + 4);
    int total = 0;
    if (n > 16) return 0;                                                   /* a Java class has the same magic */
    if (!inside(8, n * 20, size)) return -1;
    for (u32 i = 0; i < n; i++) {
        u32 off = be(d + 8 + 20 * i + 8), len = be(d + 8 + 20 * i + 12);
        if (!inside(off, len, size)) return -1;
        int r = thin(d + off, len, loader);
        if (r < 0) return r;
        total += r;
    }
    return total;
}

static int all(int fd, u8 *b, size_t n, int out) {
    while (n) {
        ssize_t r = out ? write(fd, b, n) : read(fd, b, n);
        if (r <= 0) return -1;
        b += r, n -= (size_t)r;
    }
    return 0;
}

static void file(const char *path, const struct stat *st) {
    char tmp[1200];
    u8 magic[4], *d;
    if (st->st_size < 28 || st->st_size > 64 << 20 || strlen(path) > sizeof tmp - 16) return;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return;
    if (all(fd, magic, 4, 0) || (be(magic) != 0xcafebabe && le(magic) != 0xfeedface)) { close(fd); return; }
    u32 size = (u32)st->st_size;
    d = malloc(size);
    if (!d || lseek(fd, 0, SEEK_SET) || all(fd, d, size, 0)) {
        say(path, "cannot read it"); failed = 1; close(fd); free(d); return;
    }
    close(fd);
    const char *name = strrchr(path, '/');
    int r = image(d, size, !strcmp(name ? name + 1 : path, "SubstrateLoader.dylib"));
    if (r == -2) say(path, "unknown Substrate version, left alone: it will refuse old tweaks");
    else if (r < 0) say(path, "damaged or incomplete, left alone");
    if (r < 0) failed = 1;
    if (r > 0) {
        snprintf(tmp, sizeof tmp, "%s" SUFFIX, path);
        unlink(tmp);
        fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL, 0600);
        int bad = fd < 0 || all(fd, d, size, 1) || fchown(fd, st->st_uid, st->st_gid) || fchmod(fd, st->st_mode & 07777) || fsync(fd);
        if (fd >= 0) close(fd);
        if (bad || rename(tmp, path)) { unlink(tmp); say(path, "cannot write it, left alone"); failed = 1; }
        else say(path, "converted");
    }
    free(d);
}

/* Visit files below `path`; links are not followed. With `sum`, only add up what would show a change. */
static void walk(const char *path, int depth, u32 *sum) {
    struct stat st;
    char sub[1100];
    if (lstat(path, &st)) return;
    if (S_ISREG(st.st_mode)) {
        size_t n = strlen(path), k = strlen(SUFFIX);
        if (n > k && !strcmp(path + n - k, SUFFIX)) return;
        if (sum) *sum = *sum * 31 + (u32)st.st_size * 7 + (u32)st.st_mtime + (u32)st.st_ino;
        else file(path, &st);
        return;
    }
    if (!S_ISDIR(st.st_mode) || depth > 8) return;
    DIR *dir = opendir(path);
    if (!dir) return;
    for (struct dirent *e; (e = readdir(dir));) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (snprintf(sub, sizeof sub, "%s/%s", path, e->d_name) < (int)sizeof sub) walk(sub, depth + 1, sum);
    }
    closedir(dir);
}

/* Ask to be woken when something is added to, renamed in or removed from a folder. */
static int kq, watched;
static void notice(const char *path, int depth) {
    struct stat st;
    char sub[1100];
    if (watched >= 200 || lstat(path, &st) || !S_ISDIR(st.st_mode)) return;
    int fd = open(path, O_EVTONLY);
    if (fd < 0) return;
    struct kevent e;
    EV_SET(&e, fd, EVFILT_VNODE, EV_ADD | EV_CLEAR, NOTE_WRITE | NOTE_EXTEND | NOTE_DELETE | NOTE_RENAME, 0, 0);
    if (kevent(kq, &e, 1, 0, 0, 0) < 0) { say(path, "cannot watch it"); close(fd); return; }
    watched++;
    DIR *dir = depth ? opendir(path) : 0;
    if (!dir) return;
    for (struct dirent *d; (d = readdir(dir));) {
        size_t n = strlen(d->d_name);
        if (d->d_name[0] == '.' || (n > 6 && !strcmp(d->d_name + n - 6, ".lproj"))) continue;
        if (snprintf(sub, sizeof sub, "%s/%s", path, d->d_name) < (int)sizeof sub) notice(sub, depth - 1);
    }
    closedir(dir);
}

static void watch(const char **what) {
    char up[1100];
    for (;;) {
        kq = kqueue();                                  /* a new one each time: the folders may be new, too */
        watched = 0;
        if (kq < 0) return;
        for (const char **p = what; *p; p++) {
            snprintf(up, sizeof up, "%s", *p);
            if (!access(up, F_OK)) notice(up, 2);
            else {                                      /* not there yet: watch for it in the nearest folder */
                char *slash;
                do { slash = strrchr(up, '/'); if (slash) *(slash == up ? slash + 1 : slash) = 0; }
                while (slash && slash != up && access(up, F_OK));
                notice(up, 0);
            }
        }
        for (const char **p = what; *p; p++) walk(*p, 0, 0);        /* after asking, so nothing falls in between */
        struct kevent e;
        while (kevent(kq, 0, 0, &e, 1, 0) < 1) sleep(1);
        for (u32 last = 0, sum, turn = 0, same = 0; same < 2 && turn < 60; last = sum, turn++) {
            if (turn) sleep(1);
            sum = 1;
            for (const char **p = what; *p; p++) walk(*p, 0, &sum);
            same = turn && sum == last ? same + 1 : 0;
        }
        for (int fd = getdtablesize() - 1; fd > 2; fd--) close(fd);
    }
}

int main(int argc, char **argv) {
    int stay = argc > 1 && !strcmp(argv[1], "--watch");
    const char **what = argc > 1 + stay ? (const char **)argv + 1 + stay : folders;
    if (stay) watch(what);
    for (const char **p = what; *p; p++) walk(*p, 0, 0);
    return failed;
}
