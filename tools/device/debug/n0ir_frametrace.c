/* n0ir_frametrace: in backboardd, log what QuartzCore sends to the screen, and save the surfaces it submits.
 *
 * It hooks QuartzCore's pre-bound IOMobileFramebuffer pointers (iPhone5,1 6.1.4 10B350 armv7s cache). It also applies
 * the IOSurface lock-size fix (0x548 -> 0x3c8) in memory, for boots whose cache was not patched yet. There is no
 * __interpose: every pointer is checked before it is replaced, else the tracer stays off.
 *
 * Output: stderr (bb.log) and /var/mobile/Library/Logs/ft_N_idM.raw (640x1136 BGRA, 2560 bytes per row).
 *
 * /var/mobile/Library/Logs/ft_mode (one digit, re-read every 30 swaps, default 0 = off) asks for extra work around each
 * swap; add them up:
 *   1   flush the surface from the cache with vm_machine_attribute
 *   2   evict the cache by reading 4 MB
 *   4   wait 17 ms afterwards
 * It was written to test a cache theory for the colour noise, which turned out to be p26 A1 (see iomfb_scanout in
 * n0ir/kernel/patches.py).
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#include <mach-o/dyld.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>

#define LOGS            "/var/mobile/Library/Logs/"
#define QUARTZCORE      FRAMEWORK("QuartzCore")
#define QUARTZCORE_TEXT 0x32d2c000u /* its address in the cache file */
#define PAGE            0x3fffu

enum { BEGIN, LAYER, END, HOOKS };

static const u32 pointer_at[HOOKS] = {0x39794e00, 0x39794e0c, 0x39794e04};
static const u32 function_at[HOOKS] = {0x34fdf1a1, 0x34fdf111, 0x34fdf1b9};

typedef int (*begin_function)(void *, int *);
typedef int (*layer_function)(void *, int, void *, u32, u32, u32, u32, u32, u32, u32, u32, u32);
typedef int (*end_function)(void *);
static begin_function real_begin;
static layer_function real_layer;
static end_function real_end;

static u32 (*IOSurfaceGetID)(void *);
static u32 (*IOSurfaceGetWidth)(void *);
static u32 (*IOSurfaceGetHeight)(void *);
static u32 (*IOSurfaceGetBytesPerRow)(void *);
static u32 (*IOSurfaceGetPixelFormat)(void *);
static u32 (*IOSurfaceGetAllocSize)(void *);
static void *(*IOSurfaceGetBaseAddress)(void *);
static int (*IOSurfaceLock)(void *, u32, u32 *);
static int (*IOSurfaceUnlock)(void *, u32, u32 *);

static volatile u32 begins, layers, ends, begin_errors, layer_errors, end_errors;

#define MAX_SURFACES 8
static void *volatile current; /* surface submitted in the open swap */
static void *volatile surfaces[MAX_SURFACES];
static u32 ids[MAX_SURFACES];
static volatile int surface_count;

static void write_log(const char *line, int length) {
    if (length > 0) {
        write(2, line, (ulong)length);
    }
}

#define LOG(...)                                                                                                       \
    do {                                                                                                               \
        char line_[320];                                                                                               \
        int length_ = snprintf(line_, sizeof line_, __VA_ARGS__);                                                      \
        write_log(line_, length_ < 320 ? length_ : 319);                                                               \
    } while (0)

/* ---- the three hooks ---- */

static int on_begin(void *framebuffer, int *id) {
    int result = real_begin(framebuffer, id);
    u32 n = ++begins;
    if (result) {
        begin_errors++;
    }
    if ((n <= 12 || result) && n < 400) {
        LOG("[ft] begin #%u r=%x id=%d\n", n, result, id ? *id : -1);
    }
    return result;
}

static int on_layer(void *framebuffer, int layer, void *surface, u32 a, u32 b, u32 c, u32 d, u32 e, u32 f, u32 g, u32 h,
                    u32 flags) {
    int result = real_layer(framebuffer, layer, surface, a, b, c, d, e, f, g, h, flags);
    u32 n = ++layers;
    if (result) {
        layer_errors++;
    }
    if (surface) {
        current = surface;
        u32 id = IOSurfaceGetID(surface);
        int i, count = surface_count;
        for (i = 0; i < count; i++) {
            if (ids[i] == id) {
                surfaces[i] = surface;
                break;
            }
        }
        if (i == count && count < MAX_SURFACES) {
            ids[count] = id;
            surfaces[count] = surface;
            surface_count = count + 1;
            LOG("[ft] surface id=%u %ux%u rb=%u fmt=%x size=%u base=%p\n", id, IOSurfaceGetWidth(surface),
                IOSurfaceGetHeight(surface), IOSurfaceGetBytesPerRow(surface), IOSurfaceGetPixelFormat(surface),
                IOSurfaceGetAllocSize(surface), IOSurfaceGetBaseAddress(surface));
        }
    }
    if (n <= 12) {
        LOG("[ft] layer #%u r=%x l=%d id=%u src=%x,%x,%x,%x dst=%x,%x,%x,%x fl=%x\n", n, result, layer,
            surface ? IOSurfaceGetID(surface) : 0, a, b, c, d, e, f, g, h, flags);
    }
    return result;
}

