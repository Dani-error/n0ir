/* n0ir_btcal: loads the radio's factory calibration into the Bluetooth chip, inserted into iOS 6's BlueTool.
 *
 * The device tree's bluetooth node holds the calibration that was measured for this one device. iOS 10's BlueTool
 * sends it with `bcm -Q` right before `bcm -s`; iOS 6's BlueTool knows no such command. This library waits for the
 * sleep-mode command (`bcm -s`) after a firmware download and sends the calibration first:
 *     0xfd18  bluetooth-tx-calibration, 20 bytes
 *     0xfd1e  bluetooth-rx-calibration, 206 bytes
 * Both sizes are the ones iOS 10.2.1's BlueTool insists on. Any other size: nothing is sent.
 *
 * Copyright (C) 2026  n0ir contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include <string.h>
#include <sys/select.h>
#include "../common.h"

#define HCI_COMMAND   1
#define HCI_EVENT     4
#define EVENT_DONE    0x0e /* Command Complete */
#define LAUNCH_RAM    0xfc4e
#define SLEEP_MODE    0xfc27
#define LOAD_TX       0xfd18
#define LOAD_RX       0xfd1e
#define TX_SIZE       0x14
#define RX_SIZE       0xce
#define REPLY_SECONDS 2
#define LOG_ERR       3

extern void syslog(int priority, const char *format, ...);
extern u32 IOServiceNameMatching(const char *name);
extern u32 IOServiceGetMatchingService(u32 port, u32 matching);
extern const void *IORegistryEntryCreateCFProperty(u32 entry, const void *key, const void *allocator, u32 options);
extern int IOObjectRelease(u32 object);
extern const void *CFStringCreateWithCString(const void *allocator, const char *text, u32 encoding);
extern const uint8_t *CFDataGetBytePtr(const void *data);
extern long CFDataGetLength(const void *data);
extern u32 CFGetTypeID(const void *object);
extern u32 CFDataGetTypeID(void);
extern void CFRelease(const void *object);

static int firmware_loaded;

/* 0 if the property is missing or has another size. */
static int read_property(u32 node, const char *name, uint8_t *to, long size) {
    const void *key = CFStringCreateWithCString(0, name, UTF8);
    const void *data = IORegistryEntryCreateCFProperty(node, key, 0, 0);
    int ok = 0;
    if (data) {
        ok = CFGetTypeID(data) == CFDataGetTypeID() && CFDataGetLength(data) == size;
        if (ok) {
            memcpy(to, CFDataGetBytePtr(data), size);
        }
        CFRelease(data);
    }
    CFRelease(key);
    return ok;
}

static int read_fully(int fd, uint8_t *to, int size) {
    if (fd < 0 || fd >= FD_SETSIZE) {
        return 0;
    }
    while (size > 0) {
        struct timeval wait = {REPLY_SECONDS, 0};
        fd_set set = {{0}};
        set.fds_bits[fd / 32] |= 1 << fd % 32; /* FD_SET needs a function that iOS 6 does not have */
        if (select(fd + 1, &set, 0, 0, &wait) <= 0) {
            return 0;
        }
        long got = read(fd, to, size);
        if (got <= 0) {
            return 0;
        }
        to += got;
        size -= got;
    }
    return 1;
}

/* The chip's status for the command, 0 if it worked; -1 without an answer. */
static int send_command(int fd, u32 opcode, const uint8_t *data, int size) {
    uint8_t packet[4 + 255] = {HCI_COMMAND, opcode & 0xff, opcode >> 8, size};
    memcpy(packet + 4, data, size);
    if (write(fd, packet, 4 + size) != 4 + size) {
        return -1;
    }
    for (int events = 0; events < 8; events++) {
        uint8_t head[3], body[255];
        if (!read_fully(fd, head, sizeof head) || head[0] != HCI_EVENT || !read_fully(fd, body, head[2])) {
            return -1;
        }
        if (head[1] == EVENT_DONE && head[2] >= 4 && (body[1] | body[2] << 8) == opcode) {
            return body[3];
        }
    }
    return -1;
}

static void load_calibration(int fd) {
    uint8_t tx[TX_SIZE], rx[RX_SIZE];
    u32 node = IOServiceGetMatchingService(0, IOServiceNameMatching("bluetooth"));
    if (!node) {
        syslog(LOG_ERR, "n0ir_btcal: no bluetooth node");
        return;
    }
    int ok = read_property(node, "bluetooth-tx-calibration", tx, sizeof tx) &&
             read_property(node, "bluetooth-rx-calibration", rx, sizeof rx);
    IOObjectRelease(node);
    if (!ok) {
        syslog(LOG_ERR, "n0ir_btcal: no calibration of the expected size");
        return;
    }
    int tx_status = send_command(fd, LOAD_TX, tx, sizeof tx);
    int rx_status = send_command(fd, LOAD_RX, rx, sizeof rx);
    syslog(LOG_ERR, "n0ir_btcal: transmit %d, receive %d (0 is success)", tx_status, rx_status);
}

static ssize_t n0ir_write(int fd, const void *buffer, size_t size) {
    const uint8_t *packet = buffer;
    if (size >= 4 && packet[0] == HCI_COMMAND) {
        u32 opcode = packet[1] | packet[2] << 8;
        if (opcode == LAUNCH_RAM) {
            firmware_loaded = 1;
        } else if (opcode == SLEEP_MODE && firmware_loaded) {
            firmware_loaded = 0;
            load_calibration(fd);
        }
    }
    return write(fd, buffer, size);
}

__attribute__((used, section("__DATA,__interpose"))) static const void *const interpose[] = {n0ir_write, write};
