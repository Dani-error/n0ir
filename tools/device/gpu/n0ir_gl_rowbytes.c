/* n0ir_gl_rowbytes: texture uploads of iOS 6 QuartzCore on iOS 10's GL engine. Part of libn0irGPUCompat.dylib.
 * Adapted from Skeuse's tools/skeuse_gl_rowbytes.c, Copyright (C) 2026 KiwiOnGit, GPL-2.0-or-later.
 *
 * iOS 6 QuartzCore passes the row stride of a layer bitmap with GL_APPLE_row_bytes, which iOS 10's GLEngine
 * rejects: any bitmap with padded rows (most icons and labels) comes out sheared. It also uploads xRGB1555
 * thumbnails, which the engine misreads. The wrappers below remember the stride and hand over tightly packed
 * (or converted) copies; the engine always copies the pixels, so ours can be freed right after the call.
 *
 * CoreVideo asks for the stride before it changes it and puts it back afterwards. The engine does not know that
 * question and leaves the answer unset, so the next upload would use whatever was on the stack. It is answered here.
 *
 * They replace eleven pointers in GLEngin1's dispatch templates. Offsets are from its Mach-O header and hold only for
 * the 14D27 armv7s build: the UUID and every old pointer are checked first, else nothing is changed. */
#include "gl.h"

#include <mach-o/loader.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern void _dyld_register_func_for_add_image(void (*)(const struct mach_header *, long));

/* ---- what each GL context has set ---- */

#define MAX_CONTEXTS 16

static struct {
    void *context;
    int32_t row_bytes, alignment;
} states[MAX_CONTEXTS];

static unsigned next_state;
static volatile uint32_t states_lock;

static void lock(void) {
    while (__sync_lock_test_and_set(&states_lock, 1)) {
        __asm__ volatile("yield");
    }
}

static void unlock(void) {
    __sync_lock_release(&states_lock);
}

/* The context's place in the list, or -1; with `make` a new one, in place of the oldest. */
static int find_state(void *context, int make) {
    for (int i = 0; i < MAX_CONTEXTS; i++) {
        if (states[i].context == context) {
            return i;
        }
    }
    if (!make) {
        return -1;
    }
    int i = next_state++ % MAX_CONTEXTS;
    states[i].context = context;
    states[i].row_bytes = 0;
    states[i].alignment = 4;
    return i;
}

static void get_state(void *context, int32_t *row_bytes, int32_t *alignment) {
    lock();
    int i = find_state(context, 0);
    *row_bytes = i < 0 ? 0 : states[i].row_bytes;
    *alignment = i < 0 ? 4 : states[i].alignment;
    unlock();
}

/* ---- copies of the pixels in a form the engine reads right ---- */

static size_t align_up(size_t size, int32_t alignment) {
    return (size + alignment - 1) & ~((size_t)alignment - 1);
}

/* 0 = unknown: leave alone */
static int bytes_per_pixel(uint32_t format, uint32_t type) {
    int channels;
    switch (format) {
    case GL_ALPHA:
    case GL_LUMINANCE:
    case GL_RED:
        channels = 1;
        break;
    case GL_LUMINANCE_ALPHA:
    case GL_RG:
        channels = 2;
        break;
    case GL_RGB:
        channels = 3;
        break;
    case GL_RGBA:
    case GL_BGRA:
        channels = 4;
        break;
    case GL_RGB_422_APPLE:
        return 2;
    default:
        return 0;
    }
    switch (type) {
    case GL_UNSIGNED_BYTE:
        return channels;
    case GL_UNSIGNED_SHORT_5_6_5:
    case GL_UNSIGNED_SHORT_4_4_4_4:
    case GL_UNSIGNED_SHORT_5_5_5_1:
    case GL_UNSIGNED_SHORT_4_4_4_4_REV:
    case GL_UNSIGNED_SHORT_1_5_5_5_REV:
        return 2;
    case GL_UNSIGNED_INT_8_8_8_8_REV:
        return 4;
    case GL_HALF_FLOAT_OES:
    case GL_HALF_FLOAT:
        return 2 * channels;
    case GL_FLOAT:
        return 4 * channels;
    default:
        return 0;
    }
}

/* A copy without the padding at the end of each row; NULL if there is none to remove. */
static void *repack(void *context, int32_t width, int32_t height, uint32_t format, uint32_t type,
                    const uint8_t *pixels) {
    int32_t row_bytes, alignment;
    get_state(context, &row_bytes, &alignment);
    int pixel_size = bytes_per_pixel(format, type);
    if (row_bytes <= 0 || !pixels || width <= 0 || height <= 0 || !pixel_size) {
        return NULL;
    }
    size_t used = (size_t)width * pixel_size, packed = align_up(used, alignment);
    if ((size_t)row_bytes == packed || (size_t)row_bytes < used || (uint64_t)packed * height > 64u << 20) {
        return NULL;
    }
    uint8_t *copy = malloc(packed * height);
    if (!copy) {
        return NULL;
    }
    for (int32_t y = 0; y < height; y++) {
        memcpy(copy + y * packed, pixels + (size_t)y * row_bytes, used);
    }
    return copy;
}

