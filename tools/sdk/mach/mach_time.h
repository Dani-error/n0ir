/* See ../darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_MACH_TIME_H
#define N0IR_MACH_TIME_H
#include <stdint.h>

typedef struct mach_timebase_info {
    uint32_t numer, denom;
} *mach_timebase_info_t, mach_timebase_info_data_t;

uint64_t mach_absolute_time(void);
int mach_timebase_info(mach_timebase_info_t);
#endif
