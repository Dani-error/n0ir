/*
 * Skeuse - iOS 6.1.4 on iPhone SE (1st gen, A9).
 * Copyright (C) 2026  KiwiOnGit
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

/* n0ir_h264enc: iOS 6 VideoToolbox H.264 encoder on x264, installed as H264H2.videoencoder.
 *
 * iOS 6's own H264H2.videoencoder drives an encoder block the A8 does not have. The plug-in interface is
 * Skeuse's h264h2_videoencoder.c, which stored raw macroblocks; here x264 encodes, on both cores with sliced
 * threads, so every frame goes out before the next comes in. Built by tools/scripts/build_video_encoder.sh. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#include <fcntl.h>
#include <unistd.h>
#include <dlfcn.h>
#include <pthread.h>
#include <sched.h>
#include <arm_neon.h>
#include "x264.h"

typedef const void *CFTypeRef;
typedef const void *CFAllocatorRef;
typedef const void *CFStringRef;
typedef const void *CFDictionaryRef;
typedef void *CFMutableDictionaryRef;
typedef const void *CFArrayRef;
typedef const void *CFDataRef;
typedef const void *CFNumberRef;
typedef const void *CFBooleanRef;
typedef long CFIndex;
typedef int32_t OSStatus;
typedef uint32_t CMVideoCodecType;

typedef struct {
    int32_t width;
    int32_t height;
} CMVideoDimensions;

typedef struct {
    int64_t value;
    int32_t timescale;
    uint32_t flags;
    int64_t epoch;
} CMTime;

typedef struct {
    CMTime duration;
    CMTime presentationTimeStamp;
    CMTime decodeTimeStamp;
} CMSampleTimingInfo;

/* Dynamic function pointers */
static CFAllocatorRef *p_kCFAllocatorDefault;
static CFAllocatorRef *p_kCFAllocatorMalloc;
static CFBooleanRef *p_kCFBooleanTrue;
static CFBooleanRef *p_kCFBooleanFalse;
static const void *p_kCFTypeDictionaryKeyCallBacks;
static const void *p_kCFTypeDictionaryValueCallBacks;

static CFStringRef (*p_CFStringCreateWithCString)(CFAllocatorRef, const char *, uint32_t);
static CFDataRef (*p_CFDataCreate)(CFAllocatorRef, const uint8_t *, CFIndex);
static CFNumberRef (*p_CFNumberCreate)(CFAllocatorRef, int, const void *);
static CFMutableDictionaryRef (*p_CFDictionaryCreateMutable)(CFAllocatorRef, CFIndex, const void *, const void *);
static void (*p_CFDictionarySetValue)(CFMutableDictionaryRef, const void *, const void *);
static const void *(*p_CFArrayGetValueAtIndex)(CFArrayRef, CFIndex);
static CFIndex (*p_CFArrayGetCount)(CFArrayRef);
static void (*p_CFRelease)(CFTypeRef);
static CFTypeRef (*p_CFRetain)(CFTypeRef);
static uint8_t (*p_CFStringGetCString)(CFStringRef, char *, CFIndex, uint32_t);
static uint8_t (*p_CFNumberGetValue)(CFNumberRef, int, void *);
static unsigned long (*p_CFNumberGetTypeID)(void);
static unsigned long (*p_CFGetTypeID)(CFTypeRef);
static double (*p_CFAbsoluteTimeGetCurrent)(void);
static const void *(*p_CFDictionaryGetValue)(CFDictionaryRef, const void *);
static void *(*p_CFArrayCreateMutable)(CFAllocatorRef, CFIndex, const void *);
static void (*p_CFArrayAppendValue)(void *, const void *);
static const void *p_kCFTypeArrayCallBacks;

static OSStatus (*p_CMDerivedObjectCreate)(CFAllocatorRef, const void *, uint32_t, void **);
static void *(*p_CMBaseObjectGetDerivedStorage)(void *);
static OSStatus (*p_CMBlockBufferCreateWithMemoryBlock)(CFAllocatorRef, void *, size_t, CFAllocatorRef, const void *,
                                                        size_t, size_t, uint32_t, void **);
static OSStatus (*p_CMSampleBufferCreate)(CFAllocatorRef, void *, uint8_t, void *, void *, void *, CFIndex, CFIndex,
                                          const CMSampleTimingInfo *, CFIndex, const size_t *, void **);
static CFArrayRef (*p_CMSampleBufferGetSampleAttachmentsArray)(void *, uint8_t);

