/* n0ir_h264dec: iOS 6 VideoToolbox H.264 decoder on FFmpeg's libavcodec, installed as H264H2.videodecoder.
 *
 * Skeuse's h264sw_videodecoder.c with small changes. iOS 6's own decoder drives a block the A8 does not have.
 * Pictures come out as 420v buffers from the session's pool. B-frames are reordered by libavcodec; each picture goes
 * out with the frameRef of the sample it came from (packet pts = our sequence number), and pictures still in the
 * reorder buffer go out on later calls (kVTDecodeInfo_Asynchronous) or in FinishDelayedFrames.
 * Built by tools/scripts/build_video_decoder.sh. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#include <fcntl.h>
#include <unistd.h>
#include <dlfcn.h>
#include <arm_neon.h>
#include <pthread.h>
#include <mach/mach_time.h>
#include <libavcodec/avcodec.h>
#include <libavutil/log.h>

typedef const void *CF;
typedef int32_t OSStatus;

typedef struct {
    int32_t width, height;
} Dims;

#define DECLARE(ret, name, args) static ret(*p_##name) args
DECLARE(void *, CMBaseObjectGetDerivedStorage, (void *));
DECLARE(OSStatus, CMDerivedObjectCreate, (CF, const void *, uint32_t, void **));
DECLARE(CF, CMFormatDescriptionGetExtension, (CF, CF));
DECLARE(Dims, CMVideoFormatDescriptionGetDimensions, (CF));
DECLARE(CF, CMSampleBufferGetDataBuffer, (CF));
DECLARE(size_t, CMBlockBufferGetDataLength, (CF));
DECLARE(OSStatus, CMBlockBufferCopyDataBytes, (CF, size_t, size_t, void *));
DECLARE(CF, CFDictionaryGetValue, (CF, CF));
DECLARE(void *, CFDictionaryCreateMutable, (CF, long, const void *, const void *));
DECLARE(void, CFDictionarySetValue, (void *, CF, CF));
DECLARE(CF, CFNumberCreate, (CF, long, const void *));
DECLARE(CF, CFStringCreateWithCString, (CF, const char *, uint32_t));
DECLARE(const uint8_t *, CFDataGetBytePtr, (CF));
DECLARE(long, CFDataGetLength, (CF));
DECLARE(unsigned long, CFGetTypeID, (CF));
DECLARE(unsigned long, CFDataGetTypeID, (void));
DECLARE(void, CFRelease, (CF));
DECLARE(CF, CFCopyDescription, (CF));
DECLARE(int, CFStringGetCString, (CF, char *, long, uint32_t));
DECLARE(OSStatus, CVPixelBufferPoolCreatePixelBuffer, (CF, CF, void **));
DECLARE(OSStatus, CVPixelBufferLockBaseAddress, (CF, unsigned long));
DECLARE(OSStatus, CVPixelBufferUnlockBaseAddress, (CF, unsigned long));
DECLARE(void *, CVPixelBufferGetBaseAddressOfPlane, (CF, size_t));
DECLARE(size_t, CVPixelBufferGetBytesPerRowOfPlane, (CF, size_t));
DECLARE(size_t, CVPixelBufferGetHeightOfPlane, (CF, size_t));
DECLARE(size_t, CVPixelBufferGetWidthOfPlane, (CF, size_t));
DECLARE(void, CVBufferRelease, (CF));
DECLARE(uint32_t, VTVideoDecoderGetClassID, (void));
DECLARE(OSStatus, VTRegisterVideoDecoder, (uint32_t, OSStatus (*)(uint32_t, CF, void **)));
DECLARE(OSStatus, VTDecoderSessionSetPixelBufferAttributes, (void *, CF));
DECLARE(CF, VTDecoderSessionGetPixelBufferPool, (void *));
DECLARE(OSStatus, VTDecoderSessionEmitDecodedFrame, (void *, void *, OSStatus, uint32_t, CF));
static CF *p_kCFAllocatorDefault, *p_kCFTypeDictionaryKeyCallBacks, *p_kCFTypeDictionaryValueCallBacks;
static CF *p_kAtoms, *p_kCVPixelBufferPixelFormatTypeKey, *p_kCVPixelBufferWidthKey, *p_kCVPixelBufferHeightKey,
    *p_kCVPixelBufferIOSurfacePropertiesKey;

static void write_log(const char *fmt, ...) {
    char b[200];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(b, sizeof b, fmt, ap);
    va_end(ap);
    if (n <= 0) {
        return;
    }
    if (n >= (int)sizeof b) {
        n = sizeof b - 1;
    }
    int fd = open("/var/mobile/Library/Logs/h264dec.log", O_WRONLY | O_APPEND); // only if `n0ir ios6 debug` made it
    if (fd >= 0) {
        write(fd, b, n);
        close(fd);
    }
}

#define LOAD(h, n)                                                                                                     \
    do {                                                                                                               \
        p_##n = dlsym(h, #n);                                                                                          \
        if (!p_##n) {                                                                                                  \
            write_log("missing %s\n", #n);                                                                             \
            return -1;                                                                                                 \
        }                                                                                                              \
    } while (0)

static int resolve(void) {
    static int done;
    if (done) {
        return 0;
    }
    void *cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_LAZY);
    void *cm = dlopen("/System/Library/Frameworks/CoreMedia.framework/CoreMedia", RTLD_LAZY);
    void *cv = dlopen("/System/Library/Frameworks/CoreVideo.framework/CoreVideo", RTLD_LAZY);
    void *vt = dlopen("/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox", RTLD_LAZY);
    if (!cf || !cm || !cv || !vt) {
        return -1;
    }
    LOAD(cf, kCFAllocatorDefault);
    LOAD(cf, kCFTypeDictionaryKeyCallBacks);
    LOAD(cf, kCFTypeDictionaryValueCallBacks);
    LOAD(cf, CFDictionaryGetValue);
    LOAD(cf, CFDictionaryCreateMutable);
    LOAD(cf, CFDictionarySetValue);
    LOAD(cf, CFNumberCreate);
    LOAD(cf, CFStringCreateWithCString);
    LOAD(cf, CFDataGetBytePtr);
    LOAD(cf, CFDataGetLength);
    LOAD(cf, CFGetTypeID);
    LOAD(cf, CFDataGetTypeID);
    LOAD(cf, CFRelease);
    LOAD(cf, CFCopyDescription);
    LOAD(cf, CFStringGetCString);
    LOAD(cm, CMBaseObjectGetDerivedStorage);
    LOAD(cm, CMDerivedObjectCreate);
    LOAD(cm, CMFormatDescriptionGetExtension);
    LOAD(cm, CMVideoFormatDescriptionGetDimensions);
    LOAD(cm, CMSampleBufferGetDataBuffer);
    LOAD(cm, CMBlockBufferGetDataLength);
    LOAD(cm, CMBlockBufferCopyDataBytes);
    p_kAtoms = dlsym(cm, "kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms");
    LOAD(cv, CVPixelBufferPoolCreatePixelBuffer);
    LOAD(cv, CVPixelBufferLockBaseAddress);
    LOAD(cv, CVPixelBufferUnlockBaseAddress);
    LOAD(cv, CVPixelBufferGetBaseAddressOfPlane);
    LOAD(cv, CVPixelBufferGetBytesPerRowOfPlane);
    LOAD(cv, CVPixelBufferGetHeightOfPlane);
    LOAD(cv, CVPixelBufferGetWidthOfPlane);
    LOAD(cv, CVBufferRelease);
    LOAD(cv, kCVPixelBufferPixelFormatTypeKey);
    LOAD(cv, kCVPixelBufferWidthKey);
    LOAD(cv, kCVPixelBufferHeightKey);
    LOAD(cv, kCVPixelBufferIOSurfacePropertiesKey);
    LOAD(vt, VTVideoDecoderGetClassID);
    LOAD(vt, VTRegisterVideoDecoder);
    LOAD(vt, VTDecoderSessionSetPixelBufferAttributes);
    LOAD(vt, VTDecoderSessionGetPixelBufferPool);
    LOAD(vt, VTDecoderSessionEmitDecodedFrame);
    if (!p_kAtoms) {
        return -1;
    }
    done = 1;
    return 0;
}

#define MAX_PENDING 32
#define MAX_GOP     150
#define SEQ_REFEED  (-2)
static unsigned g_calls, g_emitted, g_dropped, g_flagged, g_nooutput;
static uint32_t g_flags_or;
static uint64_t g_busy, g_maxbusy;

typedef struct {
    void *frameRef;
    int64_t seq;
    int used;
} Pend;

typedef struct {
    void *session;
    AVCodecContext *ctx;
    AVFrame *frm;
    AVPacket *pkt;
    int w, h;
    Pend pend[MAX_PENDING];
    int64_t next_seq;
    pthread_mutex_t mu;
    int mu_ok;
    int nal_len;           /* avcC NAL length size (1..4) */
    uint8_t *gop[MAX_GOP]; /* packets since last IDR */
    int gop_len[MAX_GOP];
    int gop_count, gop_ok;
} Dec;

