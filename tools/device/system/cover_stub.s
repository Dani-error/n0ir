@ Album covers for chips without iPhone5,1's GPU. Written into the shared cache by tools/python/cover_stub.py.
@
@ iOS 6 keeps the two largest cover sizes in that GPU's own order of pixels (Morton order: the bits of x and y take turns)
@ and gives them to it unchanged. +[MPUtilities imageFromAlbumArtData:artworkInfo:] does that in one place. This code
@ takes that place: it puts the pixels in rows and goes on with the function's own way for ordinary pictures.
@
@ r6 = the format: id, width, height, bytes per row. r8 = the data, 16 bits per pixel. r4, r5 and r10 are free.
@ CALL n stands for a call, filled in by cover_stub.py.

.macro CALL n
    .short 0xde00 + \n, 0xbf00
.endm

.syntax unified
.thumb
    ldrd    r4, r5, [r6, #4]
    cmp     r4, r5
    bne     done                        @ only squares with a power of two have this order
    subs    r0, r4, #1
    tst     r0, r4
    bne     done
    mov     r0, r8
    CALL    0                           @ CFDataGetLength
    mul     r1, r4, r4
    cmp     r0, r1, lsl #1
    blt     done
    movs    r0, #0
    movs    r1, #0
    mov     r2, r8
    CALL    1                           @ CFDataCreateMutableCopy
    cbz     r0, done
    movw    r1, #0                      @ the selector "autorelease", address filled in
    movt    r1, #0
selector:
    add     r1, pc
    ldr     r1, [r1]
    CALL    2                           @ objc_msgSend
    mov     r5, r0
    CALL    3                           @ CFDataGetMutableBytePtr
    mov     r10, r0
    mov     r0, r8
    CALL    4                           @ CFDataGetBytePtr
    mov     r8, r5
    mov     lr, r4
    mov     r12, #0                     @ y, spread over the even bits
row:
    movs    r1, #0                      @ x, spread over the odd bits
    mov     r5, r4
pixel:
    orr     r2, r12, r1
    ldrh    r2, [r0, r2, lsl #1]
    strh    r2, [r10], #2
    sub     r1, r1, #0xaaaaaaaa         @ the next x
    and     r1, r1, #0xaaaaaaaa
    subs    r5, #1
    bne     pixel
    sub     r12, r12, #0x55555555       @ the next y
    and     r12, r12, #0x55555555
    subs    lr, lr, #1
    bne     row
done:
