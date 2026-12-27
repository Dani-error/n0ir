/* n0ir_passcode: what MobileKeyBag's lock-state, lock, unlock and change functions do on this port. The shared
 * cache edits made by tools/python/passcode_stub.py load it and call n0irS, n0irL, n0irU, n0irC and n0irB.
 * Build: tools/scripts/build_device.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <notify.h>
#include <pthread.h>
#include <string.h>
#include "n0ir_passcode.h"

typedef const void *CFDataRef;
extern const uint8_t *CFDataGetBytePtr(CFDataRef);
extern long CFDataGetLength(CFDataRef);
extern CFDataRef CFDataCreate(const void *, const uint8_t *, long);

static int call(pc_request *q, pc_reply *out) {
    union {
        pc_reply a;
        uint8_t room[sizeof(pc_reply) + 256];
    } in;

    mach_port_t service = 0, reply = 0;
    if (bootstrap_look_up(bootstrap_port, PC_SERVICE, &service)) {
        return PC_FAILED;
    }
    int r = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply);
    if (!r) {
        q->h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
        q->h.msgh_size = sizeof *q;
        q->h.msgh_remote_port = service;
        q->h.msgh_local_port = reply;
        r = mach_msg(&q->h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof *q, 0, 0, 5000, 0);
        if (!r) {
            r = mach_msg(&in.a.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof in, reply, 10000, 0);
        }
        if (!r && in.a.h.msgh_size != sizeof in.a) {
            mach_msg_destroy(&in.a.h);
            r = 1;
        }
        mach_port_mod_refs(mach_task_self(), reply, MACH_PORT_RIGHT_RECEIVE, -1);
    }
    mach_port_deallocate(mach_task_self(), service);
    memset(q->old, 0, sizeof q->old + sizeof q->new_);
    if (r) {
        return PC_FAILED;
    }
    *out = in.a;
    return in.a.rc;
}

static int put(CFDataRef d, uint8_t *to, uint32_t *n, long room) {
    long k = d ? CFDataGetLength(d) : 0;
    if (k > room) {
        return 0;
    }
    if (k) {
        memcpy(to, CFDataGetBytePtr(d), (size_t)k);
    }
    *n = (uint32_t)k;
    return 1;
}

static int token = -1;

static void watch(void) {
    if (notify_register_check(PC_STATE, &token)) {
        token = -1;
    }
}

int n0irS(int *state) {
    static pthread_once_t once = PTHREAD_ONCE_INIT;
    uint64_t v = 0;
    pthread_once(&once, watch);
    if (token >= 0 && !notify_get_state(token, &v) && v >= 1 && v <= 4) {
        *state = (int)v - 1;
        return 0;
    }
    pc_request q; /* the service has not published it yet */
    pc_reply a;
    memset(&q, 0, sizeof q);
    q.op = PC_OP_STATE;
    *state = call(&q, &a) ? PC_NONE : a.state;
    return 0;
}

int n0irL(void) {
    pc_request q;
    pc_reply a;
    memset(&q, 0, sizeof q);
    q.op = PC_OP_LOCK;
    return call(&q, &a);
}

int n0irU(CFDataRef code) {
    pc_request q;
    pc_reply a;
    memset(&q, 0, sizeof q);
    q.op = PC_OP_UNLOCK;
    return put(code, q.old, &q.nold, PC_CODE) ? call(&q, &a) : PC_WRONG;
}

int n0irC(CFDataRef old, CFDataRef new_, CFDataRef blob) {
    pc_request q;
    pc_reply a;
    memset(&q, 0, sizeof q);
    q.op = PC_OP_CHANGE;
    if (!put(old, q.old, &q.nold, PC_CODE) || !put(new_, q.new_, &q.nnew, PC_CODE) ||
        !put(blob, q.blob, &q.nblob, PC_BLOB)) {
        return PC_BAD;
    }
    return call(&q, &a);
}

int n0irB(CFDataRef *blob) {
    pc_request q;
    pc_reply a;
    memset(&q, 0, sizeof q);
    q.op = PC_OP_BLOB;
    int r = call(&q, &a);
    if (!r && a.nblob && a.nblob <= PC_BLOB) {
        *blob = CFDataCreate(0, a.blob, (long)a.nblob);
    }
    return r;
}
