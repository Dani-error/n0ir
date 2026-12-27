/* n0ir_chroot <folder> [program arguments...]: run a program with <folder> as its root.
 * Without a program it prints what statfs says about the folder.
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#include <errno.h>

static void put(const char *s) {
    ulong length = 0;
    while (s[length]) {
        length++;
    }
    write(1, s, length);
}

static void put_hex(u32 value) {
    char hex[9];
    for (int i = 0; i < 8; i++) {
        hex[i] = "0123456789abcdef"[(value >> (28 - 4 * i)) & 15];
    }
    hex[8] = ' ';
    write(1, hex, 9);
}

int main(int argc, char **argv, char **environment) {
    int (*do_chroot)(const char *) = dlsym(RTLD_DEFAULT, "chroot");
    int (*do_chdir)(const char *) = dlsym(RTLD_DEFAULT, "chdir");
    int (*do_execve)(const char *, char **, char **) = dlsym(RTLD_DEFAULT, "execve");
    if (argc < 2) {
        return 2;
    }

    if (argc == 2) {
        u32 info[600];
        int (*do_statfs)(const char *, void *) = dlsym(RTLD_DEFAULT, "statfs$INODE64");
        if (!do_statfs) {
            do_statfs = dlsym(RTLD_DEFAULT, "statfs");
        }
        int result = do_statfs(argv[1], info);
        put("statfs ");
        put_hex(result);
        for (int i = 0; i < 12; i++) {
            put_hex(info[i]);
        }
        put("\n");
        return 0;
    }

    if (do_chroot(argv[1]) || do_chdir("/")) {
        put("chroot failed ");
        put_hex(errno);
        put("\n");
        return 1;
    }
    do_execve(argv[2], argv + 2, environment);
    put("exec failed ");
    put_hex(errno);
    put("\n");
    return 1;
}
