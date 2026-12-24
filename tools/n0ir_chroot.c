/* n0ir_chroot <dir> [program args...]: run a program with <dir> as its root (statfs only without a program). */
typedef unsigned int u32; typedef unsigned long long u64; typedef unsigned long ulong;
extern long write(int, const void *, ulong); extern int *__error(void); extern void *dlsym(void *, const char *);
static void s(const char *p) { ulong n = 0; while (p[n]) n++; write(1, p, n); }
static void h(u32 v) { char b[9]; for (int i = 0; i < 8; i++) b[i] = "0123456789abcdef"[(v >> (28 - 4 * i)) & 15]; b[8] = ' '; write(1, b, 9); }
int main(int c, char **v, char **e) {
    int (*chroot)(const char *) = dlsym((void *)-2, "chroot"), (*chdir)(const char *) = dlsym((void *)-2, "chdir"), (*execve)(const char *, char **, char **) = dlsym((void *)-2, "execve");
    if (c < 2) return 2;
    if (c == 2) { u32 f[600]; int (*sf)(const char *, void *) = dlsym((void *)-2, "statfs$INODE64"); if (!sf) sf = dlsym((void *)-2, "statfs"); int r = sf(v[1], f); s("statfs "); h(r); for (int i = 0; i < 12; i++) h(f[i]); s("\n"); return 0; }
    if (chroot(v[1]) || chdir("/")) { s("chroot failed "); h(*__error()); s("\n"); return 1; }
    execve(v[2], v + 2, e); s("exec failed "); h(*__error()); s("\n"); return 1;
}
