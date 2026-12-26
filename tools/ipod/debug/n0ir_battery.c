/* n0ir_battery [seconds]: append a battery line to /var/mobile/Library/Logs/battery.log every minute (or <seconds>).
 * Columns: time, seconds awake since boot, charge in mAh, mV, temperature in 0.01 C, charger (1 = plugged in), screen (1 = on),
 * brightness (the driver's CurrentNits), CPU busy %, then the four programs that used the most CPU (% of one core). The clock behind "seconds
 * awake" stops while the iPod sleeps, so time - awake shows sleep. Holds no wake lock; lines are written when it is awake.
 * Build: tools/scripts/build_ipod.sh */
typedef unsigned int u32; typedef unsigned long ulong; typedef unsigned long long u64;
extern void *dlopen(const char *, int); extern void *dlsym(void *, const char *); extern int snprintf(char *, ulong, const char *, ...);
extern int open(const char *, int, ...); extern long write(int, const void *, ulong); extern int close(int); extern u64 mach_absolute_time(void);
extern long time(long *); extern u32 sleep(u32); extern u32 mach_task_self_;
#define F(ret, name, args) static ret (*name) args;
#define L(name) name = dlsym((void *)-2, #name); if (!name) { write(2, "missing " #name "\n", sizeof("missing " #name)); return 1; }
F(void *, IOServiceMatching, (const char *)) F(int, IOServiceGetMatchingServices, (u32, void *, u32 *)) F(u32, IOIteratorNext, (u32)) F(int, IOObjectRelease, (u32))
F(void *, IORegistryEntryCreateCFProperty, (u32, void *, void *, u32)) F(void *, CFStringCreateWithCString, (void *, const char *, u32))
F(unsigned char, CFNumberGetValue, (void *, int, void *)) F(unsigned char, CFBooleanGetValue, (void *)) F(ulong, CFGetTypeID, (void *)) F(ulong, CFBooleanGetTypeID, (void)) F(ulong, CFNumberGetTypeID, (void))
F(void, CFRelease, (void *)) F(int, proc_listpids, (u32, u32, void *, int)) F(int, proc_pidinfo, (int, int, u64, void *, int)) F(int, proc_name, (int, void *, u32))
F(int, notify_register_check, (const char *, int *)) F(int, notify_get_state, (int, u64 *)) F(u32, mach_host_self, (void)) F(int, host_statistics, (u32, int, u32 *, u32 *))

static u32 service(const char *cls) { u32 it = 0, s = 0; IOServiceGetMatchingServices(0, IOServiceMatching(cls), &it); if (it) { s = IOIteratorNext(it); IOObjectRelease(it); } return s; }
static int prop(u32 s, const char *k) {
    int v = -1; void *n = CFStringCreateWithCString(0, k, 0x08000100), *p = s ? IORegistryEntryCreateCFProperty(s, n, 0, 0) : 0; CFRelease(n);
    if (p) { if (CFGetTypeID(p) == CFNumberGetTypeID()) CFNumberGetValue(p, 3, &v); else if (CFGetTypeID(p) == CFBooleanGetTypeID()) v = CFBooleanGetValue(p); CFRelease(p); }
    return v;
}
static struct { int pid; u64 t; } old[600], now[600]; static int nold;

int main(int argc, char **argv) {
    int every = 0; if (argc > 1) for (const char *c = argv[1]; *c >= '0' && *c <= '9'; c++) every = every * 10 + *c - '0'; if (every < 5) every = 60;
    dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", 2); dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", 2);
    L(IOServiceMatching) L(IOServiceGetMatchingServices) L(IOIteratorNext) L(IOObjectRelease) L(IORegistryEntryCreateCFProperty) L(CFStringCreateWithCString) L(CFNumberGetValue)
    L(CFBooleanGetValue) L(CFGetTypeID) L(CFBooleanGetTypeID) L(CFNumberGetTypeID) L(CFRelease) L(proc_listpids) L(proc_pidinfo) L(proc_name) L(notify_register_check) L(notify_get_state) L(mach_host_self) L(host_statistics)
    u32 bat = service("AppleARMPMUCharger"), bl = service("AppleARMBacklight"), host = mach_host_self(), tick[4] = {0}; int tok = -1; notify_register_check("com.apple.iokit.hid.displayStatus", &tok);
    u64 last = mach_absolute_time();
    for (;; sleep(every)) {
        /* the clock runs at 24 MHz; shifts, because 64-bit division is not available here */
        char line[700]; u64 abs = mach_absolute_time(), disp = 9; u32 t[8] = {0}, n = 4; notify_get_state(tok, &disp);
        host_statistics(host, 3, t, &n); u32 idle = t[2] - tick[2], all = 0; for (int i = 0; i < 4; i++) { all += t[i] - tick[i]; tick[i] = t[i]; }
        int k = snprintf(line, sizeof line, "%ld %u %d %d %d %d %d %d %u%%", time(0), (u32)((u32)(abs >> 13) / 2929.6875f), prop(bat, "AppleRawCurrentCapacity"), prop(bat, "Voltage"), prop(bat, "Temperature"),
                         prop(bat, "ExternalConnected"), (int)disp, prop(bl, "CurrentNits"), all ? (u32)((float)(all - idle) * 100 / (float)all) : 0);
        static int pids[600]; int np = proc_listpids(1, 0, pids, sizeof pids) / 4, m = 0; float per = (float)(u32)((abs - last) >> 10) + 1;
        int best[4] = {-1, -1, -1, -1}; float use[4] = {0};
        for (int i = 0; i < np && i < 600; i++) {
            u64 ti[12] = {0}; if (pids[i] <= 0 || proc_pidinfo(pids[i], 4, 0, ti, sizeof ti) < 32) continue;    /* PROC_PIDTASKINFO: sizes, then user and system time */
            now[m].pid = pids[i]; now[m].t = ti[2] + ti[3]; u64 d = 0; for (int j = 0; j < nold; j++) if (old[j].pid == pids[i] && now[m].t > old[j].t) d = now[m].t - old[j].t;
            float u = (float)(u32)(d >> 10) * 100 / per;
            for (int j = 0; j < 4; j++) if (u > use[j]) { for (int q = 3; q > j; q--) { use[q] = use[q - 1]; best[q] = best[q - 1]; } use[j] = u; best[j] = pids[i]; break; }
            m++;
        }
        for (int j = 0; nold && j < 4 && use[j] >= 0.1f; j++) { char nm[64] = "?"; proc_name(best[j], nm, sizeof nm); int x = (int)(use[j] * 10); k += snprintf(line + k, sizeof line - k, " %s:%d.%d", nm, x / 10, x % 10); }
        for (int i = 0; i < m; i++) old[i] = now[i]; nold = m; last = abs;
        line[k++] = '\n'; int fd = open("/var/mobile/Library/Logs/battery.log", 0x209, 0644); if (fd >= 0) { write(fd, line, k); close(fd); }
    }
}
