/* n0ir_ioreg: list IORegistry services by class, for iOS 6 (which ships no ioreg).
 * usage: n0ir_ioreg <class> [-p]     -p also prints each service's properties as XML
 * Build: tools/scripts/build_ipod.sh */
typedef unsigned int u32; typedef unsigned long ulong;
extern void *dlopen(const char *, int); extern void *dlsym(void *, const char *); extern int snprintf(char *, ulong, const char *, ...);
extern long write(int, const void *, ulong); extern ulong strlen(const char *);
#define P(...) do { char b_[600]; int n_ = snprintf(b_, sizeof b_, __VA_ARGS__); write(1, b_, n_ < 600 ? n_ : 599); } while (0)
#define F(ret, name, args) ret (*name) args = (ret (*) args)dlsym((void *)-2, #name); if (!name) { P("missing %s\n", #name); return 1; }
int main(int argc, char **argv) {
    if (argc < 2) { P("usage: n0ir_ioreg <class> [-p]\n"); return 2; }
    dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", 2); dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 2);
    F(void *, IOServiceMatching, (const char *)) F(int, IOServiceGetMatchingServices, (u32, void *, u32 *)) F(u32, IOIteratorNext, (u32))
    F(int, IOObjectGetClass, (u32, char *)) F(int, IORegistryEntryGetName, (u32, char *)) F(int, IORegistryEntryGetPath, (u32, const char *, char *))
    F(int, IORegistryEntryCreateCFProperties, (u32, void **, void *, u32)) F(void *, CFPropertyListCreateXMLData, (void *, void *))
    F(const void *, CFDataGetBytePtr, (void *)) F(long, CFDataGetLength, (void *)) F(int, IOServiceGetBusyState, (u32, u32 *))
    u32 it = 0, s; int e = IOServiceGetMatchingServices(0, IOServiceMatching(argv[1]), &it), n = 0; if (e) P("matching failed %x\n", e);
    while (it && (s = IOIteratorNext(it))) {
        char c[128] = "", nm[128] = "", p[512] = ""; u32 busy = 0; n++;
        IOObjectGetClass(s, c); IORegistryEntryGetName(s, nm); IORegistryEntryGetPath(s, "IOService", p); IOServiceGetBusyState(s, &busy);
        P("%s <%s> busy=%u\n", nm, c, busy); P("  %s\n", p);
        if (argc > 2) { void *d = 0; e = IORegistryEntryCreateCFProperties(s, &d, 0, 0); if (e || !d) { P("  properties failed %x\n", e); continue; }
            void *x = CFPropertyListCreateXMLData(0, d); if (x) { write(1, CFDataGetBytePtr(x), CFDataGetLength(x)); write(1, "\n", 1); } else P("  properties not representable as a plist\n"); }
    }
    P("%d service(s) of class %s\n", n, argv[1]); return 0;
}
