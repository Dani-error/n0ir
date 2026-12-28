/* n0ir_tweakfix [--watch] [file or folder ...]: make what jailbreak packages install run on this model and this kernel.
 *
 * Built for each model, with the page size of its 32-bit programs from model.h. The next two paragraphs are for 16 KB
 * pages; with 4 KB ones these libraries fit as they are and Substrate's own check lets them through. All the rest
 * comes from the kernel and iOS 6, and is needed on every model.
 *
 * Libraries of iOS 6's time have 4 KB segments. __LINKEDIT then starts in the 16 KB page where __DATA ends, that page
 * becomes read-only and dyld dies writing to __DATA (SIGBUS). Moving only __LINKEDIT's address to the next 16 KB
 * boundary is enough (as realign_linkedit_16k in n0ir/ios6.py, method from Skeuse's patch_linkedit16k.py).
 *
 * Cydia Substrate refuses libraries with ANY segment off a 16 KB boundary. In SubstrateLoader.dylib that check is
 * narrowed to __LINKEDIT, so a library that was not converted yet is skipped and cannot crash the program loading it.
 *
 * It also puts every changed page of code in place by writing a library to TMPDIR, or /tmp, and loading it, up to twice
 * for each function a tweak hooks. While the device starts, all services do that at once and stand in line for the disk
 * for 10 to 15 seconds. vm_remap puts a page in place in one step, too, without the disk, and our kernel lets such a
 * page run. In case a version of it writes files anyway: this kernel maps no code from the data partition, so they go
 * to /n0t.
 *
 * A program with a 32-bit and an arm64 part is killed: the kernel picks arm64, and iOS 6 has nothing to load it with.
 * The arm64 part is relabelled as an unknown processor, which the kernel skips.
 *
 * A program without any signature is killed (a library is not). It gets one, as `ldid -S` would make it.
 *
 * Libraries made for iOS 7 and later may keep their Objective-C lists in __DATA_CONST. iOS 6 looks only in __DATA, so
 * none of their classes and selectors exist and the first message they send is an exception. That segment is renamed to
 * __DATA, too.
 *
 * Without arguments: the folders packages put libraries in, and every file dpkg has listed.
 *
 * --watch: convert, then stay and convert again after every change, once nothing has changed for two seconds. (launchd's
 * WatchPaths never fires on this kernel.)
 *
 * --keep-socket: launchctl reads /etc/launchd.conf first and empties /tmp afterwards. The setenv in ours makes launchd
 * create its socket in there, once, so it would be gone and nothing could load a service until the next start. The next
 * line of that file calls this to move the folder away; --watch, the first thing launchd starts, moves it back.
 *
 * A file is replaced by rename, never written in place: the kernel keeps a signature per inode, and it may be in use.
 *
 * Build: tools/scripts/build_model.sh, and build_host.sh for the computer.  SPDX-License-Identifier: GPL-2.0-or-later */
#ifdef N0IR_OPENSSL /* on a Linux computer, which only converts packages */
#include <openssl/sha.h>
#define CC_SHA1(data, size, out)   SHA1(data, size, out)
#define CC_SHA256(data, size, out) SHA256(data, size, out)
#else
#include <CommonCrypto/CommonDigest.h>
#include <sys/event.h>
#endif
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "model.h"

typedef unsigned char u8;
typedef unsigned int u32;
#define PAGE     PROGRAM_PAGE_SIZE
#define OLD_PAGE 0x1000u /* what the libraries of iOS 6's time are made for */
#define SUFFIX   ".n0irfix"

/* Where the parts of a universal file start, as a power of two: the most any model needs. */
#define PART_SHIFT 14
#define PART       (1u << PART_SHIFT)

/* The first word of a 32-bit program, of its signature, and of the page hashes in there */
#define MACH_O_32      0xfeedface
#define SIGNATURE      0xfade0cc0
#define CODE_DIRECTORY 0xfade0c02