static uint32_t (*p_CVPixelBufferGetPixelFormatType)(void *);
static size_t (*p_CVPixelBufferGetWidth)(void *);
static size_t (*p_CVPixelBufferGetHeight)(void *);
static OSStatus (*p_CVPixelBufferLockBaseAddress)(void *, uint32_t);
static OSStatus (*p_CVPixelBufferUnlockBaseAddress)(void *, uint32_t);
static void *(*p_CVPixelBufferGetBaseAddress)(void *);
static size_t (*p_CVPixelBufferGetBytesPerRow)(void *);
static void *(*p_CVPixelBufferGetBaseAddressOfPlane)(void *, size_t);
static size_t (*p_CVPixelBufferGetBytesPerRowOfPlane)(void *, size_t);

static uint32_t (*p_VTVideoEncoderGetClassID)(void);
static OSStatus (*p_VTRegisterVideoEncoder)(CMVideoCodecType, OSStatus (*)(CMVideoCodecType, CFAllocatorRef, void **));
static OSStatus (*p_VTEncoderSessionSetPixelBufferAttributes)(void *, CFDictionaryRef);
static OSStatus (*p_VTEncoderSessionCreateVideoFormatDescription)(void *, CMVideoCodecType, int32_t, int32_t,
                                                                  CFDictionaryRef, void **);
static OSStatus (*p_VTEncoderSessionEmitEncodedFrame)(void *, void *, OSStatus, uint32_t, void *);

static CFStringRef *p_kCVPixelBufferPixelFormatTypeKey;
static CFStringRef *p_kCVPixelBufferWidthKey;
static CFStringRef *p_kCVPixelBufferHeightKey;
static CFStringRef *p_kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms;
static CFStringRef *p_kCMSampleAttachmentKey_NotSync;

static int g_syms_ready = 0;

static void h264log(const char *fmt, ...) {
    char buf[256];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n <= 0) {
        return;
    }
    if (n >= (int)sizeof(buf)) {
        n = (int)sizeof(buf) - 1;
    }
    int fd = open("/var/mobile/Library/Logs/h264enc.log", O_WRONLY | O_APPEND); // only if `n0ir ios6 debug` made it
    if (fd >= 0) {
        (void)write(fd, buf, (size_t)n);
        close(fd);
    }
}

#define LOAD_SYM(h, name)                                                                                              \
    do {                                                                                                               \
        p_##name = dlsym(h, #name);                                                                                    \
        if (!p_##name) {                                                                                               \
            h264log("[h264enc] missing sym %s\n", #name);                                                              \
            return -1;                                                                                                 \
        }                                                                                                              \
    } while (0)

static int resolve_symbols(void) {
    if (g_syms_ready) {
        return 0;
    }
    void *hCF = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_LAZY);
    void *hCM = dlopen("/System/Library/Frameworks/CoreMedia.framework/CoreMedia", RTLD_LAZY);
    void *hCV = dlopen("/System/Library/Frameworks/CoreVideo.framework/CoreVideo", RTLD_LAZY);
    void *hVT = dlopen("/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox", RTLD_LAZY);
    if (!hCF || !hCM || !hCV || !hVT) {
        return -1;
    }

    LOAD_SYM(hCF, kCFAllocatorDefault);
    LOAD_SYM(hCF, kCFAllocatorMalloc);
    LOAD_SYM(hCF, kCFBooleanTrue);
    LOAD_SYM(hCF, kCFBooleanFalse);
    p_kCFTypeDictionaryKeyCallBacks = dlsym(hCF, "kCFTypeDictionaryKeyCallBacks");
    p_kCFTypeDictionaryValueCallBacks = dlsym(hCF, "kCFTypeDictionaryValueCallBacks");
    LOAD_SYM(hCF, CFStringCreateWithCString);
    LOAD_SYM(hCF, CFDataCreate);
    LOAD_SYM(hCF, CFNumberCreate);
    LOAD_SYM(hCF, CFDictionaryCreateMutable);
    LOAD_SYM(hCF, CFDictionarySetValue);
    LOAD_SYM(hCF, CFArrayGetValueAtIndex);
    LOAD_SYM(hCF, CFArrayGetCount);
    LOAD_SYM(hCF, CFRelease);
    LOAD_SYM(hCF, CFRetain);
    LOAD_SYM(hCF, CFStringGetCString);
    LOAD_SYM(hCF, CFNumberGetValue);
    LOAD_SYM(hCF, CFNumberGetTypeID);
    LOAD_SYM(hCF, CFGetTypeID);
    LOAD_SYM(hCF, CFAbsoluteTimeGetCurrent);
    LOAD_SYM(hCF, CFDictionaryGetValue);
    LOAD_SYM(hCF, CFArrayCreateMutable);
    LOAD_SYM(hCF, CFArrayAppendValue);
    LOAD_SYM(hCF, kCFTypeArrayCallBacks);

    LOAD_SYM(hCM, CMDerivedObjectCreate);
    LOAD_SYM(hCM, CMBaseObjectGetDerivedStorage);
    LOAD_SYM(hCM, CMBlockBufferCreateWithMemoryBlock);
    LOAD_SYM(hCM, CMSampleBufferCreate);
    LOAD_SYM(hCM, CMSampleBufferGetSampleAttachmentsArray);
    LOAD_SYM(hCM, kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms);
    LOAD_SYM(hCM, kCMSampleAttachmentKey_NotSync);

    LOAD_SYM(hCV, CVPixelBufferGetPixelFormatType);
    LOAD_SYM(hCV, CVPixelBufferGetWidth);
    LOAD_SYM(hCV, CVPixelBufferGetHeight);
    LOAD_SYM(hCV, CVPixelBufferLockBaseAddress);
    LOAD_SYM(hCV, CVPixelBufferUnlockBaseAddress);
    LOAD_SYM(hCV, CVPixelBufferGetBaseAddress);
    LOAD_SYM(hCV, CVPixelBufferGetBytesPerRow);
    LOAD_SYM(hCV, CVPixelBufferGetBaseAddressOfPlane);
    LOAD_SYM(hCV, CVPixelBufferGetBytesPerRowOfPlane);
    LOAD_SYM(hCV, kCVPixelBufferPixelFormatTypeKey);
    LOAD_SYM(hCV, kCVPixelBufferWidthKey);
    LOAD_SYM(hCV, kCVPixelBufferHeightKey);

    LOAD_SYM(hVT, VTVideoEncoderGetClassID);
    LOAD_SYM(hVT, VTRegisterVideoEncoder);
    LOAD_SYM(hVT, VTEncoderSessionSetPixelBufferAttributes);
    LOAD_SYM(hVT, VTEncoderSessionCreateVideoFormatDescription);
    LOAD_SYM(hVT, VTEncoderSessionEmitEncodedFrame);

    g_syms_ready = 1;
    return 0;
}