static int is_1555(uint32_t format, uint32_t type) {
    return (type == GL_UNSIGNED_SHORT_1_5_5_5_REV && (format == GL_BGRA || format == GL_RGBA || format == GL_RGB)) ||
           (type == GL_UNSIGNED_SHORT_5_5_5_1 && format == GL_BGRA);
}

/* A copy with 8 bits per colour, tightly packed. */
static void *expand_1555(void *context, int32_t width, int32_t height, int opaque, const uint8_t *pixels) {
    if (!pixels || width <= 0 || height <= 0 || (uint64_t)width * height > 16u << 20) {
        return NULL;
    }
    int32_t row_bytes, alignment;
    get_state(context, &row_bytes, &alignment);
    size_t used = (size_t)width * 2;
    size_t stride = row_bytes > 0 && (size_t)row_bytes >= used ? (size_t)row_bytes : align_up(used, alignment);
    uint32_t *copy = malloc((size_t)width * height * 4);
    if (!copy) {
        return NULL;
    }

    uint16_t any = 0;
    for (int32_t y = 0; y < height && !opaque; y++) {
        const uint16_t *row = (const uint16_t *)(pixels + y * stride);
        for (int32_t x = 0; x < width; x++) {
            any |= row[x];
        }
    }
    if (!(any & 0x8000)) {
        opaque = 1; /* thumbnails leave the alpha bit clear everywhere */
    }

    for (int32_t y = 0; y < height; y++) {
        const uint16_t *row = (const uint16_t *)(pixels + y * stride);
        for (int32_t x = 0; x < width; x++) {
            uint32_t pixel = row[x];
            uint32_t red = pixel >> 10 & 31, green = pixel >> 5 & 31, blue = pixel & 31;
            copy[(size_t)y * width + x] = (opaque || pixel & 0x8000 ? 0xff000000u : 0) | (red << 3 | red >> 2) << 16 |
                                          (green << 3 | green >> 2) << 8 | (blue << 3 | blue >> 2);
        }
    }
    return copy;
}

/* ---- the replacements ---- */

typedef void (*pixel_store_function)(void *, uint32_t, int32_t);
typedef void (*tex_image_function)(void *, uint32_t, int32_t, int32_t, int32_t, int32_t, uint32_t, uint32_t, uint32_t,
                                   const void *);
typedef void (*tex_sub_image_function)(void *, uint32_t, int32_t, int32_t, int32_t, int32_t, int32_t, uint32_t,
                                       uint32_t, const void *);
typedef void (*get_integer_function)(void *, uint32_t, int32_t *);
static void *old_pixel_store[2], *old_tex_image[4], *old_tex_sub_image[4], *old_get_integer;

static void pixel_store(pixel_store_function original, void *context, uint32_t name, int32_t value) {
    if (name == GL_PACK_ROW_BYTES_APPLE || name == GL_UNPACK_CLIENT_STORAGE_APPLE) {
        return;
    }
    if (name == GL_UNPACK_ROW_BYTES_APPLE) {
        if (value >= 0) {
            lock();
            states[find_state(context, 1)].row_bytes = value;
            unlock();
        }
        return;
    }
    if (name == GL_UNPACK_ALIGNMENT && (value == 1 || value == 2 || value == 4 || value == 8)) {
        lock();
        states[find_state(context, 1)].alignment = value;
        unlock();
    }
    original(context, name, value);
}

static void get_integer(void *context, uint32_t name, int32_t *value) {
    int32_t alignment;
    if (name == GL_UNPACK_ROW_BYTES_APPLE) {
        if (value) {
            get_state(context, value, &alignment);
        }
        return;
    }
    if (name == GL_PACK_ROW_BYTES_APPLE || name == GL_UNPACK_CLIENT_STORAGE_APPLE) {
        if (value) {
            *value = 0;
        }
        return;
    }
    ((get_integer_function)old_get_integer)(context, name, value);
}

static void tex_image(tex_image_function original, void *context, uint32_t target, int32_t level, int32_t internal,
                      int32_t width, int32_t height, uint32_t border, uint32_t format, uint32_t type,
                      const void *pixels) {
    void *copy;
    if (is_1555(format, type)) {
        copy = expand_1555(context, width, height, internal == GL_RGB, pixels);
        if (copy || !pixels) {
            internal = GL_RGBA;
            format = GL_BGRA;
            type = GL_UNSIGNED_BYTE;
        }
    } else {
        copy = repack(context, width, height, format, type, pixels);
    }
    original(context, target, level, internal, width, height, border, format, type, copy ? copy : pixels);
    free(copy);
}

