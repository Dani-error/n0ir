/* See ../darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_DYLD_H
#define N0IR_DYLD_H
#include "loader.h"
uint32_t _dyld_image_count(void);
const char *_dyld_get_image_name(uint32_t);
const struct mach_header *_dyld_get_image_header(uint32_t);
intptr_t _dyld_get_image_vmaddr_slide(uint32_t);
void _dyld_register_func_for_add_image(void (*)(const struct mach_header *, intptr_t));
int _NSGetExecutablePath(char *, uint32_t *);
#endif