static int g_dbg = -1;

static double now_ms(void) {
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    return (double)mach_absolute_time() * tb.numer / tb.denom / 1e6;
}

#define debug_log(...)                                                                                                 \
    do {                                                                                                               \
        if (g_dbg > 0)                                                                                                 \
            write_log(__VA_ARGS__);                                                                                    \
    } while (0)

static void lock(Dec *d) {
    if (d->mu_ok) {
        pthread_mutex_lock(&d->mu);
    }
}

static void unlock(Dec *d) {
    if (d->mu_ok) {
        pthread_mutex_unlock(&d->mu);
    }
}

/* Emit (and forget) the pending frameRef for sequence number seq. pb may be NULL (error / dropped). */
static int emit_seq(Dec *d, int64_t seq, OSStatus err, void *pb) {
    for (int i = 0; i < MAX_PENDING; i++) {
        if (d->pend[i].used && d->pend[i].seq == seq) {
            void *ref = d->pend[i].frameRef;
            d->pend[i].used = 0;
            if (err) {
                g_dropped++;
            } else {
                g_emitted++;
            }
            debug_log("%.1f emit seq %lld err %d\n", now_ms(), (long long)seq, (int)err);
            p_VTDecoderSessionEmitDecodedFrame(d->session, ref, err, err ? 2 /* FrameDropped */ : 0,
                                               err == 0 ? pb : NULL);
            return 1;
        }
    }
    return 0;
}

