/*
 * n0ir: what the camera plug-in (n0ir_h6isp.c) takes from iOS 6: types, constants, functions found
 * at run time, and the log.
 * Changed 2026-12-25 from Skeuse's h6isp_mediacapture.c (iPhone8,4, A9): A8 firmware
 * (adc-athena), sensors IMX229 (rear) and IMX190 (front), their modes and calibration files.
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
#ifndef N0IR_H6ISP_SYSTEM_H
#define N0IR_H6ISP_SYSTEM_H

#include <stdint.h>
#include <arm_neon.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdarg.h>

/* -------------------------------------------------------------------------- */
/* libSystem / POSIX / pthread / dlfcn declarations                           */
/* -------------------------------------------------------------------------- */
extern void *malloc(size_t size);
extern void *calloc(size_t count, size_t size);
extern void free(void *ptr);
extern void *memcpy(void *dst, const void *src, size_t n);
extern void *memset(void *s, int c, size_t n);
extern int snprintf(char *str, size_t size, const char *fmt, ...);
extern int vsnprintf(char *str, size_t size, const char *fmt, va_list ap);
extern int open(const char *path, int oflag, ...);
extern long read(int fd, void *buf, size_t nbyte);
extern long write(int fd, const void *buf, size_t nbyte);
extern int64_t lseek(int fd, int64_t offset, int whence);
extern int close(int fd);
extern int usleep(unsigned int usec);
extern void *dlopen(const char *path, int mode);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
extern uint32_t mach_task_self_;
extern uint64_t mach_absolute_time(void);

typedef struct {
    long __sig;
    char __opaque[40];
} pthread_mutex_t;

typedef void *pthread_t;
extern int pthread_mutex_init(pthread_mutex_t *m, const void *attr);
extern int pthread_mutex_lock(pthread_mutex_t *m);
extern int pthread_mutex_unlock(pthread_mutex_t *m);
extern int pthread_mutex_destroy(pthread_mutex_t *m);
extern int pthread_create(pthread_t *t, const void *attr, void *(*fn)(void *), void *arg);
extern int pthread_join(pthread_t t, void **ret);
extern int pthread_detach(pthread_t t);

#define O_RDONLY     0x0000
#define O_WRONLY     0x0001
#define O_APPEND     0x0008
#define O_CREAT      0x0200
#define SEEK_SET     0
#define SEEK_END     2
#define RTLD_NOW     2
#define RTLD_GLOBAL  8
#define RTLD_DEFAULT ((void *)(intptr_t)-2)

/* -------------------------------------------------------------------------- */
/* Base Apple Framework Types (32-bit armv7s ABI)                             */
/* -------------------------------------------------------------------------- */
typedef int32_t OSStatus;
typedef int32_t kern_return_t;
typedef uint32_t mach_port_t;
typedef uint32_t io_object_t;
typedef uint32_t io_service_t;
typedef uint32_t io_connect_t;
typedef void *IONotificationPortRef;

typedef const void *CFTypeRef;
typedef const void *CFAllocatorRef;
typedef const void *CFStringRef;
typedef const void *CFNumberRef;
typedef const void *CFBooleanRef;
typedef const void *CFArrayRef;
typedef void *CFMutableArrayRef;
typedef const void *CFDictionaryRef;
typedef void *CFMutableDictionaryRef;
typedef void *CFRunLoopRef;
typedef void *CFRunLoopSourceRef;
typedef int32_t CFIndex;
typedef double CFTimeInterval;
typedef uint32_t CFTypeID;

typedef void *IOSurfaceRef;
typedef void *CVPixelBufferRef;
typedef void *CVBufferRef;

typedef void *CMBaseObjectRef;
typedef void *FigCaptureDeviceRef;
typedef void *FigCaptureStreamRef;
typedef void *CMClockRef;
typedef void *CMBufferQueueRef;
typedef void *CMVideoFormatDescriptionRef;
typedef void *CMSampleBufferRef;
typedef void *CMNotificationCenterRef;
typedef uint32_t CMBaseClassID;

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

typedef struct {
    uint32_t version; /* 1 */
    size_t derivedStorageSize;
    unsigned char (*equal)(CMBaseObjectRef, CMBaseObjectRef);
    OSStatus (*invalidate)(CMBaseObjectRef); /* only from FigDisposeVideoCaptureDevice, not before every release */
    void (*finalize)(CMBaseObjectRef);       /* when the last reference is gone; the memory is freed right after */
    CFStringRef (*copyDebugDescription)(CMBaseObjectRef);
    OSStatus (*copyProperty)(CMBaseObjectRef, CFStringRef, CFAllocatorRef, void *);
    OSStatus (*setProperty)(CMBaseObjectRef, CFStringRef, CFTypeRef);
    void *reserved; /* NULL */
} CMBaseClass;
/* As CoreMedia calls them (FigBaseObjectFinalize takes 0x10). In the wrong slot the ISP thread outlives its device. */
_Static_assert(__builtin_offsetof(CMBaseClass, invalidate) == 0x0c && __builtin_offsetof(CMBaseClass, finalize) == 0x10,
               "CMBaseClass layout");

