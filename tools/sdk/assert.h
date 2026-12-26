/* See darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#include "darwin.h"
#undef assert
#ifdef NDEBUG
#define assert(e) ((void)0)
#else
#define assert(e) (__builtin_expect(!(e), 0) ? __assert_rtn(__func__, __FILE__, __LINE__, #e) : (void)0)
#endif
#define static_assert _Static_assert
