/* Test tweak: every home-screen name gets a tick, and one C function is hooked. */
extern void *dlopen(const char *, int), *dlsym(void *, const char *);
#define ALL ((void *)-2)
#ifndef WHO
#define WHO "16k"
#endif
static void *(*send)(void *, void *, ...), *(*sel)(const char *), *(*cls)(const char *);
static void *(*name_orig)(void *, void *);
static void *tick, *append;
static void *name_new(void *self, void *cmd) {
    void *s = name_orig(self, cmd);
    return s && tick ? send(s, append, tick) : s;
}
static long (*a64l_orig)(const char *);
static long a64l_new(const char *s) { return a64l_orig(s) + 1000; }
static const char *table[] = { "relocated", WHO };   /* needs a rebase in __DATA */
__attribute__((constructor)) static void start(void) {
    void *(*fopen_)(const char *, const char *) = dlsym(ALL, "fopen");
    int (*fp)(void *, const char *, ...) = dlsym(ALL, "fprintf");
    void *f = fopen_("/var/mobile/Library/Logs/n0ir_tweak.log", "a");
    void *h = dlopen("/usr/lib/libsubstrate.dylib", 2);
    void (*fun)(void *, void *, void *) = dlsym(h, "MSHookFunction");
    void (*msg)(void *, void *, void *, void *) = dlsym(h, "MSHookMessageEx");
    send = dlsym(ALL, "objc_msgSend"); sel = dlsym(ALL, "sel_registerName"); cls = dlsym(ALL, "objc_getClass");
    void *(*meth)(void *, void *) = dlsym(ALL, "class_getInstanceMethod");
    void *c = cls("SBApplicationIcon"), *m = c ? meth(c, sel("displayName")) : 0;
    append = sel("stringByAppendingString:");
    tick = send(send(cls("NSString"), sel("stringWithUTF8String:"), " \xe2\x9c\x93"), sel("retain"));
    if (m) msg(c, sel("displayName"), (void *)name_new, &name_orig);
    long (*a)(const char *) = dlsym(ALL, "a64l");
    fun((void *)a, (void *)a64l_new, &a64l_orig);
    if (f) { fp(f, "%s %s pid=%d class=%p method=%p a64l=%ld\n", table[0], table[1], ((int (*)(void))dlsym(ALL, "getpid"))(), c, m, a("zz"));
             ((int (*)(void *))dlsym(ALL, "fclose"))(f); }
}