enum { FLUSH = 1, EVICT = 2, WAIT = 4 };

#define EVICT_WORDS (4 << 18)
static int (*vm_machine_attribute)(u32, u32, u32, u32, int *);
static volatile int mode = 0;
static u32 evict[EVICT_WORDS];
volatile u32 ft_sink; /* so that the compiler keeps the reads */

static void read_mode(void) {
    int file = open(LOGS "ft_mode", O_RDONLY), wanted = 0;
    char c;
    if (file >= 0) {
        if (read(file, &c, 1) == 1 && c >= '0' && c <= '7') {
            wanted = c - '0';
        }
        close(file);
    }
    if (wanted != mode) {
        mode = wanted;
        LOG("[ft] mode %d\n", wanted);
    }
}

static int on_end(void *framebuffer) {
    if (ends % 30 == 0) {
        read_mode();
    }
    int now = mode;
    void *surface = current;
    current = 0;
    if (surface && (now & FLUSH) && vm_machine_attribute) {
        int value = 7;
        static int said;
        int error = vm_machine_attribute(mach_task_self_, (u32)IOSurfaceGetBaseAddress(surface) & ~PAGE,
                                         (IOSurfaceGetAllocSize(surface) + PAGE) & ~PAGE, 1, &value);
        if (error && !said) {
            said = 1;
            LOG("[ft] flush error %x\n", error);
        }
    }
    if (surface && (now & EVICT)) {
        u32 sum = 0;
        for (u32 i = 0; i < EVICT_WORDS; i += 16) {
            sum += ((volatile u32 *)evict)[i];
        }
        ft_sink = sum;
    }
    int result = real_end(framebuffer);
    if (surface && (now & WAIT)) {
        usleep(17000);
    }
    u32 n = ++ends;
    if (result) {
        end_errors++;
    }
    if (n <= 12) {
        LOG("[ft] end #%u r=%x\n", n, result);
    }
    return result;
}

/* ---- every 2.7 seconds: what is in the surfaces? ---- */

static void *sample(void *unused) {
    static u32 last_sum[MAX_SURFACES];
    int files = 0;
    for (int t = 0; t < 90; t++) {
        usleep(900000);
        usleep(900000);
        usleep(900000);
        LOG("[ft] t%d begin=%u/%u layer=%u/%u end=%u/%u (count/errors) surfaces=%d\n", t, begins, begin_errors, layers,
            layer_errors, ends, end_errors, surface_count);
        for (int i = 0; i < surface_count; i++) {
            void *surface = surfaces[i];
            u32 seed = 0;
            int locked = IOSurfaceLock(surface, 1, &seed);
            u32 *pixels = (u32 *)IOSurfaceGetBaseAddress(surface);
            u32 count = IOSurfaceGetBytesPerRow(surface) * IOSurfaceGetHeight(surface) / 4, not_black = 0, sum = 0;
            if (pixels) {
                for (u32 k = 0; k < count; k++) {
                    u32 pixel = pixels[k];
                    if (pixel & 0xffffff) {
                        not_black++;
                    }
                    sum = sum * 31 + pixel;
                }
            }
            if (sum != last_sum[i]) {
                LOG("[ft]  id=%u lock=%x seed=%u nonblack=%u/%u sum=%08x\n", ids[i], locked, seed, not_black, count,
                    sum);
            }
            if (pixels && sum != last_sum[i] && not_black && files < 16) {
                char path[96];
                snprintf(path, sizeof path, LOGS "ft_%d_id%u.raw", files, ids[i]);
                int file = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
                if (file >= 0) {
                    write(file, pixels, count * 4);
                    close(file);
                    files++;
                    LOG("[ft]  saved %s\n", path);
                } else {
                    LOG("[ft]  open failed %s\n", path);
                }
            }
            last_sum[i] = sum;
            IOSurfaceUnlock(surface, 1, &seed);
        }
    }
    LOG("[ft] sampler done\n");
    return 0;
}