typedef struct {
    uint32_t version; /* 0 */
    const CMBaseClass *baseClass;
    const void *derivedClass;
} CMBaseVTable;

typedef struct {
    uint32_t version; /* 1 (verified @ 0x39967c24 in iOS 6 H4ISP) */
    OSStatus (*Start)(FigCaptureStreamRef stream);
    OSStatus (*Stop)(FigCaptureStreamRef stream);
    void *reserved; /* NULL */
} FigCaptureStreamVTable;

#define kCFStringEncodingUTF8             0x08000100u
#define kCFNumberSInt32Type               3
#define kCFNumberFloat32Type              5
#define kCFNumberFloat64Type              6
#define kCMAttachmentMode_ShouldPropagate 1u
#define kCVAttachmentMode_ShouldPropagate 1u

#define kFigBaseObjectError_PropertyNotFound (-12784)
#define kFigBaseObjectError_InvalidParameter (-12780)
#define kFigBaseObjectError_AllocationFailed (-12786)

#define H6_NUM_STREAMS     2
#define H6_NUM_SLOTS       8
#define H6_ASSET_DIR       "/System/Library/MediaCapture/H6ISP"
#define H6_LOG_PATH        "/var/mobile/Library/Logs/h6isp.log"
#define PIXFMT_420V        0x34323076u /* '420v' */
#define PIXFMT_420F        0x34323066u /* '420f' */
#define MODULE_PARAMS_SIZE 0x364u

/* -------------------------------------------------------------------------- */
/* Logging to H6_LOG_PATH, only if `n0ir ios6 debug` made that file            */
/* -------------------------------------------------------------------------- */
static pthread_mutex_t g_log_mu;
static int g_log_mu_init = 0;
static int g_log_fd = -1; /* -2: no logging */

static void h6log_init(void) {
    if (!g_log_mu_init) {
        pthread_mutex_init(&g_log_mu, NULL);
        g_log_mu_init = 1;
    }
}

static void h6log(const char *fmt, ...) {
    if (g_log_fd == -2) {
        return;
    }
    char buf[768];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n <= 0) {
        return;
    }
    if ((size_t)n >= sizeof(buf)) {
        n = (int)(sizeof(buf) - 1);
    }

    if (g_log_mu_init) {
        pthread_mutex_lock(&g_log_mu);
    }
    if (g_log_fd == -1) {
        g_log_fd = open(H6_LOG_PATH, O_WRONLY | O_APPEND);
        if (g_log_fd < 0) {
            g_log_fd = -2;
        }
    }
    if (g_log_fd >= 0) {
        (void)write(g_log_fd, buf, (size_t)n);
    }
    if (g_log_mu_init) {
        pthread_mutex_unlock(&g_log_mu);
    }
}

/* -------------------------------------------------------------------------- */
/* Dynamically Resolved Framework Symbols                                     */
/* -------------------------------------------------------------------------- */
/* CoreFoundation */
static CFTypeRef (*p_CFRetain)(CFTypeRef);
static void (*p_CFRelease)(CFTypeRef);
static CFIndex (*p_CFGetRetainCount)(CFTypeRef);
static bool (*p_CFEqual)(CFTypeRef, CFTypeRef);
static CFTypeID (*p_CFGetTypeID)(CFTypeRef);
static CFTypeID (*p_CFNumberGetTypeID)(void);
static CFTypeID (*p_CFBooleanGetTypeID)(void);
static CFTypeID (*p_CFDictionaryGetTypeID)(void);
static CFTypeID (*p_CFStringGetTypeID)(void);
static bool (*p_CFBooleanGetValue)(CFBooleanRef);
static CFStringRef (*p_CFStringCreateWithCString)(CFAllocatorRef, const char *, uint32_t);
static bool (*p_CFStringGetCString)(CFStringRef, char *, CFIndex, uint32_t);
static CFNumberRef (*p_CFNumberCreate)(CFAllocatorRef, int32_t, const void *);
static bool (*p_CFNumberGetValue)(CFNumberRef, int32_t, void *);
static CFMutableDictionaryRef (*p_CFDictionaryCreateMutable)(CFAllocatorRef, CFIndex, const void *, const void *);
static void (*p_CFDictionarySetValue)(CFMutableDictionaryRef, const void *, const void *);
static const void *(*p_CFDictionaryGetValue)(CFDictionaryRef, const void *);
static CFMutableArrayRef (*p_CFArrayCreateMutable)(CFAllocatorRef, CFIndex, const void *);
static void (*p_CFArrayAppendValue)(CFMutableArrayRef, const void *);
static CFRunLoopRef (*p_CFRunLoopGetCurrent)(void);
static void (*p_CFRunLoopAddSource)(CFRunLoopRef, CFRunLoopSourceRef, CFStringRef);
static int32_t (*p_CFRunLoopRunInMode)(CFStringRef, CFTimeInterval, bool);
static void (*p_CFRunLoopStop)(CFRunLoopRef);
static const void *p_kCFTypeDictionaryKeyCallBacks;
static const void *p_kCFTypeDictionaryValueCallBacks;
static const void *p_kCFTypeArrayCallBacks;
static CFStringRef *p_kCFRunLoopDefaultMode;
static CFBooleanRef *p_kCFBooleanTrue;
static CFBooleanRef *p_kCFBooleanFalse;

