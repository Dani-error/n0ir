/* n0ir_thermal: publish how hot the iPod is, the way iOS 6 expects it.
 *
 * iOS 6 keeps the camera light off (while saying it is on) until something publishes a thermal level: stock, that
 * is OSThermalNotificationCurrentLevel() == -1. Nothing in 6.1.4 does so on this hardware, so this job reads the
 * battery's temperature every 30 seconds: level 0 is normal, and from 10 on iOS 6 forbids the light.
 * No reading means no new level.
 *
 * iOS 6 trusts the levels only while the "ready" state is 11. After one boot every state but the first read 16, and the light
 * was off again. So the states are read back; if they are wrong the job ends, and launchd starts it afresh.
 * Build: tools/build_ios6_helpers.sh */
#include <dlfcn.h>
#include <stdint.h>
#include <unistd.h>

#define HOT  4500       /* 0.01 C: forbid the light ... */
#define NO_LIGHT 10     /* the level from which the camera service forbids it */
#define NEVER 100
#define READY 11        /* what iOS 6 itself writes to state 10 */
#define COOL 4200       /* ... until it is back below this */
#define SYM(ret, name, args) ret (*name) args = (ret (*) args)dlsym(RTLD_DEFAULT, #name); if (!name) return 1

int main(void) {
    dlopen("/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit", RTLD_NOW);
    dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_NOW);
    SYM(void *, IOServiceMatching, (const char *));
    SYM(uint32_t, IOServiceGetMatchingService, (uint32_t, void *));
    SYM(void *, IORegistryEntryCreateCFProperty, (uint32_t, void *, void *, uint32_t));
    SYM(void *, CFStringCreateWithCString, (void *, const char *, uint32_t));
    SYM(unsigned char, CFNumberGetValue, (void *, int, void *));
    SYM(void, CFRelease, (void *));
    SYM(void, _OSThermalNotificationSetLevelForBehavior, (int, int));
    SYM(int, _OSThermalNotificationLevelForBehavior, (int));
    SYM(uint32_t, notify_post, (const char *));

    uint32_t battery = IOServiceGetMatchingService(0, IOServiceMatching("AppleARMPMUCharger"));
    if (!battery) return 1;
    void *key = CFStringCreateWithCString(0, "Temperature", 0x08000100);
    int checks = 0;     /* every 2 s in the first minute, while the other services start */
    for (int level = -1;; sleep(checks++ < 30 ? 2 : 30)) {
        int temp = 0, now;
        if (level >= 0 && (_OSThermalNotificationLevelForBehavior(10) != READY || _OSThermalNotificationLevelForBehavior(0) != level
                           || _OSThermalNotificationLevelForBehavior(5) != NO_LIGHT)) return 1;
        void *n = IORegistryEntryCreateCFProperty(battery, key, 0, 0);
        if (!n) continue;
        unsigned char ok = CFNumberGetValue(n, 9 /* kCFNumberIntType */, &temp);
        CFRelease(n);
        if (!ok) continue;
        now = temp >= HOT ? NO_LIGHT : temp < COOL || level < 0 ? 0 : level;
        if (now == level) continue;
        _OSThermalNotificationSetLevelForBehavior(now, 0);
        /* The others are the levels at which iOS 6 acts: 8 closes apps, 9 locks the screen with the temperature
         * warning. A limit of 0 means always, so they are set out of reach; only 5, no light, is used.
         * 8 comes last, because setting it also marks the table as valid. */
        for (int i = 0; level < 0 && i < 9; i++) {
            static const signed char behavior[9] = {1, 2, 3, 4, 5, 6, 7, 9, 8};
            _OSThermalNotificationSetLevelForBehavior(behavior[i] == 5 ? NO_LIGHT : NEVER, behavior[i]);
        }
        notify_post("com.apple.system.thermalstatus");
        level = now;
    }
}
