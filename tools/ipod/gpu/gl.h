/* The OpenGL ES constants that n0ir's GPU code uses, with the names and values of the standard. */
#ifndef N0IR_GL_H
#define N0IR_GL_H

#define GL_TRIANGLES        0x0004
#define GL_COLOR_BUFFER_BIT 0x4000
#define GL_UNPACK_ALIGNMENT 0x0CF5
#define GL_TEXTURE_2D       0x0DE1

#define GL_UNSIGNED_BYTE              0x1401
#define GL_FLOAT                      0x1406
#define GL_HALF_FLOAT                 0x140B
#define GL_HALF_FLOAT_OES             0x8D61
#define GL_UNSIGNED_SHORT_4_4_4_4     0x8033
#define GL_UNSIGNED_SHORT_5_5_5_1     0x8034
#define GL_UNSIGNED_SHORT_5_6_5       0x8363
#define GL_UNSIGNED_SHORT_4_4_4_4_REV 0x8365
#define GL_UNSIGNED_SHORT_1_5_5_5_REV 0x8366
#define GL_UNSIGNED_INT_8_8_8_8_REV   0x8367

#define GL_RED             0x1903
#define GL_ALPHA           0x1906
#define GL_RGB             0x1907
#define GL_RGBA            0x1908
#define GL_LUMINANCE       0x1909
#define GL_LUMINANCE_ALPHA 0x190A
#define GL_BGRA            0x80E1
#define GL_RG              0x8227
#define GL_RGB_422_APPLE   0x8A1F
#define GL_RGBA4           0x8056
#define GL_RGBA8           0x8058
#define GL_RGB565          0x8D62

#define GL_VENDOR   0x1F00
#define GL_RENDERER 0x1F01
#define GL_VERSION  0x1F02

#define GL_LINEAR             0x2601
#define GL_TEXTURE_MAG_FILTER 0x2800
#define GL_TEXTURE_MIN_FILTER 0x2801
#define GL_TEXTURE_WRAP_S     0x2802
#define GL_TEXTURE_WRAP_T     0x2803
#define GL_CLAMP_TO_EDGE      0x812F

#define GL_UNPACK_CLIENT_STORAGE_APPLE 0x85B2
#define GL_PACK_ROW_BYTES_APPLE        0x8A15
#define GL_UNPACK_ROW_BYTES_APPLE      0x8A16

#define GL_FRAGMENT_SHADER 0x8B30
#define GL_VERTEX_SHADER   0x8B31
#define GL_COMPILE_STATUS  0x8B81
#define GL_LINK_STATUS     0x8B82

#define GL_FRAMEBUFFER_COMPLETE 0x8CD5
#define GL_COLOR_ATTACHMENT0    0x8CE0
#define GL_FRAMEBUFFER          0x8D40
#define GL_RENDERBUFFER         0x8D41

#endif