static const char *folders[] = {"/Library/MobileSubstrate/DynamicLibraries", "/Library/PreferenceBundles",
                                "/Library/Frameworks", "/var/lib/dpkg/info", 0};
#define LAUNCHD "/private/var/tmp/launchd"
#define KEPT    "/private/var/db/n0ir_launchd"

static u32 read_le(const u8 *p) {
    return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24;
}

static u32 read_be(const u8 *p) {
    return p[3] | p[2] << 8 | p[1] << 16 | (u32)p[0] << 24;
}

static void write_le(u8 *p, u32 v) {
    p[0] = v;
    p[1] = v >> 8;
    p[2] = v >> 16;
    p[3] = v >> 24;
}

static void write_be(u8 *p, u32 v) {
    p[0] = v >> 24;
    p[1] = v >> 16;
    p[2] = v >> 8;
    p[3] = v;
}

static int inside(u32 off, u32 len, u32 size) {
    return off <= size && len <= size - off;
}

static int failed;

static void say(const char *path, const char *what) {
    char b[1400];
    int n = snprintf(b, sizeof b, "%s: %s\n", path, what);
    write(1, b, n < (int)sizeof b ? n : (int)sizeof b - 1);
}

/* Redo the page hashes a changed range [at, at+len) belongs to, in one CodeDirectory. */
static int rehash(u8 *s, u32 size, u8 *cd, u32 room, u32 at, u32 len) {
    if (room < 44 || read_be(cd) != CODE_DIRECTORY) {
        return -1;
    }
    u32 hashes = read_be(cd + 16), count = read_be(cd + 28), limit = read_be(cd + 32), hsize = cd[36], type = cd[37],
        shift = cd[39];
    if (limit > size || shift < 12 || shift > 16 || !((type == 1 && hsize == 20) || (type == 2 && hsize == 32))) {
        return -1;
    }
    if (count > room / hsize || !inside(hashes, count * hsize, room)) {
        return -1;
    }
    for (u32 i = at >> shift; i <= (at + len - 1) >> shift; i++) {
        u32 from = i << shift, n = 1u << shift;
        if (i >= count || from >= limit) {
            return -1;
        }
        if (n > limit - from) {
            n = limit - from;
        }
        if (type == 1) {
            CC_SHA1(s + from, n, cd + hashes + i * hsize);
        } else {
            CC_SHA256(s + from, n, cd + hashes + i * hsize);
        }
    }
    return 0;
}

/* Replace the only `was` by `now`. 1: done, 0: it was done before, -1: neither is there, or more than one. */
static int swap(u8 *s, u32 from, u32 len, const void *was, const void *now, u32 n, u32 *at) {
    u32 hits = 0, done = 0;
    for (u32 i = from; i + n <= from + len; i++) {
        if (s[i] != *(const u8 *)was && s[i] != *(const u8 *)now) {
            continue;
        }
        if (!memcmp(s + i, was, n)) {
            *at = i, hits++;
        } else if (!memcmp(s + i, now, n)) {
            done++;
        }
    }
    if (hits == 1 && !done) {
        memcpy(s + *at, now, n);
        return 1;
    }
    return hits || done != 1 ? -1 : 0;
}

/* Does this segment command have Objective-C sections? */
static int objc(const u8 *seg, u32 len) {
    u32 n = read_le(seg + 48);
    if (n > (len - 56) / 68) {
        return 0;
    }
    for (u32 i = 0; i < n; i++) {
        if (!strncmp((char *)seg + 56 + 68 * i, "__objc_", 7)) {
            return 1;
        }
    }
    return 0;
}

static void rename_segment(u8 *seg) {
    static const char name[16] = "__DATA";
    memcpy(seg + 8, name, 16);
    for (u32 i = 0; i < read_le(seg + 48); i++) {
        memcpy(seg + 56 + 68 * i + 16, name, 16);
    }
}

enum { OTHER, LOADER, SUBSTRATE }; /* which files get more than the usual */

