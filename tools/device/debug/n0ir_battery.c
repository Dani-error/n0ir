/* n0ir_battery [seconds]: append a line to /var/mobile/Library/Logs/battery.log every minute, or every <seconds>.
 *
 * Columns: time, seconds awake since boot, charge in mAh, mV, temperature in 0.01 C, charger (1 = plugged in), screen
 * (1 = on), brightness (the driver's CurrentNits), CPU busy %, then the four programs that used the most CPU (% of one
 * core). The clock behind "seconds awake" stops while the device sleeps, so time - awake shows sleep. It holds no wake
 * lock; lines are written when the device is awake.
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#include <time.h>

#define MAX_PROCESSES      600
#define PROC_ALL_PIDS      1
#define PROC_PIDTASKINFO   4
#define HOST_CPU_LOAD_INFO 3
#define CPU_IDLE           2 /* its place in that information */

#define LOAD_AS(variable, name)                                                                                        \
    variable = dlsym(RTLD_DEFAULT, name);                                                                              \
    if (!variable) {                                                                                                   \
        write(2, "missing " name "\n", sizeof("missing " name));                                                       \
        return 1;                                                                                                      \
    }                                                                                                                  \
    _Static_assert(1, "") /* takes the semicolon */
#define LOAD(name) LOAD_AS(name, #name)

static void *(*IOServiceMatching)(const char *);
static int (*IOServiceGetMatchingServices)(u32, void *, u32 *);
static u32 (*IOIteratorNext)(u32);
static int (*IOObjectRelease)(u32);
static void *(*IORegistryEntryCreateCFProperty)(u32, void *, void *, u32);
static void *(*CFStringCreateWithCString)(void *, const char *, u32);
static unsigned char (*CFNumberGetValue)(void *, int, void *);
static unsigned char (*CFBooleanGetValue)(void *);
static ulong (*CFGetTypeID)(void *);
static ulong (*CFBooleanGetTypeID)(void);
static ulong (*CFNumberGetTypeID)(void);
static void (*CFRelease)(void *);
static int (*proc_listpids)(u32, u32, void *, int);
static int (*proc_pidinfo)(int, int, u64, void *, int);
static int (*proc_name)(int, void *, u32);
static int (*register_notification)(const char *, int *);
static int (*get_notification_state)(int, u64 *);
static u32 (*mach_host_self)(void);
static int (*host_statistics)(u32, int, u32 *, u32 *);
extern u64 mach_absolute_time(void);

static u32 find_service(const char *class) {
    u32 iterator = 0, service = 0;
    IOServiceGetMatchingServices(0, IOServiceMatching(class), &iterator);
    if (iterator) {
        service = IOIteratorNext(iterator);
        IOObjectRelease(iterator);
    }
    return service;
}

/* A number or a yes/no property of a service; -1 if there is none. */
static int property(u32 service, const char *name) {
    int result = -1;
    void *key = CFStringCreateWithCString(0, name, UTF8);
    void *value = service ? IORegistryEntryCreateCFProperty(service, key, 0, 0) : 0;
    CFRelease(key);
    if (value) {
        if (CFGetTypeID(value) == CFNumberGetTypeID()) {
            CFNumberGetValue(value, SINT32, &result);
        } else if (CFGetTypeID(value) == CFBooleanGetTypeID()) {
            result = CFBooleanGetValue(value);
        }
        CFRelease(value);
    }
    return result;
}

/* How much CPU time each process had used, last time and now */
static struct {
    int pid;
    u64 time;
} before[MAX_PROCESSES], now[MAX_PROCESSES];

static int before_count;

