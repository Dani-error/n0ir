/* The n0ir install screen: 8-bit logo, status text and progress bar, drawn into a plain
 * 32-bit buffer (0xAARRGGBB). Shared by the installer (device) and preview.c (computer).
 * SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_SCREEN_H
#define N0IR_SCREEN_H
#include <stdint.h>
#include <string.h>

typedef struct {
    uint32_t *px;
    int stride, w, h;
} canvas; /* stride in pixels */

typedef struct {
    uint32_t back, logo, shade, text, dim;
} palette;

typedef struct {
    char title[64], detail[64], hint[64];
    int percent; /* -1: busy, no known end */
    int tick;    /* advances the busy animation */
    int failed;
} screen_state;

/* ---- colours: everything follows the device's own two colours ---- */
static float lum1(uint32_t c, int s) {
    float v = ((c >> s) & 255) / 255.0f;
    return v * v;
} /* gamma 2 is close enough */

static float lum(uint32_t c) {
    return 0.2126f * lum1(c, 16) + 0.7152f * lum1(c, 8) + 0.0722f * lum1(c, 0);
}

static float contrast(uint32_t a, uint32_t b) {
    float x = lum(a) + 0.05f, y = lum(b) + 0.05f;
    return x > y ? x / y : y / x;
}

static uint32_t mix(uint32_t a, uint32_t b, int t) { /* t: 0 = a, 256 = b */
    uint32_t r = 0xff000000u;
    for (int s = 0; s < 24; s += 8) {
        int x = (a >> s) & 255, y = (b >> s) & 255;
        r |= (uint32_t)(x + (y - x) * t / 256) << s;
    }
    return r;
}

/* Move `c` away from `back` until it stands out enough. */
static uint32_t stand_out(uint32_t c, uint32_t back, float want) {
    uint32_t end = lum(back) > 0.18f ? 0xff000000u : 0xffffffffu;
    for (int t = 0; t <= 256; t += 8) {
        uint32_t m = mix(c, end, t);
        if (contrast(m, back) >= want) {
            return m;
        }
    }
    return end;
}

/* Pale anodised colours (gold) turn to mud when darkened: strengthen a visible but weak tint. */
static uint32_t vivid(uint32_t c) {
    int hi = 0, lo = 255;
    for (int s = 0; s < 24; s += 8) {
        int v = (c >> s) & 255;
        if (v > hi) {
            hi = v;
        }
        if (v < lo) {
            lo = v;
        }
    }
    int spread = hi - lo, want = hi * 45 / 100;
    if (spread * 12 < hi || spread >= want) {
        return c; /* grey, or strong enough */
    }
    uint32_t r = 0xff000000u;
    for (int s = 0; s < 24; s += 8) {
        r |= (uint32_t)(hi - (hi - (int)((c >> s) & 255)) * want / spread) << s;
    }
    return r;
}

/* `body` is the aluminium, `glass` the front. A black front becomes true black, like the panel. */
static palette palette_for(uint32_t body, uint32_t glass) {
    palette p;
    body = vivid(body);
    p.back = lum(glass) > 0.18f ? (glass | 0xff000000u) : 0xff000000u;
    p.logo = stand_out(body, p.back, 3.0f);
    p.shade = mix(p.logo, p.back, 150);
    p.text = stand_out(body, p.back, 7.0f);
    p.dim = stand_out(body, p.back, 4.5f);
    return p;
}

static void box(canvas *c, int x, int y, int w, int h, uint32_t col) {
    if (x < 0) {
        w += x;
        x = 0;
    }
    if (y < 0) {
        h += y;
        y = 0;
    }
    if (x + w > c->w) {
        w = c->w - x;
    }
    if (y + h > c->h) {
        h = c->h - y;
    }
    for (int j = 0; j < h; j++) {
        for (int i = 0; i < w; i++) {
            c->px[(y + j) * c->stride + x + i] = col;
        }
    }
}

