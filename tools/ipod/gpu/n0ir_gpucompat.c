/*
 * Skeuse - iOS 6.1.4 on iPhone SE (1st gen, A9).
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
 *
 * Adapted for n0ir (iPod touch 6G, iPod7,1 / A8) from the A9 skeuse_compat.c:
 * adds the 4 A8 shim symbols (os_trace buffer, fscache_maps_async,
 * gpumReadTextureData, gpusGenerateCrashLog). install_name libn0irGPUCompat.dylib.
 * Assisted-by: Claude Code
 */

/*
 * libSkeuSECompat.dylib — iOS 6.1.4 -> iOS 10.2.1 userspace compatibility shim
 * for native 32-bit armv7s Apple A9 GPU drivers (AGXMetalA9, AppleMetalGLRenderer,
 * Metal.framework, IOAccelerator.framework) on iPhone SE (2016).
 */
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/* ---- Optional GL-engagement trace (build with -DN0IR_GPU_TRACE) --------------
 * Writes one line per tag, per process, the FIRST time the GL stack calls that
 * shim symbol, to the process's stderr (backboardd -> bb.log, SpringBoard ->
 * sb.log via the launchd wrappers), prefixed "[n0ir-gl]". Lets us
 * see how far the render path gets: ctor only = stack merely mapped;
 * +mg/cfruntime = IOAccelerator/driver initializing; +iosurface/kdebug =
 * surfaces created + GPU work submitted (rendering); +gpucrash = GPU faulted.
 * Compiles to nothing in the default (committed) build. */
#ifdef N0IR_GPU_TRACE
/* Write to STDERR (fd 2), never open() a file: a sandboxed daemon like backboardd
 * is hard-killed by its sandbox if it opens a path under /var/mobile/Library/Logs.
 * The launchd wrappers already redirect fd 2 -> …/Logs/bb.log (backboardd) and
 * …/Logs/sb.log (SpringBoard), so markers land there with no new file open. */
extern long write(int, const void *, unsigned long);
extern const char *getprogname(void);

static void n0ir_mark(const char *tag) {
    const char *p = getprogname();
    if (!p) {
        p = "?";
    }
    char b[160];
    int n = 0;
    const char pre[] = "[n0ir-gl] ";
    for (const char *s = pre; *s; s++) {
        b[n++] = *s;
    }
    for (const char *s = tag; *s && n < 80; s++) {
        b[n++] = *s;
    }
    b[n++] = ' ';
    for (const char *s = p; *s && n < 150; s++) {
        b[n++] = *s;
    }
    b[n++] = '\n';
    write(2, b, (unsigned long)n);
}

#define N0IR_MARK_ONCE(tag)                                                                                            \
    do {                                                                                                               \
        static int _m = 0;                                                                                             \
        if (__sync_bool_compare_and_swap(&_m, 0, 1))                                                                   \
            n0ir_mark(tag);                                                                                            \
    } while (0)
#else
#define N0IR_MARK_ONCE(tag) ((void)0)
#endif

/* ---- External iOS 6.1.4 symbols resolved dynamically at runtime ---- */
extern void *dispatch_queue_create(const char *label, void *attr);
extern void dispatch_set_target_queue(void *object, void *queue);
extern void *MGCopyAnswer(void *property);
extern void *CFStringCreateWithCString(void *alloc, const char *cStr, uint32_t encoding);
extern void CFRelease(void *cf);
extern bool CFBooleanGetValue(void *boolean);
extern void *CFBooleanGetTypeID(void);
extern void *CFGetTypeID(void *cf);
extern void *CFDictionaryCreate(void *alloc, const void **keys, const void **values, long numValues,
                                const void *keyCallBacks, const void *valueCallBacks);

/* ---- 1. os_log / os_activity / kdebug (no-op shims) ---- */
uint64_t _os_log_default = 0;
uint64_t _os_activity_current = 0;

bool os_log_type_enabled(void *oslog, uint8_t type) {
    (void)oslog;
    (void)type;
    N0IR_MARK_ONCE("os_log_type_enabled");
    return false;
}

void _os_log_impl(void *dso, void *log, uint8_t type, const char *format, uint8_t *buf, uint32_t size) {
    (void)dso;
    (void)log;
    (void)type;
    (void)format;
    (void)buf;
    (void)size;
    N0IR_MARK_ONCE("os_log_impl");
}

void *_os_activity_create(void *dso, const char *description, void *activity, uint32_t flags) {
    (void)dso;
    (void)description;
    (void)activity;
    (void)flags;
    return (void *)0;
}

