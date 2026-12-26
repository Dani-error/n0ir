/*
 * n0ir_stackshot.c -- tiny armv7 thread-stack sampler for the iOS 6 userland.
 *
 * The stripped iOS 6 overlay has no working ReportCrash / sample / spindump, so
 * when backboardd or SpringBoard hang silently we cannot see where. This reads a
 * target pid's threads with task_for_pid + thread_get_state and prints each
 * thread's pc/lr/sp/r7/cpsr, plus the target's main-image + dyld load addresses
 * (from its dyld_all_image_infos, read with vm_read_overwrite) so the raw PCs can
 * be symbolicated offline against the shared cache and the main binary.
 *
 * Built -arch armv7 -marm against a minimal libSystem .tbd, linked with -e _main and
 * signed with task_for_pid-allow; runs as root with AMFI disabled. Also walks each
 * thread's r7 frame chain ("bt:") and lists every image. No libc beyond write(); all formatting here.
 *
 * usage:  n0ir_stackshot <pid>
 */

typedef unsigned int u32;
typedef unsigned long ulong;
typedef unsigned long long u64;

/* --- mach externs (added to the .tbd; resolved by iOS 6 libSystem at runtime) */
extern u32 mach_task_self_; /* data: our task port      */
extern int task_for_pid(u32 target, int pid, u32 *t);
extern int task_threads(u32 task, u32 **list, u32 *count);
extern int thread_get_state(u32 thr, int flavor, u32 *state, u32 *count);
extern int task_info(u32 task, int flavor, u32 *info, u32 *count);
extern int vm_read_overwrite(u32 task, u32 addr, u32 size, void *data, u32 *outsz);
extern int vm_deallocate(u32 task, u32 addr, u32 size);
extern long write(int fd, const void *buf, ulong n);
extern ulong strlen(const char *s);

#define ARM_THREAD_STATE       1
#define ARM_THREAD_STATE_COUNT 17 /* r[0..12], sp, lr, pc, cpsr           */
#define TASK_DYLD_INFO         17

/* ---- tiny output helpers (no stdio) ---------------------------------------- */
static void sput(const char *s) {
    if (s) {
        write(1, s, strlen(s));
    }
}

static void sx8(u32 v) {
    char b[9];
    b[8] = 0;
    for (int i = 7; i >= 0; i--) {
        int d = v & 0xf;
        b[i] = (char)(d < 10 ? '0' + d : 'a' + d - 10);
        v >>= 4;
    }
    write(1, b, 8);
}

static void sx16(u64 v) {
    sx8((u32)(v >> 32));
    sx8((u32)v);
}

static void sdec(u32 u) {
    char b[12];
    int i = 11;
    b[11] = 0;
    if (!u) {
        sput("0");
        return;
    }
    while (u && i > 0) {
        b[--i] = (char)('0' + (u % 10));
        u /= 10;
    }
    write(1, &b[i], (ulong)(11 - i));
}

static int parse_pid(const char *s) {
    int v = 0;
    for (int i = 0; s[i]; i++) {
        if (s[i] < '0' || s[i] > '9') {
            break;
        }
        v = v * 10 + (s[i] - '0');
    }
    return v;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        sput("usage: n0ir_stackshot <pid>\n");
        return 2;
    }
    int pid = parse_pid(argv[1]);
    u32 self = mach_task_self_;

    u32 task = 0;
    int kr = task_for_pid(self, pid, &task);
    if (kr) {
        sput("task_for_pid pid=");
        sdec((u32)pid);
        sput(" kr=");
        sx8((u32)kr);
        sput("\n");
        return 1;
    }

    /* dyld image info: all_image_info_addr lives in the target's address space.
       struct task_dyld_info { u64 addr; u64 size; int fmt; } -> 5 natural_t.    */
    u32 di[5];
    u32 dic = 5;
    u64 aii = 0;
    if (task_info(task, TASK_DYLD_INFO, di, &dic) == 0) {
        aii = ((u64)di[1] << 32) | di[0]; /* all_image_info_addr (u64 LE)   */
    }
    sput("pid=");
    sdec((u32)pid);
    sput(" all_image_info_addr=");
    sx16(aii);
    sput("\n");

    /* dyld_all_image_infos (32-bit process layout):
         u32 version; u32 infoArrayCount; u32 infoArray;  (each dyld_image_info:
         u32 imageLoadAddress; u32 imageFilePath; u32 imageFileModDate)
         ... later: u32 dyldImageLoadAddress (offset 0x1c on v<=14).
       We read the first ~64 bytes and the first few infoArray entries.          */
    if (aii) {
        u32 hdr[16];
        u32 got = 0;
        if (vm_read_overwrite(task, (u32)aii, sizeof hdr, hdr, &got) == 0) {
            u32 ver = hdr[0], cnt = hdr[1], arr = hdr[2];
            sput("  dyld_aii ver=");
            sdec(ver);
            sput(" infoCount=");
            sdec(cnt);
            sput(" infoArray=");
            sx8(arr);
            sput(" dyldLoad~=");
            sx8(hdr[7]);
            sput("\n");
            u32 show = cnt;
            for (u32 i = 0; i < show; i++) {
                u32 ent[3];
                u32 g2 = 0;
                if (vm_read_overwrite(task, arr + i * 12, sizeof ent, ent, &g2)) {
                    break;
                }
                /* read up to 80 bytes of the path */
                char path[81];
                u32 g3 = 0;
                path[0] = 0;
                if (vm_read_overwrite(task, ent[1], 80, (u32 *)path, &g3) == 0) {
                    path[80] = 0;
                }
                sput(" img load=");
                sx8(ent[0]);
                sput(" slide=00000000 ");
                sput(path[0] ? path : "?");
                sput("\n");
            }
        } else {
            sput("  (vm_read all_image_infos failed)\n");
        }
    }

    u32 *threads = 0;
    u32 n = 0;
    kr = task_threads(task, &threads, &n);
    if (kr) {
        sput("task_threads kr=");
        sx8((u32)kr);
        sput("\n");
        return 1;
    }
    sput("threads=");
    sdec(n);
    sput("\n");
    for (u32 i = 0; i < n; i++) {
        u32 st[ARM_THREAD_STATE_COUNT];
        u32 c = ARM_THREAD_STATE_COUNT;
        kr = thread_get_state(threads[i], ARM_THREAD_STATE, st, &c);
        sput(" t");
        sdec(i);
        if (kr) {
            sput(" get_state kr=");
            sx8((u32)kr);
            sput("\n");
            continue;
        }
        sput(" pc=");
        sx8(st[15]);
        sput(" lr=");
        sx8(st[14]);
        sput(" sp=");
        sx8(st[13]);
        sput(" r7=");
        sx8(st[7]);
        sput(" cpsr=");
        sx8(st[16]);
        sput("\n");
        sput("  bt: ");
        sx8(st[15]);
        sput(" ");
        sx8(st[14]);
        u32 fp = st[7];
        for (int d = 0; d < 40 && fp && !(fp & 3); d++) {
            u32 fr[2];
            u32 g = 0;
            if (vm_read_overwrite(task, fp, 8, fr, &g)) {
                break;
            }
            if (!fr[1]) {
                break;
            }
            sput(" ");
            sx8(fr[1]);
            if (fr[0] <= fp) {
                break;
            }
            fp = fr[0];
        }
        sput("\n");
    }
    return 0;
}
