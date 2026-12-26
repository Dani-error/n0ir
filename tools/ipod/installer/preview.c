/* Draw the install screen into a PPM, to look at it on the computer.
 * cc preview.c -o preview && ./preview <body RRGGBB> <glass RRGGBB> <percent|-1> <title> <detail> > out.ppm
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include <stdio.h>
#include <stdlib.h>
#include "screen.h"

int main(int argc, char **argv) {
    if (argc < 6) {
        return 2;
    }
    static uint32_t px[640 * 1136];
    canvas c = {px, 640, 640, 1136};
    palette p = palette_for(strtoul(argv[1], 0, 16), strtoul(argv[2], 0, 16));
    screen_state s = {.percent = atoi(argv[3]), .tick = 3, .failed = argc > 6};
    snprintf(s.title, sizeof s.title, "%s", argv[4]);
    snprintf(s.detail, sizeof s.detail, "%s", argv[5]);
    snprintf(s.hint, sizeof s.hint, "%s", "Keep the cable plugged in");
    draw_screen(&c, &p, &s);
    printf("P6 640 1136 255\n");
    for (int i = 0; i < 640 * 1136; i++) {
        putchar(px[i] >> 16);
        putchar(px[i] >> 8);
        putchar(px[i]);
    }
    return 0;
}
