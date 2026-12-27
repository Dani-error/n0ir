/* n0ir_prof: sampling profiler for one iOS 6 process.
 * usage: n0ir_prof <pid> <samples> <max seconds>
 *
 * Every ~10 ms it prints one "bt: pc lr ret ret..." line per RUNNING thread, until enough samples were taken or the
 * time is up. Idle threads cost nothing, so it can wait for the UI to get busy. A "# t=<s> n=<samples>" line follows
 * each second that had samples. Symbolicate offline together with the " img load=" lines of n0ir_stackshot.
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#define THREAD_BASIC_INFO 3
#define RUN_STATE         6 /* its place in that information; 1 = running */
#define ARM_THREAD_STATE  1
#define ONE_SECOND        24000000 /* the clock runs at 24 MHz */
#define MAX_DEPTH         24

static int number(const char *s) {
    int value = 0;
    while (*s >= '0' && *s <= '9') {
        value = value * 10 + *s++ - '0';
    }
    return value;
}

/* Everything is collected here first, to disturb the process as little as possible. */
static char out[65536];
static int on;

static void flush(void) {
    int done = 0;
    while (done < on) {
        long n = write(1, out + done, on - done);
        if (n <= 0) {
            break;
        }
        done += n;
    }
    on = 0;
}

static void put_char(char c) {
    out[on++] = c;
    if (on == sizeof out) {
        flush();
    }
}

static void put(const char *s) {
    while (*s) {
        put_char(*s++);
    }
}

static void put_hex(u32 value) {
    for (int shift = 28; shift >= 0; shift -= 4) {
        put_char("0123456789abcdef"[(value >> shift) & 15]);
    }
}

int main(int argc, char **argv) {
    if (argc < 4) {
        put("usage: n0ir_prof <pid> <samples> <max seconds>\n");
        flush();
        return 2;
    }

    int (*task_threads)(u32, u32 **, u32 *) = dlsym(RTLD_DEFAULT, "task_threads");
    int (*thread_info)(u32, int, u32 *, u32 *) = dlsym(RTLD_DEFAULT, "thread_info");
    int (*mach_port_deallocate)(u32, u32) = dlsym(RTLD_DEFAULT, "mach_port_deallocate");
    int (*vm_deallocate)(u32, u32, u32) = dlsym(RTLD_DEFAULT, "vm_deallocate");
    u64 (*now)(void) = dlsym(RTLD_DEFAULT, "mach_absolute_time");
    u32 task;
    if (!task_threads || !thread_info || !mach_port_deallocate || !vm_deallocate || !now) {
        put("missing symbols\n");
        flush();
        return 1;
    }
    if (task_for_pid(mach_task_self_, number(argv[1]), &task)) {
        put("no such task\n");
        flush();
        return 1;
    }

    int wanted = number(argv[2]), got = 0, got_before = 0;
    u32 seconds = 0, limit = number(argv[3]);
    u64 next = now() + ONE_SECOND;
    while (got < wanted && seconds < limit) {
        u32 *threads, count = 0;
        if (task_threads(task, &threads, &count)) {
            put("task ended\n");
            break;
        }
        for (u32 i = 0; i < count; i++) {
            u32 info[10], info_count = 10;
            u32 r[17], r_count = 17;
            if (!thread_info(threads[i], THREAD_BASIC_INFO, info, &info_count) && info[RUN_STATE] == 1 &&
                !thread_get_state(threads[i], ARM_THREAD_STATE, r, &r_count)) {
                got++;
                put("bt: ");
                put_hex(r[15]);
                put_char(' ');
                put_hex(r[14]);
                /* r7 points to the caller's r7 and the return address, and so on. */
                u32 frame = r[7];
                for (int depth = 0; depth < MAX_DEPTH && frame && !(frame & 3); depth++) {
                    u32 saved[2], size = 0;
                    if (vm_read_overwrite(task, frame, 8, saved, &size) || !saved[1]) {
                        break;
                    }
                    put_char(' ');
                    put_hex(saved[1]);
                    if (saved[0] <= frame) {
                        break;
                    }
                    frame = saved[0];
                }
                put_char('\n');
            }
            mach_port_deallocate(mach_task_self_, threads[i]);
        }
        vm_deallocate(mach_task_self_, (u32)threads, count * 4);

        if (now() >= next) {
            next += ONE_SECOND;
            seconds++;
            if (got != got_before) {
                put("# t=");
                put_hex(seconds);
                put(" n=");
                put_hex(got - got_before);
                put_char('\n');
                got_before = got;
                flush();
            }
        }
        usleep(10000);
    }
    flush();
    return 0;
}
