/* See ../darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_DIGEST_H
#define N0IR_DIGEST_H
#include <stdint.h>
unsigned char *CC_SHA1(const void *, uint32_t, unsigned char *), *CC_SHA256(const void *, uint32_t, unsigned char *);
#endif