/* IOKit */
static mach_port_t *p_kIOMasterPortDefault;
static void *(*p_IOServiceMatching)(const char *);
static io_service_t (*p_IOServiceGetMatchingService)(mach_port_t, void *);
static kern_return_t (*p_IOServiceOpen)(io_service_t, mach_port_t, uint32_t, io_connect_t *);
static kern_return_t (*p_IOServiceClose)(io_connect_t);
static kern_return_t (*p_IOObjectRelease)(io_object_t);
static kern_return_t (*p_IOConnectCallScalarMethod)(io_connect_t, uint32_t, const uint64_t *, uint32_t, uint64_t *,
                                                    uint32_t *);
static kern_return_t (*p_IOConnectCallMethod)(io_connect_t, uint32_t, const uint64_t *, uint32_t, const void *, size_t,
                                              uint64_t *, uint32_t *, void *, size_t *);
static kern_return_t (*p_IOConnectCallAsyncMethod)(io_connect_t, uint32_t, mach_port_t, uint64_t *, uint32_t,
                                                   const uint64_t *, uint32_t, const void *, size_t, uint64_t *,
                                                   uint32_t *, void *, size_t *);
static IONotificationPortRef (*p_IONotificationPortCreate)(mach_port_t);
static mach_port_t (*p_IONotificationPortGetMachPort)(IONotificationPortRef);
static CFRunLoopSourceRef (*p_IONotificationPortGetRunLoopSource)(IONotificationPortRef);
static void (*p_IONotificationPortDestroy)(IONotificationPortRef);

/* IOSurface */
static uint32_t (*p_IOSurfaceGetID)(IOSurfaceRef);
static bool (*p_IOSurfaceIsInUse)(IOSurfaceRef);
static kern_return_t (*p_IOSurfaceLock)(IOSurfaceRef, uint32_t, uint32_t *);
static kern_return_t (*p_IOSurfaceUnlock)(IOSurfaceRef, uint32_t, uint32_t *);
static void *(*p_IOSurfaceGetBaseAddress)(IOSurfaceRef);
static void *(*p_IOSurfaceGetBaseAddressOfPlane)(IOSurfaceRef, size_t);
static size_t (*p_IOSurfaceGetBytesPerRow)(IOSurfaceRef);
static size_t (*p_IOSurfaceGetBytesPerRowOfPlane)(IOSurfaceRef, size_t);
static size_t (*p_IOSurfaceGetWidthOfPlane)(IOSurfaceRef, size_t);
static size_t (*p_IOSurfaceGetHeightOfPlane)(IOSurfaceRef, size_t);

/* CoreVideo */
static OSStatus (*p_CVPixelBufferCreate)(CFAllocatorRef, size_t, size_t, uint32_t, CFDictionaryRef, CVPixelBufferRef *);
static IOSurfaceRef (*p_CVPixelBufferGetIOSurface)(CVPixelBufferRef);
static void (*p_CVBufferSetAttachment)(CVBufferRef, CFStringRef, CFTypeRef, uint32_t);
static CFStringRef *p_kCVPixelBufferWidthKey;
static CFStringRef *p_kCVPixelBufferHeightKey;
static CFStringRef *p_kCVPixelBufferPixelFormatTypeKey;
static CFStringRef *p_kCVPixelBufferBytesPerRowAlignmentKey;
static CFStringRef *p_kCVPixelBufferIOSurfacePropertiesKey;
static CFStringRef *p_kCVImageBufferYCbCrMatrixKey;
static CFStringRef *p_kCVImageBufferYCbCrMatrix_ITU_R_601_4;
static CFStringRef *p_kCVImageBufferYCbCrMatrix_ITU_R_709_2;
static CFStringRef *p_kCVImageBufferColorPrimariesKey;
static CFStringRef *p_kCVImageBufferColorPrimaries_ITU_R_709_2;
static CFStringRef *p_kCVImageBufferTransferFunctionKey;
static CFStringRef *p_kCVImageBufferTransferFunction_ITU_R_709_2;

