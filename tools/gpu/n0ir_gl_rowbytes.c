/* n0ir_gl_rowbytes: texture uploads of iOS 6 QuartzCore on iOS 10's GL engine. Part of libn0irGPUCompat.dylib.
 * Adapted from Skeuse's tools/skeuse_gl_rowbytes.c, Copyright (C) 2026 KiwiOnGit, GPL-2.0-or-later.
 *
 * iOS 6 QuartzCore passes the row stride of a layer bitmap with GL_APPLE_row_bytes, which iOS 10's GLEngine
 * rejects: any bitmap with padded rows (most icons and labels) comes out sheared. It also uploads xRGB1555
 * thumbnails, which the engine misreads. The wrappers below remember the stride and hand over tightly packed
 * (or converted) copies; the engine always copies the pixels, so ours can be freed right after the call.
 *
 * CoreVideo asks for the stride before it changes it and puts it back afterwards. The engine does not know that question
 * and leaves the answer unset, so the next upload would use whatever was on the stack. It is answered here.
 *
 * They replace eleven pointers in GLEngin1's dispatch templates. Offsets are from its Mach-O header and hold only for
 * the 14D27 armv7s build: the UUID and every old pointer are checked first, else nothing is changed. */
#include <stdint.h>
#include <stddef.h>
extern void *malloc(size_t), *memcpy(void *, const void *, size_t); extern void free(void *);
extern long write(int, const void *, unsigned long);
extern void _dyld_register_func_for_add_image(void (*)(const uint32_t *, long));

#define NSTATE 16
static struct { void *gc; int32_t rb, align; } st[NSTATE]; static unsigned st_next; static volatile uint32_t st_lock;
static void lock(void) { while (__sync_lock_test_and_set(&st_lock, 1)) __asm__ volatile("yield"); }
static void unlock(void) { __sync_lock_release(&st_lock); }
static int slot(void *gc, int make) {
    for (int i = 0; i < NSTATE; i++) if (st[i].gc == gc) return i;
    if (!make) return -1;
    int i = st_next++ % NSTATE; st[i].gc = gc; st[i].rb = 0; st[i].align = 4; return i;
}
static void state(void *gc, int32_t *rb, int32_t *al) { lock(); int i = slot(gc, 0); *rb = i < 0 ? 0 : st[i].rb; *al = i < 0 ? 4 : st[i].align; unlock(); }

static int bpp(uint32_t f, uint32_t t) { /* bytes per pixel, 0 = unknown: leave alone */
    int c;
    switch (f) { case 0x1906: case 0x1909: case 0x1903: c = 1; break; case 0x190A: case 0x8227: c = 2; break; case 0x1907: c = 3; break;
                 case 0x1908: case 0x80E1: c = 4; break; case 0x8A1F: return 2; default: return 0; }
    switch (t) { case 0x1401: return c; case 0x8363: case 0x8033: case 0x8034: case 0x8365: case 0x8366: return 2; case 0x8367: return 4;
                 case 0x8D61: case 0x140B: return 2 * c; case 0x1406: return 4 * c; default: return 0; }
}
static void *repack(void *gc, int32_t w, int32_t h, uint32_t f, uint32_t t, const uint8_t *px) {
    int32_t rb, al; state(gc, &rb, &al); int b = bpp(f, t);
    if (rb <= 0 || !px || w <= 0 || h <= 0 || !b) return NULL;
    size_t n = (size_t)w * b, d = (n + al - 1) & ~((size_t)al - 1);
    if ((size_t)rb == d || (size_t)rb < n || (uint64_t)d * h > 64u << 20) return NULL;
    uint8_t *o = malloc(d * h); if (!o) return NULL;
    for (int32_t y = 0; y < h; y++) memcpy(o + y * d, px + (size_t)y * rb, n);
    return o;
}
static int is_1555(uint32_t f, uint32_t t) { return (t == 0x8366 && (f == 0x80E1 || f == 0x1908 || f == 0x1907)) || (t == 0x8034 && f == 0x80E1); }
static void *expand_1555(void *gc, int32_t w, int32_t h, int opaque, const uint8_t *px) {
    if (!px || w <= 0 || h <= 0 || (uint64_t)w * h > 16u << 20) return NULL;
    int32_t rb, al; state(gc, &rb, &al); size_t n = (size_t)w * 2, s = rb > 0 && (size_t)rb >= n ? (size_t)rb : (n + al - 1) & ~((size_t)al - 1);
    uint32_t *o = malloc((size_t)w * h * 4); if (!o) return NULL;
    uint16_t any = 0; for (int32_t y = 0; y < h && !opaque; y++) { const uint16_t *r = (const uint16_t *)(px + y * s); for (int32_t x = 0; x < w; x++) any |= r[x]; }
    if (!(any & 0x8000)) opaque = 1; /* thumbnails leave the alpha bit clear everywhere */
    for (int32_t y = 0; y < h; y++) { const uint16_t *r = (const uint16_t *)(px + y * s); for (int32_t x = 0; x < w; x++) {
        uint32_t p = r[x], R = p >> 10 & 31, G = p >> 5 & 31, B = p & 31;
        o[(size_t)y * w + x] = (opaque || p & 0x8000 ? 0xff000000u : 0) | (R << 3 | R >> 2) << 16 | (G << 3 | G >> 2) << 8 | (B << 3 | B >> 2); } }
    return o;
}