/* ---- start ---- */

static u32 find_quartzcore(void) {
    u32 header = 0;
    for (u32 i = 0; i < _dyld_image_count(); i++) {
        const char *name = _dyld_get_image_name(i);
        if (name && !strcmp(name, QUARTZCORE)) {
            header = (u32)_dyld_get_image_header(i);
        }
    }
    return header;
}

/* Both places have `mov.w r0, #0x548`; the size this kernel expects is 0x3c8. */
static void fix_lock_size(void) {
    static const u32 at[2] = {0x34fe4ea8, 0x34fe4fae};
    u32 header = find_quartzcore();
    if (!header) {
        return;
    }
    void (*sys_icache_invalidate)(void *, ulong) = dlsym(RTLD_DEFAULT, "sys_icache_invalidate");
    int (*vm_protect)(u32, u32, u32, int, int) = dlsym(RTLD_DEFAULT, "vm_protect");
    if (!sys_icache_invalidate || !vm_protect) {
        return;
    }

    u32 slide = header - QUARTZCORE_TEXT;
    u32 page = (at[0] + slide) & ~PAGE;
    int error = vm_protect(mach_task_self_, page, PAGE + 1, 0, 0x13); /* read, write, a copy of our own */
    if (!error) {
        for (int i = 0; i < 2; i++) {
            volatile unsigned short *instruction = (unsigned short *)(at[i] + slide);
            if (instruction[0] == 0xf44f && instruction[1] == 0x60a9) {
                instruction[1] = 0x7072;
            }
        }
        error = vm_protect(mach_task_self_, page, PAGE + 1, 0, 5); /* read, execute */
        sys_icache_invalidate((void *)page, PAGE + 1);
    }
    LOG("[ft] lock-size patch: vm=%x insn=%04x %04x\n", error, *(unsigned short *)(at[0] + slide + 2),
        *(unsigned short *)(at[1] + slide + 2));
}

#define LOAD(name)                                                                                                     \
    if (!(name = dlsym(RTLD_DEFAULT, #name))) {                                                                        \
        LOG("[ft] missing %s\n", #name);                                                                               \
        return;                                                                                                        \
    }                                                                                                                  \
    _Static_assert(1, "")

__attribute__((constructor)) static void init(void) {
    const char *program = getprogname();
    if (!program) {
        return;
    }
    fix_lock_size();
    if (strcmp(program, "backboardd") && strcmp(program, "backboardd.real")) {
        return;
    }
    LOG("[ft] loaded in %s\n", program);

    LOAD(IOSurfaceGetID);
    LOAD(IOSurfaceGetWidth);
    LOAD(IOSurfaceGetHeight);
    LOAD(IOSurfaceGetBytesPerRow);
    LOAD(IOSurfaceGetPixelFormat);
    LOAD(IOSurfaceGetAllocSize);
    LOAD(IOSurfaceGetBaseAddress);
    LOAD(IOSurfaceLock);
    LOAD(IOSurfaceUnlock);
    LOAD(vm_machine_attribute);
    for (u32 i = 0; i < EVICT_WORDS; i += 16) {
        evict[i] = i;
    }
    int (*vm_protect)(u32, u32, u32, int, int);
    LOAD(vm_protect);

    u32 header = find_quartzcore();
    if (!header) {
        LOG("[ft] no QuartzCore\n");
        return;
    }
    u32 slide = header - QUARTZCORE_TEXT;
    volatile u32 *pointers[HOOKS];
    for (int i = 0; i < HOOKS; i++) {
        pointers[i] = (u32 *)(pointer_at[i] + slide);
        if (*pointers[i] != function_at[i] + slide) {
            LOG("[ft] ptr %d is %x, off\n", i, *pointers[i]);
            return;
        }
    }
    int error = vm_protect(mach_task_self_, (pointer_at[0] + slide) & ~PAGE, PAGE + 1, 0, 3); /* read, write */
    if (error) {
        LOG("[ft] vm_protect %x\n", error);
        return;
    }
    real_begin = (begin_function)*pointers[BEGIN];
    real_layer = (layer_function)*pointers[LAYER];
    real_end = (end_function)*pointers[END];
    *pointers[BEGIN] = (u32)on_begin;
    *pointers[LAYER] = (u32)on_layer;
    *pointers[END] = (u32)on_end;
    static pthread_t thread;
    pthread_create(&thread, 0, sample, 0);
    LOG("[ft] hooks installed slide=%x\n", slide);
}
