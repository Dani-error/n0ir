/* n0ir_btaudio: sound and hands-free for Bluetooth headphones, inserted into iOS 6.1.4's Bluetooth service, BTServer.
 *
 * 1. Sound. Every packet says when it is to be played, on a clock of 44100 ticks a second. BTServer adds bytes / 32 for
 *    each AAC packet instead, and nothing while no sound is sent. After a gap, such as the one between two songs, every
 *    packet looks late, and AirPods drop them all. Here an AAC packet counts as its 1024 samples, and a gap as its length.
 *    That goes for all headphones that use AAC. SBC packets stay as they are.
 * 2. Hands-free. AirPods send their battery level, AT+IPHONEACCEV, without the return character that ends a command.
 *    BTServer waits for it, never answers, and after 10 seconds the AirPods hang up. Here this one command also ends where
 *    its data ends. Any other command may still arrive in pieces.
 *
 * Both causes were found by Dane Bentley (ios6-airpods-fix) and first fixed for 6.1.4 in Skeuse by KiwiOnGit. This is our
 * own code, and it changes other places. The addresses belong to iPhone5,1's BTServer, which every model here runs. In
 * any other BTServer the library changes nothing.
 *
 * It writes to BTServer's code while that starts, before any other thread runs:
 *   - the code that hands a packet over, inside the sending loop, now calls send_packet();
 *   - the function that reads the next character of a command is replaced by next_character().
 *
 * To turn it off: create /private/var/tmp/n0ir_no_btaudio and restart BTServer.
 *
 * Copyright (C) 2026  n0ir contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include <stdint.h>
#include <string.h>
#include <unistd.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;

extern void syslog(int priority, const char *format, ...);

#define LOG_NOTICE 5
#define OFF_SWITCH "/private/var/tmp/n0ir_no_btaudio"

/* ---- sound ---- */

#define AAC            2      /* the codec's number in A2DP */
#define SAMPLE_RATE    44100
#define PACKET_SAMPLES 1024   /* one AAC frame, and each packet holds one */
#define STREAM         0x100  /* the stream's number in BTServer's A2DP client */

/* Builds the packet with *timestamp and sends it. The first argument is not used. */
typedef int (*build_packet_t)(u32 amount, const void *data, u32 length, u32 sbc_frames, u32 stream);

static build_packet_t build_packet;
static volatile u32 *timestamp; /* BTServer's own. Set to 0 when a stream starts; it adds to it after each packet. */
static u64 ticks_per_second;    /* of mach_absolute_time */

/* The timestamp for a packet that is sent now. `current` is BTServer's. */
static u32 packet_time(u32 current, u64 now) {
    static u32 clock;
    static u64 last;
    u64 elapsed = now - last;

    last = now;
    if (!current) {
        clock = PACKET_SAMPLES; /* a new stream. Not 0: BTServer would add 0 for a tiny packet, and it would look new again */
        return clock;
    }
    clock += PACKET_SAMPLES;
    /* Packets leave every 23 ms, or a few at once. More than 100 ms is a gap. */
    if (elapsed > ticks_per_second / 10) {
        clock += (u32)(elapsed * SAMPLE_RATE / ticks_per_second) - PACKET_SAMPLES;
        syslog(LOG_NOTICE, "n0ir_btaudio: %u ms without sound", (u32)(elapsed * 1000 / ticks_per_second));
    }
    return clock;
}

/* ---- hands-free ---- */

#define END_OF_DATA 0x7fffffff
#define IN_COMMAND  3 /* a step of the parser: after "AT", before the return character */
#define BATTERY     "+IPHONEACCEV="

struct parser {
    void (*handler)(void *command);
    const char *text; /* the command so far, without "AT" */
    u16 capacity;
    u16 length;
    u8 step;
    u8 unused[3];
    u32 in_quotes;
};

/* Same as BTServer's own: skips spaces and gives capitals, except between quotes. */
static int next_character(struct parser *parser, const u8 *data, u32 size, u16 *position) {
    while (*position < size) {
        int character = (int8_t)data[*position];
        *position += 1;
        if (character == ' ' && !parser->in_quotes) {
            continue;
        }
        if (character == '"' && parser->step == IN_COMMAND) {
            parser->in_quotes ^= 1;
        }
        if (!parser->in_quotes && character >= 'a' && character <= 'z') {
            character -= 'a' - 'A';
        }
        return character;
    }

    /* The addition. Moving on makes sure that it happens once. */
    if (*position == size && parser->step == IN_COMMAND && !parser->in_quotes && parser->length >= sizeof BATTERY &&
        !memcmp(parser->text, BATTERY, sizeof BATTERY - 1)) {
        *position += 1;
        return '\r';
    }
    return END_OF_DATA;
}

/* ---- changing BTServer ---- */

#ifndef N0IR_HOST_TEST

#define PAGE       0x1000
#define EXECUTABLE 2 /* MH_EXECUTE */

#define READ_WRITE_COPY 0x13
#define READ_EXECUTE    5

/* Where things are in BTServer of 10B350 (MobileBluetooth-85.10.1) */
#define BUILD_PACKET   0x11aa8
#define SEND_SITE      0x11eca
#define SEND_SITE_END  0x11ef0
#define NEXT_CHARACTER 0xef6b0
#define TIMESTAMP      0x15c794

struct image_header {
    u32 magic, cpu, cpu_kind, kind;
};

extern const struct image_header *_dyld_get_image_header(u32 index);
extern long _dyld_get_image_vmaddr_slide(u32 index);
extern const char *getprogname(void);
extern u32 mach_task_self_;
extern int vm_protect(u32 task, u32 address, u32 size, int maximum, int protection);
extern int mach_timebase_info(u32 *numerator_and_denominator);
extern u64 mach_absolute_time(void);
extern void sys_icache_invalidate(void *start, unsigned long size);

