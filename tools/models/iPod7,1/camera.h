/* iPod7,1: the sensors IMX229 (rear, channel 0) and IMX190 (front, channel 1), for n0ir_h6isp.c, which includes this
 * after its H6ISPPreset. Taken out of that file: Skeuse's h6isp_mediacapture.c, changed for iPod7,1 on 2026-12-25.
 * Copyright (C) 2026  KiwiOnGit, n0ir contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#define CAMERA_FIRMWARE      "adc-athena.bin"
#define CAMERA_PHOTO_WIDTH   3264
#define CAMERA_PHOTO_HEIGHT  2448
/* what iOS 6 is told: the sensors of iPhone5,1 */
#define CAMERA_REAR_ID       0x0149
#define CAMERA_FRONT_ID      0x9760
#define CAMERA_REAR_FNUMBER  2.2
#define CAMERA_FRONT_FNUMBER 2.4
#define CAMERA_REAR_FOCAL    4.15
#define CAMERA_FRONT_FOCAL   2.15

typedef struct {
    uint32_t w, h, pf;
    int32_t min_fps, max_fps;
} FmtSpec;

static const FmtSpec kBackFormats[5] = {
    {640, 480, PIXFMT_420V, 1, 30},   {960, 540, PIXFMT_420V, 1, 30},    {1280, 720, PIXFMT_420V, 1, 30},
    {1920, 1080, PIXFMT_420V, 1, 30}, {3264, 2448, PIXFMT_420F, 15, 20}, /* AVCaptureSessionPresetPhoto */
};
static const FmtSpec kFrontFormats[5] = {
    {640, 480, PIXFMT_420V, 1, 30},  {352, 288, PIXFMT_420V, 1, 30},   {960, 540, PIXFMT_420V, 1, 30},
    {1280, 720, PIXFMT_420V, 1, 30}, {1280, 960, PIXFMT_420F, 15, 30}, /* AVCaptureSessionPresetPhoto */
};

/* Calibration files, by the module maker (mod_id >> 4); any other maker uses the first one,
 * as Apple's H6ISPSetfileSelector does. The sizes are the ones it passes on. */
static const char *pick_setfile(uint32_t ch, uint16_t mod_id, uint32_t sf_variant, size_t *out_exact_len) {
    uint8_t vendor = (uint8_t)(mod_id >> 4);
    (void)sf_variant;
    if (ch == 0) {
        *out_exact_len = 0xa2a0;
        return vendor == 2 ? "IMX229_setfile_8522_01XX.bin" : "IMX229_setfile_8521_01XX.bin";
    }
    *out_exact_len = 0xa710;
    return vendor == 2 ? "IMX190_setfile_1422_01XX.bin" : "IMX190_setfile_1421_01XX.bin";
}

/* Modes and crops from h6ispOutputPreset_IMX229 / _IMX190 in iOS 10.2.1's own plug-in. */
static void choose_isp_preset(uint32_t ch, uint32_t out_w, uint32_t out_h, H6ISPPreset *p) {
    int wide = out_w * 100 > out_h * 155; /* about 16:9 */
    memset(p, 0, sizeof(*p));
    if (ch == 0) {
        if (wide) {
            preset_set(p, 1, 4, 4, 3264, 1836);
        } else if (out_w > 1632) {
            preset_set(p, 0, 4, 4, 3264, 2448); /* full sensor */
        } else {
            preset_set(p, 3, 4, 4, 1632, 1224); /* binned 2x2 */
        }
    } else {
        if (wide) {
            preset_set(p, 1, 0, 96, 1376, 776);
        } else {
            preset_set(p, 1, 48, 4, 1280, 960);
        }
    }
}

/* The front sensor is mounted the other way round from the rear one. */
static int camera_needs_rotate180(uint32_t channel) {
    return channel == 1;
}
