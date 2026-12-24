/* n0ir_catest: draw a small layer tree with iOS 6's own QuartzCore GL renderer into an IOSurface, off screen,
 * using the ported iOS 10 GL stack. Covers what backboardd needs from GL beyond n0ir_gltest: the class
 * QuartzCore resolves, its private dispatch table, IOSurface render targets, blending and textures.
 * usage: n0ir_catest [frames]   Build: tools/build_ios6_helpers.sh */
typedef unsigned int u32; typedef unsigned long ulong; typedef void *id; typedef float F; typedef double D;
extern void *dlopen(const char *, int); extern void *dlsym(void *, const char *); extern const char *dlerror(void);
extern int snprintf(char *, ulong, const char *, ...); extern long write(int, const void *, ulong); extern char *strrchr(const char *, int);
#define P(...) do { char b_[600]; int n_ = snprintf(b_, sizeof b_, __VA_ARGS__); write(1, b_, n_ < 600 ? n_ : 599); } while (0)
struct dli { const char *f; void *b; const char *s; void *a; }; typedef struct { F x, y, w, h; } R4;
#define W 640
#define H 1136
int main(int argc, char **argv) {
    int frames = 1; if (argc > 1) { frames = 0; for (const char *c = argv[1]; *c; c++) frames = frames * 10 + *c - '0'; }
    void *o = dlopen("/usr/lib/libobjc.A.dylib", 1); dlopen("/System/Library/Frameworks/Foundation.framework/Foundation", 1);
    void *cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 1), *cg = dlopen("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics", 1);
    void *qc = dlopen("/System/Library/Frameworks/QuartzCore.framework/QuartzCore", 1), *ios = dlopen("/System/Library/PrivateFrameworks/IOSurface.framework/IOSurface", 1);
    void *gl = dlopen("/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1", 2);
    if (!o || !cf || !cg || !qc || !ios || !gl) { P("dlopen failed: %s\n", dlerror()); return 1; }
    id (*cls)(const char *) = dlsym(o, "objc_getClass"), (*sel)(const char *) = dlsym(o, "sel_registerName"); void *ms = dlsym(o, "objc_msgSend"); int (*dladdr_)(const void *, struct dli *) = dlsym((void *)-2, "dladdr");
#define M0(x, s) ((id (*)(id, id))ms)(x, sel(s))
#define M1(x, s, a) ((id (*)(id, id, id))ms)(x, sel(s), (id)(a))
#define G(ret, name, args) ret (*name) args = (ret (*) args)dlsym(gl, #name); if (!name) { P("missing %s\n", #name); return 1; }
    M0(M0(cls("NSAutoreleasePool"), "alloc"), "init");
    id gC = dlsym(gl, "OBJC_CLASS_$_EAGLContext"), rC = cls("EAGLContext"); struct dli a = { 0 }, b = { 0 }; dladdr_(gC, &a); dladdr_(rC, &b);
    P("1 class: ours %s, runtime %s%s\n", a.f ? a.f : "?", b.f ? b.f : "?", gC == rC ? "" : "  (DIFFERENT)");
    id ctx = M1(M0(gC, "alloc"), "initWithAPI:", 2); if (!ctx || !((u32)M1(gC, "setCurrentContext:", ctx) & 0xff)) { P("  no context\n"); return 1; }
    P("2 IOSurface\n"); id d = M0(cls("NSMutableDictionary"), "dictionary"); id N = cls("NSNumber");
    struct { const char *k; int v; } kv[] = { { "kIOSurfaceWidth", W }, { "kIOSurfaceHeight", H }, { "kIOSurfaceBytesPerElement", 4 }, { "kIOSurfaceBytesPerRow", W * 4 }, { "kIOSurfaceAllocSize", W * H * 4 }, { "kIOSurfacePixelFormat", 0x42475241 } };
    for (int i = 0; i < 6; i++) { id *k = dlsym(ios, kv[i].k); if (!k) { P("  missing %s\n", kv[i].k); return 1; } ((id (*)(id, id, id, id))ms)(d, sel("setObject:forKey:"), M1(N, "numberWithInt:", (long)kv[i].v), *k); }
    id (*screate)(id) = dlsym(ios, "IOSurfaceCreate"); int (*slock)(id, u32, u32 *) = dlsym(ios, "IOSurfaceLock"), (*sunlock)(id, u32, u32 *) = dlsym(ios, "IOSurfaceUnlock"); void *(*sbase)(id) = dlsym(ios, "IOSurfaceGetBaseAddress");
    ulong (*sbpr)(id) = dlsym(ios, "IOSurfaceGetBytesPerRow"); id surf = screate(d); P("  surface=%p row=%lu\n", surf, surf ? sbpr(surf) : 0); if (!surf) return 1;
    G(u32, glGetError, (void)) G(void, glGenTextures, (int, u32 *)) G(void, glBindTexture, (u32, u32)) G(void, glGenFramebuffers, (int, u32 *)) G(void, glBindFramebuffer, (u32, u32)) G(void, glTexParameteri, (u32, u32, int))
    G(void, glFramebufferTexture2D, (u32, u32, u32, u32, int)) G(u32, glCheckFramebufferStatus, (u32)) G(void, glViewport, (int, int, int, int)) G(void, glClearColor, (F, F, F, F)) G(void, glClear, (u32)) G(void, glFinish, (void))
    u32 tex, fbo; glGenTextures(1, &tex); glBindTexture(0x0DE1, tex); glTexParameteri(0x0DE1, 0x2801, 0x2601); glTexParameteri(0x0DE1, 0x2800, 0x2601); glTexParameteri(0x0DE1, 0x2802, 0x812F); glTexParameteri(0x0DE1, 0x2803, 0x812F);
    int ok = 0xff & (int)((id (*)(id, id, id, u32, u32, u32, u32, u32, u32, u32, int))ms)(ctx, sel("texImageIOSurface:target:internalFormat:width:height:format:type:plane:invert:"), surf, 0x0DE1, 0x1908, W, H, 0x80E1, 0x8367, 0, 0);
    P("  texImageIOSurface=%d err=%x\n", ok, glGetError()); glGenFramebuffers(1, &fbo); glBindFramebuffer(0x8D40, fbo); glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, tex, 0);
    u32 st = glCheckFramebufferStatus(0x8D40); P("  status=%x (want 8cd5) err=%x\n", st, glGetError()); if (st != 0x8cd5) return 1;
    glViewport(0, 0, W, H); glClearColor(0, 0, 1, 1); glClear(0x4000); glFinish(); u32 seed = 0; int lk = slock(surf, 1, &seed); u32 *px = sbase(surf); P("3 clear: lock=%x base=%p %08x %08x (want ff0000ff)\n", lk, px, px ? px[0] : 0, px ? px[W * H - 1] : 0); sunlock(surf, 1, &seed);
    P("4 layers\n"); id CT = cls("CATransaction"); id (*rgb)(F *) = 0; id (*space)(void) = dlsym(cg, "CGColorSpaceCreateDeviceRGB"), (*color)(id, const F *) = dlsym(cg, "CGColorCreate"); (void)rgb; id sp = space();
    id (*bctx)(void *, ulong, ulong, ulong, ulong, id, u32) = dlsym(cg, "CGBitmapContextCreate"), (*bimg)(id) = dlsym(cg, "CGBitmapContextCreateImage"); static u32 im[64 * 64]; for (int i = 0; i < 4096; i++) im[i] = 0xff00ff00; id img = bimg(bctx(im, 64, 64, 8, 256, sp, 0x2002));
    /* 50 pixels wide with padded rows, like most icons and labels: needs GL_APPLE_row_bytes */
    static u32 pd[64 * 64]; for (int y = 0; y < 64; y++) for (int x = 0; x < 64; x++) pd[y * 64 + x] = x >= 50 ? 0xffffffff : x < 25 ? 0xff0000ff : 0xffffff00; id pimg = bimg(bctx(pd, 50, 64, 8, 256, sp, 0x2002));
    static unsigned short th[64 * 64]; for (int y = 0; y < 64; y++) for (int x = 0; x < 64; x++) th[y * 64 + x] = x >= 50 ? 0x7fff : x < 25 ? 0x7c00 : 0x001f; id timg = bimg(bctx(th, 50, 64, 5, 128, sp, 0x1006));
    id L = cls("CALayer"), s4 = 0, s5, root = M0(L, "layer"), s1 = M0(L, "layer"), s2 = M0(L, "layer"), s3 = M0(L, "layer"); D (*now)(void) = dlsym(qc, "CACurrentMediaTime");
#define FR(l, X, Y, WW, HH) ((void (*)(id, id, R4))ms)(l, sel("setFrame:"), (R4){ X, Y, WW, HH })
    F red[] = { 1, 0, 0, 1 }, half[] = { 1, 1, 1, .5f }, gray[] = { .2f, .2f, .2f, 1 }; FR(root, 0, 0, W, H); M1(root, "setBackgroundColor:", color(sp, gray));
    FR(s1, 100, 100, 200, 200); M1(s1, "setBackgroundColor:", color(sp, red)); FR(s2, 200, 100, 200, 200); M1(s2, "setBackgroundColor:", color(sp, half)); FR(s3, 100, 500, 200, 200); M1(s3, "setContents:", img);
    s4 = M0(L, "layer"); FR(s4, 400, 500, 200, 256); M1(s4, "setContents:", pimg); M1(root, "addSublayer:", s4); s5 = M0(L, "layer"); FR(s5, 400, 800, 200, 256); M1(s5, "setContents:", timg); M1(root, "addSublayer:", s5); M1(root, "addSublayer:", s1); M1(root, "addSublayer:", s2); M1(root, "addSublayer:", s3); id rn = ((id (*)(id, id, id, id))ms)(cls("CARenderer"), sel("rendererWithEAGLContext:options:"), ctx, 0); P("  renderer=%p\n", rn); if (!rn) return 1;
    M1(rn, "setLayer:", root); ((void (*)(id, id, R4))ms)(rn, sel("setBounds:"), (R4){ 0, 0, W, H }); M0(CT, "flush"); D t0 = now();
    for (int i = 0; i < frames; i++) { if (i) { FR(s1, 100 + i % 50, 100, 200, 200); M0(CT, "flush"); }
        ((void (*)(id, id, D, void *))ms)(rn, sel("beginFrameAtTime:timeStamp:"), now(), 0); ((void (*)(id, id, R4))ms)(rn, sel("addUpdateRect:"), (R4){ 0, 0, W, H }); M0(rn, "render"); M0(rn, "endFrame"); glFinish(); if (!i) P("  first frame done err=%x\n", glGetError()); }
    D dt = now() - t0; P("5 %d frame(s), %d us each, err=%x\n", frames, (int)(dt * 1e6 / frames), glGetError());
    lk = slock(surf, 1, &seed); px = sbase(surf); ulong row = sbpr(surf) / 4; if (px && frames == 1) for (int flip = 0; flip < 2; flip++) {
#define PX(X, Y) px[(flip ? H - 1 - (Y) : (Y)) * row + (X)]
        P("  %s: back %08x red %08x blend %08x image %08x\n", flip ? "bottom-up" : "top-down", PX(20, 20), PX(150, 200), PX(250, 200), PX(200, 600));
        if (!flip) { int bad = 0; for (int y = 510; y < 746; y++) { if (PX(440, y) != 0xff0000ff) bad++; if (PX(560, y) != 0xffffff00) bad++; } P("  padded image: %d of 472 pixels wrong, e.g. %08x %08x (want 0, ff0000ff ffffff00)\n", bad, PX(440, 700), PX(560, 700));
            bad = 0; for (int y = 810; y < 1046; y++) { if (PX(440, y) != 0xffff0000) bad++; if (PX(560, y) != 0xff0000ff) bad++; } P("  16-bit image: %d of 472 pixels wrong, e.g. %08x %08x (want 0, ffff0000 ff0000ff)\n", bad, PX(440, 1000), PX(560, 1000)); } }
    P("  want: back ff333333 red ffff0000 blend ffff8080 image ff00ff00, in one of the two\n"); sunlock(surf, 1, &seed); return 0;
}
