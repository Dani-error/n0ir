/* n0ir_passcoded: keeps the passcode, because the device's keystore (the SEP) does not run under iOS 6.
 *
 * A SCREEN LOCK, NOT ENCRYPTION: the file holds a salted PBKDF2 hash and the data on the device is not tied
 * to it. Whoever can read the storage from a computer gets past it, and can try all short codes offline.
 * It starts locked when there is a passcode. An empty or damaged file means "no passcode", which is how
 * `n0ir clear-passcode` removes a forgotten one.
 * Build: tools/scripts/build_device.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "n0ir_passcode.h"

#ifndef PC_FILE
#define PC_FILE "/private/var/db/n0ir_passcode"
#endif
#define ROUNDS 20000

extern int CCKeyDerivationPBKDF(uint32_t alg, const char *pw, size_t npw, const uint8_t *salt, size_t nsalt,
                                uint32_t prf, unsigned rounds, uint8_t *key, size_t nkey);
extern void syslog(int, const char *, ...);

typedef struct {
    char magic[8];
    uint32_t rounds, nblob;
    uint8_t salt[16], hash[32], blob[PC_BLOB];
} record;

static record rec;
static int state = PC_NONE;

static int derive(const uint8_t *pw, uint32_t n, const record *r, uint8_t out[32]) {
    return CCKeyDerivationPBKDF(2, (const char *)pw, n, r->salt, sizeof r->salt, 3 /* HMAC-SHA256 */, r->rounds, out,
                                32);
}

static int matches(const uint8_t *pw, uint32_t n) {
    uint8_t h[32], diff = 0;
    if (!n || derive(pw, n, &rec, h)) {
        return 0;
    }
    for (int i = 0; i < 32; i++) {
        diff |= h[i] ^ rec.hash[i];
    }
    return !diff;
}

static void load(void) {
    char extra;
    int fd = open(PC_FILE, O_RDONLY);
    state = PC_NONE;
    if (fd < 0) {
        return;
    }
    int ok = read(fd, &rec, sizeof rec) == sizeof rec && read(fd, &extra, 1) == 0 && !memcmp(rec.magic, "n0irPC1", 8) &&
             rec.rounds && rec.rounds <= 1000000 && rec.nblob <= PC_BLOB;
    close(fd);
    if (ok) {
        state = PC_LOCKED;
    } else {
        memset(&rec, 0, sizeof rec);
    }
}

/* Written next to the old one and renamed, so a crash leaves either the old passcode or the new one. */
static int save(const record *r) {
    int fd = open(PC_FILE ".new", O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0) {
        return -1;
    }
    int ok = write(fd, r, sizeof *r) == sizeof *r && !fcntl(fd, F_FULLFSYNC);
    close(fd);
    return ok && !rename(PC_FILE ".new", PC_FILE) ? 0 : -1;
}

static int change(const pc_request *q) {
    if (state != PC_NONE && !matches(q->old, q->nold)) {
        return PC_WRONG;
    }
    if (!q->nnew) {
        if (unlink(PC_FILE) && access(PC_FILE, F_OK) == 0) {
            return PC_FAILED;
        }
        memset(&rec, 0, sizeof rec);
        state = PC_NONE;
        return 0;
    }
    record r;
    memset(&r, 0, sizeof r);
    memcpy(r.magic, "n0irPC1", 8);
    r.rounds = ROUNDS;
    r.nblob = q->nblob;
    memcpy(r.blob, q->blob, q->nblob);
    int fd = open("/dev/random", O_RDONLY), ok = fd >= 0 && read(fd, r.salt, sizeof r.salt) == sizeof r.salt;
    if (fd >= 0) {
        close(fd);
    }
    if (!ok || derive(q->new_, q->nnew, &r, r.hash) || save(&r)) {
        return PC_FAILED;
    }
    rec = r;
    state = PC_UNLOCKED;
    return 0;
}

static int handle(const pc_request *q, pc_reply *a) {
    if (q->nold > PC_CODE || q->nnew > PC_CODE || q->nblob > PC_BLOB) {
        return PC_BAD;
    }
    switch (q->op) {
    case PC_OP_STATE:
        return 0;
    case PC_OP_LOCK:
        if (state != PC_NONE) {
            state = PC_LOCKED;
        }
        return 0;
    case PC_OP_UNLOCK:
        if (state == PC_NONE) {
            return 0;
        }
        if (!matches(q->old, q->nold)) {
            return PC_WRONG;
        }
        state = PC_UNLOCKED;
        return 0;
    case PC_OP_CHANGE:
        return change(q);
    case PC_OP_BLOB:
        a->nblob = rec.nblob;
        memcpy(a->blob, rec.blob, rec.nblob);
        return 0;
    }
    return PC_BAD;
}

#ifndef N0IR_HOST_TEST
#include <notify.h>

int main(void) {
    mach_port_t port = 0;
    int token = 0, shown = -1;
    if (bootstrap_check_in(bootstrap_port, PC_SERVICE, &port)) {
        syslog(3, "n0ir_passcoded: not started by launchd");
        return 1;
    }
    notify_register_check(PC_STATE, &token);
    load();
    for (;;) {
        if (state != shown) {
            if (notify_set_state(token, (uint64_t)state + 1)) {
                syslog(3, "n0ir_passcoded: cannot publish the state");
            }
            notify_post(PC_STATE);
            shown = state;
        }

        static union {
            pc_request q;
            uint8_t room[sizeof(pc_request) + 256];
        } in;

        static pc_reply a;
        if (mach_msg(&in.q.h, MACH_RCV_MSG, 0, sizeof in, port, 0, 0)) {
            usleep(100000);
            continue;
        }
        if (in.q.h.msgh_size != sizeof in.q || (in.q.h.msgh_bits & MACH_MSGH_BITS_COMPLEX)) {
            mach_msg_destroy(&in.q.h);
            continue;
        }
        memset(&a, 0, sizeof a);
        a.rc = handle(&in.q, &a);
        a.state = state;
        a.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0);
        a.h.msgh_size = sizeof a;
        a.h.msgh_remote_port = in.q.h.msgh_remote_port;
        memset(in.q.old, 0, sizeof in.q.old + sizeof in.q.new_);
        /* Publish before answering: the caller reads the state next. */
        if (state != shown) {
            notify_set_state(token, (uint64_t)state + 1);
            notify_post(PC_STATE);
            shown = state;
        }
        if (mach_msg(&a.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof a, 0, 0, 1000, 0)) {
            mach_msg_destroy(&a.h);
        }
    }
}
#endif
