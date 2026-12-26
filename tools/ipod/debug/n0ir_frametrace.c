/* n0ir_frametrace: in backboardd, hook QuartzCore's pre-bound IOMobileFramebuffer pointers
 * (iPhone5,1 6.1.4 10B350 armv7s cache), log swap results, and save the surfaces submitted.
 * Also applies the IOSurface lock-size fix (0x548 -> 0x3c8) in memory, for boots whose
 * cache was not patched yet. Output: stderr (bb.log) + /var/mobile/Library/Logs/ft_N_idM.raw
 * (640x1136 BGRA, 2560 bytes/row).
 * FT_MODE (one digit, re-read every 30 swaps, default 0 = off) runs extra work around each SwapEnd:
 * bit 0 = vm_machine_attribute flush of the surface, bit 1 = evict the cache by reading 4 MB,
 * bit 2 = wait 17 ms after. It was written to test a cache theory for the colour noise, which
 * turned out to be p26 A1 (see iomfb_scanout in n0ir/kernel/patches.py).
 * BUILD WITH -marm: current ld drops the Thumb bit in __mod_init_func, so a Thumb
 * constructor is entered as ARM code and the host dies (see tools/scripts/build_ipod.sh).
 *   xcrun clang -target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector -c
 *   xcrun ld -arch armv7 -dylib -platform_version ios 6.0 6.0 ... libSystem.tbd ; codesign -f -s -
 * No __interpose: every pointer is checked before it is replaced, else the tracer stays off. */
typedef unsigned int u32; typedef unsigned long ulong;
extern void *dlsym(void *, const char *);
extern long write(int, const void *, ulong);
extern int open(const char *, int, ...);
extern int close(int);
extern int snprintf(char *, ulong, const char *, ...);
extern int strcmp(const char *, const char *);
extern const char *getprogname(void);
extern unsigned usleep(unsigned);
extern int pthread_create(void *, const void *, void *(*)(void *), void *);
extern u32 _dyld_image_count(void);
extern u32 _dyld_get_image_header(u32);
extern const char *_dyld_get_image_name(u32);
extern u32 mach_task_self_;
#define QC "/System/Library/Frameworks/QuartzCore.framework/QuartzCore"
#define QC_TEXT 0x32d2c000u
enum { BEGIN, LAYER, END, NP };
static const u32 kp[NP] = { 0x39794e00, 0x39794e0c, 0x39794e04 };
static const u32 kf[NP] = { 0x34fdf1a1, 0x34fdf111, 0x34fdf1b9 };
typedef int (*begin_f)(void *, int *);
typedef int (*layer_f)(void *, int, void *, u32, u32, u32, u32, u32, u32, u32, u32, u32);
typedef int (*end_f)(void *);
static begin_f o_begin; static layer_f o_layer; static end_f o_end;
static u32 (*sid)(void *), (*sw)(void *), (*sh)(void *), (*srb)(void *), (*sfmt)(void *), (*ssz)(void *);
static void *(*sbase)(void *); static int (*slock)(void *, u32, u32 *), (*sunlock)(void *, u32, u32 *);
static volatile u32 nb, nl, ne, eb, el, ee;
#define NS 8
static void *volatile cur;   /* surface submitted in the open swap */
static void *volatile surf[NS]; static u32 ids[NS]; static volatile int nsurf;
static void out(const char *b, int n) { if (n > 0) write(2, b, (ulong)n); }
#define LOG(...) do { char _b[320]; int _n = snprintf(_b, sizeof _b, __VA_ARGS__); out(_b, _n < 320 ? _n : 319); } while (0)

