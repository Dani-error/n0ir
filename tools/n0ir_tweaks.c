/* n0ir_tweaks: the library SpringBoard and every app is started with when the jailbreak is on. It loads Cydia Substrate.
 *
 * dyld kills a program whose inserted library is missing. Were Substrate inserted directly, removing its package in
 * Cydia would leave an iPod on which nothing starts. This file belongs to no package, and without Substrate it does nothing.
 * Build: tools/build_ios6_helpers.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <dlfcn.h>
#include <unistd.h>

__attribute__((constructor)) static void start(void) {
    static const char substrate[] = "/Library/MobileSubstrate/MobileSubstrate.dylib";
    if (!access(substrate, F_OK)) dlopen(substrate, RTLD_LAZY);
}
