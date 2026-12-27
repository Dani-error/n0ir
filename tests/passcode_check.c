/* The rules of tools/device/system/n0ir_passcoded.c, run on this computer by test_ios6.py. */
#define N0IR_HOST_TEST
#include "n0ir_passcoded.c"
#include <assert.h>

static pc_reply a;
static int op(int o, const char *old, const char *new_, const char *blob) {
    static pc_request q;
    memset(&q, 0, sizeof q);
    q.op = o;
    memcpy(q.old, old, q.nold = (uint32_t)strlen(old));
    memcpy(q.new_, new_, q.nnew = (uint32_t)strlen(new_));
    memcpy(q.blob, blob, q.nblob = (uint32_t)strlen(blob));
    return handle(&q, &a);
}
#define LOCK()        op(PC_OP_LOCK, "", "", "")
#define UNLOCK(c)     op(PC_OP_UNLOCK, c, "", "")
#define CHANGE(o, n)  op(PC_OP_CHANGE, o, n, "note")

int main(void) {
    load();
    assert(state == PC_NONE && !LOCK() && state == PC_NONE && !UNLOCK(""));
    assert(!CHANGE("", "1234") && state == PC_UNLOCKED && !LOCK() && state == PC_LOCKED);
    assert(UNLOCK("1235") == PC_WRONG && UNLOCK("") == PC_WRONG && UNLOCK("123") == PC_WRONG && state == PC_LOCKED);
    assert(!UNLOCK("1234") && state == PC_UNLOCKED);
    assert(CHANGE("9", "5678") == PC_WRONG && CHANGE("", "") == PC_WRONG);
    assert(!op(PC_OP_BLOB, "", "", "") && a.nblob == 4 && !memcmp(a.blob, "note", 4));
    load();                                             /* a restart */
    assert(state == PC_LOCKED && !CHANGE("1234", "5678"));
    LOCK();
    assert(UNLOCK("1234") == PC_WRONG && !UNLOCK("5678"));
    static pc_request big = {.op = PC_OP_UNLOCK, .nold = 9999};
    assert(handle(&big, &a) == PC_BAD);
    close(open(PC_FILE, O_WRONLY | O_TRUNC));           /* `n0ir clear-passcode` */
    load();
    assert(state == PC_NONE && !CHANGE("", "1") && !CHANGE("1", "") && state == PC_NONE && access(PC_FILE, F_OK));
    return 0;
}
