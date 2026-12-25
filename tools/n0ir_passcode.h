/* Messages between n0ir_passcode.dylib (in every program that asks) and the n0ir_passcoded service.
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include <mach/mach.h>
#include <stdint.h>

/* <servers/bootstrap.h> is not in the iOS SDK. */
extern mach_port_t bootstrap_port;
extern kern_return_t bootstrap_look_up(mach_port_t, const char *, mach_port_t *);
extern kern_return_t bootstrap_check_in(mach_port_t, const char *, mach_port_t *);

#define PC_SERVICE "com.n0ir.passcoded"
/* notifyd lets only root change names under com.apple.system. Its value is the lock state + 1; 0 = not known yet. */
#define PC_STATE   "com.apple.system.n0ir.passcode"
#define PC_CODE    256                                  /* longest passcode in bytes */
#define PC_BLOB    1024                                 /* iOS's note next to it: the keyboard type */

enum { PC_UNLOCKED = 0, PC_LOCKED = 1, PC_NONE = 3 };   /* as MKBGetDeviceLockState returns them */
enum { PC_OP_STATE, PC_OP_LOCK, PC_OP_UNLOCK, PC_OP_CHANGE, PC_OP_BLOB };
#define PC_WRONG   ((int)0xe00002e2)                    /* kIOReturnNotPermitted: MobileKeyBag's "wrong passcode" */
#define PC_BAD     ((int)0xe00002c2)
#define PC_FAILED  ((int)0xe00002bc)

typedef struct { mach_msg_header_t h; int op; uint32_t nold, nnew, nblob; uint8_t old[PC_CODE], new_[PC_CODE], blob[PC_BLOB]; } pc_request;
typedef struct { mach_msg_header_t h; int rc, state; uint32_t nblob; uint8_t blob[PC_BLOB]; } pc_reply;
