/* iPhone6,1: the sensors IMX164 or IMX149 (rear, channel 0) and OV9762 or OV9760 (front, channel 1), for n0ir_h6isp.c,
 * which includes this after its H6ISPPreset. AppleH6CamIn reports which ones a unit has (GetModuleParams): IMX164 and
 * OV9762 on the tested A1533. The other two follow iOS 10.2.1's plug-in and were not tried on a device.
 * Copyright (C) 2026  n0ir contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

/* the device tree's isp/sensor-type; the firmware picks its board settings by it (found by Sundance) */
#define CAMERA_SENSOR_TYPE   0x11
/* Apple's plug-in runs the A7's ISP on its fast clock all the time, and that of later chips only when needed */
#define CAMERA_FAST_CLOCK    1
#define CAMERA_FIRMWARE      "adc-athena.bin"
#define CAMERA_PHOTO_WIDTH   3264
#define CAMERA_PHOTO_HEIGHT  2448
/* what iOS 6 is told: the sensors of iPhone5,1 */
#define CAMERA_REAR_ID       0x0149
#define CAMERA_FRONT_ID      0x9760
#define CAMERA_REAR_FNUMBER  2.2
#define CAMERA_FRONT_FNUMBER 2.4
#define CAMERA_REAR_FOCAL    4.12
#define CAMERA_FRONT_FOCAL   2.15

/* Calibration files, by sensor and module maker, as Apple's H6ISPSetfileSelector picks them: the maker is mod_id >> 4
 * for IMX164 and OV9762, and mod_id itself for the other two. The sizes are the ones it passes on. A sensor that could
 * not be read counts as the tested one. */
static const char *pick_setfile(uint32_t ch, uint16_t sensor, uint16_t mod_id, size_t *out_exact_len) {
    uint8_t vendor = (uint8_t)(mod_id >> 4);
    if (sensor == 0x0149) {
        *out_exact_len = 0x33d8;
        return mod_id == 3 ? "IMX149_setfile_8723_01XX.bin" : "IMX149_setfile_8721_01XX.bin";
    }
    if (sensor == 0x9760) {
        *out_exact_len = 0x38d0;
        return mod_id == 3 ? "OV9760_setfile_4413_02XX.bin" : "OV9760_setfile_4441_02XX.bin";
    }
    if (ch == 0) {
        *out_exact_len = 0x3438;
        return vendor == 2 ? "IMX164_setfile_8122_01XX.bin" : "IMX164_setfile_8121_01XX.bin";
    }
    *out_exact_len = 0xa7f4;
    return vendor == 3   ? "OV9762_setfile_7153_01XX.bin"
           : vendor == 2 ? "OV9762_setfile_7152_01XX.bin"
                         : "OV9762_setfile_7151_01XX.bin";
}

/* Modes and crops from h6ispOutputPreset_IMX164 / _IMX149 / _OV9762 / _OV9760 in iOS 10.2.1's own plug-in. */
static void choose_isp_preset(uint32_t ch, uint16_t sensor, uint32_t out_w, uint32_t out_h, H6ISPPreset *p) {
    int wide = out_w * 100 > out_h * 155; /* about 16:9 */
    memset(p, 0, sizeof(*p));
    if (ch == 0) {
        if (wide && sensor == 0x0149) {
            preset_set(p, 1, 0, 0, 3072, 1728);
        } else if (wide) {
            preset_set(p, 1, 0, 0, 3264, 1836);
        } else if (out_w > 1632) {
            preset_set(p, 0, 0, 0, 3264, 2448); /* full sensor */
        } else {
            preset_set(p, 2, 0, 0, 1632, 1224); /* binned 2x2 */
        }
    } else {
        if (wide && sensor == 0x9760) {
            preset_set(p, 1, 0, 0, 1472, 828);
        } else if (wide) {
            preset_set(p, 1, 0, 0, 1376, 776);
        } else {
            preset_set(p, 0, 0, 0, 1280, 960);
        }
    }
}

/* None: turning the front one (OV9762), as on iPod7,1, shows it upside down. */
static int camera_needs_rotate180(uint32_t channel) {
    (void)channel;
    return 0;
}