static int64_t oldest_pending(Dec *d) {
    int64_t m = -1;
    for (int i = 0; i < MAX_PENDING; i++) {
        if (d->pend[i].used && (m < 0 || d->pend[i].seq < m)) {
            m = d->pend[i].seq;
        }
    }
    return m;
}

static int pending_count(Dec *d) {
    int n = 0;
    for (int i = 0; i < MAX_PENDING; i++) {
        n += d->pend[i].used;
    }
    return n;
}

/* Copy one decoded picture into a pool buffer and emit it for the frameRef of its own packet. */
static void output_frame(Dec *d, AVFrame *f) {
    int64_t seq = f->pts;
    if (seq == SEQ_REFEED) {
        return; /* replayed reference picture: already shown */
    }
    if (seq == AV_NOPTS_VALUE || seq < 0) {
        seq = oldest_pending(d);
    }
    void *pb = NULL;
    OSStatus err = -12909;
    CF pool = p_VTDecoderSessionGetPixelBufferPool(d->session);
    if (pool && p_CVPixelBufferPoolCreatePixelBuffer(*p_kCFAllocatorDefault, pool, &pb) == 0 &&
        p_CVPixelBufferLockBaseAddress(pb, 0) == 0) {
        size_t pw = p_CVPixelBufferGetWidthOfPlane(pb, 0), ph = p_CVPixelBufferGetHeightOfPlane(pb, 0);
        size_t sy = p_CVPixelBufferGetBytesPerRowOfPlane(pb, 0), sc = p_CVPixelBufferGetBytesPerRowOfPlane(pb, 1);
        uint8_t *Y = p_CVPixelBufferGetBaseAddressOfPlane(pb, 0), *C = p_CVPixelBufferGetBaseAddressOfPlane(pb, 1);
        size_t w = pw < (size_t)f->width ? pw : (size_t)f->width, h = ph < (size_t)f->height ? ph : (size_t)f->height;
        for (size_t y = 0; y < h; y++) {
            memcpy(Y + y * sy, f->data[0] + y * f->linesize[0], w);
        }
        for (size_t y = 0; y < h / 2; y++) {
            uint8_t *dst = C + y * sc;
            const uint8_t *u = f->data[1] + y * f->linesize[1], *v = f->data[2] + y * f->linesize[2];
            size_t x = 0;
            for (; x + 16 <= w / 2; x += 16) {
                uint8x16x2_t uv = {{vld1q_u8(u + x), vld1q_u8(v + x)}};
                vst2q_u8(dst + 2 * x, uv);
            }
            for (; x < w / 2; x++) {
                dst[2 * x] = u[x];
                dst[2 * x + 1] = v[x];
            }
        }
        p_CVPixelBufferUnlockBaseAddress(pb, 0);
        err = 0;
    }
    if (!emit_seq(d, seq, err, pb)) {
        write_log("no pending frameRef for seq %lld\n", (long long)seq);
    }
    if (pb) {
        p_CVBufferRelease(pb);
    }
}

