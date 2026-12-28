/* iPod7,1: N102AP, A8 (T7000). The values our shared programs need; tools/README.md explains each one. */
#pragma once

/* its kernel's own */
#define PROGRAM_PAGE_SIZE 0x4000u

#define CPU_SPEED_CONTROLLER "AppleT7000CLPC"

/* AppleBCMWLANCore, BCM4345 */
#define WIFI_FILE_SIZE    uint32_t
#define WIFI_REQUEST_SIZE 0x1c

/* the charger driver reports it */
#define BATTERY_TEMPERATURE "battery_charger.h"