/* ---- logo ---- X: logo colour, o: shade ---- */
#define LOGO_W 28
static const char *const LOGO[] = {
    ".......XXXXX....XXXXX.......", "......XXXXXXXXXXXXXXXX......", "......XXXXXXXXXXXXXXXX......",
    "......XXXXXXXXXXXXXXXX......", "......oooooooooooooooo......", "......oooooooooooooooo......",
    ".XX..XXXXXXXXXXXXXXXXXX..XX.", "..XXXXXXXXXXXXXXXXXXXXXXXX..", "....XXXXXXXXXXXXXXXXXXXX....",
    "............................", "............................", "...........XXXXX...XX.......",
    "..........XXXXXXX..XX.......", "..........XX...XX...........", "XXXXXX....XX..XXX..XX..XX.XX",
    "XXXXXXX...XX.XXXX..XX..XXXXX", "XX...XX...XXXX.XX..XX..XXX..", "XX...XX...XXX..XX..XX..XX...",
    "XX...XX...XX...XX..XX..XX...", "XX...XX...XXXXXXX..XX..XX...", "XX...XX....XXXXX...XX..XX...",
};
#define LOGO_H ((int)(sizeof LOGO / sizeof *LOGO))

static int logo_at(int x, int y) {
    return x >= 0 && y >= 0 && x < LOGO_W && y < LOGO_H ? LOGO[y][x] : '.';
}

static void draw_logo(canvas *c, const palette *p, int x, int y, int s) {
    for (int j = 0; j <= LOGO_H; j++) {
        for (int i = 0; i <= LOGO_W; i++) {
            int k = logo_at(i, j);
            if (k == 'X') {
                box(c, x + i * s, y + j * s, s, s, p->logo);
            } else if (k == 'o') {
                box(c, x + i * s, y + j * s, s, s, p->shade);
            } else if (logo_at(i - 1, j - 1) != '.') { /* half a pixel of drop shadow */
                box(c, x + i * s, y + j * s, s / 2, s / 2, p->shade);
            }
        }
    }
}

/* ---- 5x7 capitals, one byte per row, bit 4 on the left ---- */
static const struct {
    char ch;
    uint8_t row[7];
} FONT[] = {
    {'A', {14, 17, 17, 31, 17, 17, 17}}, {'B', {30, 17, 17, 30, 17, 17, 30}}, {'C', {14, 17, 16, 16, 16, 17, 14}},
    {'D', {30, 17, 17, 17, 17, 17, 30}}, {'E', {31, 16, 16, 30, 16, 16, 31}}, {'F', {31, 16, 16, 30, 16, 16, 16}},
    {'G', {14, 17, 16, 23, 17, 17, 14}}, {'H', {17, 17, 17, 31, 17, 17, 17}}, {'I', {14, 4, 4, 4, 4, 4, 14}},
    {'J', {7, 2, 2, 2, 2, 18, 12}},      {'K', {17, 18, 20, 24, 20, 18, 17}}, {'L', {16, 16, 16, 16, 16, 16, 31}},
    {'M', {17, 27, 21, 21, 17, 17, 17}}, {'N', {17, 25, 21, 19, 17, 17, 17}}, {'O', {14, 17, 17, 17, 17, 17, 14}},
    {'P', {30, 17, 17, 30, 16, 16, 16}}, {'Q', {14, 17, 17, 17, 21, 18, 13}}, {'R', {30, 17, 17, 30, 20, 18, 17}},
    {'S', {15, 16, 16, 14, 1, 1, 30}},   {'T', {31, 4, 4, 4, 4, 4, 4}},       {'U', {17, 17, 17, 17, 17, 17, 14}},
    {'V', {17, 17, 17, 17, 17, 10, 4}},  {'W', {17, 17, 17, 21, 21, 27, 17}}, {'X', {17, 17, 10, 4, 10, 17, 17}},
    {'Y', {17, 17, 10, 4, 4, 4, 4}},     {'Z', {31, 1, 2, 4, 8, 16, 31}},     {'0', {14, 17, 19, 21, 25, 17, 14}},
    {'1', {4, 12, 4, 4, 4, 4, 14}},      {'2', {14, 17, 1, 6, 8, 16, 31}},    {'3', {30, 1, 1, 14, 1, 1, 30}},
    {'4', {2, 6, 10, 18, 31, 2, 2}},     {'5', {31, 16, 30, 1, 1, 17, 14}},   {'6', {14, 16, 16, 30, 17, 17, 14}},
    {'7', {31, 1, 2, 4, 8, 8, 8}},       {'8', {14, 17, 17, 14, 17, 17, 14}}, {'9', {14, 17, 17, 15, 1, 1, 14}},
    {'.', {0, 0, 0, 0, 0, 12, 12}},      {',', {0, 0, 0, 0, 12, 4, 8}},       {':', {0, 12, 12, 0, 12, 12, 0}},
    {'-', {0, 0, 0, 31, 0, 0, 0}},       {'+', {0, 4, 4, 31, 4, 4, 0}},       {'/', {1, 1, 2, 4, 8, 16, 16}},
    {'%', {25, 25, 2, 4, 8, 19, 19}},    {'!', {4, 4, 4, 4, 4, 0, 4}},        {'?', {14, 17, 1, 6, 4, 0, 4}},
    {'(', {2, 4, 8, 8, 8, 4, 2}},        {')', {8, 4, 2, 2, 2, 4, 8}},        {'\'', {4, 4, 8, 0, 0, 0, 0}},
};