/* Two rows of BGRA to video-range BT.601 NV12 (the matrix H6ISP.mediacapture used to make the BGRA). */
static void bgra_rows(const uint8_t *s0, const uint8_t *s1, uint8_t *y0, uint8_t *y1, uint8_t *uv, int w) {
    int x = 0;
    const uint8x8_t kr = vdup_n_u8(66), kg = vdup_n_u8(129), kb = vdup_n_u8(25);
    for (; x + 16 <= w; x += 16) {
        uint8x16x4_t a = vld4q_u8(s0 + x * 4), b = vld4q_u8(s1 + x * 4);
#define LUMA(p, half)                                                                                                  \
    vrshrn_n_u16(vmlal_u8(vmlal_u8(vmull_u8(half(p.val[2]), kr), half(p.val[1]), kg), half(p.val[0]), kb), 8)
        const uint8x16_t k16 = vdupq_n_u8(16);
        vst1q_u8(y0 + x, vaddq_u8(vcombine_u8(LUMA(a, vget_low_u8), LUMA(a, vget_high_u8)), k16));
        vst1q_u8(y1 + x, vaddq_u8(vcombine_u8(LUMA(b, vget_low_u8), LUMA(b, vget_high_u8)), k16));
#undef LUMA
        /* mean of each 2x2 block */
#define MEAN(c) vreinterpretq_s16_u16(vrshrq_n_u16(vpadalq_u8(vpaddlq_u8(a.val[c]), b.val[c]), 2))
        int16x8_t B = MEAN(0), G = MEAN(1), R = MEAN(2), k128 = vdupq_n_s16(128);
#undef MEAN
        int16x8_t u = vmlaq_n_s16(vmlaq_n_s16(vmulq_n_s16(B, 112), G, -74), R, -38);
        int16x8_t v = vmlaq_n_s16(vmlaq_n_s16(vmulq_n_s16(R, 112), G, -94), B, -18);
        uint8x8x2_t o = {
            {vqmovun_s16(vaddq_s16(vrshrq_n_s16(u, 8), k128)), vqmovun_s16(vaddq_s16(vrshrq_n_s16(v, 8), k128))}};
        vst2_u8(uv + x, o);
    }
    for (; x < w; x++) {
        const uint8_t *p = s0 + x * 4, *q = s1 + x * 4;
        y0[x] = 16 + ((66 * p[2] + 129 * p[1] + 25 * p[0] + 128) >> 8);
        y1[x] = 16 + ((66 * q[2] + 129 * q[1] + 25 * q[0] + 128) >> 8);
        if (!(x & 1)) {
            uv[x] = 128 + ((112 * p[0] - 74 * p[1] - 38 * p[2] + 128) >> 8);
            uv[x + 1] = 128 + ((112 * p[2] - 94 * p[1] - 18 * p[0] + 128) >> 8);
        }
    }
}