/* CoreMedia / MediaToolbox / Celestial */
static OSStatus (*p_CMDerivedObjectCreate)(CFAllocatorRef, const CMBaseVTable *, CMBaseClassID, CMBaseObjectRef *);
static void *(*p_CMBaseObjectGetDerivedStorage)(CMBaseObjectRef);
static CMBaseClassID (*p_FigCaptureDeviceGetClassID)(void);
static CMBaseClassID (*p_FigCaptureStreamGetClassID)(void);
static CMNotificationCenterRef (*p_FigCaptureDeviceGetNotificationCenter)(void);
static OSStatus (*p_CMNotificationCenterPostNotification)(CMNotificationCenterRef, CFStringRef, const void *,
                                                          CFTypeRef);
static CMClockRef (*p_CMClockGetHostTimeClock)(void);
static OSStatus (*p_CMBufferQueueCreate)(CFAllocatorRef, CFIndex, const void *, CMBufferQueueRef *);
static const void *(*p_CMBufferQueueGetCallbacksForUnsortedSampleBuffers)(void);
static OSStatus (*p_CMBufferQueueEnqueue)(CMBufferQueueRef, CFTypeRef);
static CFIndex (*p_CMBufferQueueGetBufferCount)(CMBufferQueueRef);
static OSStatus (*p_CMBufferQueueReset)(CMBufferQueueRef);
static OSStatus (*p_CMVideoFormatDescriptionCreate)(CFAllocatorRef, uint32_t, int32_t, int32_t, CFDictionaryRef,
                                                    CMVideoFormatDescriptionRef *);
static OSStatus (*p_CMVideoFormatDescriptionCreateForImageBuffer)(CFAllocatorRef, CVPixelBufferRef,
                                                                  CMVideoFormatDescriptionRef *);
static OSStatus (*p_CMSampleBufferCreateForImageBuffer)(CFAllocatorRef, CVPixelBufferRef, bool, void *, void *,
                                                        CMVideoFormatDescriptionRef, const CMSampleTimingInfo *,
                                                        CMSampleBufferRef *);
static void (*p_CMSetAttachment)(CFTypeRef, CFStringRef, CFTypeRef, uint32_t);
static int64_t (*p_FigHostTimeToNanoseconds)(uint64_t);
static CMTime (*p_CMTimeMake)(int64_t, int32_t);
static const CMTime *p_kCMTimeInvalid;

/* FigCapture Constants */
static CFStringRef *p_kFigCaptureDeviceProperty_StreamArray;
static CFStringRef *p_kFigCaptureDeviceProperty_Clock;
static CFStringRef *p_kFigCaptureDeviceProperty_FirmwareVersion;
static CFStringRef *p_kFigCaptureProperty_SupportedPropertiesDictionary;

static CFStringRef *p_kFigCaptureStreamProperty_PortType;
static CFStringRef *p_kFigCaptureStreamProperty_SupportedFormatsArray;
static CFStringRef *p_kFigCaptureStreamProperty_FormatIndex;
static CFStringRef *p_kFigCaptureStreamProperty_FormatDescription;
static CFStringRef *p_kFigCaptureStreamProperty_AlternateOutputSize;
static CFStringRef *p_kFigCaptureStreamProperty_AlternateOutputSizeLimits;
static CFStringRef *p_kFigCaptureStreamProperty_BufferQueue;
static CFStringRef *p_kFigCaptureStreamProperty_StillImageBufferQueue;
static CFStringRef *p_kFigCaptureStreamProperty_StillImageCaptureNow;
static CFStringRef *p_kFigCaptureStreamProperty_ModuleInfo;
static CFStringRef *p_kFigCaptureStreamProperty_ColorRange;
static CFStringRef *p_kFigCaptureStreamProperty_MinimumFrameRate;
static CFStringRef *p_kFigCaptureStreamProperty_MaximumFrameRate;
static CFStringRef *p_kFigCaptureStreamMetadata_SNR, *p_kFigCaptureStreamProperty_FlashMode,
    *p_kFigCaptureStreamProperty_TorchLevel;
static CFStringRef *p_kFigCaptureFlashMode_ForceFlashOn, *p_kFigCaptureFlashMode_Auto,
    *p_kFigCapturePropertyType_Enumeration;
static CFStringRef *p_kFigCaptureStreamNotification_FlashFired, *p_kFigCaptureStreamNotification_PreFlashComplete;
static CFStringRef *p_kFigCaptureStreamProperty_AEEnabled;
static CFStringRef *p_kFigCaptureStreamProperty_AWBEnabled;
static CFStringRef *p_kFigCaptureStreamProperty_AutoFocusNow;
static CFStringRef *p_kFigCaptureStreamProperty_LockAENow;
static CFStringRef *p_kFigCaptureStreamProperty_UnlockAENow;
static CFStringRef *p_kFigCaptureStreamProperty_LockAWBNow;
static CFStringRef *p_kFigCaptureStreamProperty_UnlockAWBNow;

static CFStringRef *p_kFigCapturePortType_Camera;
static CFStringRef *p_kFigCapturePortType_FrontFacingCamera;

static CFStringRef *p_kFigSupportedFormat_FormatDescription;
static CFStringRef *p_kFigSupportedFormat_VideoMinFrameRate;
static CFStringRef *p_kFigSupportedFormat_VideoMaxFrameRate;
static CFStringRef *p_kFigSupportedFormat_VideoIsBinned;
static CFStringRef *p_kFigSupportedFormat_VideoScaleFactor;

static CFStringRef *p_kFigCaptureStreamNotification_StreamStarted;
static CFStringRef *p_kFigCaptureStreamNotification_StreamStopped;
static CFStringRef *p_kFigCaptureStreamNotification_AFOperationCompleted;

static CFStringRef *p_kFigCapturePropertyValue_ColorRangeFull;
static CFStringRef *p_kFigCapturePropertyValue_ColorRangeSDVideo;
static CFStringRef *p_kFigCapturePropertyValue_SensorID;
static CFStringRef *p_kFigCapturePropertyValue_ModuleIntegratorInfo;

static CFStringRef *p_kFigCaptureStreamPropertyValue_OutputWidth;
static CFStringRef *p_kFigCaptureStreamPropertyValue_OutputHeight;
static CFStringRef *p_kFigCaptureStreamPropertyValue_OutputWidthMinimum;
static CFStringRef *p_kFigCaptureStreamPropertyValue_OutputWidthMaximum;
static CFStringRef *p_kFigCaptureStreamPropertyValue_OutputHeightMinimum;
static CFStringRef *p_kFigCaptureStreamPropertyValue_OutputHeightMaximum;
static CFStringRef *p_kFigCaptureStreamPropertyValue_FirmwareName;
static CFStringRef *p_kFigCaptureStreamPropertyValue_MetadataVersion;

static CFStringRef *p_kFigCapturePropertyReadWriteStatusKey;
static CFStringRef *p_kFigCapturePropertyReadWriteStatus_ReadOnly;
static CFStringRef *p_kFigCapturePropertyReadWriteStatus_ReadWrite;
static CFStringRef *p_kFigCapturePropertyReadWriteStatus_WriteOnly;
static CFStringRef *p_kFigCapturePropertyTypeKey;
static CFStringRef *p_kFigCapturePropertyType_Collection;
static CFStringRef *p_kFigCapturePropertyType_Clock;
static CFStringRef *p_kFigCapturePropertyType_BufferQueue;
static CFStringRef *p_kFigCapturePropertyType_FormatDescription;
static CFStringRef *p_kFigCapturePropertyType_Number;
static CFStringRef *p_kFigCapturePropertyType_Boolean;
static CFStringRef *p_kFigCapturePropertyType_String;

static CFStringRef *p_kFigCaptureSampleBufferAttachmentKey_MetadataDictionary;
static CFStringRef *p_kFigCaptureStreamMetadata_SensorID;
static CFStringRef *p_kFigCaptureStreamMetadata_AEStable;
static CFStringRef *p_kFigCaptureStreamMetadata_AWBStable;
static CFStringRef *p_kFigCaptureStreamMetadata_AFStable;
static CFStringRef *p_kFigCaptureStreamMetadata_AFStatus;
static CFStringRef *p_kFigCaptureStreamMetadata_CurrentFocusPosition;
static CFStringRef *p_kFigCaptureStreamMetadata_FullyExposed;
static CFStringRef *p_kFigCaptureStreamMetadata_ExposureTime;
static CFStringRef *p_kFigCaptureStreamMetadata_ISOSpeedRating;
static CFStringRef *p_kFigCaptureStreamMetadata_Fnumber;
static CFStringRef *p_kFigCaptureStreamMetadata_FocalLength;

static int g_symbols_resolved = 0;

static void *sym_lookup(void *fallback_handle, const char *name) {
    void *p = dlsym(RTLD_DEFAULT, name);
    if (!p && fallback_handle) {
        p = dlsym(fallback_handle, name);
    }
    return p;
}