static void draw_text(canvas *c, const char *t, int cy, int s, uint32_t col) {
    int n = (int)strlen(t);
    while (s > 1 && n * 6 * s > c->w - 32) {
        s--;
    }
    int x = (c->w - (n * 6 - 1) * s) / 2;
    for (; *t; t++, x += 6 * s) {
        char ch = *t >= 'a' && *t <= 'z' ? *t - 32 : *t;
        for (unsigned g = 0; g < sizeof FONT / sizeof *FONT; g++) {
            if (FONT[g].ch == ch) {
                for (int j = 0; j < 7; j++) {
                    for (int i = 0; i < 5; i++) {
                        if (FONT[g].row[j] >> (4 - i) & 1) {
                            box(c, x + i * s, cy + j * s, s, s, col);
                        }
                    }
                }
            }
        }
    }
}

#define BLOCKS 20

static void draw_bar(canvas *c, const palette *p, const screen_state *st, int y, int u) {
    int block = 4 * u, gap = u, w = BLOCKS * (block + gap) - gap, x = (c->w - w) / 2, h = 5 * u;
    for (int i = 0; i < BLOCKS; i++) {
        int on = st->percent >= 0 ? i * 100 < st->percent * BLOCKS
                                  : ((i - st->tick) % BLOCKS + BLOCKS) % BLOCKS >= BLOCKS - 5;
        box(c, x + i * (block + gap), y, block, h, on ? p->logo : mix(p->back, p->logo, 50));
    }
}

static void draw_screen(canvas *c, const palette *p, const screen_state *st) {
    int s = c->w / (LOGO_W + 18), t = c->w / 150; /* 640 wide: 13 and 4 */
    if (t < 1) {
        t = 1;
    }
    int y = c->h * 27 / 100;
    box(c, 0, 0, c->w, c->h, p->back);
    draw_logo(c, p, (c->w - LOGO_W * s) / 2, y, s);
    y += LOGO_H * s + 7 * s;
    draw_text(c, st->title, y, t, p->text);
    y += 7 * t + 3 * s;
    if (!st->failed) {
        draw_bar(c, p, st, y, t);
        y += 5 * t + 3 * s;
    }
    draw_text(c, st->detail, y, t > 1 ? t - 1 : 1, p->dim);
    draw_text(c, st->hint, c->h - 8 * s, t > 1 ? t - 1 : 1, p->dim);
}
#endif