/* ---------------- Encoder Instance State ---------------- */
typedef struct {
    void *session;
    void *fmtDesc;
    x264_t *x264;
    uint8_t *nv12; /* converted BGRA input */
    int32_t width;
    int32_t height;
    int32_t bitrate; /* bit/s, 0 = pick from the size */
    int32_t fps;
    int64_t pts;
    uint32_t frame_count;
    double busy, worst; /* seconds spent per 30 frames, for the log */
    double convert;     /* of which on BGRA input */
    double bytes;
} Encoder;

/* CMBaseClass callbacks */
static void enc_finalize(void *obj) {
    Encoder *enc = (Encoder *)p_CMBaseObjectGetDerivedStorage(obj);
    if (enc) {
        h264log("[h264enc] Finalize (frames=%u)\n", enc->frame_count);
        if (enc->x264) {
            x264_encoder_close(enc->x264);
        }
        free(enc->nv12);
        enc->x264 = NULL;
        enc->nv12 = NULL;
        if (enc->fmtDesc) {
            p_CFRelease(enc->fmtDesc);
            enc->fmtDesc = NULL;
        }
    }
}

static CFStringRef enc_copy_debug_desc(void *obj) {
    (void)obj;
    return p_CFStringCreateWithCString(*p_kCFAllocatorDefault, "n0ir x264 VideoEncoder", 0x08000100);
}

static OSStatus enc_copy_property(void *obj, CFStringRef key, CFAllocatorRef alloc, void *valueOut) {
    (void)obj;
    (void)key;
    (void)alloc;
    if (valueOut) {
        *(void **)valueOut = NULL;
    }
    return -12784; /* kCMBaseObjectError_PropertyNotFound */
}

/* What the capture settings ask for. Only the bitrate and the frame rate change anything. */
static const char *const kProps[] = {
    "AverageBitRate",
    "ExpectedFrameRate",
    "MaxKeyFrameInterval",
    "MaxKeyFrameIntervalDuration",
    "ProfileLevel",
    "AllowFrameReordering",
    "AllowTemporalCompression",
    "H264EntropyMode",
    "NumberOfSlices",
    "NumberOfParallelCores",
    "Priority",
    "RealTime",
    "ThrottleForBackground",
    "ClientPID",
    "FigThreadPriority",
    "InputQueueMaxCount",
};

/* x264 is built with pthread_create renamed to this. The recorder asks for a low thread priority (14), and at the
 * default one the slice threads lose the processor to the rest of the camera: 45 ms a frame against 12 ms alone. */
int n0ir_pthread_create(pthread_t *t, const pthread_attr_t *a, void *(*fn)(void *), void *arg) {
    int e = pthread_create(t, a, fn, arg);
    struct sched_param sp = {.sched_priority = 47};
    if (!e) {
        pthread_setschedparam(*t, SCHED_OTHER, &sp);
    }
    return e;
}

static int32_t number(const void *v) {
    int32_t n = 0;
    if (v && p_CFGetTypeID(v) == p_CFNumberGetTypeID()) {
        p_CFNumberGetValue(v, 3 /* SInt32 */, &n);
    }
    return n;
}

static void x264_settings(Encoder *enc, x264_param_t *p) {
    int kbps = enc->bitrate > 0 ? enc->bitrate / 1000 : enc->width * enc->height / 90; /* 720p: 10 Mbit/s */
    p->rc.i_rc_method = X264_RC_ABR;
    p->rc.i_bitrate = kbps;
    p->rc.i_vbv_max_bitrate = kbps * 3 / 2;
    p->rc.i_vbv_buffer_size = kbps;
}

static OSStatus enc_set_property(void *obj, CFStringRef key, const void *value) {
    Encoder *enc = (Encoder *)p_CMBaseObjectGetDerivedStorage(obj);
    char k[64] = "?";
    p_CFStringGetCString(key, k, sizeof(k), 0x08000100);
    int32_t n = number(value);
    h264log("[h264enc] SetProperty %s = %d\n", k, (int)n);
    if (!enc || n <= 0) {
        return 0; /* everything else is accepted and ignored */
    }
    if (!strcmp(k, "AverageBitRate")) {
        enc->bitrate = n;
        if (enc->x264) {
            x264_param_t p;
            x264_encoder_parameters(enc->x264, &p);
            x264_settings(enc, &p);
            x264_encoder_reconfig(enc->x264, &p);
        }
    } else if (!strcmp(k, "ExpectedFrameRate") && !enc->x264) {
        enc->fps = n > 60 ? 60 : n;
    }
    return 0;
}

