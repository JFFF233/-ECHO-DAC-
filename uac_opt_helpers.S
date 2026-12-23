.syntax unified
.cpu cortex-m3
.thumb

// Optimized hot-path helpers placed in reclaimed dead stock module 11 slots:
//   Slot 1 (__OPT_RX32__        .. __OPT_RX32_END__, 76 B):    rx_direct_32
//   Slot 2 (__OPT_RX16__        .. __OPT_RX16_END__, 56 B):    rx_direct_16
//   Slot 3a (__OPT_RX24__       .. __OPT_MEMSET_ZERO__, 104 B): rx_direct_24
//   Slot 3b (__OPT_MEMSET_ZERO__ .. __OPT_SLOT3_END__, 44 B):   fast_memset_zero
//
// All rx_direct_* functions share the ABI:
//   Inputs:  r0 = ring write offset (multiple of 8, 0..0x8FF8)
//            r1 = FIFO2 MMIO address (0x60083000)
//            r2 = RING base address
//            r7 = stereo frame count (>= 1)
//   Output:  r0 = updated ring write offset (0..0x8FF8)
//   Clobbers: r3, r4, r7, ip (preserves r1, r2, r5, r6, r8..r11)

rx_direct_32:
    push  {r5}
    add.w r0, r2, r0
    add.w ip, r2, #0x9000
rx32_seg:
    subs  r5, ip, r0
    lsrs  r5, r5, #3
    cmp   r5, r7
    it    hi
    movhi r5, r7
    subs  r7, r7, r5
rx32_loop:
    ldr   r3, [r1]
    ldr   r4, [r1]
    strd  r3, r4, [r0], #8
    subs  r5, #1
    bne   rx32_loop
    cmp   r0, ip
    it    eq
    moveq r0, r2
    cmp   r7, #0
    bne   rx32_seg
    subs  r0, r0, r2
    pop   {r5}
    bx    lr
.org __OPT_RX32_END__

.org __OPT_RX16__
rx_direct_16:
    push  {r5}
    add.w r0, r2, r0
    add.w ip, r2, #0x9000
rx16_seg:
    subs  r5, ip, r0
    lsrs  r5, r5, #3
    cmp   r5, r7
    it    hi
    movhi r5, r7
    subs  r7, r7, r5
rx16_loop:
    ldr   r3, [r1]
    lsls  r4, r3, #16
    bfc   r3, #0, #16
    strd  r4, r3, [r0], #8
    subs  r5, #1
    bne   rx16_loop
    cmp   r0, ip
    it    eq
    moveq r0, r2
    cmp   r7, #0
    bne   rx16_seg
    subs  r0, r0, r2
    pop   {r5}
    bx    lr
.org __OPT_RX16_END__

.org __OPT_RX24__
rx_direct_24:
    push  {r4, r5, r6}
    add.w r0, r2, r0
    add.w r6, r2, #0x9000
    subs  r7, #2
    blo   rx24_odd
rx24_pair:
    ldr   r3, [r1]
    ldr   r4, [r1]
    ldr   r5, [r1]
    lsl.w ip, r3, #8
    lsrs  r3, r3, #24
    orr.w r3, r3, r4, lsl #8
    lsls  r3, r3, #8
    strd  ip, r3, [r0], #8
    cmp   r0, r6
    it    eq
    moveq r0, r2
    lsrs  r4, r4, #16
    orr.w ip, r4, r5, lsl #16
    lsl.w ip, ip, #8
    bfc   r5, #0, #8
    strd  ip, r5, [r0], #8
    cmp   r0, r6
    it    eq
    moveq r0, r2
    subs  r7, #2
    bhs   rx24_pair
    adds  r7, #1
    bne   rx24_done
rx24_odd:
    ldr   r3, [r1]
    ldr   r4, [r1]
    lsl.w ip, r3, #8
    lsrs  r3, r3, #24
    orr.w r3, r3, r4, lsl #8
    lsls  r3, r3, #8
    strd  ip, r3, [r0], #8
    cmp   r0, r6
    it    eq
    moveq r0, r2
rx24_done:
    subs  r0, r0, r2
    pop   {r4, r5, r6}
    bx    lr
.org __OPT_MEMSET_ZERO__

// fast_memset_zero(r0 = 8-byte aligned dst, r1 = byte count multiple of 8)
// Preserves r4..r11, clobbers r0..r3.
fast_memset_zero:
    cbz   r1, z_ret
    push  {r4, r5}
    movs  r2, #0
    movs  r3, #0
    movs  r4, #0
    movs  r5, #0
    lsrs  r1, r1, #4
    it    cs
    strdcs r2, r3, [r0], #8
    lsrs  r1, r1, #1
    it    cs
    stmiacs r0!, {r2, r3, r4, r5}
    cbz   r1, z_pop
z_loop32:
    stmia r0!, {r2, r3, r4, r5}
    stmia r0!, {r2, r3, r4, r5}
    subs  r1, #1
    bne   z_loop32
z_pop:
    pop   {r4, r5}
z_ret:
    bx    lr
.org __OPT_SLOT3_END__