/* What has to be there before anything is changed */
static const u16 build_packet_code[] = {
    0xb5f0, 0xaf03, 0xb089, 0xf247, 0x2590, 0x2a00, 0xf2c0, 0x0514, /* saves registers, finds the packet's number */
};
static const u16 send_site_code[] = {
    0x981a,         /* ldr    r0, [sp, #0x68]    amount: bytes of AAC, or SBC frames */
    0x990d,         /* ldr    r1, [sp, #0x34]    bytes of one SBC frame, 1 for AAC */
    0x9b11,         /* ldr    r3, [sp, #0x44]    codec */
    0xfb00, 0xf201, /* mul    r2, r0, r1 */
    0x991b,         /* ldr    r1, [sp, #0x6c]    data */
    0x2b02,         /* cmp    r3, #2 */
    0xd104,         /* bne    0x11ee4 */
    0xf8b4, 0x0100, /* ldrh.w r0, [r4, #0x100]   stream */
    0x2300,         /* movs   r3, #0 */
    0x9000,         /* str    r0, [sp] */
    0xe003,         /* b      0x11eec */
    0xf8b4, 0x3100, /* ldrh.w r3, [r4, #0x100] */
    0x9300,         /* str    r3, [sp] */
    0xb2c3,         /* uxtb   r3, r0 */
    0xf7ff, 0xfddc, /* bl     BUILD_PACKET */
};
static const u16 next_character_code[] = {
    0xb580, 0xf8b3, 0xc000, 0x466f, 0xfa1f, 0xfe8c, 0xf06f, 0x4900, 0x4596, 0xd22c, /* up to the check for the end */
};

/* What is written there. The last two halfwords of each are the address of our function. */
static u16 new_send_site[] = {
    0x9811,         /* ldr    r0, [sp, #0x44] */
    0x9000,         /* str    r0, [sp]           codec */
    0x4620,         /* mov    r0, r4             client */
    0x991b,         /* ldr    r1, [sp, #0x6c]    data */
    0x9a1a,         /* ldr    r2, [sp, #0x68]    amount */
    0x9b0d,         /* ldr    r3, [sp, #0x34]    size */
    0xf8df, 0xc008, /* ldr.w  ip, [pc, #8] */
    0x47e0,         /* blx    ip */
    0xe008,         /* b      SEND_SITE_END */
    0xbf00,         /* nop */
    0, 0,
};
static u16 new_next_character[] = {
    0xf8df, 0xf000, /* ldr.w  pc, [pc] */
    0, 0,
};

_Static_assert(sizeof send_site_code == SEND_SITE_END - SEND_SITE, "the whole site is checked");
_Static_assert((SEND_SITE + sizeof new_send_site - 4) % 4 == 0, "the address must be aligned");
_Static_assert(NEXT_CHARACTER % 4 == 0, "the address must be aligned");

/* Called by the sending loop instead of build_packet. */
static void send_packet(const u8 *client, const void *data, u32 amount, u32 size, u32 codec) {
    if (codec == AAC) {
        *timestamp = packet_time(*timestamp, mach_absolute_time());
    }
    build_packet(amount, data, amount * size, codec == AAC ? 0 : (u8)amount, *(const u16 *)(client + STREAM));
}

static int replace(u32 address, u16 *code, u32 size, u32 function) {
    u32 page = address & ~(PAGE - 1);
    u32 length = ((address + size + PAGE - 1) & ~(PAGE - 1)) - page;

    memcpy((u8 *)code + size - sizeof function, &function, sizeof function);
    if (vm_protect(mach_task_self_, page, length, 0, READ_WRITE_COPY)) {
        return 0;
    }
    memcpy((void *)address, code, size);
    int error = vm_protect(mach_task_self_, page, length, 0, READ_EXECUTE);
    sys_icache_invalidate((void *)address, size);
    return !error;
}

static int is_at(u32 address, const u16 *code, u32 size) {
    return !memcmp((const void *)address, code, size);
}

__attribute__((constructor)) static void start(void) {
    const char *program = getprogname();
    u32 timebase[2];

    /* What BTServer starts inherits the library. */
    if (!program || strcmp(program, "BTServer") || _dyld_get_image_header(0)->kind != EXECUTABLE) {
        return;
    }
    if (access(OFF_SWITCH, F_OK) == 0) {
        syslog(LOG_NOTICE, "n0ir_btaudio: turned off");
        return;
    }

    u32 slide = _dyld_get_image_vmaddr_slide(0);
    if (!is_at(slide + BUILD_PACKET, build_packet_code, sizeof build_packet_code) ||
        !is_at(slide + SEND_SITE, send_site_code, sizeof send_site_code) ||
        !is_at(slide + NEXT_CHARACTER, next_character_code, sizeof next_character_code)) {
        syslog(LOG_NOTICE, "n0ir_btaudio: unknown BTServer, nothing changed");
        return;
    }
    if (mach_timebase_info(timebase) || !timebase[0] || !timebase[1]) {
        return;
    }

    ticks_per_second = 1000000000ull * timebase[1] / timebase[0];
    timestamp = (volatile u32 *)(slide + TIMESTAMP);
    build_packet = (build_packet_t)(slide + BUILD_PACKET + 1); /* + 1: Thumb code */
    int sound = replace(slide + SEND_SITE, new_send_site, sizeof new_send_site, (u32)send_packet);
    int hands_free = replace(slide + NEXT_CHARACTER, new_next_character, sizeof new_next_character, (u32)next_character);
    syslog(LOG_NOTICE, "n0ir_btaudio: sound %s, hands-free %s", sound ? "ready" : "FAILED", hands_free ? "ready" : "FAILED");
}
#endif
