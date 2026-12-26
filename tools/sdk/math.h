/* See darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_MATH_H
#define N0IR_MATH_H
#define NAN         __builtin_nanf("0x7fc00000")
#define INFINITY    __builtin_huge_valf()
#define HUGE_VAL    __builtin_huge_val()
#define M_E         2.71828182845904523536028747135266250
#define M_LN2       0.693147180559945309417232121458176568
#define M_LN10      2.30258509299404568401799145468436421
#define M_LOG2E     1.44269504088896340735992468100189214
#define M_PI        3.14159265358979323846264338327950288
#define M_PI_2      1.57079632679489661923132169163975144
#define M_PI_4      0.785398163397448309615660845819875721
#define M_SQRT1_2   0.707106781186547524400844362104849039
#define M_SQRT2     1.41421356237309504880168872420969808
#define isfinite(x) __builtin_isfinite(x)
#define isinf(x)    __builtin_isinf(x)
#define isnan(x)    __builtin_isnan(x)
#define signbit(x)  __builtin_signbit(x)
double acos(double), asin(double), atan(double), atan2(double, double), cbrt(double), ceil(double),
    copysign(double, double), cos(double), cosh(double), erf(double), exp(double), exp2(double), fabs(double),
    floor(double), fmax(double, double), fmin(double, double), fmod(double, double), frexp(double, int *),
    hypot(double, double), ldexp(double, int), log(double), log10(double), log2(double), pow(double, double),
    rint(double), round(double), scalbn(double, int), sin(double), sinh(double), sqrt(double), tan(double),
    tanh(double), trunc(double);
float atan2f(float, float), atanf(float), cbrtf(float), ceilf(float), copysignf(float, float), cosf(float),
    exp2f(float), expf(float), fabsf(float), floorf(float), fmaxf(float, float), fminf(float, float),
    ldexpf(float, int), log10f(float), log2f(float), logf(float), powf(float, float), rintf(float), roundf(float),
    sinf(float), sqrtf(float), truncf(float);
long lrint(double), lrintf(float), lround(double), lroundf(float);
long long llrint(double), llrintf(float);
#endif