static void x264_message(void *arg, int level, const char *fmt, va_list ap) {
    (void)arg;
    (void)level;
    char b[200];
    vsnprintf(b, sizeof(b), fmt, ap);
    h264log("[x264] %s", b);
}

/* Open x264 and return its SPS and PPS, without their length prefixes. */
static int open_x264(Encoder *enc, uint8_t *sps, size_t *sps_len, uint8_t *pps, size_t *pps_len) {
    x264_param_t p;
    if (x264_param_default_preset(&p, "ultrafast", "zerolatency") < 0) {
        return -1;
    }
    p.i_width = enc->width;
    p.i_height = enc->height;
    p.i_csp = X264_CSP_NV12;
    p.i_threads = 2;
    p.i_fps_num = enc->fps ? enc->fps : 30;
    p.i_fps_den = 1;
    p.i_timebase_num = 1;
    p.i_timebase_den = p.i_fps_num;
    p.b_vfr_input = 0;
    p.i_keyint_max = p.i_fps_num;
    p.b_annexb = 0;
    p.b_repeat_headers = 0;
    p.vui.b_fullrange = 0;
    p.vui.i_colmatrix = 6; /* BT.601, see bgra_rows */
    p.pf_log = x264_message;
    p.i_log_level = X264_LOG_WARNING;
    x264_settings(enc, &p);
    if (x264_param_apply_profile(&p, "baseline") < 0) {
        return -1;
    }
    enc->x264 = x264_encoder_open(&p);
    if (!enc->x264) {
        return -1;
    }
    x264_nal_t *nal;
    int n;
    *sps_len = *pps_len = 0;
    if (x264_encoder_headers(enc->x264, &nal, &n) < 0) {
        return -1;
    }
    for (int i = 0; i < n; i++) {
        size_t len = nal[i].i_payload - 4;
        if (nal[i].i_type == NAL_SPS && len <= 64) {
            memcpy(sps, nal[i].p_payload + 4, len);
            *sps_len = len;
        }
        if (nal[i].i_type == NAL_PPS && len <= 32) {
            memcpy(pps, nal[i].p_payload + 4, len);
            *pps_len = len;
        }
    }
    return *sps_len && *pps_len ? 0 : -1;
}