void os_activity_scope_enter(void *activity, void *state) {
    (void)activity;
    (void)state;
}

void os_activity_scope_leave(void *state) {
    (void)state;
}

uint64_t kdebug_trace_string(uint32_t debugid, uint64_t str_id, const char *str) {
    (void)debugid;
    (void)str_id;
    (void)str;
    return 0;
}

int kdebug_trace(uint32_t code, uintptr_t a1, uintptr_t a2, uintptr_t a3, uintptr_t a4) {
    (void)code;
    (void)a1;
    (void)a2;
    (void)a3;
    (void)a4;
    N0IR_MARK_ONCE("kdebug_trace(gpu-submit)");
    return 0;
}

/* ---- 2. _os_nospin_lock (atomic spinlock) ---- */
void _os_nospin_lock_lock(volatile uint32_t *lock) {
    while (__sync_lock_test_and_set(lock, 1U) != 0U) {
        __asm__ volatile("yield");
    }
}

void _os_nospin_lock_unlock(volatile uint32_t *lock) {
    __sync_lock_release(lock);
}

/* ---- 3. CoreFoundation ___NSDictionary0__ singleton ---- */
/* Pointer to an immutable empty CFDictionary, initialized on library load */
void *__NSDictionary0__ = (void *)0;

__attribute__((constructor)) static void skeuse_compat_init(void) {
    if (!__NSDictionary0__) {
        N0IR_MARK_ONCE("ctor(stack-mapped)");
        __NSDictionary0__ =
            CFDictionaryCreate((void *)0, (const void **)0, (const void **)0, 0, (const void *)0, (const void *)0);
    }
}

/* ---- 4. libdispatch iOS 8+/10+ queue helpers ---- */
void *dispatch_queue_attr_make_with_qos_class(void *attr, uint32_t qos_class, int relative_priority) {
    (void)qos_class;
    (void)relative_priority;
    return attr;
}

void *dispatch_queue_create_with_target_v2(const char *label, void *attr,
                                           void *target) __asm__("_dispatch_queue_create_with_target$V2");

void *dispatch_queue_create_with_target_v2(const char *label, void *attr, void *target) {
    void *q = dispatch_queue_create(label, attr);
    if (q && target) {
        dispatch_set_target_queue(q, target);
    }
    return q;
}

void *dispatch_pthread_root_queue_copy_current(void) {
    return (void *)0;
}

/* ---- 5. MobileGestalt MGGetBoolAnswer ---- */
bool MGGetBoolAnswer(void *property) {
    if (!property) {
        return false;
    }
    N0IR_MARK_ONCE("MGGetBoolAnswer");
    void *ans = MGCopyAnswer(property);
    if (!ans) {
        return false;
    }
    bool res = false;
    if (CFGetTypeID(ans) == CFBooleanGetTypeID()) {
        res = CFBooleanGetValue(ans);
    }
    CFRelease(ans);
    return res;
}

/* ---- 6. IOSurface & CoreFSCache iOS 10+ helpers ---- */
bool IOSurfaceAllowsPixelSizeCasting(void *surface) {
    (void)surface;
    N0IR_MARK_ONCE("IOSurfaceAllowsPixelSizeCasting");
    return false;
}

int fscache_open_with_key(void *cache, const void *key, size_t key_len, void *out_elem) {
    (void)cache;
    (void)key;
    (void)key_len;
    (void)out_elem;
    return -1;
}

int fscache_get_cache_keys(void *cache, void *callback, void *ctx) {
    (void)cache;
    (void)callback;
    (void)ctx;
    return 0;
}

/* ---- 7. 16-byte aligned _CFRuntimeCreateInstance for IOAccelerat10 ----
 * iOS 6 _CFRuntimeCreateInstance prepends a 4-byte allocator pointer to a */
extern void *dlopen(const char *path, int mode);
extern void *dlsym(void *handle, const char *symbol);
extern void *malloc(size_t size);
extern void free(void *ptr);
extern int pthread_once(void *once_control, void (*init_routine)(void));

typedef struct {
    long version;
    void *info;
    const void *(*retain)(const void *info);
    void (*release)(const void *info);
    void *(*copyDescription)(const void *info);
    void *(*allocate)(long allocSize, unsigned long hint, void *info);
    void *(*reallocate)(void *ptr, long newsize, unsigned long hint, void *info);
    void (*deallocate)(void *ptr, void *info);
    long (*preferredSize)(long size, unsigned long hint, void *info);
} skeuse_CFAllocatorContext;