/* One 32-bit little-endian Mach-O. Returns the number of changes, or -1 when it is not intact. */
static int thin(u8 *s, u32 size, int which) {
    if (size < 28 || read_le(s) != MACH_O_32) {
        return 0; /* 64-bit code never runs in iOS 6 */
    }
    u32 type = read_le(s + 12), n = read_le(s + 16), off = 28, sig = 0, sigsize = 0, link = 0, constant = 0, code = 0,
        codesize = 0;
    if (type != 6 && type != 8) {
        return 0; /* only dylibs and bundles */
    }
    if (read_le(s + 20) > size - 28) {
        return -1;
    }
    for (; n; n--) {
        if (!inside(off, 8, size)) {
            return -1;
        }
        u32 cmd = read_le(s + off), len = read_le(s + off + 4);
        if (len < 8 || (len & 3) || !inside(off, len, size)) {
            return -1;
        }
        if (cmd == 1) {
            if (len < 56 || !inside(read_le(s + off + 32), read_le(s + off + 36), size)) {
                return -1; /* still being copied */
            }
            if (!strncmp((char *)s + off + 8, "__LINKEDIT", 16)) {
                link = off;
            }
            if (!strncmp((char *)s + off + 8, "__DATA_CONST", 16) && objc(s + off, len)) {
                constant = off;
            }
            if (!strncmp((char *)s + off + 8, "__TEXT", 16)) {
                code = read_le(s + off + 32);
                codesize = read_le(s + off + 36);
            }
        } else if (cmd == 0x1d) {
            if (len < 16) {
                return -1;
            }
            sig = read_le(s + off + 8), sigsize = read_le(s + off + 12);
            if (!inside(sig, sigsize, size)) {
                return -1;
            }
        }
        off += len;
    }

    struct {
        u32 at, len;
    } change[6];

    int changes = 0;
    if (constant) {
        rename_segment(s + constant);
        change[changes].at = constant;
        change[changes++].len = read_le(s + constant + 4);
    }
    if (link && (read_le(s + link + 24) & (PAGE - 1))) {
        u32 va = read_le(s + link + 24);
        if (va > 0u - PAGE) {
            return -1;
        }
        write_le(s + link + 24, (va + PAGE - 1) & ~(PAGE - 1));
        change[changes].at = link + 24;
        change[changes++].len = 4;
    }
    if (which == LOADER && PAGE > OLD_PAGE) {
        /* cmp r5,#0x38; blo fail; cmp r4,#0; beq next; ldr r0,[r4,#0x18]; ldr r1,[sp]   ("% getpagesize()" follows)
         * ->  ldrb r0,[r4,#10]; cmp r0,#'L'; bne next; nop    only "__LINKEDIT" has an L there */
        static const u8 was[] = {0x38, 0x2d, 0x0e, 0xd3, 0x00, 0x2c, 0x07, 0xd0, 0xa0, 0x69, 0x00, 0x99};
        static const u8 now[] = {0xa0, 0x7a, 0x4c, 0x28, 0x08, 0xd1, 0xc0, 0x46, 0xa0, 0x69, 0x00, 0x99};
        int r = swap(s, code, codesize, was, now, sizeof was, &change[changes].at);
        if (r < 0) {
            return -2;
        }
        if (r) {
            change[changes++].len = sizeof now;
        }
    }
    if (which == SUBSTRATE) {
        static const char *was[] = {"\0TMPDIR", "\0/tmp"}, *now[] = {"\0N0TDIR", "\0/n0t"};
        static const u8 n[] = {8, 6}; /* with the zero after it */
        for (int i = 0; i < 2; i++) {
            int r = swap(s, code, codesize, was[i], now[i], n[i], &change[changes].at);
            if (r < 0) {
                return -2;
            }
            if (r) {
                change[changes++].len = n[i];
            }
        }
        /* int place(void *code, size_t size, void *where), in the armv7 part, which iOS 6 loads. Its new start is all
         * of it:
         *   if (code == where) return executable(code, size);       <- Substrate's own, at 0x12f24
         *   sys_dcache_flush(code, size);
         *   if (mprotect(code, size, READ | EXEC)) return 0;
         *   if (vm_remap(mach_task_self_, &where, size, 0, OVERWRITE, mach_task_self_, code, 0, &cur, &max, COPY))
         *       return 0;
         *   sys_icache_invalidate(where, size);
         *   return 1; */
        static const u8 by_file[] = {
            0xf0, 0xb5, 0x03, 0xaf, 0x2d, 0xe9, 0x00, 0x0d, 0xad, 0xf1, 0x10, 0x04, 0x24, 0xf0, 0x0f, 0x04, 0xa5,
            0x46, 0x04, 0xf9, 0xef, 0x8a, 0xad, 0xf5, 0x94, 0x6d, 0x0c, 0x91, 0x92, 0x46, 0x0a, 0x90, 0x45, 0xf6,
            0x78, 0x00, 0xc0, 0xf2, 0x00, 0x00, 0x45, 0xf6, 0xb6, 0x38, 0x78, 0x44, 0xc0, 0xf2, 0x00, 0x08, 0xf8,
            0x44, 0x06, 0x68, 0x30, 0x68, 0xcd, 0xf8, 0x9c, 0x04, 0x98, 0xf8, 0x00, 0x00, 0x60, 0xbb, 0x42, 0xf2,
            0x53, 0x70, 0xc0, 0xf2, 0x00, 0x00, 0x78, 0x44, 0x02, 0xf0, 0x02, 0xe8, 0x42, 0xf2, 0x42, 0x72, 0x27,
            0xac, 0xc0, 0xf2, 0x00, 0x02, 0x42, 0xf2, 0x24, 0x71, 0xc0, 0xf2, 0x00, 0x01, 0x7a, 0x44, 0x00, 0x28,
            0x79, 0x44, 0x18, 0xbf, 0x02, 0x46, 0x20, 0x46, 0x02, 0xf0, 0x6a, 0xe8};
        static const u8 by_memory[] = {
            0xf0, 0xb5, 0x03, 0xaf, 0x8b, 0xb0, 0x04, 0x46, 0x0d, 0x46, 0x0a, 0x92, 0x90, 0x42, 0x2b, 0xd0, 0x02,
            0xf0, 0xd8, 0xe8, 0x20, 0x46, 0x29, 0x46, 0x05, 0x22, 0x02, 0xf0, 0x74, 0xe8, 0x00, 0x28, 0x1f, 0xd1,
            0x45, 0xf6, 0x7e, 0x00, 0xc0, 0xf2, 0x00, 0x00, 0x78, 0x44, 0x00, 0x68, 0x00, 0x68, 0x01, 0x90, 0x02,
            0x94, 0x4f, 0xf4, 0x80, 0x43, 0x00, 0x93, 0x01, 0x23, 0x06, 0x93, 0x00, 0x23, 0x03, 0x93, 0x07, 0xa9,
            0x04, 0x91, 0x08, 0xa9, 0x05, 0x91, 0x0a, 0xa9, 0x2a, 0x46, 0x02, 0xf0, 0xf2, 0xe8, 0x00, 0x28, 0x05,
            0xd1, 0x0a, 0x98, 0x29, 0x46, 0x02, 0xf0, 0xbc, 0xe8, 0x01, 0x20, 0x00, 0xe0, 0x00, 0x20, 0x0b, 0xb0,
            0xf0, 0xbd, 0x20, 0x46, 0x29, 0x46, 0x00, 0xf0, 0xaa, 0xfb, 0xf8, 0xe7};
        if (swap(s, code, codesize, by_file, by_memory, sizeof by_file, &change[changes].at) == 1) {
            change[changes++].len = sizeof by_file;
        }
    }
    if (!changes || !sig) {
        return changes;
    }
    if (sigsize < 12) {
        return -1;
    }
    u8 *blob = s + sig;
    u32 blobs = read_be(blob + 8), redone = 0;
    if (read_be(blob) != SIGNATURE || blobs > (sigsize - 12) / 8) {
        return -1;
    }
    for (u32 i = 0; i < blobs; i++) {
        u32 slot = read_be(blob + 12 + 8 * i), at = read_be(blob + 16 + 8 * i);
        if (slot != 0 && (slot < 0x1000 || slot > 0x1004)) {
            continue;
        }
        if (at >= sigsize) {
            return -1;
        }
        for (int c = 0; c < changes; c++) {
            if (rehash(s, size, blob + at, sigsize - at, change[c].at, change[c].len)) {
                return -1;
            }
        }
        redone++;
    }
    return redone ? changes : -1;
}

