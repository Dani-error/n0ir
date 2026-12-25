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
#include <mach-o/loader.h>
#include <mach-o/nlist.h>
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

/* Substrate asks CoreFoundation for every bundle that a tweak's filter names. For one that is not loaded, CoreFoundation
 * looks at all few hundred loaded images on disk again, each time: seconds in SpringBoard and lsd while the iPod starts.
 * After the first such miss we know every loaded bundle, and only look at images that were loaded since. */
typedef const void *Ref;
static struct {
    Ref (*find)(Ref), (*all)(void), (*identifier)(Ref), (*url)(Ref, const uint8_t *, long, unsigned char), (*create)(Ref, Ref);
    long (*count)(Ref);
    Ref (*at)(Ref, long), (*set)(Ref, long, const void *);
    void (*add)(Ref, Ref), (*release)(Ref);
    unsigned char (*has)(Ref, Ref);
} cf;
static Ref known;
static uint32_t seen;

static void remember(Ref bundle) {
    Ref id = bundle ? cf.identifier(bundle) : 0;
    if (id) cf.add(known, id);
}

static Ref find_bundle(Ref id) {
    uint32_t n = _dyld_image_count();
    if (!id) return 0;
    if (!known) {
        Ref bundle = cf.find(id), list = bundle ? 0 : cf.all();
        if (!list) return bundle;
        known = cf.set(0, 0, dlsym(RTLD_DEFAULT, "kCFTypeSetCallBacks"));
        for (long i = 0, c = cf.count(list); i < c; i++) remember(cf.at(list, i));
        seen = n;
        return 0;
    }
    for (; seen < n; seen++) {
        const char *image = _dyld_get_image_name(seen), *end = 0;
        static const char *kinds[] = { ".framework/", ".bundle/", ".app/" };
        for (int k = 0; image && !end && k < 3; k++) if ((end = strstr(image, kinds[k]))) end += strlen(kinds[k]) - 1;
        Ref url = end ? cf.url(0, (const uint8_t *)image, end - image, 1) : 0;
        if (!url) continue;
        remember(cf.create(0, url));                /* kept, as CoreFoundation itself keeps them */
        cf.release(url);
    }
    seen = n;
    return cf.has(known, id) ? cf.find(id) : 0;
}

/* Called for every image after its symbols are bound and before its code runs: gives Substrate's loader our search. */
static void loaded(const struct mach_header *mh, intptr_t slide) {
    const char *end = "/SubstrateLoader.dylib";
    const struct load_command *lc = (const void *)(mh + 1);
    const struct symtab_command *st = 0;
    const struct dysymtab_command *dt = 0;
    Dl_info at;
    const char *name = dladdr(mh, &at) ? at.dli_fname : 0;
    uintptr_t link = 0;
    if (!name || strlen(name) < strlen(end) || strcmp(name + strlen(name) - strlen(end), end)) return;
    for (uint32_t i = 0; i < mh->ncmds; i++, lc = (const void *)((const char *)lc + lc->cmdsize)) {
        const struct segment_command *g = (const void *)lc;
        if (lc->cmd == LC_SYMTAB) st = (const void *)lc;
        if (lc->cmd == LC_DYSYMTAB) dt = (const void *)lc;
        if (lc->cmd == LC_SEGMENT && !strcmp(g->segname, "__LINKEDIT")) link = g->vmaddr + slide - g->fileoff;
    }
    if (!st || !dt || !link) return;
    struct { void *to; const char *symbol; } need[] = {
        { &cf.find, "CFBundleGetBundleWithIdentifier" }, { &cf.all, "CFBundleGetAllBundles" }, { &cf.identifier, "CFBundleGetIdentifier" },
        { &cf.url, "CFURLCreateFromFileSystemRepresentation" }, { &cf.create, "CFBundleCreate" }, { &cf.count, "CFArrayGetCount" },
        { &cf.at, "CFArrayGetValueAtIndex" }, { &cf.set, "CFSetCreateMutable" }, { &cf.add, "CFSetAddValue" },
        { &cf.has, "CFSetContainsValue" }, { &cf.release, "CFRelease" } };
    for (unsigned i = 0; i < sizeof need / sizeof *need; i++)
        if (!(*(void **)need[i].to = dlsym(RTLD_DEFAULT, need[i].symbol))) return;
    const struct nlist *symbols = (const void *)(link + st->symoff);
    const uint32_t *indirect = (const void *)(link + dt->indirectsymoff);
    lc = (const void *)(mh + 1);
    for (uint32_t i = 0; i < mh->ncmds; i++, lc = (const void *)((const char *)lc + lc->cmdsize)) {
        const struct segment_command *g = (const void *)lc;
        const struct section *s = (const void *)(g + 1);
        if (lc->cmd != LC_SEGMENT || strcmp(g->segname, "__DATA")) continue;
        for (uint32_t k = 0; k < g->nsects; k++, s++) {
            unsigned type = s->flags & SECTION_TYPE;
            if (type != S_LAZY_SYMBOL_POINTERS && type != S_NON_LAZY_SYMBOL_POINTERS) continue;
            for (uint32_t j = 0; j < s->size / 4; j++) {
                uint32_t which = indirect[s->reserved1 + j];
                if (which >= st->nsyms) continue;           /* local or absolute */
                if (!strcmp((const char *)link + st->stroff + symbols[which].n_un.n_strx, "_CFBundleGetBundleWithIdentifier"))
                    ((void **)(s->addr + slide))[j] = (void *)find_bundle;
            }
        }
    }
}

/* iOS keeps the icons it drew, themed ones too, and nothing tells it that tweaks were switched off or on since. lsd draws
 * them and SpringBoard shows them: whichever starts first with another setting than last time throws them away. */
static void fresh_icons(int tweaks) {
#define CACHES "/var/mobile/Library/Caches/"
    static const char icons[] = CACHES "com.apple.IconsCache", old[] = CACHES "com.n0ir.old-icons", last[] = CACHES "com.n0ir.tweaks";
    char was = 0, now = tweaks ? '1' : '0';
    int fd = open(last, O_RDONLY);
    if (fd >= 0) { read(fd, &was, 1); close(fd); }
    if (was == now) return;
    for (int turn = 0; turn < 2; turn++) {                  /* leftovers of a start that was cut short, then today's */
        DIR *d = opendir(old);
        struct dirent *e;
        while (d && (e = readdir(d))) {
            char path[1200];
            if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
            snprintf(path, sizeof path, "%s/%s", old, e->d_name);
            unlink(path);
        }
        if (d) closedir(d);
        rmdir(old);
        if (!turn && rename(icons, old)) break;             /* in one step: the other one may be reading it */
    }
    fd = open(last, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) { write(fd, &now, 1); close(fd); }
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
    if (!strcmp(program, "SpringBoard") || !strcmp(program, "lsd")) fresh_icons(!off && !access(substrate, F_OK));
    /* /etc/launchd.conf gives this library to every service. Most have no tweak: leave them, and what they start, alone.
     * The 64-bit shader compiler could not even start with it. */
    if (!strstr(path, ".app/") && (off || !*program || !wanted(program))) {
        unsetenv("DYLD_INSERT_LIBRARIES");
        return;
    }
    if (off || access(substrate, F_OK)) return;
    _dyld_register_func_for_add_image(loaded);
    dlopen(substrate, RTLD_LAZY);
}