/* VTVideoEncoder callbacks */
static OSStatus enc_start_session(void *obj, void *session, CMVideoDimensions dims, CFAllocatorRef alloc) {
    (void)alloc;
    Encoder *enc = (Encoder *)p_CMBaseObjectGetDerivedStorage(obj);
    if (!enc) {
        return -12902;
    }

    enc->session = session;
    enc->width = dims.width > 0 ? dims.width : 640;
    enc->height = dims.height > 0 ? dims.height : 480;
    enc->frame_count = 0;

    h264log("[h264enc] StartSession %dx%d session=%p\n", enc->width, enc->height, session);

    /* BGRA is what H6ISP.mediacapture delivers; NV12 needs no conversion at all */
    CFMutableDictionaryRef attrs = p_CFDictionaryCreateMutable(
        *p_kCFAllocatorDefault, 4, p_kCFTypeDictionaryKeyCallBacks, p_kCFTypeDictionaryValueCallBacks);
    if (attrs) {
        uint32_t bgra = 0x42475241, nv12 = 0x34323076; /* 'BGRA', '420v' */
        CFNumberRef n0 = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &bgra);
        CFNumberRef n1 = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &nv12);
        void *nFmt = p_CFArrayCreateMutable(*p_kCFAllocatorDefault, 2, p_kCFTypeArrayCallBacks);
        p_CFArrayAppendValue(nFmt, n0);
        p_CFArrayAppendValue(nFmt, n1);
        p_CFRelease(n0);
        p_CFRelease(n1);
        CFNumberRef nW = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &enc->width);
        CFNumberRef nH = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &enc->height);
        p_CFDictionarySetValue(attrs, *p_kCVPixelBufferPixelFormatTypeKey, nFmt);
        p_CFDictionarySetValue(attrs, *p_kCVPixelBufferWidthKey, nW);
        p_CFDictionarySetValue(attrs, *p_kCVPixelBufferHeightKey, nH);
        p_VTEncoderSessionSetPixelBufferAttributes(session, attrs);
        p_CFRelease(nFmt);
        p_CFRelease(nW);
        p_CFRelease(nH);
        p_CFRelease(attrs);
    }

    /* Build SPS, PPS, and ISO 14496-15 avcC box */
    uint8_t sps[64], pps[32], avcc[128];
    size_t sps_len, pps_len;
    if (open_x264(enc, sps, &sps_len, pps, &pps_len)) {
        h264log("[h264enc] x264 did not open\n");
        return -12902;
    }
    size_t p = 0;
    avcc[p++] = 1;      /* configurationVersion */
    avcc[p++] = sps[1]; /* AVCProfileIndication */
    avcc[p++] = sps[2]; /* profile_compatibility */
    avcc[p++] = sps[3]; /* AVCLevelIndication */
    avcc[p++] = 0xff;   /* 6 bits reserved + lengthSizeMinusOne=3 (4 bytes) */
    avcc[p++] = 0xe1;   /* 3 bits reserved + numOfSPS=1 */
    avcc[p++] = (uint8_t)(sps_len >> 8);
    avcc[p++] = (uint8_t)(sps_len & 0xff);
    memcpy(avcc + p, sps, sps_len);
    p += sps_len;
    avcc[p++] = 1; /* numOfPPS=1 */
    avcc[p++] = (uint8_t)(pps_len >> 8);
    avcc[p++] = (uint8_t)(pps_len & 0xff);
    memcpy(avcc + p, pps, pps_len);
    p += pps_len;

    CFDataRef avccData = p_CFDataCreate(*p_kCFAllocatorDefault, avcc, (CFIndex)p);
    CFStringRef kAvcC = p_CFStringCreateWithCString(*p_kCFAllocatorDefault, "avcC", 0x08000100);
    CFMutableDictionaryRef atoms = p_CFDictionaryCreateMutable(
        *p_kCFAllocatorDefault, 1, p_kCFTypeDictionaryKeyCallBacks, p_kCFTypeDictionaryValueCallBacks);
    p_CFDictionarySetValue(atoms, kAvcC, avccData);
    CFMutableDictionaryRef exts = p_CFDictionaryCreateMutable(
        *p_kCFAllocatorDefault, 1, p_kCFTypeDictionaryKeyCallBacks, p_kCFTypeDictionaryValueCallBacks);
    p_CFDictionarySetValue(exts, *p_kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms, atoms);

    OSStatus err = p_VTEncoderSessionCreateVideoFormatDescription(session, 0x61766331 /* 'avc1' */, enc->width,
                                                                  enc->height, exts, &enc->fmtDesc);
    h264log("[h264enc] CreateVideoFormatDescription err=%d fmtDesc=%p\n", (int)err, enc->fmtDesc);

    p_CFRelease(exts);
    p_CFRelease(atoms);
    p_CFRelease(kAvcC);
    p_CFRelease(avccData);
    return err;
}

