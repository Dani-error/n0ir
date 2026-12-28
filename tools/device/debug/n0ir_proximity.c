/* n0ir_proximity [seconds]: turn the proximity sensor on as a call does, and print when something comes near or leaves.
 *
 * SpringBoard follows the same notification, so the screen goes dark while something is near. The sensor is switched off
 * again at the end. If the program is stopped early, backboardd does that by itself.
 *
 * The call and its mode 3 are the ones SpringBoard uses.
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#define BACKBOARD       "/System/Library/PrivateFrameworks/BackBoardServices.framework/BackBoardServices"
#define CHANGED         "com.apple.backboard.proximity.changed"
#define MODE_OFF        0
#define MODE_CALL       3
#define STEP_MS         100
#define SETTLE_US       500000 /* requests are sent by another thread */
#define DEFAULT_SECONDS 20

int main(int argc, char **argv) {
    void *backboard = dlopen(BACKBOARD, RTLD_NOW);
    if (!backboard) {
        print("%s\n", dlerror());
        return 1;
    }
    FIND_IN(backboard, void, BKSHIDServicesRequestProximityDetectionMode, (int));
    FIND(u32, notify_register_check, (const char *, int *));
    FIND(u32, notify_get_state, (int, u64 *));
    FIND(int, atoi, (const char *));

    int token = 0;
    if (notify_register_check(CHANGED, &token)) {
        print("cannot watch %s\n", CHANGED);
        return 1;
    }
    int seconds = argc > 1 ? atoi(argv[1]) : DEFAULT_SECONDS;
    int changes = 0;
    u64 before = 0;
    BKSHIDServicesRequestProximityDetectionMode(MODE_CALL);
    print("on for %d s: cover the earpiece, then uncover it\n", seconds);
    for (int ms = 0; ms < seconds * 1000; ms += STEP_MS) {
        u64 near = 0;
        notify_get_state(token, &near);
        if (near != before) {
            print("%3d.%d s  %s\n", ms / 1000, ms % 1000 / 100, near ? "near" : "far");
            before = near;
            changes++;
        }
        usleep(STEP_MS * 1000);
    }
    BKSHIDServicesRequestProximityDetectionMode(MODE_OFF);
    usleep(SETTLE_US);
    print("%d changes\n", changes);
    return changes ? 0 : 1;
}
