/* n0ir_poke: read and change bytes of a file on the device.
 *
 * usage: n0ir_poke <file> <0xoffset> <hexbytes> [expect_hex]    change up to 64 bytes, if the old ones are as expected
 *        n0ir_poke -r <file> <hexoff:hexlen>...                 print each span as one line of hex
 *        n0ir_poke -s                                           write everything to storage; a DFU reset right after an
 *                                                               install lost file permissions
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

#include <string.h>

#define FAIL(code, message)                                                                                            \
    do {                                                                                                               \
        write(2, message, sizeof message - 1);                                                                         \
        return code;                                                                                                   \
    } while (0)

static int digit(char c) {
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
    }
    if (c >= 'A' && c <= 'F') {
        return c - 'A' + 10;
    }
    return -1;
}

static long long number(const char *s) {
    long long value = 0;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        s += 2;
    }
    for (; *s; s++) {
        int d = digit(*s);
        if (d < 0) {
            break;
        }
        value = value * 16 + d;
    }
    return value;
}

static unsigned char byte_at(const char *hex, int i) {
    return (unsigned char)((digit(hex[2 * i]) << 4) | digit(hex[2 * i + 1]));
}

static int print_spans(int argc, char **argv) {
    int file = open(argv[2], O_RDONLY);
    if (file < 0) {
        FAIL(1, "open failed\n");
    }
    for (int i = 3; i < argc; i++) {
        const char *colon = argv[i];
        while (*colon && *colon != ':') {
            colon++;
        }
        if (!*colon) {
            return 2;
        }
        long long offset = number(argv[i]), left = number(colon + 1);
        if (lseek(file, offset, SEEK_SET) != offset) {
            FAIL(1, "lseek failed\n");
        }
        while (left > 0) {
            unsigned char data[64];
            char hex[128];
            long n = read(file, data, left > 64 ? 64 : (ulong)left);
            if (n <= 0) {
                return 1;
            }
            for (long j = 0; j < n; j++) {
                hex[2 * j] = "0123456789abcdef"[data[j] >> 4];
                hex[2 * j + 1] = "0123456789abcdef"[data[j] & 15];
            }
            write(1, hex, (ulong)n * 2);
            left -= n;
        }
        write(1, "\n", 1);
    }
    close(file);
    return 0;
}

static int sync_storage(void) {
    void (*do_sync)(void) = dlsym(RTLD_DEFAULT, "sync");
    int (*do_fcntl)(int, int, ...) = dlsym(RTLD_DEFAULT, "fcntl");
    int folder = open("/usr/libexec", O_RDONLY);
    if (!do_sync || !do_fcntl || folder < 0) {
        return 1;
    }
    do_sync();
    int result = do_fcntl(folder, F_FULLFSYNC);
    close(folder);
    return result == -1;
}

int main(int argc, char **argv) {
    char message[300];
    if (argc >= 4 && argv[1][0] == '-' && argv[1][1] == 'r') {
        return print_spans(argc, argv);
    }
    if (argc == 2 && argv[1][0] == '-' && argv[1][1] == 's') {
        return sync_storage();
    }
    if (argc < 4) {
        FAIL(2, "usage: n0ir_poke <file> <0xoffset> <hexbytes> [expect_hex]\n");
    }

    int file = open(argv[1], O_RDWR);
    if (file < 0) {
        FAIL(1, "open failed\n");
    }
    long long offset = number(argv[2]);
    const char *wanted = argv[3];
    int count = (int)strlen(wanted) / 2;
    if (count > 64) {
        close(file);
        FAIL(2, "at most 64 bytes at once\n");
    }
    unsigned char new[64], old[64];
    for (int i = 0; i < count; i++) {
        new[i] = byte_at(wanted, i);
    }

    if (lseek(file, offset, SEEK_SET) != offset) {
        close(file);
        FAIL(1, "lseek failed\n");
    }
    read(file, old, count);
    int length = snprintf(message, sizeof message, "orig:");
    for (int i = 0; i < count; i++) {
        length += snprintf(message + length, sizeof message - length, "%02x", old[i]);
    }
    length += snprintf(message + length, sizeof message - length, "\n");
    write(1, message, length);

    if (argc >= 5) {
        const char *expected = argv[4];
        int expected_count = (int)strlen(expected) / 2;
        for (int i = 0; i < expected_count && i < count; i++) {
            if (old[i] != byte_at(expected, i)) {
                close(file);
                FAIL(3, "expect mismatch; aborting\n");
            }
        }
    }

    if (lseek(file, offset, SEEK_SET) != offset) {
        close(file);
        FAIL(1, "lseek2 failed\n");
    }
    long written = write(file, new, count);
    close(file);
    length = snprintf(message, sizeof message, "wrote %d bytes at 0x%llx\n", count, offset);
    write(1, message, length);
    return written == count ? 0 : 1;
}
