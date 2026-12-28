/* iPhone6,1: N51AP, A7 (S5L8960X). The values our shared programs need; tools/README.md explains each one. */
#pragma once

/* through the boot-args in its profile */
#define PROGRAM_PAGE_SIZE 0x1000u

#define CPU_SPEED_CONTROLLER "AppleS5L8960XCLPC"

/* AppleBCMWLANCoreLegacy, BCM43342 */
#define WIFI_FILE_SIZE    uint64_t
#define WIFI_REQUEST_SIZE 0x30

/* the charger driver does not report it */
#define BATTERY_TEMPERATURE "battery_sensor.h"
