/* n0ir_gltest: off-screen check of the ported iOS 10 GL stack, in its own process (no UI involved).
 * usage: n0ir_gltest <last step 1..6> [trace]
 *
 * Each step is printed before and after, so a hang or crash is attributable. A second argument (any) also logs every
 * IOKit call the GL stack makes, with sizes, result and caller. The steps follow Skeuse's skeuse_glestest.c
 * (GPL-2.0-or-later).
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"
#include "gl.h"

#include <mach-o/loader.h>
#include <mach-o/nlist.h>
#include <string.h>

typedef void *id;

#define SIZE 64
static u32 pixels[SIZE * SIZE];

/* ---- log of IOKit calls: replaces the lazy pointers of each image as dyld adds it ---- */

static int (*real_struct)(u32, u32, const void *, ulong, void *, ulong *);
static int (*real_scalar)(u32, u32, const u64 *, u32, u64 *, u32 *);
static int (*real_open)(u32, u32, u32, u32 *);
static int (*real_dladdr)(const void *, Dl_info *);
static int (*real_method)(u32, u32, const u64 *, u32, const void *, ulong, u64 *, u32 *, void *, ulong *);

static void print_caller(void *address, int result) {
    Dl_info info = {0};
    if (real_dladdr) {
        real_dladdr(address, &info);
    }
    const char *name = info.dli_fname ? strrchr(info.dli_fname, '/') : 0;
    print(" = %x  <- %s+%lx\n", result, name ? name + 1 : "?", (ulong)address - (ulong)info.dli_fbase);
}

static int log_struct(u32 connection, u32 selector, const void *in, ulong in_size, void *out, ulong *out_size) {
    ulong room = out_size ? *out_size : 0;
    int result = real_struct(connection, selector, in, in_size, out, out_size);
    print("    struct conn %x sel %x in %lx out %lx->%lx", connection, selector, in_size, room,
          out_size ? *out_size : 0);
    print_caller(__builtin_return_address(0), result);
    return result;
}

static int log_scalar(u32 connection, u32 selector, const u64 *in, u32 in_count, u64 *out, u32 *out_count) {
    u32 room = out_count ? *out_count : 0;
    int result = real_scalar(connection, selector, in, in_count, out, out_count);
    print("    scalar conn %x sel %x in %x[%llx] out %x", connection, selector, in_count, in_count ? in[0] : 0ULL,
          room);
    print_caller(__builtin_return_address(0), result);
    return result;
}

static int log_method(u32 connection, u32 selector, const u64 *in, u32 in_count, const void *in_struct, ulong in_size,
                      u64 *out, u32 *out_count, void *out_struct, ulong *out_size) {
    ulong room = out_size ? *out_size : 0;
    int result =
        real_method(connection, selector, in, in_count, in_struct, in_size, out, out_count, out_struct, out_size);
    print("    method conn %x sel %x in %x[%llx]+%lx out %x+%lx->%lx", connection, selector, in_count,
          in_count ? in[0] : 0ULL, in_size, out_count ? *out_count : 0, room, out_size ? *out_size : 0);
    print_caller(__builtin_return_address(0), result);
    return result;
}

static int log_open(u32 service, u32 task, u32 type, u32 *connection) {
    int result = real_open(service, task, type, connection);
    print("    IOServiceOpen type %x -> conn %x", type, connection ? *connection : 0);
    print_caller(__builtin_return_address(0), result);
    return result;
}

static const struct load_command *next_command(const struct load_command *command) {
    return (const void *)((const char *)command + command->cmdsize);
}