/* A copy of a 32-bit program with a signature. NULL: it has one, is something else or has no room for it. */
static u8 *sign(const u8 *s, u32 size, const char *name, u32 *newsize) {
    if (size < 28 || read_le(s) != MACH_O_32) {
        return NULL;
    }
    u32 n = read_le(s + 16), off = 28, link = 0, first = size;
    if (read_le(s + 12) != 2 || read_le(s + 20) > size - 28) {
        return NULL;
    }
    for (; n; n--) {
        if (!inside(off, 8, size)) {
            return NULL;
        }
        u32 cmd = read_le(s + off), len = read_le(s + off + 4);
        if (len < 8 || (len & 3) || !inside(off, len, size) || cmd == 0x1d) {
            return NULL;
        }
        if (cmd == 1) {
            if (len < 56 || !inside(read_le(s + off + 32), read_le(s + off + 36), size)) {
                return NULL;
            }
            if (!strncmp((char *)s + off + 8, "__LINKEDIT", 16)) {
                link = off;
            } else if (link) {
                return NULL; /* it has to be the last one */
            }
            if (read_le(s + off + 48) > (len - 56) / 68) {
                return NULL;
            }
            for (u32 i = 0; i < read_le(s + off + 48); i++) { /* where the contents start */
                const u8 *sect = s + off + 56 + 68 * i;
                if (read_le(sect + 36) && read_le(sect + 40) && read_le(sect + 40) < first) {
                    first = read_le(sect + 40);
                }
            }
        }
        off += len;
    }
    if (!link || off != 28 + read_le(s + 20) || off + 16 > first) {
        return NULL;
    }
    for (u32 i = 0; i < 16; i++) {
        if (s[off + i]) {
            return NULL;
        }
    }

    u32 at = (size + 15) & ~15u, ident = (u32)strlen(name) + 1, pages = (at + 0xfff) >> 12;
    u32 hashes = 44 + ident + 2 * 20, dir = hashes + pages * 20, total = 28 + dir + 12, room = (total + 15) & ~15u;
    u8 *d = calloc(1, at + room);
    if (!d) {
        return NULL;
    }
    memcpy(d, s, size);
    write_le(d + 16, read_le(d + 16) + 1);
    write_le(d + 20, read_le(d + 20) + 16);
    write_le(d + off, 0x1d);
    write_le(d + off + 4, 16);
    write_le(d + off + 8, at);
    write_le(d + off + 12, room);
    u32 linked = at + room - read_le(d + link + 32);
    write_le(d + link + 36, linked);
    if (read_le(d + link + 28) < linked) {
        write_le(d + link + 28, (linked + PAGE - 1) & ~(PAGE - 1));
    }

    u8 *b = d + at, *cd = b + 28, *req = cd + dir;
    const u32 super[] = {SIGNATURE, total, 2, 0, 28, 2, 28 + dir}, none[] = {0xfade0c01, 12, 0};
    const u32 head[] = {CODE_DIRECTORY, dir, 0x20001,    2, hashes, 44, 2,
                        pages,          at,  0x1401000c, 0}; /* SHA-1, 4 KB pages, ad hoc */
    for (u32 i = 0; i < 7; i++) {
        write_be(b + 4 * i, super[i]);
    }
    for (u32 i = 0; i < 11; i++) {
        write_be(cd + 4 * i, head[i]);
    }
    for (u32 i = 0; i < 3; i++) {
        write_be(req + 4 * i, none[i]);
    }
    memcpy(cd + 44, name, ident);
    CC_SHA1(req, 12, cd + hashes - 40);
    for (u32 i = 0; i < pages; i++) {
        CC_SHA1(d + (i << 12), i == pages - 1 ? at - (i << 12) : 0x1000, cd + hashes + 20 * i);
    }
    *newsize = at + room;
    return d;
}

