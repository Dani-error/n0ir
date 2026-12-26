/* n0ir_clpc: set integer properties of the A8's CPU speed controller (AppleT7000CLPC). They last until reboot.
 * usage: n0ir_clpc <property> <value> [<property> <value>...]
 * The com.n0ir.clpc job runs it at boot with UIRunningThresholdFPS 65536000 (1000 fps in 16.16; stock is 1638400, 25 fps): above that
 * frame rate the controller follows the frame rate and quality-of-service hints instead of the CPU load. iOS 6 gives no such
 * hints, so the CPU stayed slow whenever the screen moved (video encoding: 49 ms a frame against 16 ms).
 * Build: tools/scripts/build_ipod.sh */
typedef unsigned int u32; typedef unsigned long ulong;
extern void *dlopen(const char *, int); extern void *dlsym(void *, const char *); extern int snprintf(char *, ulong, const char *, ...);
extern long write(int, const void *, ulong);
#define P(...) do { char b_[300]; int n_ = snprintf(b_, sizeof b_, __VA_ARGS__); write(1, b_, n_ < 300 ? n_ : 299); } while (0)
#define F(ret, name, args) ret (*name) args = (ret (*) args)dlsym((void *)-2, #name); if (!name) { P("missing %s\n", #name); return 1; }
int main(int argc, char **argv) {
    if (argc < 3 || !(argc & 1)) { P("usage: n0ir_clpc <property> <value>...\n"); return 2; }
    dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", 2); dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 2);
    F(void *, IOServiceMatching, (const char *)) F(int, IOServiceGetMatchingServices, (u32, void *, u32 *)) F(u32, IOIteratorNext, (u32))
    F(int, IORegistryEntrySetCFProperty, (u32, void *, void *)) F(void *, CFStringCreateWithCString, (void *, const char *, u32)) F(void *, CFNumberCreate, (void *, int, const void *))
    u32 it = 0, s = 0; int bad = 0;
    IOServiceGetMatchingServices(0, IOServiceMatching("AppleT7000CLPC"), &it);
    if (!it || !(s = IOIteratorNext(it))) { P("n0ir_clpc: no AppleT7000CLPC\n"); return 1; }
    for (int i = 1; i < argc; i += 2) {
        int v = 0; for (const char *c = argv[i + 1]; *c >= '0' && *c <= '9'; c++) v = v * 10 + *c - '0';
        int e = IORegistryEntrySetCFProperty(s, CFStringCreateWithCString(0, argv[i], 0x08000100), CFNumberCreate(0, 3, &v));
        P("n0ir_clpc: %s = %d%s\n", argv[i], v, e ? " refused" : ""); bad |= e;
    }
    return bad ? 1 : 0;
}
