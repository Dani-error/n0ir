/* n0ir_prof: sampling profiler for one iOS 6 process.
 * usage: n0ir_prof <pid> <samples> <max seconds>
 * Every ~10 ms, prints one "bt: pc lr ret ret..." line per RUNNING thread, until enough samples were
 * taken or the time is up. Idle threads cost nothing, so it can wait for the UI to get busy.
 * A "# t=<s> n=<samples>" line follows each second that had samples. Symbolicate offline together with
 * the " img load=" lines of n0ir_stackshot. Build: tools/scripts/build_ipod.sh */
typedef unsigned int u32; typedef unsigned long ulong; typedef unsigned long long u64;
extern void *dlsym(void *, const char *); extern long write(int, const void *, ulong); extern u32 mach_task_self_;
extern int task_for_pid(u32, int, u32 *); extern int vm_read_overwrite(u32, u32, u32, void *, u32 *);
extern int thread_get_state(u32, int, u32 *, u32 *); extern unsigned usleep(unsigned);
static int num(const char *s) { int v = 0; while (*s >= '0' && *s <= '9') v = v * 10 + *s++ - '0'; return v; }
static char out[65536]; static int on;
static void flush(void) { int o = 0; while (o < on) { long w = write(1, out + o, on - o); if (w <= 0) break; o += w; } on = 0; }
static void ch(char c) { out[on++] = c; if (on == sizeof out) flush(); }
static void str(const char *s) { while (*s) ch(*s++); }
static void hex(u32 v) { for (int i = 28; i >= 0; i -= 4) ch("0123456789abcdef"[(v >> i) & 15]); }
int main(int argc, char **argv) {
    if (argc < 4) { str("usage: n0ir_prof <pid> <samples> <max seconds>\n"); flush(); return 2; }
    int (*threads)(u32, u32 **, u32 *) = dlsym((void *)-2, "task_threads"), (*info)(u32, int, u32 *, u32 *) = dlsym((void *)-2, "thread_info");
    int (*pd)(u32, u32) = dlsym((void *)-2, "mach_port_deallocate"), (*vd)(u32, u32, u32) = dlsym((void *)-2, "vm_deallocate");
    u64 (*now)(void) = dlsym((void *)-2, "mach_absolute_time"); u32 task;
    if (!threads || !info || !pd || !vd || !now) { str("missing symbols\n"); flush(); return 1; }
    if (task_for_pid(mach_task_self_, num(argv[1]), &task)) { str("no such task\n"); flush(); return 1; }
    int want = num(argv[2]), got = 0, lastgot = 0; u32 secs = 0, limit = num(argv[3]); u64 next = now() + 24000000;
    while (got < want && secs < limit) {
        u32 *l, n = 0; if (threads(task, &l, &n)) { str("task ended\n"); break; }
        for (u32 k = 0; k < n; k++) {
            u32 in[10], c = 10, r[17], rc = 17;
            if (!info(l[k], 3, in, &c) && in[6] == 1 && !thread_get_state(l[k], 1, r, &rc)) {
                got++; str("bt: "); hex(r[15]); ch(' '); hex(r[14]); u32 fp = r[7];
                for (int d = 0; d < 24 && fp && !(fp & 3); d++) { u32 f[2], g = 0;
                    if (vm_read_overwrite(task, fp, 8, f, &g) || !f[1]) break; ch(' '); hex(f[1]); if (f[0] <= fp) break; fp = f[0]; }
                ch('\n');
            }
            pd(mach_task_self_, l[k]);
        }
        vd(mach_task_self_, (u32)l, n * 4);
        if (now() >= next) { next += 24000000; secs++; if (got != lastgot) { str("# t="); hex(secs); str(" n="); hex(got - lastgot); ch('\n'); lastgot = got; flush(); } }
        usleep(10000);
    }
    flush(); return 0;
}