/* The same for a file that may be universal. */
static u8 *sign_file(const u8 *d, u32 size, const char *name, u32 *newsize) {
    if (size < 8 || read_be(d) != 0xcafebabe) {
        return sign(d, size, name, newsize);
    }
    u32 n = read_be(d + 4), end = 0, any = 0, len[16];
    u8 *part[16] = {0}, *out = NULL;
    if (!n || n > 16 || !inside(8, n * 20, size)) {
        return NULL;
    }
    for (u32 i = 0; i < n; i++) {
        u32 from = read_be(d + 8 + 20 * i + 8);
        len[i] = read_be(d + 8 + 20 * i + 12);
        if (!inside(from, len[i], size)) {
            any = 0;
            goto done;
        }
        if ((part[i] = sign(d + from, len[i], name, &len[i]))) {
            any = 1;
        }
        end = ((end ? end : 8 + n * 20) + PART - 1) & ~(PART - 1);
        end += len[i];
    }
    if (!any || !(out = calloc(1, end))) {
        goto done;
    }
    memcpy(out, d, 8 + n * 20);
    end = 8 + n * 20;
    for (u32 i = 0; i < n; i++) {
        end = (end + PART - 1) & ~(PART - 1);
        memcpy(out + end, part[i] ? part[i] : d + read_be(d + 8 + 20 * i + 8), len[i]);
        write_be(out + 8 + 20 * i + 8, end);
        write_be(out + 8 + 20 * i + 12, len[i]);
        write_be(out + 8 + 20 * i + 16, PART_SHIFT);
        end += len[i];
    }
    *newsize = end;
done:
    for (u32 i = 0; i < n; i++) {
        free(part[i]);
    }
    return out;
}

