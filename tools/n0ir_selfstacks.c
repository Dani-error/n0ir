/*
 * n0ir_selfstacks.c -- in-process thread-stack dumper (armv7 dylib).
 *
 * The iOS 6 overlay has no working ReportCrash and task_for_pid needs a restricted
 * entitlement that AMFI (amfid untrusted) kills us for. But a process can read its
 * OWN threads with no entitlement. So we inject this dylib with
 * DYLD_INSERT_LIBRARIES into backboardd / SpringBoard: a constructor spawns a
 * helper thread that waits for the process to reach its (silent) hang, then dumps
 * every thread's pc/lr/sp/r7 plus the dyld image load addresses to a file, which we
 * read over SSH and symbolicate offline against the shared cache + main binary.
 *
 * Env:  N0IR_DUMP_PATH  (output file; default /var/mobile/Library/Logs/self.stacks)
 *       N0IR_DUMP_DELAY (seconds before the dump; default 9)
 * Built -arch armv7 -dynamiclib against the extended libSystem .tbd.
 */

typedef unsigned int   u32;
typedef unsigned long  ulong;

extern u32  mach_task_self_;
extern int  task_threads(u32 task, u32 **list, u32 *count);
extern int  thread_get_state(u32 thr, int flavor, u32 *state, u32 *count);
extern int  pthread_create(void *tid, const void *attr, void *(*fn)(void *), void *arg);
extern int  pthread_detach(void *thread);
extern unsigned usleep(unsigned usec);
extern int  open(const char *path, int flags, int mode);
extern long write(int fd, const void *buf, ulong n);
extern int  close(int fd);
extern char *getenv(const char *name);
extern ulong strlen(const char *s);
extern u32  _dyld_image_count(void);
extern u32  _dyld_get_image_header(u32 i);
extern const char *_dyld_get_image_name(u32 i);
extern long _dyld_get_image_vmaddr_slide(u32 i);

#define ARM_THREAD_STATE        1
#define ARM_THREAD_STATE_COUNT  17
#define O_WRONLY  1
#define O_CREAT   0x200
#define O_TRUNC   0x400

static int g_fd = -1;
static void w(const char *s){ if (g_fd>=0 && s) write(g_fd, s, strlen(s)); }
static void wx8(u32 v){ char b[9]; b[8]=0; for(int i=7;i>=0;i--){int d=v&0xf;b[i]=(char)(d<10?'0'+d:'a'+d-10);v>>=4;} write(g_fd,b,8); }
static void wdec(u32 u){ char b[12]; int i=11; b[11]=0; if(!u){w("0");return;} while(u&&i>0){b[--i]=(char)('0'+u%10);u/=10;} write(g_fd,&b[i],(ulong)(11-i)); }

static void *dump_thread(void *arg)
{
    (void)arg;
    const char *path = getenv("N0IR_DUMP_PATH");
    if (!path) path = "/var/mobile/Library/Logs/self.stacks";
    const char *ds = getenv("N0IR_DUMP_DELAY");
    unsigned secs = 9;
    if (ds){ unsigned v=0; for(int i=0;ds[i]>='0'&&ds[i]<='9';i++) v=v*10+(ds[i]-'0'); if(v) secs=v; }

    for (unsigned s=0;s<secs;s++) usleep(1000000);

    g_fd = open(path, O_WRONLY|O_CREAT|O_TRUNC, 0644);
    if (g_fd < 0) return 0;

    /* image table (this process): name + load addr + slide */
    u32 ic = _dyld_image_count();
    w("images="); wdec(ic); w("\n");
    for (u32 i=0;i<ic;i++){
        u32 hdr = _dyld_get_image_header(i);
        long slide = _dyld_get_image_vmaddr_slide(i);
        const char *nm = _dyld_get_image_name(i);
        w(" img load="); wx8(hdr); w(" slide="); wx8((u32)slide); w(" "); w(nm?nm:"?"); w("\n");
    }

    u32 *threads = 0; u32 n = 0;
    if (task_threads(mach_task_self_, &threads, &n) == 0){
        w("threads="); wdec(n); w("\n");
        for (u32 i=0;i<n;i++){
            u32 st[ARM_THREAD_STATE_COUNT]; u32 c = ARM_THREAD_STATE_COUNT;
            if (thread_get_state(threads[i], ARM_THREAD_STATE, st, &c) == 0){
                w(" t"); wdec(i);
                w(" pc="); wx8(st[15]); w(" lr="); wx8(st[14]);
                w(" sp="); wx8(st[13]); w(" r7="); wx8(st[7]);
                w(" cpsr="); wx8(st[16]); w("\n");
                /* unwind the ARM frame-pointer (r7) chain: [r7]=prev fp, [r7+4]=ret.
                   Same address space (we are in-process), but validate every fp to
                   avoid faulting on a bad frame. */
                w("   bt: "); wx8(st[15]); w(" "); wx8(st[14]);
                u32 fp = st[7]; u32 prev = st[13];
                for (int d=0; d<24; d++){
                    if (fp==0 || (fp & 3) || fp <= prev || fp < 0x1000) break;
                    if (fp - prev > 0x200000) break;
                    u32 nfp = ((volatile u32*)fp)[0];
                    u32 ret = ((volatile u32*)fp)[1];
                    if (ret) { w(" "); wx8(ret); }
                    if (nfp <= fp) break;
                    prev = fp; fp = nfp;
                }
                w("\n");
            }
        }
    } else {
        w("task_threads failed\n");
    }
    close(g_fd); g_fd = -1;
    return 0;
}

__attribute__((constructor))
static void n0ir_init(void)
{
    unsigned long tid = 0;
    if (pthread_create(&tid, 0, dump_thread, 0) == 0)
        pthread_detach((void*)tid);
}