static void hook_image(const struct mach_header *header, long slide) {
    Dl_info info = {0};
    real_dladdr(header, &info);
    if (!info.dli_fname || (ulong)header >= 0x2f000000) { /* the iOS 6 shared cache */
        return;
    }

    const struct load_command *first = (const void *)(header + 1), *command = first;
    const struct symtab_command *symtab = 0;
    const struct dysymtab_command *dysymtab = 0;
    const struct segment_command *linkedit = 0;
    for (u32 i = 0; i < header->ncmds; i++, command = next_command(command)) {
        if (command->cmd == LC_SYMTAB) {
            symtab = (const void *)command;
        }
        if (command->cmd == LC_DYSYMTAB) {
            dysymtab = (const void *)command;
        }
        if (command->cmd == LC_SEGMENT && !strcmp((char *)(command + 1), "__LINKEDIT")) {
            linkedit = (const void *)command;
        }
    }
    if (!symtab || !dysymtab || !linkedit) {
        return;
    }
    char *file = (char *)(linkedit->vmaddr + slide - linkedit->fileoff);
    u32 *indirect = (void *)(file + dysymtab->indirectsymoff);
    struct nlist *symbols = (void *)(file + symtab->symoff);
    char *names = file + symtab->stroff;

    command = first;
    for (u32 i = 0; i < header->ncmds; i++, command = next_command(command)) {
        if (command->cmd != LC_SEGMENT) {
            continue;
        }
        const struct segment_command *segment = (const void *)command;
        const struct section *section = (const void *)(segment + 1);
        for (u32 j = 0; j < segment->nsects; j++, section++) {
            u32 type = section->flags & SECTION_TYPE;
            if (type != S_LAZY_SYMBOL_POINTERS && type != S_NON_LAZY_SYMBOL_POINTERS) {
                continue;
            }
            for (u32 k = 0; k < section->size / 4; k++) {
                u32 symbol = indirect[section->reserved1 + k];
                if (symbol & (INDIRECT_SYMBOL_LOCAL | INDIRECT_SYMBOL_ABS)) {
                    continue;
                }
                const char *name = names + symbols[symbol].n_un.n_strx;
                void **pointer = (void **)(section->addr + slide + k * 4);
                if (!strcmp(name, "_IOConnectCallStructMethod")) {
                    *pointer = log_struct;
                } else if (!strcmp(name, "_IOConnectCallScalarMethod")) {
                    *pointer = log_scalar;
                } else if (!strcmp(name, "_IOConnectCallMethod")) {
                    *pointer = log_method;
                } else if (!strcmp(name, "_IOServiceOpen")) {
                    *pointer = log_open;
                }
            }
        }
    }
}

static void start_trace(void) {
    void *iokit = dlopen(IOKIT, RTLD_NOW);
    real_struct = dlsym(iokit, "IOConnectCallStructMethod");
    real_scalar = dlsym(iokit, "IOConnectCallScalarMethod");
    real_method = dlsym(iokit, "IOConnectCallMethod");
    real_open = dlsym(iokit, "IOServiceOpen");
    real_dladdr = dlsym(RTLD_DEFAULT, "dladdr");
    void (*on_add_image)(void *) = dlsym(RTLD_DEFAULT, "_dyld_register_func_for_add_image");
    if (real_struct && real_scalar && real_method && real_open && real_dladdr && on_add_image) {
        on_add_image(hook_image);
    } else {
        print("trace unavailable\n");
    }
}

/* ---- the test ---- */