static OSStatus enc_encode_frame(void *obj, void *frame, void *pixelBuffer, CMTime pts, CMTime dur,
                                 CFDictionaryRef frameProps, unsigned long *infoFlagsOut) {
    (void)frameProps;
    Encoder *enc = (Encoder *)p_CMBaseObjectGetDerivedStorage(obj);
    if (!enc || !enc->session || !enc->fmtDesc || !enc->x264 || !pixelBuffer) {
        return -12902;
    }
    double t0 = p_CFAbsoluteTimeGetCurrent();
    int w = enc->width, h = enc->height;
    if ((int)p_CVPixelBufferGetWidth(pixelBuffer) < w || (int)p_CVPixelBufferGetHeight(pixelBuffer) < h) {
        h264log("[h264enc] picture is smaller than %dx%d\n", w, h);
        return -12902;
    }
    if (p_CVPixelBufferLockBaseAddress(pixelBuffer, 1) != 0) {
        return -12902;
    }

    x264_picture_t in, out;
    x264_picture_init(&in);
    in.img.i_csp = X264_CSP_NV12;
    in.img.i_plane = 2;
    in.i_pts = enc->pts++;
    uint32_t fmt = p_CVPixelBufferGetPixelFormatType(pixelBuffer);
    if (fmt == 0x42475241 /* 'BGRA' */) {
        int stride = (w + 15) & ~15;
        if (!enc->nv12) {
            enc->nv12 = malloc(stride * (h + 1) * 3 / 2);
        }
        const uint8_t *src = p_CVPixelBufferGetBaseAddress(pixelBuffer);
        size_t bpr = p_CVPixelBufferGetBytesPerRow(pixelBuffer);
        in.img.plane[0] = enc->nv12;
        in.img.plane[1] = enc->nv12 ? enc->nv12 + stride * h : NULL;
        in.img.i_stride[0] = in.img.i_stride[1] = stride;
        for (int y = 0; src && enc->nv12 && y + 1 < h; y += 2) {
            bgra_rows(src + y * bpr, src + (y + 1) * bpr, in.img.plane[0] + y * stride,
                      in.img.plane[0] + (y + 1) * stride, in.img.plane[1] + y / 2 * stride, w);
        }
        if (!src) {
            in.img.plane[0] = NULL;
        }
        enc->convert += p_CFAbsoluteTimeGetCurrent() - t0;
    } else {
        in.img.plane[0] = p_CVPixelBufferGetBaseAddressOfPlane(pixelBuffer, 0);
        in.img.plane[1] = p_CVPixelBufferGetBaseAddressOfPlane(pixelBuffer, 1);
        in.img.i_stride[0] = p_CVPixelBufferGetBytesPerRowOfPlane(pixelBuffer, 0);
        in.img.i_stride[1] = p_CVPixelBufferGetBytesPerRowOfPlane(pixelBuffer, 1);
    }
    x264_nal_t *nal;
    int count = 0, len = -1;
    if (in.img.plane[0] && in.img.plane[1]) {
        len = x264_encoder_encode(enc->x264, &nal, &count, &in, &out);
    }
    p_CVPixelBufferUnlockBaseAddress(pixelBuffer, 1);
    if (len <= 0) {
        h264log("[h264enc] frame %u failed (%d) fmt=0x%08x\n", enc->frame_count, len, fmt);
        return -12902;
    }

    /* x264's NALs are contiguous and already carry 4-byte lengths */
    size_t total_len = (size_t)len;
    uint8_t *data = malloc(total_len);
    if (!data) {
        return -12902;
    }
    memcpy(data, nal[0].p_payload, total_len);
    void *blockBuf = NULL;
    OSStatus err = p_CMBlockBufferCreateWithMemoryBlock(*p_kCFAllocatorDefault, data, total_len, *p_kCFAllocatorMalloc,
                                                        NULL, 0, total_len, 0, &blockBuf);
    if (err != 0 || !blockBuf) {
        free(data);
        return err ? err : -12902;
    }
    CMSampleTimingInfo timing;
    timing.duration = dur;
    timing.presentationTimeStamp = pts;
    timing.decodeTimeStamp = pts;
    void *sbuf = NULL;
    err = p_CMSampleBufferCreate(*p_kCFAllocatorDefault, blockBuf, 1, NULL, NULL, enc->fmtDesc, 1, 1, &timing, 1,
                                 &total_len, &sbuf);
    p_CFRelease(blockBuf);
    if (err != 0 || !sbuf) {
        return err ? err : -12902;
    }

    if (!out.b_keyframe) {
        CFArrayRef att = p_CMSampleBufferGetSampleAttachmentsArray(sbuf, 1);
        if (att && p_CFArrayGetCount(att) > 0) {
            p_CFDictionarySetValue((CFMutableDictionaryRef)p_CFArrayGetValueAtIndex(att, 0),
                                   *p_kCMSampleAttachmentKey_NotSync, *p_kCFBooleanTrue);
        }
    }
    if (infoFlagsOut) {
        *infoFlagsOut = 0;
    }
    enc->frame_count++;
    double t = p_CFAbsoluteTimeGetCurrent() - t0;
    enc->busy += t;
    enc->bytes += total_len;
    if (t > enc->worst) {
        enc->worst = t;
    }
    if (enc->frame_count == 1 || enc->frame_count % 30 == 0) {
        int n = enc->frame_count == 1 ? 1 : 30;
        h264log("[h264enc] frame %u fmt=0x%08x: %d ms each (%d converting), worst %d ms, %d bytes each\n",
                enc->frame_count, fmt, (int)(enc->busy * 1000 / n), (int)(enc->convert * 1000 / n),
                (int)(enc->worst * 1000), (int)(enc->bytes / n));
        enc->busy = enc->convert = enc->worst = enc->bytes = 0;
    }
    err = p_VTEncoderSessionEmitEncodedFrame(enc->session, frame, 0, 0, sbuf);
    p_CFRelease(sbuf);
    return err;
}

static OSStatus enc_complete_frames(void *obj, CMTime untilPTS) {
    (void)obj;
    (void)untilPTS;
    return 0;
}