int main(int argc, char **argv) {
    int every = 0;
    if (argc > 1) {
        for (const char *c = argv[1]; *c >= '0' && *c <= '9'; c++) {
            every = every * 10 + *c - '0';
        }
    }
    if (every < 5) {
        every = 60;
    }

    dlopen(IOKIT, RTLD_NOW);
    dlopen(COREFOUNDATION, RTLD_NOW);
    LOAD(IOServiceMatching);
    LOAD(IOServiceGetMatchingServices);
    LOAD(IOIteratorNext);
    LOAD(IOObjectRelease);
    LOAD(IORegistryEntryCreateCFProperty);
    LOAD(CFStringCreateWithCString);
    LOAD(CFNumberGetValue);
    LOAD(CFBooleanGetValue);
    LOAD(CFGetTypeID);
    LOAD(CFBooleanGetTypeID);
    LOAD(CFNumberGetTypeID);
    LOAD(CFRelease);
    LOAD(proc_listpids);
    LOAD(proc_pidinfo);
    LOAD(proc_name);
    LOAD_AS(register_notification, "notify_register_check");
    LOAD_AS(get_notification_state, "notify_get_state");
    LOAD(mach_host_self);
    LOAD(host_statistics);

    u32 battery = find_service("AppleARMPMUCharger");
    u32 backlight = find_service("AppleARMBacklight");
    u32 host = mach_host_self();
    u32 ticks_before[4] = {0};
    int screen_token = -1;
    register_notification("com.apple.iokit.hid.displayStatus", &screen_token);
    u64 clock_before = mach_absolute_time();

    for (;; sleep(every)) {
        char line[700];
        /* The clock runs at 24 MHz. Shifts, because 64-bit division is not available here. */
        u64 clock = mach_absolute_time(), screen = 9;
        u32 ticks[8] = {0}, count = 4;
        get_notification_state(screen_token, &screen);
        host_statistics(host, HOST_CPU_LOAD_INFO, ticks, &count);
        u32 idle = ticks[CPU_IDLE] - ticks_before[CPU_IDLE], all = 0;
        for (int i = 0; i < 4; i++) {
            all += ticks[i] - ticks_before[i];
            ticks_before[i] = ticks[i];
        }
        int length = snprintf(line, sizeof line, "%ld %u %d %d %d %d %d %d %u%%", time(0),
                              (u32)((u32)(clock >> 13) / 2929.6875f), property(battery, "AppleRawCurrentCapacity"),
                              property(battery, "Voltage"), property(battery, "Temperature"),
                              property(battery, "ExternalConnected"), (int)screen, property(backlight, "CurrentNits"),
                              all ? (u32)((float)(all - idle) * 100 / (float)all) : 0);

        /* The four processes that used the most since the last line */
        static int pids[MAX_PROCESSES];
        int pid_count = proc_listpids(PROC_ALL_PIDS, 0, pids, sizeof pids) / 4, now_count = 0;
        float elapsed = (float)(u32)((clock - clock_before) >> 10) + 1;
        int top[4] = {-1, -1, -1, -1};
        float top_usage[4] = {0};
        for (int i = 0; i < pid_count && i < MAX_PROCESSES; i++) {
            u64 info[12] = {0}; /* two sizes, then user and system time */
            if (pids[i] <= 0 || proc_pidinfo(pids[i], PROC_PIDTASKINFO, 0, info, sizeof info) < 32) {
                continue;
            }
            now[now_count].pid = pids[i];
            now[now_count].time = info[2] + info[3];
            u64 used = 0;
            for (int j = 0; j < before_count; j++) {
                if (before[j].pid == pids[i] && now[now_count].time > before[j].time) {
                    used = now[now_count].time - before[j].time;
                }
            }
            float usage = (float)(u32)(used >> 10) * 100 / elapsed;
            for (int j = 0; j < 4; j++) {
                if (usage > top_usage[j]) {
                    for (int k = 3; k > j; k--) {
                        top_usage[k] = top_usage[k - 1];
                        top[k] = top[k - 1];
                    }
                    top_usage[j] = usage;
                    top[j] = pids[i];
                    break;
                }
            }
            now_count++;
        }
        for (int j = 0; before_count && j < 4 && top_usage[j] >= 0.1f; j++) {
            char name[64] = "?";
            proc_name(top[j], name, sizeof name);
            int tenths = (int)(top_usage[j] * 10);
            length += snprintf(line + length, sizeof line - length, " %s:%d.%d", name, tenths / 10, tenths % 10);
        }
        for (int i = 0; i < now_count; i++) {
            before[i] = now[i];
        }
        before_count = now_count;
        clock_before = clock;

        line[length++] = '\n';
        int file = open("/var/mobile/Library/Logs/battery.log", O_WRONLY | O_APPEND | O_CREAT, 0644);
        if (file >= 0) {
            write(file, line, length);
            close(file);
        }
    }
}