#define REQ_SYM(h, name)                                                                                               \
    do {                                                                                                               \
        p_##name = sym_lookup((h), #name);                                                                             \
        if (!p_##name) {                                                                                               \
            h6log("[h6isp] FAIL: required symbol %s not found\n", #name);                                              \
            return -1;                                                                                                 \
        }                                                                                                              \
    } while (0)

#define OPT_SYM(h, name)                                                                                               \
    do {                                                                                                               \
        p_##name = sym_lookup((h), #name);                                                                             \
        if (!p_##name) {                                                                                               \
            h6log("[h6isp] WARN: optional symbol %s not found\n", #name);                                              \
        }                                                                                                              \
    } while (0)

static int resolve_all_symbols(void) {
    if (g_symbols_resolved) {
        return 0;
    }

    void *hCF = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_NOW | RTLD_GLOBAL);
    void *hIO = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW | RTLD_GLOBAL);
    void *hIS = dlopen("/System/Library/PrivateFrameworks/IOSurface.framework/IOSurface", RTLD_NOW | RTLD_GLOBAL);
    void *hCM = dlopen("/System/Library/Frameworks/CoreMedia.framework/CoreMedia", RTLD_NOW | RTLD_GLOBAL);
    void *hCV = dlopen("/System/Library/Frameworks/CoreVideo.framework/CoreVideo", RTLD_NOW | RTLD_GLOBAL);
    void *hMT = dlopen("/System/Library/Frameworks/MediaToolbox.framework/MediaToolbox", RTLD_NOW | RTLD_GLOBAL);
    void *hCel = dlopen("/System/Library/PrivateFrameworks/Celestial.framework/Celestial", RTLD_NOW | RTLD_GLOBAL);

    h6log("[h6isp] resolve_all_symbols: hCF=%p hIO=%p hIS=%p hCM=%p hCV=%p hMT=%p hCel=%p\n", hCF, hIO, hIS, hCM, hCV,
          hMT, hCel);

    /* CoreFoundation */
    REQ_SYM(hCF, CFRetain);
    REQ_SYM(hCF, CFRelease);
    REQ_SYM(hCF, CFGetRetainCount);
    REQ_SYM(hCF, CFEqual);
    REQ_SYM(hCF, CFGetTypeID);
    REQ_SYM(hCF, CFNumberGetTypeID);
    REQ_SYM(hCF, CFBooleanGetTypeID);
    REQ_SYM(hCF, CFDictionaryGetTypeID);
    REQ_SYM(hCF, CFStringGetTypeID);
    REQ_SYM(hCF, CFBooleanGetValue);
    REQ_SYM(hCF, CFStringCreateWithCString);
    REQ_SYM(hCF, CFStringGetCString);
    REQ_SYM(hCF, CFNumberCreate);
    REQ_SYM(hCF, CFNumberGetValue);
    REQ_SYM(hCF, CFDictionaryCreateMutable);
    REQ_SYM(hCF, CFDictionarySetValue);
    REQ_SYM(hCF, CFDictionaryGetValue);
    REQ_SYM(hCF, CFArrayCreateMutable);
    REQ_SYM(hCF, CFArrayAppendValue);
    REQ_SYM(hCF, CFRunLoopGetCurrent);
    REQ_SYM(hCF, CFRunLoopAddSource);
    REQ_SYM(hCF, CFRunLoopRunInMode);
    REQ_SYM(hCF, CFRunLoopStop);
    REQ_SYM(hCF, kCFTypeDictionaryKeyCallBacks);
    REQ_SYM(hCF, kCFTypeDictionaryValueCallBacks);
    REQ_SYM(hCF, kCFTypeArrayCallBacks);
    REQ_SYM(hCF, kCFRunLoopDefaultMode);
    REQ_SYM(hCF, kCFBooleanTrue);
    REQ_SYM(hCF, kCFBooleanFalse);

    /* IOKit */
    REQ_SYM(hIO, kIOMasterPortDefault);
    REQ_SYM(hIO, IOServiceMatching);
    REQ_SYM(hIO, IOServiceGetMatchingService);
    REQ_SYM(hIO, IOServiceOpen);
    REQ_SYM(hIO, IOServiceClose);
    REQ_SYM(hIO, IOObjectRelease);
    REQ_SYM(hIO, IOConnectCallScalarMethod);
    REQ_SYM(hIO, IOConnectCallMethod);
    REQ_SYM(hIO, IOConnectCallAsyncMethod);
    REQ_SYM(hIO, IONotificationPortCreate);
    REQ_SYM(hIO, IONotificationPortGetMachPort);
    REQ_SYM(hIO, IONotificationPortGetRunLoopSource);
    REQ_SYM(hIO, IONotificationPortDestroy);

    /* IOSurface */
    REQ_SYM(hIS, IOSurfaceGetID);
    REQ_SYM(hIS, IOSurfaceIsInUse);
    REQ_SYM(hIS, IOSurfaceLock);
    REQ_SYM(hIS, IOSurfaceUnlock);
    REQ_SYM(hIS, IOSurfaceGetBaseAddress);
    REQ_SYM(hIS, IOSurfaceGetBaseAddressOfPlane);
    REQ_SYM(hIS, IOSurfaceGetBytesPerRow);
    REQ_SYM(hIS, IOSurfaceGetBytesPerRowOfPlane);
    REQ_SYM(hIS, IOSurfaceGetWidthOfPlane);
    REQ_SYM(hIS, IOSurfaceGetHeightOfPlane);

    /* CoreVideo */
    REQ_SYM(hCV, CVPixelBufferCreate);
    REQ_SYM(hCV, CVPixelBufferGetIOSurface);
    REQ_SYM(hCV, CVBufferSetAttachment);
    REQ_SYM(hCV, kCVPixelBufferWidthKey);
    REQ_SYM(hCV, kCVPixelBufferHeightKey);
    REQ_SYM(hCV, kCVPixelBufferPixelFormatTypeKey);
    REQ_SYM(hCV, kCVPixelBufferBytesPerRowAlignmentKey);
    REQ_SYM(hCV, kCVPixelBufferIOSurfacePropertiesKey);
    OPT_SYM(hCV, kCVImageBufferYCbCrMatrixKey);
    OPT_SYM(hCV, kCVImageBufferYCbCrMatrix_ITU_R_601_4);
    OPT_SYM(hCV, kCVImageBufferYCbCrMatrix_ITU_R_709_2);
    OPT_SYM(hCV, kCVImageBufferColorPrimariesKey);
    OPT_SYM(hCV, kCVImageBufferColorPrimaries_ITU_R_709_2);
    OPT_SYM(hCV, kCVImageBufferTransferFunctionKey);
    OPT_SYM(hCV, kCVImageBufferTransferFunction_ITU_R_709_2);

    /* CoreMedia / MediaToolbox / Celestial */
    REQ_SYM(hCM, CMDerivedObjectCreate);
    REQ_SYM(hCM, CMBaseObjectGetDerivedStorage);
    REQ_SYM(hMT, FigCaptureDeviceGetClassID);
    REQ_SYM(hMT, FigCaptureStreamGetClassID);
    REQ_SYM(hMT, FigCaptureDeviceGetNotificationCenter);
    REQ_SYM(hCM, CMNotificationCenterPostNotification);
    REQ_SYM(hCM, CMClockGetHostTimeClock);
    REQ_SYM(hCM, CMBufferQueueCreate);
    REQ_SYM(hCM, CMBufferQueueGetCallbacksForUnsortedSampleBuffers);
    REQ_SYM(hCM, CMBufferQueueEnqueue);
    REQ_SYM(hCM, CMBufferQueueGetBufferCount);
    REQ_SYM(hCM, CMBufferQueueReset);
    REQ_SYM(hCM, CMVideoFormatDescriptionCreate);
    REQ_SYM(hCM, CMVideoFormatDescriptionCreateForImageBuffer);
    REQ_SYM(hCM, CMSampleBufferCreateForImageBuffer);
    REQ_SYM(hCM, CMSetAttachment);
    REQ_SYM(hCM, FigHostTimeToNanoseconds);
    REQ_SYM(hCM, CMTimeMake);
    REQ_SYM(hCM, kCMTimeInvalid);

    /* FigCapture property keys */
    REQ_SYM(hMT, kFigCaptureDeviceProperty_StreamArray);
    REQ_SYM(hMT, kFigCaptureDeviceProperty_Clock);
    OPT_SYM(hMT, kFigCaptureDeviceProperty_FirmwareVersion);
    OPT_SYM(hMT, kFigCaptureProperty_SupportedPropertiesDictionary);

    REQ_SYM(hMT, kFigCaptureStreamProperty_PortType);
    REQ_SYM(hMT, kFigCaptureStreamProperty_SupportedFormatsArray);
    REQ_SYM(hMT, kFigCaptureStreamProperty_FormatIndex);
    REQ_SYM(hMT, kFigCaptureStreamProperty_FormatDescription);
    OPT_SYM(hMT, kFigCaptureStreamProperty_AlternateOutputSize);
    OPT_SYM(hMT, kFigCaptureStreamProperty_AlternateOutputSizeLimits);
    REQ_SYM(hMT, kFigCaptureStreamProperty_BufferQueue);
    REQ_SYM(hMT, kFigCaptureStreamProperty_StillImageBufferQueue);
    REQ_SYM(hMT, kFigCaptureStreamProperty_StillImageCaptureNow);
    OPT_SYM(hMT, kFigCaptureStreamProperty_ModuleInfo);
    OPT_SYM(hMT, kFigCaptureStreamProperty_ColorRange);
    OPT_SYM(hMT, kFigCaptureStreamProperty_MinimumFrameRate);
    OPT_SYM(hMT, kFigCaptureStreamProperty_MaximumFrameRate);
    OPT_SYM(hMT, kFigCaptureStreamProperty_AEEnabled);
    OPT_SYM(hMT, kFigCaptureStreamProperty_AWBEnabled);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_SNR);
    OPT_SYM(hMT, kFigCaptureStreamProperty_FlashMode);
    OPT_SYM(hMT, kFigCaptureStreamProperty_TorchLevel);
    OPT_SYM(hMT, kFigCaptureFlashMode_ForceFlashOn);
    OPT_SYM(hMT, kFigCaptureFlashMode_Auto);
    OPT_SYM(hMT, kFigCapturePropertyType_Enumeration);
    OPT_SYM(hMT, kFigCaptureStreamNotification_FlashFired);
    OPT_SYM(hMT, kFigCaptureStreamNotification_PreFlashComplete);
    OPT_SYM(hMT, kFigCaptureStreamProperty_AutoFocusNow);
    OPT_SYM(hMT, kFigCaptureStreamProperty_LockAENow);
    OPT_SYM(hMT, kFigCaptureStreamProperty_UnlockAENow);
    OPT_SYM(hMT, kFigCaptureStreamProperty_LockAWBNow);
    OPT_SYM(hMT, kFigCaptureStreamProperty_UnlockAWBNow);

    REQ_SYM(hMT, kFigCapturePortType_Camera);
    REQ_SYM(hMT, kFigCapturePortType_FrontFacingCamera);

    REQ_SYM(hMT, kFigSupportedFormat_FormatDescription);
    REQ_SYM(hMT, kFigSupportedFormat_VideoMinFrameRate);
    REQ_SYM(hMT, kFigSupportedFormat_VideoMaxFrameRate);
    OPT_SYM(hMT, kFigSupportedFormat_VideoIsBinned);
    OPT_SYM(hMT, kFigSupportedFormat_VideoScaleFactor);

    REQ_SYM(hMT, kFigCaptureStreamNotification_StreamStarted);
    REQ_SYM(hMT, kFigCaptureStreamNotification_StreamStopped);
    OPT_SYM(hMT, kFigCaptureStreamNotification_AFOperationCompleted);

    OPT_SYM(hMT, kFigCapturePropertyValue_ColorRangeFull);
    OPT_SYM(hMT, kFigCapturePropertyValue_ColorRangeSDVideo);
    OPT_SYM(hMT, kFigCapturePropertyValue_SensorID);
    OPT_SYM(hMT, kFigCapturePropertyValue_ModuleIntegratorInfo);

    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_OutputWidth);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_OutputHeight);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_OutputWidthMinimum);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_OutputWidthMaximum);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_OutputHeightMinimum);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_OutputHeightMaximum);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_FirmwareName);
    OPT_SYM(hMT, kFigCaptureStreamPropertyValue_MetadataVersion);

    OPT_SYM(hMT, kFigCapturePropertyReadWriteStatusKey);
    OPT_SYM(hMT, kFigCapturePropertyReadWriteStatus_ReadOnly);
    OPT_SYM(hMT, kFigCapturePropertyReadWriteStatus_ReadWrite);
    OPT_SYM(hMT, kFigCapturePropertyReadWriteStatus_WriteOnly);
    OPT_SYM(hMT, kFigCapturePropertyTypeKey);
    OPT_SYM(hMT, kFigCapturePropertyType_Collection);
    OPT_SYM(hMT, kFigCapturePropertyType_Clock);
    OPT_SYM(hMT, kFigCapturePropertyType_BufferQueue);
    OPT_SYM(hMT, kFigCapturePropertyType_FormatDescription);
    OPT_SYM(hMT, kFigCapturePropertyType_Number);
    OPT_SYM(hMT, kFigCapturePropertyType_Boolean);
    OPT_SYM(hMT, kFigCapturePropertyType_String);

    OPT_SYM(hMT, kFigCaptureSampleBufferAttachmentKey_MetadataDictionary);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_SensorID);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_AEStable);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_AWBStable);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_AFStable);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_AFStatus);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_CurrentFocusPosition);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_FullyExposed);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_ExposureTime);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_ISOSpeedRating);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_Fnumber);
    OPT_SYM(hMT, kFigCaptureStreamMetadata_FocalLength);

    g_symbols_resolved = 1;
    h6log("[h6isp] resolve_all_symbols OK\n");
    return 0;
}

#endif
