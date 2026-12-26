/* See ../darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_NLIST_H
#define N0IR_NLIST_H
#include <stdint.h>

struct nlist {
    union {
        uint32_t n_strx;
    } n_un;

    uint8_t n_type, n_sect;
    int16_t n_desc;
    uint32_t n_value;
};
#endif