static int is_idr(Dec *d, const uint8_t *b, int n) {
    int L = d->nal_len, i = 0;
    while (i + L <= n) {
        uint32_t sz = 0;
        for (int k = 0; k < L; k++) {
            sz = (sz << 8) | b[i + k];
        }
        i += L;
        if (i >= n) {
            break;
        }
        if ((b[i] & 0x1f) == 5) {
            return 1;
        }
        i += (int)sz;
    }
    return 0;
}

static void gop_clear(Dec *d) {
    for (int i = 0; i < d->gop_count; i++) {
        av_free(d->gop[i]);
    }
    d->gop_count = 0;
}

static void gop_add(Dec *d, const uint8_t *b, int n) {
    if (is_idr(d, b, n)) {
        gop_clear(d);
        d->gop_ok = 1;
    }
    if (!d->gop_ok) {
        return;
    }
    if (d->gop_count >= MAX_GOP) { /* too long: give up until next IDR */
        gop_clear(d);
        d->gop_ok = 0;
        return;
    }
    uint8_t *c = av_malloc(n + AV_INPUT_BUFFER_PADDING_SIZE);
    if (!c) {
        gop_clear(d);
        d->gop_ok = 0;
        return;
    }
    memcpy(c, b, n);
    memset(c + n, 0, AV_INPUT_BUFFER_PADDING_SIZE);
    d->gop[d->gop_count] = c;
    d->gop_len[d->gop_count] = n;
    d->gop_count++;
}

static void drain_output(Dec *d);

/* After avcodec_flush_buffers the reference pictures are gone; replay this GOP silently to rebuild them. */
static void gop_refeed(Dec *d) {
    for (int i = 0; i < d->gop_count; i++) {
        av_packet_unref(d->pkt);
        d->pkt->data = d->gop[i];
        d->pkt->size = d->gop_len[i];
        d->pkt->pts = SEQ_REFEED;
        d->pkt->dts = SEQ_REFEED;
        int r = avcodec_send_packet(d->ctx, d->pkt);
        if (r == AVERROR(EAGAIN)) {
            drain_output(d);
            r = avcodec_send_packet(d->ctx, d->pkt);
        }
        d->pkt->data = NULL;
        d->pkt->size = 0;
        drain_output(d);
    }
    debug_log("%.1f refed %d packets\n", now_ms(), d->gop_count);
}

