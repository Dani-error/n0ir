/* n0ir_gltest: off-screen check of the ported iOS 10 GL stack, in its own process (no UI involved).
 * usage: n0ir_gltest <last step 1..6>. Each step is printed before and after, so a hang or crash is
 * attributable. Steps follow Skeuse's skeuse_glestest.c (GPL-2.0-or-later).
 * A second argument (any) also logs every IOKit call the GL stack makes, with sizes, result and caller.
 * Build: tools/scripts/build_ipod.sh */
typedef unsigned int u32; typedef unsigned long ulong; typedef void *id; typedef float F;
extern void *dlopen(const char *, int); extern void *dlsym(void *, const char *); extern const char *dlerror(void);
extern int snprintf(char *, ulong, const char *, ...); extern long write(int, const void *, ulong); extern void *memset(void *, int, ulong);
#define P(...) do { char b_[600]; int n_ = snprintf(b_, sizeof b_, __VA_ARGS__); write(1, b_, n_ < 600 ? n_ : 599); } while (0)
#define G(ret, name, args) ret (*name) args = (ret (*) args)dlsym(gl, #name); if (!name) { P("missing %s\n", #name); return 1; }
static u32 pix[64 * 64];
/* --- optional IOKit call trace: swaps the lazy pointers of each image as dyld adds it --- */
typedef unsigned long long u64; struct dli { const char *f; void *b; const char *s; void *a; };
extern int strcmp(const char *, const char *); extern char *strrchr(const char *, int);
static int (*r_st)(u32, u32, const void *, ulong, void *, ulong *), (*r_sc)(u32, u32, const u64 *, u32, u64 *, u32 *), (*r_op)(u32, u32, u32, u32 *), (*r_dl)(const void *, struct dli *);
static int (*r_me)(u32, u32, const u64 *, u32, const void *, ulong, u64 *, u32 *, void *, ulong *);
static void who(void *ra, int r) { struct dli d = { 0 }; if (r_dl) r_dl(ra, &d); const char *n = d.f ? strrchr(d.f, '/') : 0; P(" = %x  <- %s+%lx\n", r, n ? n + 1 : "?", (ulong)ra - (ulong)d.b); }
static int h_st(u32 c, u32 s, const void *i, ulong il, void *o, ulong *ol) { ulong w = ol ? *ol : 0; int r = r_st(c, s, i, il, o, ol); P("    struct conn %x sel %x in %lx out %lx->%lx", c, s, il, w, ol ? *ol : 0); who(__builtin_return_address(0), r); return r; }
static int h_sc(u32 c, u32 s, const u64 *i, u32 il, u64 *o, u32 *ol) { u32 w = ol ? *ol : 0; int r = r_sc(c, s, i, il, o, ol); P("    scalar conn %x sel %x in %x[%llx] out %x", c, s, il, il ? i[0] : 0ULL, w); who(__builtin_return_address(0), r); return r; }
static int h_me(u32 c, u32 s, const u64 *i, u32 il, const void *is, ulong isl, u64 *o, u32 *ol, void *os, ulong *osl) { ulong w = osl ? *osl : 0; int r = r_me(c, s, i, il, is, isl, o, ol, os, osl);
    P("    method conn %x sel %x in %x[%llx]+%lx out %x+%lx->%lx", c, s, il, il ? i[0] : 0ULL, isl, ol ? *ol : 0, w, osl ? *osl : 0); who(__builtin_return_address(0), r); return r; }
