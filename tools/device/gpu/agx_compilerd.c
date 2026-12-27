/* n0ir - iOS 6 on 64-bit iOS devices. SPDX-License-Identifier: GPL-2.0-or-later
 * Assisted-by: Claude Code
 *
 * agx_compilerd: arm64 stand-in for iOS 10's AGXCompilerService.xpc.
 * The A8 GL driver sends its shaders to that XPC service, which iOS 6's launchd cannot start.
 * This does the same four calls into Apple's AGXCompilerCore, but listens on a Unix socket; the
 * 32-bit end is in n0ir_gpucompat.c. Runs in a chroot holding iOS 10's dyld and arm64 shared cache
 * (kernel patch chroot_shared_region): n0ir_chroot /private/var/n0ir64 /usr/libexec/agx_compilerd
 *
 * request: magic, architecture, state length, bitcode length, state, bitcode
 * reply:   magic, ok, length, data   (Apple calls the XPC key for `ok` "error", but 1 means success) */
#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

#define CORE     "/System/Library/PrivateFrameworks/AGXCompilerCore.framework/AGXCompilerCore"
#define SOCK     "/run/agx.sock"
#define MAGIC    0x43584741u /* 'AGXC' */
#define MAX_BLOB (32u << 20)

static void *(*create)(const void *opts, size_t len, uint32_t arch);
static void (*destroy)(void *);
static int (*build)(void *, const void *state, size_t, const void *code, size_t, uint32_t arch, void **reply,
                    size_t *len);
static void (*release)(void *);

static int all(int fd, void *buf, size_t n, int out) {
    for (char *p = buf; n;) {
        ssize_t r = out ? write(fd, p, n) : read(fd, p, n);
        if (r < 0 && errno == EINTR) {
            continue;
        }
        if (r <= 0) {
            return -1;
        }
        p += r;
        n -= (size_t)r;
    }
    return 0;
}

static int serve(int fd) {
    static void *ctx;
    static uint32_t ctx_arch;
    uint32_t h[4];
    if (all(fd, h, sizeof h, 0) || h[0] != MAGIC || h[2] > MAX_BLOB || h[3] > MAX_BLOB) {
        return -1;
    }
    char *state = malloc(h[2] + 1), *code = malloc(h[3] + 1);
    int rc = -1;
    if (state && code && !all(fd, state, h[2], 0) && !all(fd, code, h[3], 0)) {
        if (!ctx || ctx_arch != h[1]) {
            if (ctx) {
                destroy(ctx);
            }
            ctx = create(NULL, 0, h[1]);
            ctx_arch = h[1];
        }
        void *reply = NULL;
        size_t len = 0;
        int ok = 0;
        if (ctx) {
            alarm(60); /* a hung compiler must not hang the UI: die, launchd starts a new one */
            ok = build(ctx, state, h[2], code, h[3], h[1], &reply, &len) & 0xff;
            alarm(0);
        }
        if (len > MAX_BLOB || !reply) {
            len = 0;
        }
        fprintf(stderr, "agx_compilerd: arch %u state %u bitcode %u -> %s, %zu bytes\n", h[1], h[2], h[3],
                ok ? "ok" : "FAILED", len);
        uint32_t r[3] = {MAGIC, (uint32_t)ok, (uint32_t)len};
        rc = all(fd, r, sizeof r, 1) || all(fd, reply, len, 1) ? -1 : 0;
        if (ctx) {
            release(ctx);
        }
    }
    free(state);
    free(code);
    return rc;
}

int main(void) {
    signal(SIGPIPE, SIG_IGN);
    void *h = dlopen(CORE, RTLD_NOW);
    if (!h) {
        fprintf(stderr, "agx_compilerd: %s\n", dlerror());
        return 1;
    }
    create = dlsym(h, "GLCompilerCreate");
    destroy = dlsym(h, "GLCompilerDelete");
    build = dlsym(h, "GLCompilerBuildRequest");
    release = dlsym(h, "GLCompilerReleaseReply");
    if (!create || !destroy || !build || !release) {
        fprintf(stderr, "agx_compilerd: compiler entry points missing\n");
        return 1;
    }
    struct sockaddr_un a = {.sun_family = AF_UNIX, .sun_path = SOCK};
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    mkdir("/run", 0755);
    unlink(SOCK);
    if (s < 0 || bind(s, (struct sockaddr *)&a, sizeof a) || chmod(SOCK, 0666) || listen(s, 16)) {
        perror("agx_compilerd: socket");
        return 1;
    }
    if (getuid() == 0 && (setgid(501) || setuid(501))) {
        perror("agx_compilerd: setuid");
        return 1;
    }
    fprintf(stderr, "agx_compilerd: ready\n");
    for (;;) {
        int c = accept(s, NULL, NULL);
        if (c < 0) {
            if (errno == EINTR) {
                continue;
            }
            perror("agx_compilerd: accept");
            return 1;
        }
        struct timeval t = {10, 0}; /* one client at a time: do not let a stuck one block the rest */
        setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t);
        setsockopt(c, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t);
        serve(c);
        close(c);
    }
}
