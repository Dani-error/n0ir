/* n0ir_gauge: read the battery's gauge chip and tell the charger driver what it says.
 * usage: n0ir_gauge [-s]
 *   without -s   print the values once and change nothing
 *   -s           pass them on every 20 seconds; the com.n0ir.gauge job runs it like this
 *
 * On iOS 10 a plug-in of backboardd does this. iOS 6's own plug-in for it does not work with the iOS 10 kernel, so the
 * charger driver kept the level it guessed at boot. For models with a gauge, such as iPhone6,1; iPod7,1 has none.
 *
 * The registers are those of TI's bq27541 family. This program only reads them.
 *
 * Build: tools/scripts/build_model.sh */
#include "../common.h"

#define GAUGE           "AppleHDQGasGaugeControl"
#define CHARGER         "AppleARMPMUCharger"
#define READ_REGISTER   8 /* the gauge driver's call: register in, value out */
#define EVERY_SECONDS   20
#define FULL            100

#define TIME_TO_FULL    0x18

enum { VOLTAGE, REMAINING, FULL_CHARGE, CURRENT, MINUTES, CYCLES, LEVEL, DESIGN, VALUES };

/* `key`: the charger driver's name for it. CurrentCapacity is a percentage there, the AppleRaw ones are mAh. Without a
 * TimeRemaining the driver ignores everything and still reports success; -1 stands for unknown. */
static const struct {
    u32 reg;
    const char *key, *unit;
} READ[VALUES] = {
    [VOLTAGE]     = {0x08, "Voltage", "mV"},
    [REMAINING]   = {0x10, "AppleRawCurrentCapacity", "mAh"},
    [FULL_CHARGE] = {0x12, "AppleRawMaxCapacity", "mAh"},
    [CURRENT]     = {0x14, "Amperage", "mA"},
    [MINUTES]     = {0x16, "TimeRemaining", "min"}, /* to empty */
    [CYCLES]      = {0x2a, "CycleCount", ""},
    [LEVEL]       = {0x2c, "CurrentCapacity", "%"},
    [DESIGN]      = {0x3c, "DesignCapacity", "mAh"},
};

static u32 gauge;
static u32 (*call)(u32, u32, const u64 *, u32, u64 *, u32 *);

static u32 read_all(int *values) {
    for (int i = 0; i < VALUES; i++) {
        u64 reg = READ[i].reg, value = 0;
        if (i == MINUTES && values[CURRENT] > 0) {
            reg = TIME_TO_FULL;
        }
        u32 count = 1;
        u32 error = call(gauge, READ_REGISTER, &reg, 1, &value, &count);
        if (error) {
            return error;
        }
        values[i] = (short)value; /* the current is negative while the battery empties, 65535 minutes are unknown */
    }
    return 0;
}

/* A gauge that is busy or was just reset can answer nonsense; the driver then keeps the last level. */
static int plausible(const int *values) {
    return values[LEVEL] >= 0 && values[LEVEL] <= FULL && values[VOLTAGE] > 2500 && values[VOLTAGE] < 5000 &&
           values[FULL_CHARGE] > 0 && values[REMAINING] >= 0;
}

int main(int argc, char **argv) {
    int serve = argc > 1 && argv[1][0] == '-' && argv[1][1] == 's';
    dlopen(IOKIT, RTLD_NOW);
    dlopen(COREFOUNDATION, RTLD_NOW);
    FIND(void *, IOServiceMatching, (const char *));
    FIND(u32, IOServiceGetMatchingServices, (u32, void *, u32 *));
    FIND(u32, IOIteratorNext, (u32));
    FIND(u32, IOServiceOpen, (u32, u32, u32, u32 *));
    FIND(u32, IOConnectCallScalarMethod, (u32, u32, const u64 *, u32, u64 *, u32 *));
    FIND(u32, IORegistryEntrySetCFProperties, (u32, void *));
    FIND(void *, CFStringCreateWithCString, (void *, const char *, u32));
    FIND(void *, CFNumberCreate, (void *, int, const void *));
    FIND(void *, CFDictionaryCreateMutable, (void *, long, const void *, const void *));
    FIND(void, CFDictionarySetValue, (void *, const void *, const void *));
    FIND(void, CFRelease, (void *));
    const void *key_calls = dlsym(RTLD_DEFAULT, "kCFTypeDictionaryKeyCallBacks");
    const void *value_calls = dlsym(RTLD_DEFAULT, "kCFTypeDictionaryValueCallBacks");
    call = IOConnectCallScalarMethod;

    u32 found = 0;
    IOServiceGetMatchingServices(0, IOServiceMatching(GAUGE), &found);
    u32 service = found ? IOIteratorNext(found) : 0;
    u32 error = service ? IOServiceOpen(service, mach_task_self_, 0, &gauge) : 0;
    if (!gauge) {
        print("n0ir_gauge: no gauge (%x)\n", error);
        return 1;
    }

    int values[VALUES];
    if (!serve) {
        error = read_all(values);
        for (int i = 0; i < VALUES && !error; i++) {
            print("%-24s %5d %s\n", READ[i].key, values[i], READ[i].unit);
        }
        if (error) {
            print("n0ir_gauge: cannot read (%x)\n", error);
        }
        return error || !plausible(values);
    }

    found = 0;
    IOServiceGetMatchingServices(0, IOServiceMatching(CHARGER), &found);
    u32 charger = found ? IOIteratorNext(found) : 0;
    if (!charger) {
        print("n0ir_gauge: no charger\n");
        return 1;
    }
    void *keys[VALUES];
    for (int i = 0; i < VALUES; i++) {
        keys[i] = CFStringCreateWithCString(0, READ[i].key, UTF8);
    }
    void *max_key = CFStringCreateWithCString(0, "MaxCapacity", UTF8);
    int full = FULL;
    void *max = CFNumberCreate(0, SINT32, &full);

    for (u32 before = 0;; sleep(EVERY_SECONDS)) {
        error = read_all(values);
        if (!error && plausible(values)) {
            void *all = CFDictionaryCreateMutable(0, 0, key_calls, value_calls);
            for (int i = 0; i < VALUES; i++) {
                void *number = CFNumberCreate(0, SINT32, &values[i]);
                CFDictionarySetValue(all, keys[i], number);
                CFRelease(number);
            }
            CFDictionarySetValue(all, max_key, max);
            error = IORegistryEntrySetCFProperties(charger, all);
            CFRelease(all);
        }
        if (error != before) { /* only what changed: this runs all the time */
            print("n0ir_gauge: %x\n", error);
            before = error;
        }
    }
}