static void *(*g_real_CFRuntimeCreateInstance)(void *, unsigned long, long, unsigned char *) = 0;
static void *g_aligned_cf_alloc = 0;

static struct {
    long sig;
    char opaque[4];
} g_cf_alloc_once = {0x30B1BCBA, {0}};

static void *aligned_cf_allocate(long allocSize, unsigned long hint, void *info) {
    (void)hint;
    (void)info;
    uint8_t *raw = (uint8_t *)malloc((size_t)allocSize + 32);
    if (!raw) {
        return (void *)0;
    }
    uintptr_t cf_addr = ((uintptr_t)(raw + 12) + 15U) & ~(uintptr_t)15U;
    uint8_t *ret = (uint8_t *)(cf_addr - 4);
    *(void **)(ret - 4) = raw;
    return ret;
}

static void aligned_cf_deallocate(void *ptr, void *info) {
    (void)info;
    if (!ptr) {
        return;
    }
    void *raw = *(void **)((uint8_t *)ptr - 4);
    free(raw);
}

static void init_aligned_cf_alloc(void) {
    void *hCF = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 1);
    if (!hCF) {
        return;
    }
    g_real_CFRuntimeCreateInstance = dlsym(hCF, "_CFRuntimeCreateInstance");
    void *(*pCreate)(void *, skeuse_CFAllocatorContext *) = dlsym(hCF, "CFAllocatorCreate");
    void **pUseCtx = dlsym(hCF, "kCFAllocatorUseContext");
    if (pCreate && pUseCtx) {
        skeuse_CFAllocatorContext ctx;
        ctx.version = 0;
        ctx.info = (void *)0;
        ctx.retain = 0;
        ctx.release = 0;
        ctx.copyDescription = 0;
        ctx.allocate = aligned_cf_allocate;
        ctx.reallocate = 0;
        ctx.deallocate = aligned_cf_deallocate;
        ctx.preferredSize = 0;
        g_aligned_cf_alloc = pCreate(*pUseCtx, &ctx);
    }
}

void *_CFRuntimeCreateInstance(void *allocator, unsigned long typeID, long extraBytes, unsigned char *category) {
    N0IR_MARK_ONCE("CFRuntimeCreateInstance(IOAccel-init)");
    pthread_once(&g_cf_alloc_once, init_aligned_cf_alloc);
    if (!g_real_CFRuntimeCreateInstance) {
        return (void *)0;
    }
    void *use_alloc = g_aligned_cf_alloc ? g_aligned_cf_alloc : allocator;
    return g_real_CFRuntimeCreateInstance(use_alloc, typeID, extraBytes, category);
}

/* ---- 8. Fortified string & math helpers for iOS 10 OpenGLES/GLEngine ---- */
extern size_t strlcpy(char *dst, const char *src, size_t size);
extern size_t strlcat(char *dst, const char *src, size_t size);
extern float sinf(float x);
extern float cosf(float x);

size_t __strlcpy_chk(char *dst, const char *src, size_t len, size_t dstlen) {
    if (len > dstlen) {
        __builtin_trap(); /* _FORTIFY_SOURCE: abort like Apple's __chk_fail (r19 B) */
    }
    return strlcpy(dst, src, len);
}

size_t __strlcat_chk(char *dst, const char *src, size_t len, size_t dstlen) {
    if (len > dstlen) {
        __builtin_trap(); /* _FORTIFY_SOURCE: abort like Apple's __chk_fail (r19 B) */
    }
    return strlcat(dst, src, len);
}

typedef struct {
    float sinval;
    float cosval;
} skeuse_sincosf_t;

skeuse_sincosf_t __sincosf_stret(float x) {
    N0IR_MARK_ONCE("sincosf(render-math)");
    skeuse_sincosf_t r;
    r.sinval = sinf(x);
    r.cosval = cosf(x);
    return r;
}

/* ======== n0ir A8 additions (iPod7,1 GX6450) ======== */
/* os_trace buffer variant (iOS10) -> no-op, like os_log */
void _os_trace_with_buffer(void *dso, const char *fmt, uint8_t type, const void *buf, uint32_t sz, void *x) {
    (void)dso;
    (void)fmt;
    (void)type;
    (void)buf;
    (void)sz;
    (void)x;
    N0IR_MARK_ONCE("os_trace_with_buffer");
}

/* CoreFSCache async maps (iOS10) -> stub success-with-no-data */
int fscache_maps_async(void *cache, void *cb, void *ctx) {
    (void)cache;
    (void)cb;
    (void)ctx;
    return 0;
}

