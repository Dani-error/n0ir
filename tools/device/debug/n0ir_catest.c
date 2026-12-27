/* n0ir_catest: draw a small layer tree with iOS 6's own QuartzCore GL renderer into an IOSurface, off screen, using the
 * ported iOS 10 GL stack.
 * usage: n0ir_catest [frames]
 *
 * It covers what backboardd needs from GL beyond n0ir_gltest: the class QuartzCore resolves, its private dispatch
 * table, IOSurface render targets, blending and textures.
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"
#include "../gpu/gl.h"

typedef void *id;

typedef struct {
    float x, y, width, height;
} rect;

#define WIDTH  640
#define HEIGHT 1136
#define IMAGE  64 /* the test images are this many pixels high, and their rows this long ... */
#define USED   50 /* ... of which this many are used, in two of them */

int main(int argc, char **argv) {
    int frames = 1;
    if (argc > 1) {
        frames = 0;
        for (const char *c = argv[1]; *c; c++) {
            frames = frames * 10 + *c - '0';
        }
    }

    void *objc = dlopen("/usr/lib/libobjc.A.dylib", RTLD_LAZY);
    dlopen(FRAMEWORK("Foundation"), RTLD_LAZY);
    void *corefoundation = dlopen(COREFOUNDATION, RTLD_LAZY);
    void *coregraphics = dlopen(FRAMEWORK("CoreGraphics"), RTLD_LAZY);
    void *quartzcore = dlopen(FRAMEWORK("QuartzCore"), RTLD_LAZY);
    void *iosurface = dlopen("/System/Library/PrivateFrameworks/IOSurface.framework/IOSurface", RTLD_LAZY);
    void *gl = dlopen(FRAMEWORK("OpenGLE1"), RTLD_NOW);
    if (!objc || !corefoundation || !coregraphics || !quartzcore || !iosurface || !gl) {
        print("dlopen failed: %s\n", dlerror());
        return 1;
    }

    id (*class)(const char *) = dlsym(objc, "objc_getClass");
    id (*selector)(const char *) = dlsym(objc, "sel_registerName");
    void *msgSend = dlsym(objc, "objc_msgSend");
    int (*find_image)(const void *, Dl_info *) = dlsym(RTLD_DEFAULT, "dladdr");
#define SEND(object, message)                ((id (*)(id, id))msgSend)(object, selector(message))
#define SEND_WITH(object, message, argument) ((id (*)(id, id, id))msgSend)(object, selector(message), (id)(argument))
#define SEND_RECT(object, message, ...)                                                                                \
    ((void (*)(id, id, rect))msgSend)(object, selector(message), (rect){__VA_ARGS__})
    SEND(SEND(class("NSAutoreleasePool"), "alloc"), "init");

    /* ---- 1: does QuartzCore get our GL? */
    id our_class = dlsym(gl, "OBJC_CLASS_$_EAGLContext"), runtime_class = class("EAGLContext");
    Dl_info ours = {0}, runtime = {0};
    find_image(our_class, &ours);
    find_image(runtime_class, &runtime);
    print("1 class: ours %s, runtime %s%s\n", ours.dli_fname ? ours.dli_fname : "?",
          runtime.dli_fname ? runtime.dli_fname : "?", our_class == runtime_class ? "" : "  (DIFFERENT)");
    id context = SEND_WITH(SEND(our_class, "alloc"), "initWithAPI:", 2);
    if (!context || !((u32)SEND_WITH(our_class, "setCurrentContext:", context) & 0xff)) {
        print("  no context\n");
        return 1;
    }

    /* ---- 2: a surface to draw into */
    print("2 IOSurface\n");
    id properties = SEND(class("NSMutableDictionary"), "dictionary");
    id number_class = class("NSNumber");

    struct {
        const char *key;
        int value;
    } wanted[] = {
        {"kIOSurfaceWidth", WIDTH},
        {"kIOSurfaceHeight", HEIGHT},
        {"kIOSurfaceBytesPerElement", 4},
        {"kIOSurfaceBytesPerRow", WIDTH * 4},
        {"kIOSurfaceAllocSize", WIDTH * HEIGHT * 4},
        {"kIOSurfacePixelFormat", 'BGRA'},
    };

    for (int i = 0; i < 6; i++) {
        id *key = dlsym(iosurface, wanted[i].key);
        if (!key) {
            print("  missing %s\n", wanted[i].key);
            return 1;
        }
        ((id (*)(id, id, id, id))msgSend)(properties, selector("setObject:forKey:"),
                                          SEND_WITH(number_class, "numberWithInt:", (long)wanted[i].value), *key);
    }
    id (*IOSurfaceCreate)(id) = dlsym(iosurface, "IOSurfaceCreate");
    int (*IOSurfaceLock)(id, u32, u32 *) = dlsym(iosurface, "IOSurfaceLock");
    int (*IOSurfaceUnlock)(id, u32, u32 *) = dlsym(iosurface, "IOSurfaceUnlock");
    void *(*IOSurfaceGetBaseAddress)(id) = dlsym(iosurface, "IOSurfaceGetBaseAddress");
    ulong (*IOSurfaceGetBytesPerRow)(id) = dlsym(iosurface, "IOSurfaceGetBytesPerRow");
    id surface = IOSurfaceCreate(properties);
    print("  surface=%p row=%lu\n", surface, surface ? IOSurfaceGetBytesPerRow(surface) : 0);
    if (!surface) {
        return 1;
    }

    FIND_IN(gl, u32, glGetError, (void));
    FIND_IN(gl, void, glGenTextures, (int, u32 *));
    FIND_IN(gl, void, glBindTexture, (u32, u32));
    FIND_IN(gl, void, glGenFramebuffers, (int, u32 *));
    FIND_IN(gl, void, glBindFramebuffer, (u32, u32));
    FIND_IN(gl, void, glTexParameteri, (u32, u32, int));
    FIND_IN(gl, void, glFramebufferTexture2D, (u32, u32, u32, u32, int));
    FIND_IN(gl, u32, glCheckFramebufferStatus, (u32));
    FIND_IN(gl, void, glViewport, (int, int, int, int));
    FIND_IN(gl, void, glClearColor, (float, float, float, float));
    FIND_IN(gl, void, glClear, (u32));
    FIND_IN(gl, void, glFinish, (void));
    u32 texture, framebuffer;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    int ok =
        0xff & (int)((id (*)(id, id, id, u32, u32, u32, u32, u32, u32, u32, int))msgSend)(
                   context, selector("texImageIOSurface:target:internalFormat:width:height:format:type:plane:invert:"),
                   surface, GL_TEXTURE_2D, GL_RGBA, WIDTH, HEIGHT, GL_BGRA, GL_UNSIGNED_INT_8_8_8_8_REV, 0, 0);
    print("  texImageIOSurface=%d err=%x\n", ok, glGetError());
    glGenFramebuffers(1, &framebuffer);
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    u32 status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    print("  status=%x (want 8cd5) err=%x\n", status, glGetError());
    if (status != GL_FRAMEBUFFER_COMPLETE) {
        return 1;
    }

    /* ---- 3: does the GPU write into it? */
    glViewport(0, 0, WIDTH, HEIGHT);
    glClearColor(0, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glFinish();
    u32 seed = 0;
    int locked = IOSurfaceLock(surface, 1, &seed);
    u32 *pixels = IOSurfaceGetBaseAddress(surface);
    print("3 clear: lock=%x base=%p %08x %08x (want ff0000ff)\n", locked, pixels, pixels ? pixels[0] : 0,
          pixels ? pixels[WIDTH * HEIGHT - 1] : 0);
    IOSurfaceUnlock(surface, 1, &seed);

    /* ---- 4: colours, transparency and images, drawn by QuartzCore */
    print("4 layers\n");
    id transaction = class("CATransaction");
    id (*CGColorSpaceCreateDeviceRGB)(void) = dlsym(coregraphics, "CGColorSpaceCreateDeviceRGB");
    id (*CGColorCreate)(id, const float *) = dlsym(coregraphics, "CGColorCreate");
    id color_space = CGColorSpaceCreateDeviceRGB();
    id (*CGBitmapContextCreate)(void *, ulong, ulong, ulong, ulong, id, u32) =
        dlsym(coregraphics, "CGBitmapContextCreate");
    id (*CGBitmapContextCreateImage)(id) = dlsym(coregraphics, "CGBitmapContextCreateImage");

    static u32 plain[IMAGE * IMAGE];
    for (int i = 0; i < IMAGE * IMAGE; i++) {
        plain[i] = 0xff00ff00;
    }
    id plain_image =
        CGBitmapContextCreateImage(CGBitmapContextCreate(plain, IMAGE, IMAGE, 8, IMAGE * 4, color_space, 0x2002));

    /* Rows with padding, like most icons and labels: needs GL_APPLE_row_bytes. The padding is white. */
    static u32 padded[IMAGE * IMAGE];
    for (int y = 0; y < IMAGE; y++) {
        for (int x = 0; x < IMAGE; x++) {
            padded[y * IMAGE + x] = x >= USED ? 0xffffffff : x < USED / 2 ? 0xff0000ff : 0xffffff00;
        }
    }
    id padded_image =
        CGBitmapContextCreateImage(CGBitmapContextCreate(padded, USED, IMAGE, 8, IMAGE * 4, color_space, 0x2002));

    /* The same with 16 bits per pixel, like the thumbnails of photos */
    static unsigned short small[IMAGE * IMAGE];
    for (int y = 0; y < IMAGE; y++) {
        for (int x = 0; x < IMAGE; x++) {
            small[y * IMAGE + x] = x >= USED ? 0x7fff : x < USED / 2 ? 0x7c00 : 0x001f;
        }
    }
    id small_image =
        CGBitmapContextCreateImage(CGBitmapContextCreate(small, USED, IMAGE, 5, IMAGE * 2, color_space, 0x1006));

    id layer_class = class("CALayer"), padded_layer = 0, small_layer;
    id root = SEND(layer_class, "layer");
    id red_layer = SEND(layer_class, "layer");
    id blended_layer = SEND(layer_class, "layer");
    id plain_layer = SEND(layer_class, "layer");
    double (*CACurrentMediaTime)(void) = dlsym(quartzcore, "CACurrentMediaTime");
    float red[] = {1, 0, 0, 1}, half_white[] = {1, 1, 1, .5f}, gray[] = {.2f, .2f, .2f, 1};
    SEND_RECT(root, "setFrame:", 0, 0, WIDTH, HEIGHT);
    SEND_WITH(root, "setBackgroundColor:", CGColorCreate(color_space, gray));
    SEND_RECT(red_layer, "setFrame:", 100, 100, 200, 200);
    SEND_WITH(red_layer, "setBackgroundColor:", CGColorCreate(color_space, red));
    SEND_RECT(blended_layer, "setFrame:", 200, 100, 200, 200);
    SEND_WITH(blended_layer, "setBackgroundColor:", CGColorCreate(color_space, half_white));
    SEND_RECT(plain_layer, "setFrame:", 100, 500, 200, 200);
    SEND_WITH(plain_layer, "setContents:", plain_image);
    padded_layer = SEND(layer_class, "layer");
    SEND_RECT(padded_layer, "setFrame:", 400, 500, 200, 256);
    SEND_WITH(padded_layer, "setContents:", padded_image);
    SEND_WITH(root, "addSublayer:", padded_layer);
    small_layer = SEND(layer_class, "layer");
    SEND_RECT(small_layer, "setFrame:", 400, 800, 200, 256);
    SEND_WITH(small_layer, "setContents:", small_image);
    SEND_WITH(root, "addSublayer:", small_layer);
    SEND_WITH(root, "addSublayer:", red_layer);
    SEND_WITH(root, "addSublayer:", blended_layer);
    SEND_WITH(root, "addSublayer:", plain_layer);

    id renderer = ((id (*)(id, id, id, id))msgSend)(class("CARenderer"), selector("rendererWithEAGLContext:options:"),
                                                    context, 0);
    print("  renderer=%p\n", renderer);
    if (!renderer) {
        return 1;
    }
    SEND_WITH(renderer, "setLayer:", root);
    SEND_RECT(renderer, "setBounds:", 0, 0, WIDTH, HEIGHT);
    SEND(transaction, "flush");
    double start = CACurrentMediaTime();
    for (int i = 0; i < frames; i++) {
        if (i) {
            SEND_RECT(red_layer, "setFrame:", 100 + i % 50, 100, 200, 200);
            SEND(transaction, "flush");
        }
        ((void (*)(id, id, double, void *))msgSend)(renderer, selector("beginFrameAtTime:timeStamp:"),
                                                    CACurrentMediaTime(), 0);
        SEND_RECT(renderer, "addUpdateRect:", 0, 0, WIDTH, HEIGHT);
        SEND(renderer, "render");
        SEND(renderer, "endFrame");
        glFinish();
        if (!i) {
            print("  first frame done err=%x\n", glGetError());
        }
    }
    double elapsed = CACurrentMediaTime() - start;

    /* ---- 5: is the picture right? */
    print("5 %d frame(s), %d us each, err=%x\n", frames, (int)(elapsed * 1e6 / frames), glGetError());
    locked = IOSurfaceLock(surface, 1, &seed);
    pixels = IOSurfaceGetBaseAddress(surface);
    ulong row = IOSurfaceGetBytesPerRow(surface) / 4;
    if (pixels && frames == 1) {
        for (int flip = 0; flip < 2; flip++) {
#define PIXEL(x, y) pixels[(flip ? HEIGHT - 1 - (y) : (y)) * row + (x)]
            print("  %s: back %08x red %08x blend %08x image %08x\n", flip ? "bottom-up" : "top-down", PIXEL(20, 20),
                  PIXEL(150, 200), PIXEL(250, 200), PIXEL(200, 600));
            if (!flip) {
                int wrong = 0;
                for (int y = 510; y < 746; y++) {
                    if (PIXEL(440, y) != 0xff0000ff) {
                        wrong++;
                    }
                    if (PIXEL(560, y) != 0xffffff00) {
                        wrong++;
                    }
                }
                print("  padded image: %d of 472 pixels wrong, e.g. %08x %08x (want 0, ff0000ff ffffff00)\n", wrong,
                      PIXEL(440, 700), PIXEL(560, 700));
                wrong = 0;
                for (int y = 810; y < 1046; y++) {
                    if (PIXEL(440, y) != 0xffff0000) {
                        wrong++;
                    }
                    if (PIXEL(560, y) != 0xff0000ff) {
                        wrong++;
                    }
                }
                print("  16-bit image: %d of 472 pixels wrong, e.g. %08x %08x (want 0, ffff0000 ff0000ff)\n", wrong,
                      PIXEL(440, 1000), PIXEL(560, 1000));
            }
        }
    }
    print("  want: back ff333333 red ffff0000 blend ffff8080 image ff00ff00, in one of the two\n");
    IOSurfaceUnlock(surface, 1, &seed);
    return 0;
}