static void tex_sub_image(tex_sub_image_function original, void *context, uint32_t target, int32_t level, int32_t x,
                          int32_t y, int32_t width, int32_t height, uint32_t format, uint32_t type,
                          const void *pixels) {
    void *copy;
    if (is_1555(format, type)) {
        copy = expand_1555(context, width, height, 0, pixels);
        if (copy || !pixels) {
            format = GL_BGRA;
            type = GL_UNSIGNED_BYTE;
        }
    } else {
        copy = repack(context, width, height, format, type, pixels);
    }
    original(context, target, level, x, y, width, height, format, type, copy ? copy : pixels);
    free(copy);
}

/* The engine has several versions of each function. Every one gets a replacement that knows which it stands for. */
#define PIXEL_STORE(n)                                                                                                 \
    static void pixel_store_##n(void *context, uint32_t name, int32_t value) {                                         \
        pixel_store(old_pixel_store[n], context, name, value);                                                         \
    }
#define TEX_IMAGE(n)                                                                                                   \
    static void tex_image_##n(void *context, uint32_t target, int32_t level, int32_t internal, int32_t width,          \
                              int32_t height, uint32_t border, uint32_t format, uint32_t type, const void *pixels) {   \
        tex_image(old_tex_image[n], context, target, level, internal, width, height, border, format, type, pixels);    \
    }
#define TEX_SUB_IMAGE(n)                                                                                               \
    static void tex_sub_image_##n(void *context, uint32_t target, int32_t level, int32_t x, int32_t y, int32_t width,  \
                                  int32_t height, uint32_t format, uint32_t type, const void *pixels) {                \
        tex_sub_image(old_tex_sub_image[n], context, target, level, x, y, width, height, format, type, pixels);        \
    }
PIXEL_STORE(0)
PIXEL_STORE(1)
TEX_IMAGE(0)
TEX_IMAGE(1)
TEX_IMAGE(2)
TEX_IMAGE(3)
TEX_SUB_IMAGE(0)
TEX_SUB_IMAGE(1)
TEX_SUB_IMAGE(2)
TEX_SUB_IMAGE(3)

/* ---- putting them in place ---- */

static const uint32_t expected_uuid[4] = {0x952471cc, 0x5331f5c7, 0xf66034b8, 0xcb99e68e};

static const struct {
    uint32_t pointer, function; /* where the pointer is, and where it must point */
    void **old, *new;
} sites[] = {
    {0xe49d0, 0x32bf5, &old_pixel_store[0], (void *)pixel_store_0},
    {0xe49cc, 0x1188d, &old_pixel_store[1], (void *)pixel_store_1},
    {0xe46bc, 0xe379, &old_get_integer, (void *)get_integer},
    {0xe4028, 0x123a7, &old_tex_image[0], (void *)tex_image_0},
    {0xe4ed0, 0x3cd57, &old_tex_image[1], (void *)tex_image_1},
    {0xe4ed4, 0x3ce53, &old_tex_image[2], (void *)tex_image_2},
    {0xe402c, 0x3cd8d, &old_tex_image[3], (void *)tex_image_3},
    {0xe4ed8, 0x3d98f, &old_tex_sub_image[0], (void *)tex_sub_image_0},
    {0xe4edc, 0x3db55, &old_tex_sub_image[1], (void *)tex_sub_image_1},
    {0xe4030, 0x12e4b, &old_tex_sub_image[2], (void *)tex_sub_image_2},
    {0xe4034, 0x3d9c5, &old_tex_sub_image[3], (void *)tex_sub_image_3},
};

#define SITE_COUNT (sizeof sites / sizeof sites[0])

static void on_image(const struct mach_header *header, long slide) {
    static int done;
    if (done || header->magic != MH_MAGIC) {
        return;
    }
    const struct load_command *command = (const void *)(header + 1);
    const uint32_t *uuid = NULL;
    for (uint32_t i = 0; i < header->ncmds; i++) {
        if (command->cmd == LC_UUID) {
            uuid = (const uint32_t *)(command + 1);
        }
        command = (const void *)((const char *)command + command->cmdsize);
    }
    if (!uuid || uuid[0] != expected_uuid[0] || uuid[1] != expected_uuid[1] || uuid[2] != expected_uuid[2] ||
        uuid[3] != expected_uuid[3]) {
        return;
    }

    uint32_t base = (uint32_t)header;
    for (unsigned i = 0; i < SITE_COUNT; i++) {
        if (*(uint32_t *)(base + sites[i].pointer) != base + sites[i].function) {
            write(2, "[n0ir-gl] row bytes: unexpected GLEngin1\n", 41);
            return;
        }
    }
    for (unsigned i = 0; i < SITE_COUNT; i++) {
        void **pointer = (void **)(base + sites[i].pointer);
        *sites[i].old = *pointer;
        *pointer = sites[i].new;
    }
    done = 1;
}

__attribute__((constructor)) static void rowbytes_init(void) {
    _dyld_register_func_for_add_image(on_image);
}