typedef void (*ps_fn)(void *, uint32_t, int32_t);
typedef void (*ti_fn)(void *, uint32_t, int32_t, int32_t, int32_t, int32_t, uint32_t, uint32_t, uint32_t, const void *);
typedef void (*ts_fn)(void *, uint32_t, int32_t, int32_t, int32_t, int32_t, int32_t, uint32_t, uint32_t, const void *);
typedef void (*gi_fn)(void *, uint32_t, int32_t *);
static void *o_ps[2], *o_ti[4], *o_ts[4], *o_gi;
static void ps(ps_fn orig, void *gc, uint32_t p, int32_t v) {
    if (p == 0x8A15 || p == 0x85B2) return;                                                        /* PACK_ROW_BYTES, UNPACK_CLIENT_STORAGE */
    if (p == 0x8A16) { if (v >= 0) { lock(); st[slot(gc, 1)].rb = v; unlock(); } return; }        /* UNPACK_ROW_BYTES */
    if (p == 0x0CF5 && (v == 1 || v == 2 || v == 4 || v == 8)) { lock(); st[slot(gc, 1)].align = v; unlock(); }
    orig(gc, p, v);
}
static void gi(void *gc, uint32_t p, int32_t *v) {
    int32_t al;
    if (p == 0x8A16) { if (v) state(gc, v, &al); return; }
    if (p == 0x8A15 || p == 0x85B2) { if (v) *v = 0; return; }
    ((gi_fn)o_gi)(gc, p, v);
}
static void ti(ti_fn orig, void *gc, uint32_t tg, int32_t l, int32_t in, int32_t w, int32_t h, uint32_t bo, uint32_t f, uint32_t t, const void *px) {
    void *c; if (is_1555(f, t)) { c = expand_1555(gc, w, h, in == 0x1907, px); if (c || !px) { in = 0x1908; f = 0x80E1; t = 0x1401; } } else c = repack(gc, w, h, f, t, px);
    orig(gc, tg, l, in, w, h, bo, f, t, c ? c : px); free(c);
}
static void ts(ts_fn orig, void *gc, uint32_t tg, int32_t l, int32_t x, int32_t y, int32_t w, int32_t h, uint32_t f, uint32_t t, const void *px) {
    void *c; if (is_1555(f, t)) { c = expand_1555(gc, w, h, 0, px); if (c || !px) { f = 0x80E1; t = 0x1401; } } else c = repack(gc, w, h, f, t, px);
    orig(gc, tg, l, x, y, w, h, f, t, c ? c : px); free(c);
}
#define PS(n) static void ps##n(void *g, uint32_t p, int32_t v) { ps(o_ps[n], g, p, v); }
#define TI(n) static void ti##n(void *g, uint32_t a, int32_t b, int32_t c, int32_t d, int32_t e, uint32_t i, uint32_t j, uint32_t k, const void *p) { ti(o_ti[n], g, a, b, c, d, e, i, j, k, p); }
#define TS(n) static void ts##n(void *g, uint32_t a, int32_t b, int32_t c, int32_t d, int32_t e, int32_t i, uint32_t j, uint32_t k, const void *p) { ts(o_ts[n], g, a, b, c, d, e, i, j, k, p); }
PS(0) PS(1) TI(0) TI(1) TI(2) TI(3) TS(0) TS(1) TS(2) TS(3)

static const uint32_t uuid[4] = { 0x952471cc, 0x5331f5c7, 0xf66034b8, 0xcb99e68e };
static const struct { uint32_t slot, fn; void **old, *now; } site[] = {
    { 0xe49d0, 0x32bf5, &o_ps[0], (void *)ps0 }, { 0xe49cc, 0x1188d, &o_ps[1], (void *)ps1 }, { 0xe46bc, 0xe379, &o_gi, (void *)gi },
    { 0xe4028, 0x123a7, &o_ti[0], (void *)ti0 }, { 0xe4ed0, 0x3cd57, &o_ti[1], (void *)ti1 }, { 0xe4ed4, 0x3ce53, &o_ti[2], (void *)ti2 }, { 0xe402c, 0x3cd8d, &o_ti[3], (void *)ti3 },
    { 0xe4ed8, 0x3d98f, &o_ts[0], (void *)ts0 }, { 0xe4edc, 0x3db55, &o_ts[1], (void *)ts1 }, { 0xe4030, 0x12e4b, &o_ts[2], (void *)ts2 }, { 0xe4034, 0x3d9c5, &o_ts[3], (void *)ts3 },
};
#define NSITE (sizeof site / sizeof site[0])
static void image(const uint32_t *mh, long slide) {
    (void)slide; static int done; if (done || mh[0] != 0xfeedface) return;
    const uint32_t *lc = mh + 7, *u = NULL;
    for (uint32_t i = 0; i < mh[4]; i++, lc = (const uint32_t *)((const char *)lc + lc[1])) if (lc[0] == 0x1b) u = lc + 2;
    if (!u || u[0] != uuid[0] || u[1] != uuid[1] || u[2] != uuid[2] || u[3] != uuid[3]) return;
    uint32_t b = (uint32_t)mh;
    for (unsigned i = 0; i < NSITE; i++) if (*(uint32_t *)(b + site[i].slot) != b + site[i].fn) { write(2, "[n0ir-gl] row bytes: unexpected GLEngin1\n", 41); return; }
    for (unsigned i = 0; i < NSITE; i++) { void **p = (void **)(b + site[i].slot); *site[i].old = *p; *p = site[i].now; }
    done = 1;
}
__attribute__((constructor)) static void rowbytes_init(void) { _dyld_register_func_for_add_image(image); }