static OSStatus enc_copy_supported_props(void *obj, CFDictionaryRef *outDict) {
    (void)obj;
    if (!outDict) {
        return 0;
    }
    /* VideoToolbox refuses any property that is not a key here */
    CFMutableDictionaryRef d = p_CFDictionaryCreateMutable(*p_kCFAllocatorDefault, 0, p_kCFTypeDictionaryKeyCallBacks,
                                                           p_kCFTypeDictionaryValueCallBacks);
    CFDictionaryRef none = p_CFDictionaryCreateMutable(*p_kCFAllocatorDefault, 0, p_kCFTypeDictionaryKeyCallBacks,
                                                       p_kCFTypeDictionaryValueCallBacks);
    for (unsigned i = 0; d && none && i < sizeof(kProps) / sizeof(kProps[0]); i++) {
        CFStringRef k = p_CFStringCreateWithCString(NULL, kProps[i], 0x08000100);
        p_CFDictionarySetValue(d, k, none);
        p_CFRelease(k);
    }
    if (none) {
        p_CFRelease(none);
    }
    *outDict = d;
    return 0;
}

static OSStatus enc_set_properties(void *obj, CFDictionaryRef props) {
    for (unsigned i = 0; props && i < sizeof(kProps) / sizeof(kProps[0]); i++) {
        CFStringRef k = p_CFStringCreateWithCString(NULL, kProps[i], 0x08000100);
        const void *v = p_CFDictionaryGetValue(props, k);
        if (v) {
            enc_set_property(obj, k, v);
        }
        p_CFRelease(k);
    }
    return 0;
}

static OSStatus enc_copy_serializable_props(void *obj, CFAllocatorRef alloc, CFDictionaryRef *outDict) {
    (void)obj;
    if (outDict) {
        *outDict = p_CFDictionaryCreateMutable(alloc ? alloc : *p_kCFAllocatorDefault, 0,
                                               p_kCFTypeDictionaryKeyCallBacks, p_kCFTypeDictionaryValueCallBacks);
    }
    return 0;
}

/* Exact iOS 6 VTVideoEncoder vtable layout (verified from stock H264H2.videoencoder) */
static const struct {
    size_t version;
    size_t storageSize;
    void *equal;
    void *copyFormattingDesc;
    void (*finalize)(void *);
    CFStringRef (*copyDebugDesc)(void *);
    OSStatus (*copyProperty)(void *, CFStringRef, CFAllocatorRef, void *);
    OSStatus (*setProperty)(void *, CFStringRef, const void *);
    void *reserved;
} kEncBaseClass = {
    1, sizeof(Encoder), NULL, NULL, enc_finalize, enc_copy_debug_desc, enc_copy_property, enc_set_property, NULL};

static const struct {
    size_t version;
    OSStatus (*startSession)(void *, void *, CMVideoDimensions, CFAllocatorRef);
    OSStatus (*encodeFrame)(void *, void *, void *, CMTime, CMTime, CFDictionaryRef, unsigned long *);
    OSStatus (*completeFrames)(void *, CMTime);
    OSStatus (*copySupportedProps)(void *, CFDictionaryRef *);
    OSStatus (*setProperties)(void *, CFDictionaryRef);
    OSStatus (*copySerializableProps)(void *, CFAllocatorRef, CFDictionaryRef *);
} kEncVideoEncoderClass = {1,
                           enc_start_session,
                           enc_encode_frame,
                           enc_complete_frames,
                           enc_copy_supported_props,
                           enc_set_properties,
                           enc_copy_serializable_props};

static const struct {
    size_t version;
    const void *baseClass;
    const void *videoEncoderClass;
} kEncVTable = {0, &kEncBaseClass, &kEncVideoEncoderClass};

static OSStatus enc_create_instance(CMVideoCodecType codecType, CFAllocatorRef alloc, void **outEncoder) {
    if (codecType != 0x61766331 /* 'avc1' */) {
        return -12902;
    }
    if (!outEncoder) {
        return -12902;
    }
    *outEncoder = NULL;
    uint32_t classID = p_VTVideoEncoderGetClassID();
    OSStatus err = p_CMDerivedObjectCreate(alloc, &kEncVTable, classID, outEncoder);
    h264log("[h264enc] CreateInstance err=%d enc=%p\n", (int)err, *outEncoder);
    return err;
}

__attribute__((visibility("default"))) void H264H2EncoderRegister(void) {
    if (resolve_symbols() != 0) {
        h264log("[h264enc] H264H2EncoderRegister: symbol resolution failed\n");
        return;
    }
    OSStatus err = p_VTRegisterVideoEncoder(0x61766331 /* 'avc1' */, enc_create_instance);
    h264log("[h264enc] H264H2EncoderRegister: VTRegisterVideoEncoder('avc1') -> %d\n", (int)err);
}
