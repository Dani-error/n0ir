/* The battery's temperature from the power chip's sensor "PMU tbat", for n0ir_thermal.c. For models whose charger driver
 * has no Temperature. iOS 6 hands the sensors out through backboardd (IOHIDEventSystem).
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <string.h>

#define TEMPERATURE 15 /* kIOHIDEventTypeTemperature */

static void *battery;
static void *(*battery_event)(void *, int64_t, int32_t, int64_t);
static float (*battery_value)(void *, uint32_t);
static void (*battery_release)(void *);

static int battery_open(void) {
    FIND(void *, IOHIDEventSystemClientCreate, (void *));
    FIND(void *, IOHIDEventSystemClientCopyServices, (void *));
    FIND(void *, IOHIDServiceClientCopyProperty, (void *, void *));
    FIND(void *, IOHIDServiceClientCopyEvent, (void *, int64_t, int32_t, int64_t));
    FIND(float, IOHIDEventGetFloatValue, (void *, uint32_t));
    FIND(long, CFArrayGetCount, (void *));
    FIND(void *, CFArrayGetValueAtIndex, (void *, long));
    FIND(void *, CFStringCreateWithCString, (void *, const char *, uint32_t));
    FIND(unsigned char, CFStringGetCString, (void *, char *, long, uint32_t));
    FIND(void, CFRelease, (void *));
    battery_event = IOHIDServiceClientCopyEvent;
    battery_value = IOHIDEventGetFloatValue;
    battery_release = CFRelease;

    /* The client and the list stay: the sensor belongs to them. */
    void *client = IOHIDEventSystemClientCreate(0);
    void *sensors = client ? IOHIDEventSystemClientCopyServices(client) : 0;
    void *key = CFStringCreateWithCString(0, "Product", 0x08000100);
    for (long i = 0; sensors && !battery && i < CFArrayGetCount(sensors); i++) {
        void *sensor = CFArrayGetValueAtIndex(sensors, i);
        void *product = IOHIDServiceClientCopyProperty(sensor, key);
        char name[32] = "";
        if (product) {
            CFStringGetCString(product, name, sizeof name, 0x08000100);
            CFRelease(product);
        }
        if (!strcmp(name, "PMU tbat")) {
            battery = sensor;
        }
    }
    return !battery;
}

/* In 0.01 C. Below 0: the connection is lost, as when backboardd restarts. It does not come back by itself. */
static int battery_read(int *temperature) {
    void *event = battery_event(battery, TEMPERATURE, 0, 0);
    if (!event) {
        return -1;
    }
    *temperature = (int)(battery_value(event, TEMPERATURE << 16) * 100);
    battery_release(event);
    return 0;
}
