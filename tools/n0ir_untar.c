/* n0ir_untar.c — minimal tar-stream extractor for the SSH staging ramdisk.
 *
 * The SSHRD payload's /usr/bin/tar is a dynamic arm64 binary that needs
 * /usr/lib/libiconv.2.dylib; the cache-extracted dylib cannot be ad-hoc signed
 * cleanly (codesign "strict validation" fails, and the host's ldid is broken),
 * so dyld rejects it ("required code signature missing"). Rather than fight the
 * dylib, ship this: a freshly-compiled static arm64 binary (libSystem only) that
 * signs cleanly with `codesign -f -s -`, the same trick as n0ir_sh.
 *
 * Reads a tar archive from stdin and extracts it under <destdir>. Handles the
 * ustar prefix field and GNU long-name / long-link ('L'/'K') extensions, so it
 * copes with the deep paths in an iOS root filesystem. Enough to populate an
 * APFS volume from `gtar -cf - -C <src> .` over an ssh exec channel:
 *
 *   gtar -cf - -C <src> . | ssh root@device "untar /mnt/iOS6"
 *
 * Build (same recipe as n0ir_sh):
 *   xcrun -sdk iphoneos clang -arch arm64 -mios-version-min=8.0 \
 *     -Os -Wl,-no_adhoc_codesign -o n0ir_untar n0ir_untar.c
 *   codesign -f -s - n0ir_untar        # ad-hoc, needed for iOS exec
 *
 * NOT supported: device/fifo nodes (skipped), pax extended headers (skipped),
 * sparse files. A root filesystem copy is regular files, dirs and symlinks.
 */
#define _DARWIN_C_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/stat.h>
#include <sys/types.h>

#define BLK 512

/* Read exactly n bytes from fd (handles short reads). Returns n, or <n at EOF. */
static size_t read_full(int fd, void *buf, size_t n) {
    size_t got = 0;
    while (got < n) {
        ssize_t r = read(fd, (char *)buf + got, n - got);
        if (r < 0) { if (errno == EINTR) continue; break; }
        if (r == 0) break;
        got += (size_t)r;
    }
    return got;
}

/* Parse an octal field of width w (may be space/NUL padded). */
static unsigned long parse_octal(const char *p, int w) {
    unsigned long v = 0;
    int i = 0;
    while (i < w && (*p == ' ' || *p == '0')) { if (*p == '0') break; p++; i++; }
    for (; i < w && *p >= '0' && *p <= '7'; i++, p++) v = (v << 3) | (unsigned long)(*p - '0');
    return v;
}

/* mkdir -p for the directory portion of path (path itself not created). */
static void mkparents(const char *path) {
    char tmp[2048];
    size_t len = strlen(path);
    if (len >= sizeof tmp) return;
    memcpy(tmp, path, len + 1);
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            mkdir(tmp, 0755);
            *p = '/';
        }
    }
}

/* mkdir -p for path itself. */
static void mkdirs(const char *path) {
    mkparents(path);
    mkdir(path, 0755);
}

int main(int argc, char **argv) {
    const char *dest = (argc > 1) ? argv[1] : ".";
    mkdirs(dest);

    char hdr[BLK];
    char longname[4096]; longname[0] = '\0';
    char longlink[4096]; longlink[0] = '\0';
    int zero_blocks = 0;
    long files = 0, dirs = 0, links = 0, skipped = 0;

    for (;;) {
        size_t got = read_full(0, hdr, BLK);
        if (got < BLK) break;

        /* two consecutive all-zero blocks end the archive */
        int allzero = 1;
        for (int i = 0; i < BLK; i++) if (hdr[i]) { allzero = 0; break; }
        if (allzero) { if (++zero_blocks >= 2) break; continue; }
        zero_blocks = 0;

        char type = hdr[156];
        unsigned long size = parse_octal(hdr + 124, 12);
        unsigned long mode = parse_octal(hdr + 100, 8);

        /* assemble the name: GNU longname override, else prefix(345,155)+name(0,100) */
        char name[4096];
        if (longname[0]) {
            snprintf(name, sizeof name, "%s", longname);
            longname[0] = '\0';
        } else {
            char nm[101]; memcpy(nm, hdr, 100); nm[100] = '\0';
            char pfx[156]; memcpy(pfx, hdr + 345, 155); pfx[155] = '\0';
            if (pfx[0]) snprintf(name, sizeof name, "%s/%s", pfx, nm);
            else        snprintf(name, sizeof name, "%s", nm);
        }

        /* GNU long-name / long-link: payload is the name of the NEXT entry */
        if (type == 'L' || type == 'K') {
            char *tgt = (type == 'L') ? longname : longlink;
            unsigned long n = size < sizeof(longname) - 1 ? size : sizeof(longname) - 1;
            read_full(0, tgt, n); tgt[n] = '\0';
            unsigned long pad = (BLK - (size % BLK)) % BLK;
            for (unsigned long r = 0; r < size - n + pad; ) {
                char junk[BLK]; size_t c = (size - n + pad - r) < BLK ? (size - n + pad - r) : BLK;
                size_t rr = read_full(0, junk, c); if (!rr) break; r += rr;
            }
            continue;
        }

        /* build the destination path, stripping a leading "./" */
        const char *rel = name;
        if (rel[0] == '.' && rel[1] == '/') rel += 2;
        char path[4200];
        snprintf(path, sizeof path, "%s/%s", dest, rel);

        if (type == '5') {                      /* directory */
            mkdirs(path);
            chmod(path, (mode_t)mode);
            dirs++;
        } else if (type == '2') {               /* symlink */
            char link[101];
            if (longlink[0]) { snprintf(link, sizeof link, "%s", longlink); longlink[0] = '\0'; }
            else { memcpy(link, hdr + 157, 100); link[100] = '\0'; }
            mkparents(path);
            unlink(path);
            if (symlink(link, path) != 0) skipped++;
            else links++;
        } else if (type == '0' || type == '\0' || type == '7') { /* regular file */
            mkparents(path);
            int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, (mode_t)(mode ? mode : 0644));
            unsigned long remaining = size;
            char buf[BLK];
            while (remaining > 0) {
                size_t want = remaining < BLK ? (size_t)remaining : BLK;
                if (read_full(0, buf, BLK) < BLK) { remaining = 0; break; }
                if (fd >= 0) { ssize_t w = write(fd, buf, want); (void)w; }
                remaining -= want;
            }
            if (fd >= 0) { fchmod(fd, (mode_t)(mode ? mode : 0644)); close(fd); files++; }
            else skipped++;
            /* no trailing padding: size rounded to BLK already consumed above */
            continue;
        } else {                                /* hardlink / device / fifo: skip body */
            links += 0; skipped++;
        }

        /* skip the data payload (rounded up to a block) for non-file entries */
        if (size > 0 && !(type == '0' || type == '\0' || type == '7')) {
            unsigned long blocks = (size + BLK - 1) / BLK;
            char junk[BLK];
            for (unsigned long b = 0; b < blocks; b++) if (read_full(0, junk, BLK) < BLK) break;
        }
    }

    fprintf(stderr, "untar: %ld files, %ld dirs, %ld links, %ld skipped\n",
            files, dirs, links, skipped);
    return 0;
}