static int w_begin(void *fb, int *id) {
    int r = o_begin(fb, id); u32 n = ++nb; if (r) eb++;
    if (n <= 12 || r) if (n < 400) LOG("[ft] begin #%u r=%x id=%d\n", n, r, id ? *id : -1);
    return r;
}
static int w_layer(void *fb, int l, void *s, u32 a, u32 b, u32 c, u32 d, u32 e, u32 f, u32 g, u32 h, u32 fl) {
    int r = o_layer(fb, l, s, a, b, c, d, e, f, g, h, fl); u32 n = ++nl; if (r) el++;
    if (s) {
        cur = s; u32 id = sid(s); int i, k = nsurf;
        for (i = 0; i < k; i++) if (ids[i] == id) { surf[i] = s; break; }
        if (i == k && k < NS) { ids[k] = id; surf[k] = s; nsurf = k + 1;
            LOG("[ft] surface id=%u %ux%u rb=%u fmt=%x size=%u base=%p\n", id, sw(s), sh(s), srb(s), sfmt(s), ssz(s), sbase(s)); }
    }
    if (n <= 12) LOG("[ft] layer #%u r=%x l=%d id=%u src=%x,%x,%x,%x dst=%x,%x,%x,%x fl=%x\n", n, r, l, s ? sid(s) : 0, a, b, c, d, e, f, g, h, fl);
    return r;
}
#define FT_MODE "/var/mobile/Library/Logs/ft_mode"
extern long read(int, void *, ulong);
static int (*vma)(u32, u32, u32, u32, int *);
static volatile int mode = 0;
static u32 evict[4 << 18]; volatile u32 ft_sink;
static void readmode(void) {
    int fd = open(FT_MODE, 0), m = 0; char c;
    if (fd >= 0) { if (read(fd, &c, 1) == 1 && c >= '0' && c <= '7') m = c - '0'; close(fd); }
    if (m != mode) { mode = m; LOG("[ft] mode %d\n", m); }
}
static int w_end(void *fb) {
    if (ne % 30 == 0) readmode();
    int m = mode; void *s = cur; cur = 0;
    if (s && (m & 1) && vma) { int v = 7; static int said; int e = vma(mach_task_self_, (u32)sbase(s) & ~0x3fffu, (ssz(s) + 0x3fff) & ~0x3fffu, 1, &v);
        if (e && !said) { said = 1; LOG("[ft] flush error %x\n", e); } }
    if (s && (m & 2)) { u32 t = 0; for (u32 i = 0; i < 4 << 18; i += 16) t += ((volatile u32 *)evict)[i]; ft_sink = t; }
    int r = o_end(fb); if (s && (m & 4)) usleep(17000); u32 n = ++ne; if (r) ee++;
    if (n <= 12) LOG("[ft] end #%u r=%x\n", n, r);
    return r;
}
static void *sampler(void *arg) {
    static u32 last[NS]; int files = 0; (void)arg;
    for (int t = 0; t < 90; t++) {
        usleep(900000); usleep(900000); usleep(900000);
        LOG("[ft] t%d begin=%u/%u layer=%u/%u end=%u/%u (count/errors) surfaces=%d\n", t, nb, eb, nl, el, ne, ee, nsurf);
        for (int i = 0; i < nsurf; i++) {
            void *s = surf[i]; u32 seed = 0; int lr = slock(s, 1, &seed);
            u32 *p = (u32 *)sbase(s); u32 words = srb(s) * sh(s) / 4, nz = 0, sum = 0;
            if (p) for (u32 k = 0; k < words; k++) { u32 v = p[k]; if (v & 0xffffff) nz++; sum = sum * 31 + v; }
            if (sum != last[i]) LOG("[ft]  id=%u lock=%x seed=%u nonblack=%u/%u sum=%08x\n", ids[i], lr, seed, nz, words, sum);
            if (p && sum != last[i] && nz && files < 16) {
                char path[96]; snprintf(path, sizeof path, "/var/mobile/Library/Logs/ft_%d_id%u.raw", files, ids[i]);
                int fd = open(path, 0x601, 0644);
                if (fd >= 0) { write(fd, p, words * 4); close(fd); files++; LOG("[ft]  saved %s\n", path); }
                else LOG("[ft]  open failed %s\n", path);
            }
            last[i] = sum; sunlock(s, 1, &seed);
        }
    }
    LOG("[ft] sampler done\n");
    return 0;
}
static void lockfix(void) {
    u32 h = 0; for (u32 i = 0; i < _dyld_image_count(); i++) { const char *n = _dyld_get_image_name(i); if (n && !strcmp(n, QC)) h = _dyld_get_image_header(i); }
    if (!h) return;
    void (*ici)(void *, ulong); *(void **)&ici = dlsym((void *)-2, "sys_icache_invalidate"); int (*vmp)(u32, u32, u32, int, int); *(void **)&vmp = dlsym((void *)-2, "vm_protect"); if (!ici || !vmp) return;
    { u32 sl2 = h - QC_TEXT;  static const u32 at[2] = { 0x34fe4ea8, 0x34fe4fae };
      u32 pg = (0x34fe4ea8 + sl2) & ~0x3fffu; int e = vmp(mach_task_self_, pg, 0x4000, 0, 0x13);
      if (!e) { for (int i = 0; i < 2; i++) { volatile unsigned short *q = (unsigned short *)(at[i] + sl2);
            if (q[0] == 0xf44f && q[1] == 0x60a9) q[1] = 0x7072; }
        e = vmp(mach_task_self_, pg, 0x4000, 0, 5); ici((void *)pg, 0x4000); }
      LOG("[ft] lock-size patch: vm=%x insn=%04x %04x\n", e, *(unsigned short *)(at[0] + sl2 + 2), *(unsigned short *)(at[1] + sl2 + 2)); }
}
__attribute__((constructor)) static void init(void) {
    const char *me = getprogname(); if (!me) return;
    lockfix();
    if (strcmp(me, "backboardd") && strcmp(me, "backboardd.real")) return;
    LOG("[ft] loaded in %s\n", me);
    void *D = (void *)-2;
#define L(v, n) if (!(*(void **)&v = dlsym(D, n))) { LOG("[ft] missing %s\n", n); return; }
    L(sid, "IOSurfaceGetID") L(sw, "IOSurfaceGetWidth") L(sh, "IOSurfaceGetHeight") L(srb, "IOSurfaceGetBytesPerRow")
    L(sfmt, "IOSurfaceGetPixelFormat") L(ssz, "IOSurfaceGetAllocSize") L(sbase, "IOSurfaceGetBaseAddress")
    L(slock, "IOSurfaceLock") L(sunlock, "IOSurfaceUnlock")
    L(vma, "vm_machine_attribute") for (u32 i = 0; i < 4 << 18; i += 16) evict[i] = i;
    int (*vmp)(u32, u32, u32, int, int); L(vmp, "vm_protect")
    u32 h = 0; for (u32 i = 0; i < _dyld_image_count(); i++) { const char *n = _dyld_get_image_name(i); if (n && !strcmp(n, QC)) h = _dyld_get_image_header(i); }
    if (!h) { LOG("[ft] no QuartzCore\n"); return; }
    u32 sl = h - QC_TEXT; volatile u32 *p[NP];
    for (int i = 0; i < NP; i++) { p[i] = (u32 *)(kp[i] + sl); if (*p[i] != kf[i] + sl) { LOG("[ft] ptr %d is %x, off\n", i, *p[i]); return; } }
    int r = vmp(mach_task_self_, (kp[0] + sl) & ~0x3fffu, 0x4000, 0, 3);
    if (r) { LOG("[ft] vm_protect %x\n", r); return; }
    o_begin = (begin_f)*p[0]; o_layer = (layer_f)*p[1]; o_end = (end_f)*p[2];
    *p[0] = (u32)w_begin; *p[1] = (u32)w_layer; *p[2] = (u32)w_end;
    static ulong tid; pthread_create(&tid, 0, sampler, 0);
    LOG("[ft] hooks installed slide=%x\n", sl);
}
