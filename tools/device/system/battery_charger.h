/* The battery's temperature from the charger driver, for n0ir_thermal.c.
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

static uint32_t battery;
static void *battery_key;
static void *(*battery_property)(uint32_t, void *, void *, uint32_t);
static unsigned char (*battery_number)(void *, int, void *);
static void (*battery_release)(void *);

static int battery_open(void) {
    FIND(void *, IOServiceMatching, (const char *));
    FIND(uint32_t, IOServiceGetMatchingService, (uint32_t, void *));
    FIND(void *, IORegistryEntryCreateCFProperty, (uint32_t, void *, void *, uint32_t));
    FIND(void *, CFStringCreateWithCString, (void *, const char *, uint32_t));
    FIND(unsigned char, CFNumberGetValue, (void *, int, void *));
    FIND(void, CFRelease, (void *));
    battery_property = IORegistryEntryCreateCFProperty;
    battery_number = CFNumberGetValue;
    battery_release = CFRelease;
    battery = IOServiceGetMatchingService(0, IOServiceMatching("AppleARMPMUCharger"));
    battery_key = CFStringCreateWithCString(0, "Temperature", 0x08000100);
    return !battery;
}

/* In 0.01 C. Above 0: no reading this time. */
static int battery_read(int *temperature) {
    void *n = battery_property(battery, battery_key, 0, 0);
    if (!n) {
        return 1;
    }
    unsigned char ok = battery_number(n, 9 /* kCFNumberIntType */, temperature);
    battery_release(n);
    return !ok;
}