static void drain_output(Dec *d) {
    while (avcodec_receive_frame(d->ctx, d->frm) >= 0) {
        output_frame(d, d->frm);
        av_frame_unref(d->frm);
    }
}

static void dec_finalize(void *o) {
    Dec *d = p_CMBaseObjectGetDerivedStorage(o);
    if (d->frm) {
        av_frame_free(&d->frm);
    }
    if (d->pkt) {
        av_packet_free(&d->pkt);
    }
    if (d->ctx) {
        avcodec_free_context(&d->ctx);
    }
    gop_clear(d);
    if (d->mu_ok) {
        pthread_mutex_destroy(&d->mu);
        d->mu_ok = 0;
    }
}

static CF dec_debug(void *o) {
    (void)o;
    return NULL;
}

static OSStatus dec_copy_prop(void *o, CF k, CF a, void *out) {
    (void)o;
    (void)k;
    (void)a;
    (void)out;
    return -12784;
}

static void desc(CF x, char *b, long n) {
    b[0] = 0;
    if (!x) {
        snprintf(b, n, "(null)");
        return;
    }
    CF dsc = p_CFCopyDescription(x);
    if (dsc) {
        p_CFStringGetCString(dsc, b, n, 0x08000100);
        p_CFRelease(dsc);
    }
}

static OSStatus dec_set_prop(void *o, CF k, CF v) {
    (void)o;
    if (access("/private/var/tmp/n0ir_h264dec_debug", F_OK) == 0) {
        char a[64], b[120];
        desc(k, a, sizeof a);
        desc(v, b, sizeof b);
        write_log("set_prop %s = %s\n", a, b);
    }
    return 0;
}

static OSStatus dec_start(void *o, void *session, CF fd) {
    Dec *d = p_CMBaseObjectGetDerivedStorage(o);
    d->session = session;
    Dims dm = p_CMVideoFormatDescriptionGetDimensions(fd);
    d->w = dm.width;
    d->h = dm.height;
    CF key = p_CFStringCreateWithCString(*p_kCFAllocatorDefault, "avcC", 0x08000100);
    CF atoms = p_CMFormatDescriptionGetExtension(fd, *p_kAtoms);
    CF avcc = atoms ? p_CFDictionaryGetValue(atoms, key) : NULL;
    p_CFRelease(key);
    if (!avcc || p_CFGetTypeID(avcc) != p_CFDataGetTypeID()) {
        write_log("no avcC\n");
        return -12911;
    }
    long n = p_CFDataGetLength(avcc);
    const AVCodec *c = avcodec_find_decoder(AV_CODEC_ID_H264);
    if (!c || !(d->ctx = avcodec_alloc_context3(c))) {
        return -12911;
    }
    d->ctx->extradata = av_mallocz(n + AV_INPUT_BUFFER_PADDING_SIZE);
    if (!d->ctx->extradata) {
        return -12911;
    }
    memcpy(d->ctx->extradata, p_CFDataGetBytePtr(avcc), n);
    d->ctx->extradata_size = (int)n;
    d->nal_len = (n > 4) ? (p_CFDataGetBytePtr(avcc)[4] & 3) + 1 : 4;
    d->ctx->thread_count = 2;              /* 2 cores */
    d->ctx->thread_type = FF_THREAD_SLICE; /* frame threads hold an extra frame; some players wait for output */
    pthread_mutexattr_t ma;
    pthread_mutexattr_init(&ma);
    pthread_mutexattr_settype(&ma, PTHREAD_MUTEX_RECURSIVE);
    d->mu_ok = pthread_mutex_init(&d->mu, &ma) == 0;
    int r = avcodec_open2(d->ctx, c, NULL);
    d->frm = av_frame_alloc();
    d->pkt = av_packet_alloc();
    if (r < 0 || !d->frm || !d->pkt) {
        write_log("open %d\n", r);
        return -12911;
    }
    int32_t v;
    void *at = p_CFDictionaryCreateMutable(*p_kCFAllocatorDefault, 0, p_kCFTypeDictionaryKeyCallBacks,
                                           p_kCFTypeDictionaryValueCallBacks);
    void *io = p_CFDictionaryCreateMutable(*p_kCFAllocatorDefault, 0, p_kCFTypeDictionaryKeyCallBacks,
                                           p_kCFTypeDictionaryValueCallBacks);
    CF nw, nh, nf;
    v = d->w;
    nw = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &v);
    v = d->h;
    nh = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &v);
    v = 0x34323076;
    nf = p_CFNumberCreate(*p_kCFAllocatorDefault, 3, &v); /* '420v' */
    p_CFDictionarySetValue(at, *p_kCVPixelBufferWidthKey, nw);
    p_CFDictionarySetValue(at, *p_kCVPixelBufferHeightKey, nh);
    p_CFDictionarySetValue(at, *p_kCVPixelBufferPixelFormatTypeKey, nf);
    p_CFDictionarySetValue(at, *p_kCVPixelBufferIOSurfacePropertiesKey, io);
    OSStatus s = p_VTDecoderSessionSetPixelBufferAttributes(session, at);
    p_CFRelease(nw);
    p_CFRelease(nh);
    p_CFRelease(nf);
    p_CFRelease(io);
    p_CFRelease(at);
    write_log("start %dx%d avcC=%ld attrs=%d\n", d->w, d->h, n, (int)s);
    return s;
}