static int image(u8 *d, u32 size, int which) {
    if (size < 8 || read_be(d) != 0xcafebabe) {
        return thin(d, size, which);
    }
    u32 n = read_be(d + 4);
    int total = 0, program = 0;
    if (n > 16) {
        return 0; /* a Java class has the same magic */
    }
    if (!inside(8, n * 20, size)) {
        return -1;
    }
    for (u32 i = 0; i < n; i++) {
        u32 off = read_be(d + 8 + 20 * i + 8), len = read_be(d + 8 + 20 * i + 12);
        if (!inside(off, len, size)) {
            return -1;
        }
        if (len >= 28 && read_le(d + off) == MACH_O_32 && read_le(d + off + 12) == 2) {
            program = 1;
        }
        int r = thin(d + off, len, which);
        if (r < 0) {
            return r;
        }
        total += r;
    }
    for (u32 i = 0; program && i < n; i++) {
        u8 *cpu = d + 8 + 20 * i;
        if (read_be(cpu) == 0x0100000c) {
            cpu[0] = 0x7f;
            total++;
        } /* no such processor */
    }
    return total;
}

static int all(int fd, u8 *b, size_t n, int out) {
    while (n) {
        ssize_t r = out ? write(fd, b, n) : read(fd, b, n);
        if (r <= 0) {
            return -1;
        }
        b += r, n -= (size_t)r;
    }
    return 0;
}

static void file(const char *path, const struct stat *st) {
    char tmp[1200];
    u8 magic[4], *d;
    if (st->st_size < 28 || st->st_size > 64 << 20 || strlen(path) > sizeof tmp - 24) {
        return;
    }
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        return;
    }
    if (all(fd, magic, 4, 0) || (read_be(magic) != 0xcafebabe && read_le(magic) != MACH_O_32)) {
        close(fd);
        return;
    }
    u32 size = (u32)st->st_size;
    d = malloc(size);
    if (!d || lseek(fd, 0, SEEK_SET) || all(fd, d, size, 0)) {
        say(path, "cannot read it");
        failed = 1;
        close(fd);
        free(d);
        return;
    }
    close(fd);
    const char *name = strrchr(path, '/');
    name = name ? name + 1 : path;
    int r = image(d, size,
                  !strcmp(name, "SubstrateLoader.dylib") ? LOADER
                  : !strcmp(name, "CydiaSubstrate")      ? SUBSTRATE
                                                         : OTHER);
    if (r == -2) {
        say(path, "unknown Substrate version, left alone");
    } else if (r < 0) {
        say(path, "damaged or incomplete, left alone");
    }
    if (r < 0) {
        failed = 1;
    }
    u32 grown = 0;
    u8 *signd = r < 0 ? NULL : sign_file(d, size, name, &grown);
    if (signd) {
        free(d);
        d = signd;
        size = grown;
        r = 1;
    }
    if (r > 0) {
        snprintf(tmp, sizeof tmp, "%s.%d" SUFFIX, path, getpid()); /* dpkg may be running us, too */
        unlink(tmp);
        fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL, 0600);
        int bad = fd < 0 || all(fd, d, size, 1) || fchown(fd, st->st_uid, st->st_gid) ||
                  fchmod(fd, st->st_mode & 07777) || fsync(fd);
        if (fd >= 0) {
            close(fd);
        }
        if (bad || rename(tmp, path)) {
            unlink(tmp);
            say(path, "cannot write it, left alone");
            failed = 1;
        } else {
            say(path, "converted");
        }
    }
    free(d);
}

/* Visit files below `path`; links are not followed. With `sum`, only add up what would show a change. */
static void walk(const char *path, int depth, u32 *sum) {
    struct stat st;
    char sub[1100];
    if (lstat(path, &st)) {
        return;
    }
    if (S_ISREG(st.st_mode)) {
        size_t n = strlen(path), k = strlen(SUFFIX);
        if (n > k && !strcmp(path + n - k, SUFFIX)) {
            return;
        }
        if (sum) {
            *sum = *sum * 31 + (u32)st.st_size * 7 + (u32)st.st_mtime + (u32)st.st_ino;
        } else {
            file(path, &st);
        }
        return;
    }
    if (!S_ISDIR(st.st_mode) || depth > 8) {
        return;
    }
    DIR *dir = opendir(path);
    if (!dir) {
        return;
    }
    for (struct dirent *e; (e = readdir(dir));) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) {
            continue;
        }
        if (snprintf(sub, sizeof sub, "%s/%s", path, e->d_name) < (int)sizeof sub) {
            walk(sub, depth + 1, sum);
        }
    }
    closedir(dir);
}

/* The files of every installed package, from dpkg's lists. */
static void packages(u32 *sum) {
    static const char info[] = "/var/lib/dpkg/info";
    char path[1100];
    struct stat st;
    DIR *dir = opendir(info);
    if (!dir) {
        return;
    }
    for (struct dirent *e; (e = readdir(dir));) {
        size_t n = strlen(e->d_name);
        if (n < 6 || strcmp(e->d_name + n - 5, ".list")) {
            continue;
        }
        if (snprintf(path, sizeof path, "%s/%s", info, e->d_name) >= (int)sizeof path) {
            continue;
        }
        int fd = open(path, O_RDONLY);
        char *text = 0;
        if (fd >= 0 && !fstat(fd, &st) && st.st_size < 16 << 20 && (text = malloc((size_t)st.st_size + 1)) &&
            !all(fd, (u8 *)text, (size_t)st.st_size, 0)) {
            text[st.st_size] = 0;
            for (char *line = text, *end; *line; line = end) {
                end = line + strcspn(line, "\n");
                if (*end) {
                    *end++ = 0;
                }
                if (*line == '/' && !lstat(line, &st) && S_ISREG(st.st_mode)) {
                    walk(line, 0, sum);
                }
            }
        }
        free(text);
        if (fd >= 0) {
            close(fd);
        }
    }
    closedir(dir);
}

static void visit(const char **what, u32 *sum) {
    for (const char **p = what; *p; p++) {
        walk(*p, 0, sum);
    }
    if (what == folders) {
        packages(sum);
    }
}

#ifdef N0IR_OPENSSL
static void watch(const char **what) {
    (void)what;
}
#else
/* Ask to be woken when something is added to, renamed in or removed from a folder. */
static int kq, watched;

static void notice(const char *path, int depth) {
    struct stat st;
    char sub[1100];
    if (watched >= 200 || lstat(path, &st) || !S_ISDIR(st.st_mode)) {
        return;
    }
    int fd = open(path, O_EVTONLY);
    if (fd < 0) {
        return;
    }
    struct kevent e;
    EV_SET(&e, fd, EVFILT_VNODE, EV_ADD | EV_CLEAR, NOTE_WRITE | NOTE_EXTEND | NOTE_DELETE | NOTE_RENAME, 0, 0);
    if (kevent(kq, &e, 1, 0, 0, 0) < 0) {
        say(path, "cannot watch it");
        close(fd);
        return;
    }
    watched++;
    DIR *dir = depth ? opendir(path) : 0;
    if (!dir) {
        return;
    }
    for (struct dirent *d; (d = readdir(dir));) {
        size_t n = strlen(d->d_name);
        if (d->d_name[0] == '.' || (n > 6 && !strcmp(d->d_name + n - 6, ".lproj"))) {
            continue;
        }
        if (snprintf(sub, sizeof sub, "%s/%s", path, d->d_name) < (int)sizeof sub) {
            notice(sub, depth - 1);
        }
    }
    closedir(dir);
}

static void watch(const char **what) {
    char up[1100];
    for (;;) {
        kq = kqueue(); /* a new one each time: the folders may be new, too */
        watched = 0;
        if (kq < 0) {
            return;
        }
        for (const char **p = what; *p; p++) {
            snprintf(up, sizeof up, "%s", *p);
            if (!access(up, F_OK)) {
                notice(up, 2);
            } else { /* not there yet: watch for it in the nearest folder */
                char *slash;
                do {
                    slash = strrchr(up, '/');
                    if (slash) {
                        *(slash == up ? slash + 1 : slash) = 0;
                    }
                } while (slash && slash != up && access(up, F_OK));
                notice(up, 0);
            }
        }
        visit(what, 0); /* after asking, so nothing falls in between */
        struct kevent e;
        while (kevent(kq, 0, 0, &e, 1, 0) < 1) {
            sleep(1);
        }
        for (u32 last = 0, sum, turn = 0, same = 0; same < 2 && turn < 60; last = sum, turn++) {
            if (turn) {
                sleep(1);
            }
            sum = 1;
            visit(what, &sum);
            same = turn && sum == last ? same + 1 : 0;
        }
        for (int fd = getdtablesize() - 1; fd > 2; fd--) {
            close(fd);
        }
    }
}

#endif

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--keep-socket")) {
        unlink(KEPT "/sock"); /* from a start that got no further */
        rmdir(KEPT);
        return rename(LAUNCHD, KEPT) != 0;
    }
    int stay = argc > 1 && !strcmp(argv[1], "--watch");
    if (stay) {
        rename(KEPT, LAUNCHD);
    }
    const char **what = argc > 1 + stay ? (const char **)argv + 1 + stay : folders;
    if (stay) {
        watch(what);
    }
    visit(what, 0);
    return failed;
}
