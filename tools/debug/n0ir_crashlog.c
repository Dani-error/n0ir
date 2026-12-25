/* n0ir_crashlog: write a register/stack-chain/image dump when the host process takes a fatal signal or exits.
 * Output format matches n0ir_stackshot ("bt:" / " img load="). Built -marm like the other injected dylibs. */
typedef unsigned int u32; typedef unsigned long ulong;
extern int open(const char *, int, ...); extern long write(int, const void *, ulong); extern int close(int);
extern int snprintf(char *, ulong, const char *, ...); extern void *dlsym(void *, const char *); extern int getpid(void);
extern u32 _dyld_image_count(void); extern const void *_dyld_get_image_header(u32); extern const char *_dyld_get_image_name(u32);
extern u32 mach_task_self_; extern int vm_read_overwrite(u32, u32, u32, void *, u32 *);
struct sa { void (*h)(int, u32 *, u32 *); u32 mask; int flags; };
static int (*p_sigaction)(int, const struct sa *, struct sa *); static void (*p__exit)(int);
static volatile int busy;
#define P(...) do { int n = snprintf(b, sizeof b, __VA_ARGS__); write(fd, b, n < (int)sizeof b ? n : (int)sizeof b - 1); } while (0)
static void dump(const char *why, int sig, u32 addr, u32 *r) {
    char b[400]; int fd = open("/var/mobile/Library/Logs/sb.crash", 0x209, 0644); if (fd < 0) return;
    P("@@@ pid %d %s sig=%d addr=%08x\n", getpid(), why, sig, addr);
    if (r) { for (int i = 0; i < 17; i++) P(" r%d=%08x", i, r[i]); P("\n  bt: %08x %08x", r[15], r[14]); }
    else P("  bt:");
    u32 fp = r ? r[7] : (u32)__builtin_frame_address(0);
    for (int i = 0; i < 48 && fp && !(fp & 3); i++) { u32 f[2], g = 0; if (vm_read_overwrite(mach_task_self_, fp, 8, f, &g) || !f[1]) break; P(" %08x", f[1]); if (f[0] <= fp) break; fp = f[0]; }
    P("\n"); for (u32 i = 0; i < _dyld_image_count(); i++) P(" img load=%08x slide=00000000 %s\n", (u32)_dyld_get_image_header(i), _dyld_get_image_name(i));
    close(fd);
}
static void on(int sig, u32 *info, u32 *uc) {
    if (!busy) { busy = 1; u32 *mc = (u32 *)uc[7]; dump("signal", sig, info ? info[6] : 0, mc ? mc + 3 : 0); }
    struct sa d = { 0, 0, 0 }; p_sigaction(sig, &d, 0);      /* default action on return */
}
static void bye(void) { if (!busy) { busy = 1; dump("exit()", 0, 0, 0); } }
extern int atexit(void (*)(void));
__attribute__((constructor)) static void init(void) {
    p_sigaction = dlsym((void *)-2, "sigaction"); if (!p_sigaction) return;
    static const int s[] = { 4, 5, 6, 8, 10, 11, 12, 15 }; struct sa a = { on, 0, 0x40 };
    for (int i = 0; i < 8; i++) p_sigaction(s[i], &a, 0);
    atexit(bye);
}
