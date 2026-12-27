/* n0ir_clpc: set integer properties of the CPU speed controller. They last until reboot.
 * usage: n0ir_clpc <property> <value> [<property> <value>...]
 *
 * The com.n0ir.clpc job runs it at boot with UIRunningThresholdFPS 65536000 (1000 fps in 16.16; stock is 1638400, 25
 * fps): above that frame rate the controller follows the frame rate and quality-of-service hints instead of the CPU
 * load. iOS 6 gives no such hints, so the CPU stayed slow whenever the screen moved (video encoding: 49 ms a frame
 * against 16 ms).
 *
 * Build: tools/scripts/build_model.sh */
#define PRINT_SIZE 300
#include "../common.h"
#include "model.h"

int main(int argc, char **argv) {
    if (argc < 3 || !(argc & 1)) {
        print("usage: n0ir_clpc <property> <value>...\n");
        return 2;
    }

    dlopen(IOKIT, RTLD_NOW);
    dlopen(COREFOUNDATION, RTLD_NOW);
    FIND(void *, IOServiceMatching, (const char *));
    FIND(int, IOServiceGetMatchingServices, (u32, void *, u32 *));
    FIND(u32, IOIteratorNext, (u32));
    FIND(int, IORegistryEntrySetCFProperty, (u32, void *, void *));
    FIND(void *, CFStringCreateWithCString, (void *, const char *, u32));
    FIND(void *, CFNumberCreate, (void *, int, const void *));

    u32 iterator = 0, controller = 0;
    int failed = 0;
    IOServiceGetMatchingServices(0, IOServiceMatching(CPU_SPEED_CONTROLLER), &iterator);
    if (!iterator || !(controller = IOIteratorNext(iterator))) {
        print("n0ir_clpc: no " CPU_SPEED_CONTROLLER "\n");
        return 1;
    }

    for (int i = 1; i < argc; i += 2) {
        int value = 0;
        for (const char *c = argv[i + 1]; *c >= '0' && *c <= '9'; c++) {
            value = value * 10 + *c - '0';
        }
        int error = IORegistryEntrySetCFProperty(controller, CFStringCreateWithCString(0, argv[i], UTF8),
                                                 CFNumberCreate(0, SINT32, &value));
        print("n0ir_clpc: %s = %d%s\n", argv[i], value, error ? " refused" : "");
        failed |= error;
    }
    return failed ? 1 : 0;
}
