@ Replaces MobileKeyBag's keystore calls in the iOS 6.1.4 shared cache: each loads n0ir_passcode.dylib and jumps
@ into it. r3 picks the function; none of them takes a fourth argument. Assembled by tools/python/passcode_stub.py.
        .syntax unified
        .thumb
        .set    HERE,    0x3554df90             @ "get lock state"; "lock" is at +0x58 and "unlock" at +0x9c
        .set    DLOPEN,  0x39299918
        .set    DLSYM,   0x39299990
        .text
        .p2align 2
main:   movs    r3, #0
common: push    {r0, r1, r2, r3, r4, lr}
        ldr     r4, open_
        adr     r0, path
        movs    r1, #1
1:      add     r4, pc
        blx     r4
        cbz     r0, fail
        ldr     r1, [sp, #12]
        adr.w   r2, names
        add.w   r1, r2, r1, lsl #3
        ldr     r4, sym_
2:      add     r4, pc
        blx     r4
        cbz     r0, fail
        mov     r12, r0
        pop.w   {r0, r1, r2, r3, r4, lr}
        bx      r12
fail:   pop.w   {r0, r1, r2, r3, r4, lr}
        cbz     r3, 3f
        ldr     r0, error_
        bx      lr
3:      movs    r1, #3                          @ no library: no passcode, never a lock nobody can open
        str     r1, [r0]
        movs    r0, #0
        bx      lr
        .org    0x58
lock:   movs    r3, #1
        b       common
        .p2align 2
path:   .asciz  "/usr/lib/n0ir_passcode.dylib"
        .p2align 2
open_:  .long   DLOPEN + 1 - HERE - (1b + 4 - main)
sym_:   .long   DLSYM + 1 - HERE - (2b + 4 - main)
error_: .long   0xe00002bc
        .org    0x9c
unlock: movs    r3, #2
        b       common
        .p2align 2
names:  .asciz  "n0irS\0\0"
        .asciz  "n0irL\0\0"
        .asciz  "n0irU\0\0"
        .asciz  "n0irC\0\0"
        .asciz  "n0irB\0\0"
        .p2align 2
end:
