/*
 * n0ir_wifiloader: Wi-Fi firmware loader for iOS 6 on 64-bit iOS devices.
 * From Skeuse (tools/ondevice/skeuse_wifiloader.c), adapted for n0ir in 2026.
 * Copyright (C) 2026  KiwiOnGit
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

// Replacement /usr/libexec/wifiFirmwareLoader for iOS 6.1.4 on the iOS 10.2.1
// kernel. iOS 6's loader speaks the old AppleBCMWLAN ABI and exits 1; iOS 10's
// AppleBCMWLANUserClient (IOServiceOpen type 'WiFi') wants the V3 shared-memory protocol:
//   sel 0 open, sel 2 prepareImageMap(0x1c in -> 0x58 out), fill the mapped buffers,
//   sel 3 completeImageMap(0x58 in), sel 1 close; sel 4 reportFileError on missing files.
// Needs root and the com.apple.wlan.userclient entitlement (entitlements/n0ir_wifiloader.plist).
#include <stdint.h>
#include <stddef.h>
#include "model.h"
// stdio-free logging: snprintf + write.
extern int snprintf(char *, unsigned long, const char *, ...);
extern long write(int, const void *, unsigned long);
static int log_file = 1;
#define print(...)                                                                                                     \
    ({                                                                                                                 \
        char line_[768];                                                                                               \
        int length_ = snprintf(line_, sizeof line_, __VA_ARGS__);                                                      \
        if (length_ > (int)sizeof line_ - 1)                                                                           \
            length_ = (int)sizeof line_ - 1;                                                                           \
        if (length_ > 0)                                                                                               \
            write(log_file, line_, (unsigned long)length_);                                                            \
        length_;                                                                                                       \
    })

typedef unsigned int mach_port_t, io_object_t, io_service_t, io_connect_t, kern_return_t;
typedef const void *CFTypeRef;
typedef const struct __CFString *CFStringRef;
typedef const struct __CFArray *CFArrayRef;
typedef const struct __CFDictionary *CFDictionaryRef;
typedef long CFIndex;
typedef unsigned long CFTypeID;

extern mach_port_t kIOMasterPortDefault, mach_task_self_;
CFDictionaryRef IOServiceMatching(const char *);
io_service_t IOServiceGetMatchingService(mach_port_t, CFDictionaryRef);
kern_return_t IOServiceOpen(io_service_t, mach_port_t, uint32_t, io_connect_t *);
kern_return_t IOServiceClose(io_connect_t);
kern_return_t IOObjectRelease(io_object_t);
kern_return_t IOConnectCallScalarMethod(io_connect_t, uint32_t, const uint64_t *, uint32_t, uint64_t *, uint32_t *);
kern_return_t IOConnectCallStructMethod(io_connect_t, uint32_t, const void *, size_t, void *, size_t *);
CFTypeRef IORegistryEntryCreateCFProperty(io_object_t, CFStringRef, const void *, uint32_t);
CFStringRef CFStringCreateWithCString(const void *, const char *, uint32_t);
int CFStringGetCString(CFStringRef, char *, CFIndex, uint32_t);
CFIndex CFArrayGetCount(CFArrayRef);
const void *CFArrayGetValueAtIndex(CFArrayRef, CFIndex);
const void *CFDictionaryGetValue(CFDictionaryRef, const void *);
CFTypeID CFGetTypeID(CFTypeRef), CFStringGetTypeID(void), CFArrayGetTypeID(void), CFBooleanGetTypeID(void);
int CFBooleanGetValue(CFTypeRef);
void CFRelease(CFTypeRef);
int open(const char *, int, ...);
long long lseek(int, long long, int);
long read(int, void *, unsigned long);
int close(int);
void *malloc(unsigned long);
void free(void *);
void *memcpy(void *, const void *, unsigned long);
int strncmp(const char *, const char *, unsigned long);
unsigned long strlen(const char *);
unsigned int sleep(unsigned int);

#define UTF8         0x08000100u
#define WIFI_UC_TYPE 0x57694669u // 'WiFi'
#define FWDIR        "/usr/share/firmware/wifi/"

// AppleBCMWLANUserClient's methods
enum { OPEN = 0, CLOSE = 1, PREPARE_IMAGE_MAP = 2, COMPLETE_IMAGE_MAP = 3, REPORT_FILE_ERROR = 4 };

// The driver's version decides how wide the sizes are; the size of the whole request follows from that.
typedef WIFI_FILE_SIZE FileSize;

typedef struct {
    FileSize firmwareSize, nvramSize, regSize, txCapSize;
    int32_t fwMatchIndex, nvramMatchIndex, regMatchIndex;
} __attribute__((aligned(sizeof(FileSize)))) PrepIn;

typedef struct {
    uint64_t firmwareAddress, firmwareLength;
    uint32_t isMfg, _pad0;
    uint64_t nvramAddress, nvramLength;
    uint64_t regAddress, regLength;
    uint8_t regOverrideFlag, _pad1[7];
    uint64_t txCapAddress, txCapLength;
    uint8_t txCapOverrideFlag, _pad2[7];
} __attribute__((aligned(8))) ImageMap;

_Static_assert(sizeof(PrepIn) == WIFI_REQUEST_SIZE, "PrepIn");
_Static_assert(sizeof(ImageMap) == 0x58, "ImageMap");
_Static_assert(offsetof(ImageMap, nvramAddress) == 0x18, "nvram");
_Static_assert(offsetof(ImageMap, regAddress) == 0x28, "reg");
_Static_assert(offsetof(ImageMap, txCapAddress) == 0x40, "txcap");
_Static_assert(offsetof(ImageMap, txCapOverrideFlag) == 0x50, "txflag");

static CFStringRef cfstring(const char *s) {
    return CFStringCreateWithCString(0, s, UTF8);
}

static CFTypeRef prop(io_service_t s, const char *k) {
    CFStringRef key = cfstring(k);
    CFTypeRef v = IORegistryEntryCreateCFProperty(s, key, 0, 0);
    CFRelease(key);
    return v;
}

// First RequestedFiles[i][key] that opens; returns fd, sets path/index/size.
static int resolve(CFArrayRef req, const char *key, int32_t *idx, long *size, char *path, int plen) {
    *idx = -1;
    if (!req) {
        return -1;
    }
    CFStringRef k = cfstring(key);
    int fd = -1;
    for (CFIndex i = 0; i < CFArrayGetCount(req) && fd < 0; i++) {
        CFDictionaryRef d = CFArrayGetValueAtIndex(req, i);
        CFStringRef rel = d ? CFDictionaryGetValue(d, k) : 0;
        char r[200];
        if (!rel || CFGetTypeID(rel) != CFStringGetTypeID() || !CFStringGetCString(rel, r, sizeof r, UTF8)) {
            continue;
        }
        snprintf(path, plen, FWDIR "%s", r);
        fd = open(path, 0);
        if (fd >= 0) {
            *idx = (int32_t)i;
            *size = (long)lseek(fd, 0, 2);
            lseek(fd, 0, 0);
        }
    }
    CFRelease(k);
    return fd;
}

static int readall(int fd, void *dst, long n) {
    long got = 0;
    while (got < n) {
        long r = read(fd, (char *)dst + got, (unsigned long)(n - got));
        if (r <= 0) {
            return -1;
        }
        got += r;
    }
    return 0;
}

// NVRAM .txt -> NUL-separated key=value, double-NUL terminated (iOS 10 normalizeNVRAM).
static long normalize(char *b, long n) {
    static const char *drop[] = {"macaddr", "nocrc", "il0macaddr", "nvramver", "moduleid"};
    long d = 0, ls = 0;
    int st = 0, sp = 0;
    for (long i = 0; i <= n; i++) {
        char c = i < n ? b[i] : '\n';
        int eol = (c == 0 || c == '\n' || c == '\r');
        if (st == 0) {
            if (c == '#') {
                st = 2;
            } else if ((unsigned char)c > 0x20) {
                ls = d;
                b[d++] = c;
                st = 1;
                sp = 0;
            }
        } else if (st == 2) {
            if (eol) {
                st = 0;
            }
        } else if (c == '\t') {
            sp = 0;
        } else if (c == ' ') {
            if (!sp) {
                b[d++] = ' ';
                sp = 1;
            }
        } else if (eol || c == '#') {
            int dropped = 0;
            for (int j = 0; j < 5; j++) {
                if (d - ls >= (long)strlen(drop[j]) && !strncmp(b + ls, drop[j], strlen(drop[j]))) {
                    dropped = 1;
                }
            }
            if (dropped) {
                d = ls;
            } else {
                if (sp) {
                    d--;
                }
                b[d++] = 0;
            }
            st = (c == '#') ? 2 : 0;
            sp = 0;
        } else {
            b[d++] = c;
            sp = 0;
        }
    }
    if (d == 0 || b[d - 1] != 0) {
        b[d++] = 0;
        b[d++] = 0;
    } else if (d < 2 || b[d - 2] != 0) {
        b[d++] = 0;
    }
    return d;
}

#define GIVE_UP(...)                                                                                                   \
    do {                                                                                                               \
        print(__VA_ARGS__);                                                                                            \
        IOConnectCallScalarMethod(c, CLOSE, 0, 0, 0, 0);                                                               \
        IOServiceClose(c);                                                                                             \
        return 1;                                                                                                      \
    } while (0)

int main(int argc, char **argv) {
    log_file = open("/var/log/n0ir_wifiloader.log", 0x1 | 0x8); // O_WRONLY|O_APPEND, only if `n0ir ios6 debug` made it
    if (log_file < 0) {
        log_file = 1;
    }
    print("n0ir_wifiloader start\n");
    io_service_t svc = 0;
    for (int t = 0; t < 120 && !svc; t++) {
        svc = IOServiceGetMatchingService(kIOMasterPortDefault, IOServiceMatching("AppleBCMWLANCore"));
        if (!svc) {
            sleep(1);
        }
    }
    if (!svc) {
        print("AppleBCMWLANCore not found\n");
        return 1;
    }
    CFTypeRef loaded = prop(svc, "FirmwareLoaded");
    if (loaded && CFGetTypeID(loaded) == CFBooleanGetTypeID() && CFBooleanGetValue(loaded) &&
        !(argc > 1 && (argv[1][0] == 'r' || (argv[1][0] == '-' && argv[1][1] == 'r')))) {
        print("FirmwareLoaded already true\n");
        return 0;
    }
    io_connect_t c = 0;
    kern_return_t kr = IOServiceOpen(svc, mach_task_self_, WIFI_UC_TYPE, &c);
    print("IOServiceOpen('WiFi') = 0x%x\n", kr);
    if (kr) {
        return 1;
    }
    kr = IOConnectCallScalarMethod(c, OPEN, 0, 0, 0, 0);
    print("sel0 open = 0x%x\n", kr);
    if (kr) {
        IOServiceClose(c);
        return 1;
    }

    CFArrayRef req = (CFArrayRef)prop(svc, "RequestedFiles");
    if (req && CFGetTypeID(req) != CFArrayGetTypeID()) {
        req = 0;
    }
    print("RequestedFiles entries: %ld\n", req ? (long)CFArrayGetCount(req) : -1L);

    PrepIn in = {0};
    char pf[256], pn[256], pr[256], pt[256];
    long fsz = 0, nsz = 0, rsz = 0, tsz = 0;
    int32_t ti;
    int ffd = resolve(req, "Firmware", &in.fwMatchIndex, &fsz, pf, sizeof pf);
    int nfd = resolve(req, "NVRAM", &in.nvramMatchIndex, &nsz, pn, sizeof pn);
    int rfd = resolve(req, "Regulatory", &in.regMatchIndex, &rsz, pr, sizeof pr);
    int tfd = resolve(req, "TxCap", &ti, &tsz, pt, sizeof pt);
    print("fw  %s (%ld) idx %d\nnv  %s (%ld) idx %d\n", ffd >= 0 ? pf : "-", fsz, in.fwMatchIndex, nfd >= 0 ? pn : "-",
          nsz, in.nvramMatchIndex);
    print("reg %s (%ld) idx %d\ntx  %s (%ld)\n", rfd >= 0 ? pr : "-", rsz, in.regMatchIndex, tfd >= 0 ? pt : "-", tsz);
    if (ffd < 0 || nfd < 0) {
        IOConnectCallScalarMethod(c, REPORT_FILE_ERROR, 0, 0, 0, 0);
        IOConnectCallScalarMethod(c, CLOSE, 0, 0, 0, 0);
        IOServiceClose(c);
        return 1;
    }
    if (rfd >= 0 && !(rsz > 32 && rsz < 0x8000)) {
        close(rfd);
        rfd = -1;
    }
    if (rfd < 0) {
        rsz = 0;
        in.regMatchIndex = -1;
    }
    if (tfd >= 0 && !(tsz > 32 && tsz < 0x4000)) {
        close(tfd);
        tfd = -1;
    }
    if (tfd < 0) {
        tsz = 0;
    }

    char *nv = malloc((unsigned long)nsz + 4);
    if (!nv || readall(nfd, nv, nsz)) {
        IOConnectCallScalarMethod(c, REPORT_FILE_ERROR, 0, 0, 0, 0);
        GIVE_UP("nvram read failed\n");
    }
    long nlen = normalize(nv, nsz);
    in.firmwareSize = (uint32_t)fsz;
    in.nvramSize = (uint32_t)nlen;
    in.regSize = (uint32_t)rsz;
    in.txCapSize = (uint32_t)tsz;
    print("normalized nvram %ld -> %ld bytes\n", nsz, nlen);

    ImageMap m = {0};
    size_t osz = sizeof m;
    kr = IOConnectCallStructMethod(c, PREPARE_IMAGE_MAP, &in, sizeof in, &m, &osz);
    print("sel2 prepareImageMap = 0x%x out %lu fw@%llx/%llx nv@%llx/%llx reg@%llx/%llx tx@%llx/%llx\n", kr,
          (unsigned long)osz, m.firmwareAddress, m.firmwareLength, m.nvramAddress, m.nvramLength, m.regAddress,
          m.regLength, m.txCapAddress, m.txCapLength);
    if (kr) {
        IOConnectCallScalarMethod(c, CLOSE, 0, 0, 0, 0);
        IOServiceClose(c);
        return 1;
    }

    if (!m.firmwareAddress || m.firmwareLength < (uint64_t)fsz ||
        readall(ffd, (void *)(uintptr_t)m.firmwareAddress, fsz)) {
        GIVE_UP("fw read failed\n");
    }
    m.firmwareLength = (uint64_t)fsz;
    if (!m.nvramAddress || m.nvramLength < (uint64_t)nlen) {
        GIVE_UP("nvram map too small\n");
    }
    memcpy((void *)(uintptr_t)m.nvramAddress, nv, (unsigned long)nlen);
    m.nvramLength = (uint64_t)nlen;
    if (rfd >= 0 && m.regAddress && m.regLength) {
        if (readall(rfd, (void *)(uintptr_t)m.regAddress, rsz)) {
            GIVE_UP("reg read failed\n");
        }
        m.regLength = (uint64_t)rsz;
    } else {
        m.regLength = 0;
    }
    if (tfd >= 0 && m.txCapAddress) {
        if (readall(tfd, (void *)(uintptr_t)m.txCapAddress, tsz)) {
            GIVE_UP("txcap read failed\n");
        }
        m.txCapLength = (uint64_t)tsz;
    } else {
        m.txCapLength = 0;
    }
    m.isMfg = 0;
    m.regOverrideFlag = m.txCapOverrideFlag = 0;

    kr = IOConnectCallStructMethod(c, COMPLETE_IMAGE_MAP, &m, sizeof m, 0, 0);
    print("sel3 completeImageMap = 0x%x\n", kr);
    IOConnectCallScalarMethod(c, CLOSE, 0, 0, 0, 0);
    IOServiceClose(c);
    CFTypeRef now = prop(svc, "FirmwareLoaded");
    print("FirmwareLoaded now: %d\n", now && CFGetTypeID(now) == CFBooleanGetTypeID() ? CFBooleanGetValue(now) : -1);
    return kr ? 1 : 0;
}
