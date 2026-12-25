/* mst <stage>: what does Substrate manage on this kernel? Each stage is its own process. */
extern void *dlopen(const char *, int), *dlsym(void *, const char *);
extern const char *dlerror(void);
#define ALL ((void *)-2)
static int (*say)(const char *, ...);
static int (*flush)(void *);
__attribute__((noinline)) int own(int x) { __asm__ volatile("nop\nnop\nnop\nnop"); return x * 3 + 1; }
static int (*own_orig)(int);
static int own_new(int x) { return own_orig(x) + 1000; }
static long (*a64l_orig)(const char *);
static long a64l_new(const char *s) { return a64l_orig(s) + 1000; }
static unsigned (*len_orig)(void *, void *);
static unsigned len_new(void *self, void *sel) { return len_orig(self, sel) + 1000; }
int main(int argc, char **argv) {
    say = dlsym(ALL, "printf"); flush = dlsym(ALL, "fflush");
    int stage = argc > 1 ? argv[1][0] - '0' : 0;
    long (*a64l)(const char *) = dlsym(ALL, "a64l");
    if (stage == 0) { say("plain a64l=%ld at %p\n", a64l("zz"), a64l); flush(0); return 0; }
    void *h = dlopen("/usr/lib/libsubstrate.dylib", 2);
    say("load %p %s\n", h, h ? "ok" : dlerror()); flush(0);
    if (!h) return 1;
    void (*hook)(void *, void *, void *) = dlsym(h, "MSHookFunction");
    if (stage == 1) {
        say("own before %d\n", own(5)); flush(0);
        hook((void *)own, (void *)own_new, &own_orig);
        say("own after %d (want 1016)\n", own(5));
    } else if (stage == 2 || stage == 4) {
        say("a64l before %ld\n", a64l("zz")); flush(0);
        hook((void *)a64l, (void *)a64l_new, &a64l_orig);
        say("a64l after %ld (want +1000)\n", a64l("zz")); flush(0);
        if (stage == 4) ((unsigned (*)(unsigned))dlsym(ALL, "sleep"))(6);
    } else if (stage == 3) {
        void *cf = dlopen("/System/Library/Frameworks/Foundation.framework/Foundation", 2);
        void *(*cls)(const char *) = dlsym(ALL, "objc_getClass"), *(*sel)(const char *) = dlsym(ALL, "sel_registerName");
        void *(*send)(void *, void *, ...) = dlsym(ALL, "objc_msgSend");
        void (*msg)(void *, void *, void *, void *) = dlsym(h, "MSHookMessageEx");
        void *s = send(cls("NSData"), sel("data")), *k = ((void *(*)(void *))dlsym(ALL, "object_getClass"))(s);
        say("objc cf=%p before %u\n", cf, (unsigned)send(s, sel("length"))); flush(0);
        msg(k, sel("length"), (void *)len_new, &len_orig);
        say("objc after %u (want 1000)\n", (unsigned)send(s, sel("length")));
    }
    flush(0);
    return 0;
}
