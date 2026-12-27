/* n0ir_oscar: start the A8's M8 motion chip ("Oscar") by giving the iOS 10 kernel its firmware, as iOS 10's oscard
 * does.
 *
 * The driver publishes an AppleOscarFirmware service that names the file each time the chip needs one. This sends
 * /usr/standalone/firmware/oscar/<name> to it (external method 0, the whole file). Without it there is no accelerometer
 * or gyroscope, so iOS 6 never rotates. It stays running, for the times the driver restarts the chip.
 *
 * Build: tools/scripts/build_device.sh */
#define PRINT_SIZE 300
#include "../common.h"

#include <stdlib.h>

#define LOAD(name)                                                                                                     \
    if (!(name = dlsym(RTLD_DEFAULT, #name))) {                                                                        \
        print("n0ir_oscar: missing %s\n", #name);                                                                      \
        return 1;                                                                                                      \
    }                                                                                                                  \
    _Static_assert(1, "")

static void *(*IOServiceMatching)(const char *);
static void *(*IONotificationPortCreate)(u32);
static void *(*IONotificationPortGetRunLoopSource)(void *);
static int (*IOServiceAddMatchingNotification)(void *, const char *, void *, void (*)(void *, u32), void *, u32 *);
static u32 (*IOIteratorNext)(u32);
static int (*IOServiceOpen)(u32, u32, u32, u32 *);
static int (*IOServiceClose)(u32);
static int (*IOObjectRelease)(u32);
static int (*IOConnectCallStructMethod)(u32, u32, const void *, ulong, void *, ulong *);
static void *(*IORegistryEntryCreateCFProperty)(u32, void *, void *, u32);
static void *(*CFStringCreateWithCString)(void *, const char *, u32);
static unsigned char (*CFStringGetCString)(void *, char *, long, u32);
static void (*CFRelease)(void *);
static void *(*CFRunLoopGetCurrent)(void);
static void (*CFRunLoopAddSource)(void *, void *, void *);
static void (*CFRunLoopRun)(void);

/* Send the firmware that this service asks for. */
static void load(u32 service) {
    char name[128] = "CoreMotionOscarFirmware.image"; /* oscard's default */
    char path[256];
    void *key = CFStringCreateWithCString(0, "firmware-image", UTF8);
    void *value = IORegistryEntryCreateCFProperty(service, key, 0, 0);
    if (value) {
        CFStringGetCString(value, name, sizeof name, UTF8);
        CFRelease(value);
    }
    CFRelease(key);

    snprintf(path, sizeof path, "/usr/standalone/firmware/oscar/%s", name);
    int file = open(path, O_RDONLY);
    if (file < 0) {
        print("n0ir_oscar: no %s\n", path);
        return;
    }
    long size = (long)lseek(file, 0, SEEK_END), got = 0, n;
    lseek(file, 0, SEEK_SET);
    char *firmware = malloc(size);
    while (firmware && got < size && (n = read(file, firmware + got, size - got)) > 0) {
        got += n;
    }
    close(file);

    u32 connection = 0;
    int opened = got == size ? IOServiceOpen(service, mach_task_self_, 0, &connection) : -1;
    int loaded = -1;
    if (!opened) {
        loaded = IOConnectCallStructMethod(connection, 0, firmware, size, 0, 0);
        IOServiceClose(connection);
    }
    print("n0ir_oscar: %s, %ld bytes: open %x, load %x\n", name, size, opened, loaded);
    free(firmware);
}

static void matched(void *context, u32 iterator) {
    u32 service;
    while ((service = IOIteratorNext(iterator))) {
        load(service);
        IOObjectRelease(service);
    }
}

int main(void) {
    dlopen(IOKIT, RTLD_NOW);
    dlopen(COREFOUNDATION, RTLD_NOW);
    LOAD(IOServiceMatching);
    LOAD(IONotificationPortCreate);
    LOAD(IONotificationPortGetRunLoopSource);
    LOAD(IOServiceAddMatchingNotification);
    LOAD(IOIteratorNext);
    LOAD(IOServiceOpen);
    LOAD(IOServiceClose);
    LOAD(IOObjectRelease);
    LOAD(IOConnectCallStructMethod);
    LOAD(IORegistryEntryCreateCFProperty);
    LOAD(CFStringCreateWithCString);
    LOAD(CFStringGetCString);
    LOAD(CFRelease);
    LOAD(CFRunLoopGetCurrent);
    LOAD(CFRunLoopAddSource);
    LOAD(CFRunLoopRun);
    void **default_mode = dlsym(RTLD_DEFAULT, "kCFRunLoopDefaultMode");
    void *port = IONotificationPortCreate(0);
    u32 iterator = 0;
    if (!default_mode || !port) {
        return 1;
    }

    CFRunLoopAddSource(CFRunLoopGetCurrent(), IONotificationPortGetRunLoopSource(port), *default_mode);
    int error = IOServiceAddMatchingNotification(port, "IOServiceFirstMatch", IOServiceMatching("AppleOscarFirmware"),
                                                 matched, 0, &iterator);
    if (error) {
        print("n0ir_oscar: notification %x\n", error);
        return 1;
    }
    matched(0, iterator); /* the ones that were there already */
    CFRunLoopRun();
    return 0;
}