static OSStatus dec_decode(void *o, void *frameRef, CF sbuf, uint32_t flags, uint32_t *infoOut) {
    Dec *d = p_CMBaseObjectGetDerivedStorage(o);
    uint64_t t0 = mach_absolute_time();
    if (g_dbg < 0) {
        g_dbg = access("/private/var/tmp/n0ir_h264dec_debug", F_OK) == 0;
    }
    g_calls++;
    g_flags_or |= flags;
    if (flags) {
        g_flagged++;
    }
    if (flags & 2) {
        g_nooutput++;
    }
    if (g_calls % 150 == 0) {
        mach_timebase_info_data_t tb;
        mach_timebase_info(&tb);
        write_log("decode calls %u emitted %u dropped %u DoNotOutput %u  avg %.1f ms max %.1f ms per call\n", g_calls,
                  g_emitted, g_dropped, g_nooutput, (double)g_busy * tb.numer / tb.denom / 1e6 / 150,
                  (double)g_maxbusy * tb.numer / tb.denom / 1e6);
        g_busy = g_maxbusy = 0;
    }
    if (infoOut) {
        *infoOut = 0;
    }
    lock(d);
    int64_t seq = d->next_seq++;
    /* keep at most MAX_PENDING - 1 outstanding: the oldest one is lost, report it dropped */
    while (pending_count(d) >= MAX_PENDING - 1) {
        emit_seq(d, oldest_pending(d), -12909, NULL);
    }
    for (int i = 0; i < MAX_PENDING; i++) {
        if (!d->pend[i].used) {
            d->pend[i].used = 1;
            d->pend[i].seq = seq;
            d->pend[i].frameRef = frameRef;
            break;
        }
    }
    CF bb = p_CMSampleBufferGetDataBuffer(sbuf);
    size_t len = bb ? p_CMBlockBufferGetDataLength(bb) : 0;
    uint8_t *buf = len ? av_malloc(len + AV_INPUT_BUFFER_PADDING_SIZE) : NULL;
    int sent = 0;
    if (buf && p_CMBlockBufferCopyDataBytes(bb, 0, len, buf) == 0) {
        memset(buf + len, 0, AV_INPUT_BUFFER_PADDING_SIZE);
        av_packet_unref(d->pkt);
        gop_add(d, buf, (int)len);
        d->pkt->data = buf;
        d->pkt->size = (int)len;
        d->pkt->pts = seq;
        d->pkt->dts = seq;
        int r = avcodec_send_packet(d->ctx, d->pkt);
        if (r == AVERROR(EAGAIN)) {
            drain_output(d);
            r = avcodec_send_packet(d->ctx, d->pkt);
        }
        d->pkt->data = NULL;
        d->pkt->size = 0;
        sent = r >= 0;
    }
    av_free(buf);
    if (!sent) {
        emit_seq(d, seq, -12909, NULL);
    }
    drain_output(d);
    /* pictures libavcodec never returns (e.g. discarded) would stay pending forever: bound the reorder window */
    while (pending_count(d) > 16) {
        emit_seq(d, oldest_pending(d), -12909, NULL);
    }
    int still = 0;
    for (int i = 0; i < MAX_PENDING; i++) {
        if (d->pend[i].used && d->pend[i].seq == seq) {
            still = 1;
        }
    }
    if (still && infoOut) {
        *infoOut |= 1; /* kVTDecodeInfo_Asynchronous */
    }
    debug_log("%.1f decode seq %lld flags %#x len %zu pending %d async %d\n", now_ms(), (long long)seq, flags, len,
              pending_count(d), still);
    unlock(d);
    uint64_t dt = mach_absolute_time() - t0;
    g_busy += dt;
    if (dt > g_maxbusy) {
        g_maxbusy = dt;
    }
    return 0;
}

