/* n0ir_tweaks: the library SpringBoard, every app and every service is started with when the jailbreak is on. It loads Cydia Substrate,
 * unless the iPod was started with `n0ir boot --no-tweaks`, which adds a word to the kernel's boot arguments.
 *
 * dyld kills a program whose inserted library is missing. Were Substrate inserted directly, removing its package in
 * Cydia would leave an iPod on which nothing starts. This file belongs to no package, and without Substrate it does nothing.
 * Build: tools/build_ios6_helpers.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <dirent.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysctl.h>
#include <unistd.h>

#ifndef NO_TWEAKS
#define NO_TWEAKS "n0ir_no_tweaks=1"        /* also in n0ir/images.py */
#endif

/* Whether this program uses a framework that the filter names: com.apple.GeoServices is GeoServices.framework/GeoServices.
 * Substrate itself decides exactly; this only has to notice every program it could matter to. */
static int uses(const char *text) {
    for (uint32_t i = 0, n = _dyld_image_count(); i < n; i++) {
        char id[128];
        const char *image = _dyld_get_image_name(i), *name = image ? strrchr(image, '/') : 0;
        if (!name || !strstr(image, ".framework/")) continue;
        snprintf(id, sizeof id, "com.apple.%s", name + 1);
        if (strcasestr(text, id)) return 1;
    }
    return 0;
}

/* Whether a tweak asks for this service: its filter names the program, or a framework that it uses. */
static int wanted(const char *program) {
    static const char folder[] = "/Library/MobileSubstrate/DynamicLibraries";
    static char text[16384];
    DIR *d = opendir(folder);
    struct dirent *e;
    int found = 0;
    while (d && !found && (e = readdir(d))) {
        char path[1200];
        const char *dot = strrchr(e->d_name, '.');
        if (!dot || strcmp(dot, ".plist")) continue;
        snprintf(path, sizeof path, "%s/%s", folder, e->d_name);
        int fd = open(path, O_RDONLY), n = fd < 0 ? -1 : (int)read(fd, text, sizeof text - 1);
        if (fd >= 0) close(fd);
        for (int i = 0; i < n; i++) if (!text[i]) text[i] = 1;      /* binary plists contain zeros */
        if (n < 0) continue;
        text[n] = 0;
        found = strstr(text, program) != 0 || uses(text);
    }
    if (d) closedir(d);
    return found;
}

__attribute__((constructor)) static void start(void) {
    static const char substrate[] = "/Library/MobileSubstrate/MobileSubstrate.dylib";
    char args[1024], path[1024] = "";
    size_t size = sizeof args - 1;
    uint32_t room = sizeof path;
    _NSGetExecutablePath(path, &room);
    const char *slash = strrchr(path, '/'), *program = slash ? slash + 1 : path;
    if (!strcmp(program, "n0ir_ui")) return;        /* becomes backboardd, which needs the library */
    int off = 0;
    if (!sysctlbyname("kern.bootargs", args, &size, 0, 0)) {
        args[size] = 0;
        off = strstr(args, NO_TWEAKS) != 0;
    }
    /* /etc/launchd.conf gives this library to every service. Most have no tweak: leave them, and what they start, alone.
     * The 64-bit shader compiler could not even start with it. */
    if (!strstr(path, ".app/") && (off || !*program || !wanted(program))) {
        unsetenv("DYLD_INSERT_LIBRARIES");
        return;
    }
    if (!off && !access(substrate, F_OK)) dlopen(substrate, RTLD_LAZY);
}