int main(int argc, char **argv) {
    int last = argc > 1 ? argv[1][0] - '0' : 6;
    if (argc > 2) {
        start_trace();
    }

    print("1 dlopen\n");
    void *objc = dlopen("/usr/lib/libobjc.A.dylib", RTLD_LAZY);
    dlopen(FRAMEWORK("Foundation"), RTLD_LAZY);
    void *gl = dlopen(FRAMEWORK("OpenGLE1"), RTLD_NOW);
    if (!objc || !gl) {
        print("  failed: %s\n", dlerror());
        return 1;
    }
    print("  ok\n");
    if (last < 2) {
        return 0;
    }

    id (*class)(const char *) = dlsym(objc, "objc_getClass");
    id (*selector)(const char *) = dlsym(objc, "sel_registerName");
    void *msgSend = dlsym(objc, "objc_msgSend");
#define SEND(object, message)                ((id (*)(id, id))msgSend)(object, selector(message))
#define SEND_WITH(object, message, argument) ((id (*)(id, id, id))msgSend)(object, selector(message), (id)(argument))
    SEND(SEND(class("NSAutoreleasePool"), "alloc"), "init");

    print("2 context\n");
    id context_class = class("EAGLContext");
    id context = SEND_WITH(SEND(context_class, "alloc"), "initWithAPI:", 2);
    print("  class=%p context=%p\n", context_class, context);
    if (!context || !((u32)SEND_WITH(context_class, "setCurrentContext:", context) & 0xff)) {
        print("  no context\n");
        return 1;
    }
    if (last < 3) {
        return 0;
    }

    FIND_IN(gl, const char *, glGetString, (u32));
    FIND_IN(gl, u32, glGetError, (void));
    print("3 strings\n");
    print("  %s | %s | %s\n", glGetString(GL_VENDOR), glGetString(GL_RENDERER), glGetString(GL_VERSION));
    if (last < 4) {
        return 0;
    }

    FIND_IN(gl, void, glGenTextures, (int, u32 *));
    FIND_IN(gl, void, glBindTexture, (u32, u32));
    FIND_IN(gl, void, glTexImage2D, (u32, int, int, int, int, int, u32, u32, const void *));
    FIND_IN(gl, void, glGenFramebuffers, (int, u32 *));
    FIND_IN(gl, void, glBindFramebuffer, (u32, u32));
    FIND_IN(gl, void, glFramebufferTexture2D, (u32, u32, u32, u32, int));
    FIND_IN(gl, u32, glCheckFramebufferStatus, (u32));
    FIND_IN(gl, void, glViewport, (int, int, int, int));
    FIND_IN(gl, void, glClearColor, (float, float, float, float));
    FIND_IN(gl, void, glClear, (u32));
    FIND_IN(gl, void, glFinish, (void));
    FIND_IN(gl, void, glReadPixels, (int, int, int, int, u32, u32, void *));
    print("4 framebuffer\n");
    u32 texture, framebuffer;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, SIZE, SIZE, 0, GL_RGBA, GL_UNSIGNED_BYTE, 0);
    glGenFramebuffers(1, &framebuffer);
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    u32 status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    print("  texture: status=%x (want 8cd5) err=%x\n", status, glGetError());

    /* If that did not work, try what else could: no mipmaps, other formats, a renderbuffer. */
    if (status != GL_FRAMEBUFFER_COMPLETE) {
        FIND_IN(gl, void, glTexParameteri, (u32, u32, int));
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
        print("  texture, no mipmaps: status=%x err=%x\n", status, glGetError());
    }
    if (status != GL_FRAMEBUFFER_COMPLETE) {
        static const u32 formats[][3] = {
            {GL_RGBA, GL_BGRA, GL_UNSIGNED_BYTE},
            {GL_RGB, GL_RGB, GL_UNSIGNED_SHORT_5_6_5},
            {GL_RGBA, GL_RGBA, GL_UNSIGNED_SHORT_4_4_4_4},
        };
        for (int i = 0; i < 3 && status != GL_FRAMEBUFFER_COMPLETE; i++) {
            glTexImage2D(GL_TEXTURE_2D, 0, formats[i][0], SIZE, SIZE, 0, formats[i][1], formats[i][2], 0);
            status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
            print("  texture %x/%x: status=%x err=%x\n", formats[i][1], formats[i][2], status, glGetError());
        }
    }
    if (status != GL_FRAMEBUFFER_COMPLETE) {
        FIND_IN(gl, void, glGenRenderbuffers, (int, u32 *));
        FIND_IN(gl, void, glBindRenderbuffer, (u32, u32));
        FIND_IN(gl, void, glRenderbufferStorage, (u32, u32, int, int));
        FIND_IN(gl, void, glFramebufferRenderbuffer, (u32, u32, u32, u32));
        static const u32 formats[] = {GL_RGBA8, GL_RGB565, GL_RGBA4};
        u32 renderbuffer;
        glGenRenderbuffers(1, &renderbuffer);
        glBindRenderbuffer(GL_RENDERBUFFER, renderbuffer);
        for (int i = 0; i < 3 && status != GL_FRAMEBUFFER_COMPLETE; i++) {
            glRenderbufferStorage(GL_RENDERBUFFER, formats[i], SIZE, SIZE);
            print("  storage err=%x\n", glGetError());
            glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, renderbuffer);
            status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
            print("  renderbuffer %x: status=%x err=%x\n", formats[i], status, glGetError());
        }
    }
    if (last < 5 || status != GL_FRAMEBUFFER_COMPLETE) {
        return status != GL_FRAMEBUFFER_COMPLETE;
    }

    print("5 clear and read back\n");
    memset(pixels, 0xEE, sizeof pixels);
    glViewport(0, 0, SIZE, SIZE);
    glClearColor(0.25f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    print("  glFinish\n");
    glFinish();
    print("  glReadPixels\n");
    glReadPixels(0, 0, SIZE, SIZE, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    print("  %08x %08x (want ff00ff40) err=%x\n", pixels[0], pixels[2080], glGetError());
    if (last < 6) {
        return 0;
    }

    FIND_IN(gl, u32, glCreateShader, (u32));
    FIND_IN(gl, void, glShaderSource, (u32, int, const char **, const int *));
    FIND_IN(gl, void, glCompileShader, (u32));
    FIND_IN(gl, void, glGetShaderiv, (u32, u32, int *));
    FIND_IN(gl, void, glGetShaderInfoLog, (u32, int, int *, char *));
    FIND_IN(gl, u32, glCreateProgram, (void));
    FIND_IN(gl, void, glAttachShader, (u32, u32));
    FIND_IN(gl, void, glLinkProgram, (u32));
    FIND_IN(gl, void, glGetProgramiv, (u32, u32, int *));
    FIND_IN(gl, void, glUseProgram, (u32));
    FIND_IN(gl, int, glGetAttribLocation, (u32, const char *));
    FIND_IN(gl, void, glEnableVertexAttribArray, (u32));
    FIND_IN(gl, void, glGetProgramInfoLog, (u32, int, int *, char *));
    FIND_IN(gl, void, glVertexAttribPointer, (u32, int, u32, int, int, const void *));
    FIND_IN(gl, void, glDrawArrays, (u32, int, int));
    print("6 shaders\n");
    const char *sources[2] = {
        "attribute vec2 pos; void main() { gl_Position = vec4(pos, 0.0, 1.0); }",
        "precision mediump float; void main() { gl_FragColor = vec4(1.0, 0.0, 0.5, 1.0); }",
    };
    u32 program = glCreateProgram();
    static char log[400];
    int ok = 0;
    for (int i = 0; i < 2; i++) {
        u32 shader = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
        glShaderSource(shader, 1, &sources[i], 0);
        glCompileShader(shader);
        glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
        glGetShaderInfoLog(shader, 399, 0, log);
        print("  compile %d: %d %s\n", i, ok, log);
        glAttachShader(program, shader);
    }
    glLinkProgram(program);
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    log[0] = 0;
    glGetProgramInfoLog(program, 399, 0, log);
    print("  link: %d %s\n", ok, log);
    if (!ok) {
        return 1;
    }

    static const float corners[] = {-1, -1, 1, -1, -1, 1, 1, -1, 1, 1, -1, 1};
    glUseProgram(program);
    int position = glGetAttribLocation(program, "pos");
    glEnableVertexAttribArray(position);
    glVertexAttribPointer(position, 2, GL_FLOAT, 0, 0, corners);
    print("  draw\n");
    glDrawArrays(GL_TRIANGLES, 0, 6);
    glFinish();
    glReadPixels(0, 0, SIZE, SIZE, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    print("  %08x (want about ff8000ff) err=%x\n", pixels[2080], glGetError());
    return 0;
}
