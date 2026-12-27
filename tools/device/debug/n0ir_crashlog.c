/* n0ir_crashlog: write registers, the call stack and the loaded images when the process gets a fatal signal or exits.
 *
 * To be inserted into a process of iOS 6. The output has the format of n0ir_stackshot ("bt:" and " img load=") and goes
 * to /var/mobile/Library/Logs/sb.crash.
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#include <mach-o/dyld.h>
#include <signal.h>
#include <stdlib.h>

#define MAX_DEPTH 48

static int (*real_sigaction)(int, const struct sigaction *, struct sigaction *);
static volatile int busy;

#define LOG(...)                                                                                                       \
    do {                                                                                                               \
        int length = snprintf(line, sizeof line, __VA_ARGS__);                                                         \
        write(file, line, length < (int)sizeof line ? length : (int)sizeof line - 1);                                  \
    } while (0)

static void dump(const char *why, int signal, u32 address, u32 *r) {
    char line[400];
    int file = open("/var/mobile/Library/Logs/sb.crash", O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (file < 0) {
        return;
    }
    LOG("@@@ pid %d %s sig=%d addr=%08x\n", getpid(), why, signal, address);
    if (r) {
        for (int i = 0; i < 17; i++) {
            LOG(" r%d=%08x", i, r[i]);
        }
        LOG("\n  bt: %08x %08x", r[15], r[14]);
    } else {
        LOG("  bt:");
    }

    /* r7 points to the caller's r7 and the return address, and so on. */
    u32 frame = r ? r[7] : (u32)__builtin_frame_address(0);
    for (int depth = 0; depth < MAX_DEPTH && frame && !(frame & 3); depth++) {
        u32 saved[2], size = 0;
        if (vm_read_overwrite(mach_task_self_, frame, 8, saved, &size) || !saved[1]) {
            break;
        }
        LOG(" %08x", saved[1]);
        if (saved[0] <= frame) {
            break;
        }
        frame = saved[0];
    }
    LOG("\n");
    for (u32 i = 0; i < _dyld_image_count(); i++) {
        LOG(" img load=%08x slide=00000000 %s\n", (u32)_dyld_get_image_header(i), _dyld_get_image_name(i));
    }
    close(file);
}

static void on_signal(int signal, siginfo_t *info, void *context) {
    if (!busy) {
        busy = 1;
        u32 *machine = (u32 *)((u32 *)context)[7];                                        /* uc_mcontext */
        dump("signal", signal, info ? (u32)info->si_addr : 0, machine ? machine + 3 : 0); /* r0 follows 3 words */
    }
    struct sigaction standard = {0};
    real_sigaction(signal, &standard, 0); /* the default action, once this returns */
}

static void on_exit(void) {
    if (!busy) {
        busy = 1;
        dump("exit()", 0, 0, 0);
    }
}

__attribute__((constructor)) static void init(void) {
    real_sigaction = dlsym(RTLD_DEFAULT, "sigaction");
    if (!real_sigaction) {
        return;
    }
    static const int signals[] = {SIGILL, SIGTRAP, SIGABRT, SIGFPE, SIGBUS, SIGSEGV, SIGSYS, SIGTERM};
    struct sigaction action = {.sa_sigaction = on_signal, .sa_flags = SA_SIGINFO};
    for (int i = 0; i < 8; i++) {
        real_sigaction(signals[i], &action, 0);
    }
    atexit(on_exit);
}