/* VTVideoDecoderClass v2 slot 0x1c: flush the reorder buffer (end of stream, seek). */
static OSStatus dec_finish(void *o) {
    Dec *d = p_CMBaseObjectGetDerivedStorage(o);
    lock(d);
    debug_log("%.1f finish, pending %d\n", now_ms(), pending_count(d));
    if (d->ctx && avcodec_send_packet(d->ctx, NULL) >= 0) {
        drain_output(d);
    }
    while (pending_count(d)) {
        emit_seq(d, oldest_pending(d), -12909, NULL);
    }
    if (d->ctx) {
        avcodec_flush_buffers(d->ctx);
        gop_refeed(d);
    }
    unlock(d);
    return 0;
}

static OSStatus dec_copy_supported(void *o, CF *out) {
    (void)o;
    if (out) {
        *out = p_CFDictionaryCreateMutable(*p_kCFAllocatorDefault, 0, p_kCFTypeDictionaryKeyCallBacks,
                                           p_kCFTypeDictionaryValueCallBacks);
    }
    return 0;
}

static const struct {
    size_t version, storage;
    void *eq, *fmt;
    void (*fin)(void *);
    CF (*dbg)(void *);
    OSStatus (*cp)(void *, CF, CF, void *);
    OSStatus (*sp)(void *, CF, CF);
    void *rsv;
} kBase = {1, sizeof(Dec), 0, 0, dec_finalize, dec_debug, dec_copy_prop, dec_set_prop, 0};

static const struct {
    size_t version;
    OSStatus (*start)(void *, void *, CF);
    OSStatus (*decode)(void *, void *, CF, uint32_t, uint32_t *);
    OSStatus (*supported)(void *, CF *);
    void *rsv[3];
    OSStatus (*finish)(void *);
} kDecClass = {2, dec_start, dec_decode, dec_copy_supported, {0, 0, 0}, dec_finish};

static const struct {
    size_t version;
    const void *base, *dec;
} kVTable = {0, &kBase, &kDecClass};

static OSStatus dec_create(uint32_t type, CF alloc, void **out) {
    (void)type;
    if (!out) {
        return -12902;
    }
    *out = NULL;
    return p_CMDerivedObjectCreate(alloc, &kVTable, p_VTVideoDecoderGetClassID(), out);
}

__attribute__((visibility("default"))) void H264H2Register(void) {
    if (resolve() != 0) {
        write_log("resolve failed\n");
        return;
    }
    av_log_set_level(AV_LOG_QUIET);
    OSStatus s = p_VTRegisterVideoDecoder(0x61766331 /* avc1 */, dec_create);
    write_log("register avc1 -> %d\n", (int)s);
}