/* GPU crash-log generator (GPUSupport) -> no-op */
void gpusGenerateCrashLog(void *a, void *b) {
    (void)a;
    (void)b;
    N0IR_MARK_ONCE("gpusGenerateCrashLog(GPU-FAULT)");
}

/* GPU texture readback (GPUSupport). Not on the CA composite path (readback only).
 * Stub returns 0 (no data) and sets an observable flag so P3 can detect if it IS hit. */
volatile int n0ir_gpumread_hit = 0;

long gpumReadTextureData(void *ctx, void *tex, void *dst, void *a, void *b, void *c) {
    (void)ctx;
    (void)tex;
    (void)dst;
    (void)a;
    (void)b;
    (void)c;
    n0ir_gpumread_hit = 1;
    N0IR_MARK_ONCE("gpumReadTextureData(readback)");
    return 0;
}

/* ---- Shader compiler bridge ----
 * AGXCompilerConnection sends { architecture, state, bitcode } to com.apple.AGXCompilerService (arm64),
 * which iOS 6 cannot start. Only its send call is rebound here: the same request goes to
 * agx_compilerd.c over a Unix socket and the answer comes back as the { error, reply }
 * dictionary the driver expects. On any failure the driver gets the usual "connection invalid" error. */
#define AGXC_SOCK  "/private/var/n0ir64/run/agx.sock"
#define AGXC_MAGIC 0x43584741u
#define AGXC_MAX   (32u << 20)
extern int socket(int, int, int), connect(int, const void *, unsigned), close(int),
    setsockopt(int, int, int, const void *, unsigned);
extern int *__error(void);
extern long read(int, void *, unsigned long), write(int, const void *, unsigned long);
extern const void *xpc_dictionary_get_data(void *, const char *, size_t *);
extern uint64_t xpc_dictionary_get_uint64(void *, const char *);
extern void *xpc_dictionary_create(const char *const *, void *const *, size_t), *xpc_retain(void *);
extern void xpc_dictionary_set_bool(void *, const char *, bool),
    xpc_dictionary_set_data(void *, const char *, const void *, size_t);
extern const char _xpc_error_connection_invalid[];

static int agxc_all(int fd, void *buf, size_t n, int out) {
    for (char *p = buf; n;) {
        long r = out ? write(fd, p, n) : read(fd, p, n);
        if (r < 0 && *__error() == 4 /* EINTR */) {
            continue;
        }
        if (r <= 0) {
            return -1;
        }
        p += r;
        n -= (size_t)r;
    }
    return 0;
}

void *xpc_connection_send_message_with_reply_sync(void *conn, void *msg) {
    (void)conn;

    struct {
        uint8_t len, family;
        char path[104];
    } a = {sizeof a, 1 /* AF_UNIX */, AGXC_SOCK};

    size_t sn = 0, cn = 0;
    const void *state = xpc_dictionary_get_data(msg, "state", &sn),
               *code = xpc_dictionary_get_data(msg, "bitcode", &cn);
    void *reply = (void *)0, *data = (void *)0;
    int fd = socket(1, 1 /* SOCK_STREAM */, 0), one = 1;
    if (fd >= 0 && sn <= AGXC_MAX && cn <= AGXC_MAX) {
        uint32_t q[4] = {AGXC_MAGIC, (uint32_t)xpc_dictionary_get_uint64(msg, "architecture"), state ? sn : 0,
                         code ? cn : 0},
                 r[3];
        setsockopt(fd, 0xffff, 0x1022 /* SO_NOSIGPIPE */, &one, sizeof one);
        if (!connect(fd, &a, sizeof a) && !agxc_all(fd, q, sizeof q, 1) && !agxc_all(fd, (void *)state, q[2], 1) &&
            !agxc_all(fd, (void *)code, q[3], 1) && !agxc_all(fd, r, sizeof r, 0) && r[0] == AGXC_MAGIC &&
            r[2] <= AGXC_MAX && (data = malloc(r[2] + 1)) && !agxc_all(fd, data, r[2], 0) &&
            (reply = xpc_dictionary_create((void *)0, (void *)0, 0))) {
            xpc_dictionary_set_bool(reply, "error", r[1] != 0);
            xpc_dictionary_set_data(reply, "reply", data, r[2]);
        }
    }
    if (data) {
        free(data);
    }
    if (fd >= 0) {
        close(fd);
    }
    N0IR_MARK_ONCE(reply ? "compiler-bridge ok" : "compiler-bridge FAILED");
    return reply ? reply : xpc_retain((void *)_xpc_error_connection_invalid);
}
