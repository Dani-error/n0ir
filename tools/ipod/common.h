/* What the small programs share: short type names, printing, and finding functions while running.
 *
 * iOS 6's IOKit and CoreFoundation are not in any current SDK. These programs open them with dlopen and ask for each
 * function by name, so nothing has to be known about them when linking.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_COMMON_H
#define N0IR_COMMON_H

#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>

typedef uint32_t u32;
typedef uint64_t u64;
typedef unsigned long ulong;

#define FRAMEWORK(name) "/System/Library/Frameworks/" name ".framework/" name
#define IOKIT           "/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit"
#define COREFOUNDATION  FRAMEWORK("CoreFoundation")

/* CoreFoundation's own constants */
#define UTF8   0x08000100 /* kCFStringEncodingUTF8 */
#define SINT32 3          /* kCFNumberSInt32Type */

/* Mach, with plain types: this is 32-bit, so ports, addresses and sizes are all one word. */
extern u32 mach_task_self_;
extern int task_for_pid(u32 self, int pid, u32 *task);
extern int thread_get_state(u32 thread, int flavor, u32 *state, u32 *count);
extern int vm_read_overwrite(u32 task, u32 address, u32 size, void *to, u32 *got);

/* Print to standard output at once, without stdio's buffers. A program can choose the longest line. */
#ifndef PRINT_SIZE
#define PRINT_SIZE 600
#endif
#define print(...)                                                                                                     \
    do {                                                                                                               \
        char line_[PRINT_SIZE];                                                                                        \
        int length_ = snprintf(line_, sizeof line_, __VA_ARGS__);                                                      \
        write(1, line_, length_ < PRINT_SIZE ? length_ : PRINT_SIZE - 1);                                              \
    } while (0)

/* Declare a variable with the name of a function and look the function up. For use inside main: gives up if missing.
 *     FIND(int, IOObjectRelease, (u32));
 *     IOObjectRelease(service); */
#define FIND_IN(library, result, name, arguments)                                                                      \
    result(*name) arguments = (result(*) arguments)dlsym(library, #name);                                              \
    if (!name) {                                                                                                       \
        print("missing %s\n", #name);                                                                                  \
        return 1;                                                                                                      \
    }                                                                                                                  \
    _Static_assert(1, "") /* takes the semicolon */
#define FIND(result, name, arguments) FIND_IN(RTLD_DEFAULT, result, name, arguments)

#endif
