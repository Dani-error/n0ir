/*
 * n0ir_mount_hfs.c -- arm64 HFS+ mount helper for the iOS 10 SSH ramdisk.
 *
 * The stock iOS 10 /sbin/mount_hfs refuses to mount in a bare restore ramdisk:
 *   "mount_hfs: Could not create property for re-key environment check:
 *    No such file or directory"  -> mount(): error = -1
 * That failure is in mount_hfs's USERSPACE content-protection/effaceable
 * ("re-key environment") pre-check, which has no IOMedia to talk to in a
 * restore ramdisk. The kernel's HFS VFS itself mounts fine (the same way iOS 6
 * mounts HFS natively at real boot), so this helper calls mount(2) directly
 * with the classic XNU hfs_mount_args struct and skips the re-key probe.
 *
 * Only needed to STAGE the iOS 6 HFS volumes from the ramdisk; iOS 6's own
 * /sbin/mount_hfs mounts them normally at boot (the re-key environment exists
 * on a real boot).
 *
 * usage:  n0ir_mount_hfs [-r|-o opts] <device> <dir>
 */

typedef unsigned int u32;

extern int  mount(const char *type, const char *dir, int flags, void *data);
extern long write(int fd, const void *buf, unsigned long n);
extern unsigned long strlen(const char *s);
extern void *memset(void *d, int c, unsigned long n);
extern int *__error(void);

static void sput(const char *s){ if (s) write(2, s, strlen(s)); }
static void sputi(int v){
    char b[16]; int i=15; b[15]=0;
    unsigned u=(v<0)?(unsigned)(-v):(unsigned)v;
    if(v<0) sput("-");
    if(!u){ sput("0"); return; }
    while(u && i>0){ b[--i]='0'+(char)(u%10); u/=10; }
    sput(&b[i]);
}
static int has(const char *hay,const char *needle){
    for(int i=0;hay[i];i++){ int j=0; while(needle[j]&&hay[i+j]==needle[j]) j++; if(!needle[j]) return 1; }
    return 0;
}

/* sys/mount.h */
#define MNT_RDONLY 0x00000001
#define MNT_NOSUID 0x00000008
#define MNT_NODEV  0x00000010
#define MNT_UPDATE 0x00010000

/* bsd/hfs/hfs_mount.h -- arm64 natural layout, 48 bytes */
struct hfs_mount_args {
    char          *fspec;               /* 0x00  block special device         */
    u32            hfs_uid;             /* 0x08  (ignored for HFS+)            */
    u32            hfs_gid;             /* 0x0c                                */
    unsigned short hfs_mask;            /* 0x10                                */
    /* 2 bytes pad */
    u32            hfs_encoding;        /* 0x14                                */
    int            tz_minuteswest;      /* 0x18  struct timezone               */
    int            tz_dsttime;          /* 0x1c                                */
    int            flags;               /* 0x20  HFSFSMNT_* (0 = basic)        */
    int            journal_tbuffer_size;/* 0x24                                */
    int            journal_flags;       /* 0x28                                */
    int            journal_disable;     /* 0x2c                                */
};                                      /* sizeof == 0x30                      */

int main(int argc, char **argv)
{
    const char *dev=0,*dir=0; int flags=0;
    sput("n0ir_mount_hfs:");
    for(int i=0;i<argc;i++){ sput(" "); sput(argv[i]); }
    sput("\n");
    for(int i=1;i<argc;i++){
        const char *a=argv[i];
        if(a[0]=='-'){
            if(a[1]=='r') flags|=MNT_RDONLY;
            else if(a[1]=='u') flags|=MNT_UPDATE;
            else if(a[1]=='o'){
                const char *o=a[2]?a+2:(i+1<argc?argv[++i]:"");
                if(has(o,"rdonly")||has(o,"ro")) flags|=MNT_RDONLY;
                if(has(o,"nosuid")) flags|=MNT_NOSUID;
                if(has(o,"nodev"))  flags|=MNT_NODEV;
                if(has(o,"update")) flags|=MNT_UPDATE;
            }
        } else if(!dev) dev=a; else if(!dir) dir=a;
    }
    if(!dir){ sput("n0ir_mount_hfs: need <device> <dir>\n"); return 2; }

    struct hfs_mount_args args;
    memset(&args,0,sizeof(args));
    args.fspec = (char*)dev;
    args.hfs_uid = 99;                  /* UNKNOWNUID (ignored by HFS+)        */
    args.hfs_gid = 99;
    args.hfs_mask = 0;
    args.hfs_encoding = 0;              /* kTextEncodingMacRoman               */
    args.flags = 0;                     /* basic args; kernel auto-journals    */

    int rc = mount("hfs", dir, flags, &args);
    if(rc!=0){
        sput("n0ir_mount_hfs: mount("); sput(dev?dev:"?"); sput(" -> "); sput(dir);
        sput(") FAILED errno="); sputi(*__error()); sput("\n");
        return 1;
    }
    sput("n0ir_mount_hfs: mounted "); sput(dir); sput(" OK\n");
    return 0;
}
