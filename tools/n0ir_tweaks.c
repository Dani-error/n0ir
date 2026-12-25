/* n0ir_tweaks: the library SpringBoard and every app is started with when the jailbreak is on. It loads Cydia Substrate,
 * unless the iPod was started with `n0ir boot --no-tweaks`, which adds a word to the kernel's boot arguments.
 *
 * dyld kills a program whose inserted library is missing. Were Substrate inserted directly, removing its package in
 * Cydia would leave an iPod on which nothing starts. This file belongs to no package, and without Substrate it does nothing.
 * Build: tools/build_ios6_helpers.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <dlfcn.h>
#include <string.h>
#include <sys/sysctl.h>
#include <unistd.h>

#ifndef NO_TWEAKS
#define NO_TWEAKS "n0ir_no_tweaks=1"        /* also in n0ir/images.py */
#endif

__attribute__((constructor)) static void start(void) {
    static const char substrate[] = "/Library/MobileSubstrate/MobileSubstrate.dylib";
    char args[1024];
    size_t size = sizeof args - 1;
    if (!sysctlbyname("kern.bootargs", args, &size, 0, 0)) {
        args[size] = 0;
        if (strstr(args, NO_TWEAKS)) return;
    }
    if (!access(substrate, F_OK)) dlopen(substrate, RTLD_LAZY);
}