static int h_op(u32 s, u32 t, u32 ty, u32 *c) { int r = r_op(s, t, ty, c); P("    IOServiceOpen type %x -> conn %x", ty, c ? *c : 0); who(__builtin_return_address(0), r); return r; }
struct sg { u32 c, cs; char n[16]; u32 va, vs, fo, fs, mp, ip, ns, fl; }; struct sc { char s[16], g[16]; u32 a, sz, o, al, ro, nr, fl, r1, r2; };
static void image(const u32 *mh, long slide) {
    struct dli d = { 0 }; r_dl(mh, &d); if (!d.f || (ulong)mh >= 0x2f000000) return; /* the iOS 6 shared cache */
    const u32 *lc = mh + 7, *sy = 0, *dy = 0; const struct sg *le = 0;
    for (u32 i = 0; i < mh[4]; i++, lc = (void *)((char *)lc + lc[1])) { if (lc[0] == 2) sy = lc; if (lc[0] == 11) dy = lc; if (lc[0] == 1 && !strcmp((char *)(lc + 2), "__LINKEDIT")) le = (void *)lc; }
    if (!sy || !dy || !le) return; char *b = (char *)(le->va + slide - le->fo); u32 *ind = (void *)(b + dy[14]), *st = (void *)(b + sy[2]); char *str = b + sy[4]; lc = mh + 7;
    for (u32 i = 0; i < mh[4]; i++, lc = (void *)((char *)lc + lc[1])) if (lc[0] == 1) { const struct sg *g = (void *)lc; const struct sc *c = (void *)(g + 1);
        for (u32 k = 0; k < g->ns; k++, c++) if ((c->fl & 0xff) == 7 || (c->fl & 0xff) == 6) for (u32 j = 0; j < c->sz / 4; j++) { u32 x = ind[c->r1 + j]; if (x & 0xc0000000) continue; const char *n = str + st[x * 3]; void **p = (void **)(c->a + slide + j * 4);
            if (!strcmp(n, "_IOConnectCallStructMethod")) *p = h_st; else if (!strcmp(n, "_IOConnectCallScalarMethod")) *p = h_sc; else if (!strcmp(n, "_IOConnectCallMethod")) *p = h_me; else if (!strcmp(n, "_IOServiceOpen")) *p = h_op; } }
}
static void trace(void) {
    void *io = dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", 2); r_st = dlsym(io, "IOConnectCallStructMethod"); r_sc = dlsym(io, "IOConnectCallScalarMethod"); r_me = dlsym(io, "IOConnectCallMethod"); r_op = dlsym(io, "IOServiceOpen"); r_dl = dlsym((void *)-2, "dladdr");
    void (*reg)(void *) = dlsym((void *)-2, "_dyld_register_func_for_add_image"); if (r_st && r_sc && r_me && r_op && r_dl && reg) reg(image); else P("trace unavailable\n");
}
int main(int argc, char **argv) {
    int last = argc > 1 ? argv[1][0] - '0' : 6;
    if (argc > 2) trace();
    P("1 dlopen\n");
    void *o = dlopen("/usr/lib/libobjc.A.dylib", 1); dlopen("/System/Library/Frameworks/Foundation.framework/Foundation", 1);
    void *gl = dlopen("/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1", 2);
    if (!o || !gl) { P("  failed: %s\n", dlerror()); return 1; }
    P("  ok\n"); if (last < 2) return 0;
    id (*cls)(const char *) = dlsym(o, "objc_getClass"), (*sel)(const char *) = dlsym(o, "sel_registerName"); void *ms = dlsym(o, "objc_msgSend");
#define M0(x, s) ((id (*)(id, id))ms)(x, sel(s))
#define M1(x, s, a) ((id (*)(id, id, id))ms)(x, sel(s), (id)(a))
    M0(M0(cls("NSAutoreleasePool"), "alloc"), "init");
    P("2 context\n"); id C = cls("EAGLContext"); id ctx = M1(M0(C, "alloc"), "initWithAPI:", 2);
    P("  class=%p context=%p\n", C, ctx); if (!ctx || !((u32)M1(C, "setCurrentContext:", ctx) & 0xff)) { P("  no context\n"); return 1; }
    if (last < 3) return 0;
    G(const char *, glGetString, (u32)) G(u32, glGetError, (void))
    P("3 strings\n"); P("  %s | %s | %s\n", glGetString(0x1F00), glGetString(0x1F01), glGetString(0x1F02));
    if (last < 4) return 0;
    G(void, glGenTextures, (int, u32 *)) G(void, glBindTexture, (u32, u32)) G(void, glTexImage2D, (u32, int, int, int, int, int, u32, u32, const void *))
    G(void, glGenFramebuffers, (int, u32 *)) G(void, glBindFramebuffer, (u32, u32)) G(void, glFramebufferTexture2D, (u32, u32, u32, u32, int))
    G(u32, glCheckFramebufferStatus, (u32)) G(void, glViewport, (int, int, int, int)) G(void, glClearColor, (F, F, F, F)) G(void, glClear, (u32))
    G(void, glFinish, (void)) G(void, glReadPixels, (int, int, int, int, u32, u32, void *))
    P("4 framebuffer\n"); u32 tex, fbo; glGenTextures(1, &tex); glBindTexture(0x0DE1, tex); glTexImage2D(0x0DE1, 0, 0x1908, 64, 64, 0, 0x1908, 0x1401, 0);
    glGenFramebuffers(1, &fbo); glBindFramebuffer(0x8D40, fbo); glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, tex, 0);
    u32 st = glCheckFramebufferStatus(0x8D40); P("  texture: status=%x (want 8cd5) err=%x\n", st, glGetError());
    if (st != 0x8cd5) { G(void, glTexParameteri, (u32, u32, int)) glTexParameteri(0x0DE1, 0x2801, 0x2601); glTexParameteri(0x0DE1, 0x2800, 0x2601); glTexParameteri(0x0DE1, 0x2802, 0x812F); glTexParameteri(0x0DE1, 0x2803, 0x812F);
        st = glCheckFramebufferStatus(0x8D40); P("  texture, no mipmaps: status=%x err=%x\n", st, glGetError()); }
    if (st != 0x8cd5) { static const u32 f[][3] = { { 0x1908, 0x80E1, 0x1401 }, { 0x1907, 0x1907, 0x8363 }, { 0x1908, 0x1908, 0x8033 } };
        for (int i = 0; i < 3 && st != 0x8cd5; i++) { glTexImage2D(0x0DE1, 0, f[i][0], 64, 64, 0, f[i][1], f[i][2], 0); st = glCheckFramebufferStatus(0x8D40); P("  texture %x/%x: status=%x err=%x\n", f[i][1], f[i][2], st, glGetError()); } }
    if (st != 0x8cd5) { G(void, glGenRenderbuffers, (int, u32 *)) G(void, glBindRenderbuffer, (u32, u32)) G(void, glRenderbufferStorage, (u32, u32, int, int)) G(void, glFramebufferRenderbuffer, (u32, u32, u32, u32))
        static const u32 rf[] = { 0x8058, 0x8D62, 0x8056 }; u32 rb; glGenRenderbuffers(1, &rb); glBindRenderbuffer(0x8D41, rb);
        for (int i = 0; i < 3 && st != 0x8cd5; i++) { glRenderbufferStorage(0x8D41, rf[i], 64, 64); P("  storage err=%x\n", glGetError()); glFramebufferRenderbuffer(0x8D40, 0x8CE0, 0x8D41, rb); st = glCheckFramebufferStatus(0x8D40); P("  renderbuffer %x: status=%x err=%x\n", rf[i], st, glGetError()); } }
    if (last < 5 || st != 0x8cd5) return st != 0x8cd5;
    P("5 clear and read back\n"); memset(pix, 0xEE, sizeof pix); glViewport(0, 0, 64, 64); glClearColor(0.25f, 1.0f, 0.0f, 1.0f); glClear(0x4000);
    P("  glFinish\n"); glFinish(); P("  glReadPixels\n"); glReadPixels(0, 0, 64, 64, 0x1908, 0x1401, pix);
    P("  %08x %08x (want ff00ff40) err=%x\n", pix[0], pix[2080], glGetError()); if (last < 6) return 0;
    G(u32, glCreateShader, (u32)) G(void, glShaderSource, (u32, int, const char **, const int *)) G(void, glCompileShader, (u32)) G(void, glGetShaderiv, (u32, u32, int *))
    G(void, glGetShaderInfoLog, (u32, int, int *, char *)) G(u32, glCreateProgram, (void)) G(void, glAttachShader, (u32, u32)) G(void, glLinkProgram, (u32))
    G(void, glGetProgramiv, (u32, u32, int *)) G(void, glUseProgram, (u32)) G(int, glGetAttribLocation, (u32, const char *)) G(void, glEnableVertexAttribArray, (u32))
    G(void, glGetProgramInfoLog, (u32, int, int *, char *)) G(void, glVertexAttribPointer, (u32, int, u32, int, int, const void *)) G(void, glDrawArrays, (u32, int, int))
    P("6 shaders\n"); const char *src[2] = { "attribute vec2 pos; void main() { gl_Position = vec4(pos, 0.0, 1.0); }", "precision mediump float; void main() { gl_FragColor = vec4(1.0, 0.0, 0.5, 1.0); }" };
    u32 pr = glCreateProgram(); static char log[400]; int ok = 0;
    for (int i = 0; i < 2; i++) { u32 s = glCreateShader(i ? 0x8B30 : 0x8B31); glShaderSource(s, 1, &src[i], 0); glCompileShader(s); glGetShaderiv(s, 0x8B81, &ok); glGetShaderInfoLog(s, 399, 0, log); P("  compile %d: %d %s\n", i, ok, log); glAttachShader(pr, s); }
    glLinkProgram(pr); glGetProgramiv(pr, 0x8B82, &ok); log[0] = 0; glGetProgramInfoLog(pr, 399, 0, log); P("  link: %d %s\n", ok, log); if (!ok) return 1;
    static const F v[] = { -1, -1, 1, -1, -1, 1, 1, -1, 1, 1, -1, 1 }; glUseProgram(pr); int a = glGetAttribLocation(pr, "pos"); glEnableVertexAttribArray(a); glVertexAttribPointer(a, 2, 0x1406, 0, 0, v);
    P("  draw\n"); glDrawArrays(4, 0, 6); glFinish(); glReadPixels(0, 0, 64, 64, 0x1908, 0x1401, pix); P("  %08x (want about ff8000ff) err=%x\n", pix[2080], glGetError());
    return 0;
}
