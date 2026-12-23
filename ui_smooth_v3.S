.syntax unified
.cpu cortex-m3
.thumb

// V3.0.0 (0319) power-aware UI & key responsiveness patches in Module 0:
//   - Slot 1 (0x030644E8..0x03064532): UI_FILL_RECT single-window fast fill
//   - Slot 2 (0x03065A00..0x03065A80): FB_FillRect_FG / FB_FillRect_18A5 single-window fill
//   - Slot 3 (0x03068A40..0x03068ABC): Interactive power-aware CPU boost hook

// 1. UI_FILL_RECT(r0=x1, r1=y1, r2=x2, r3=y2, [sp]=rgb565)
//    Targets the 480x222 hardware LCD directly (boot clear passes y2=0xDE/0xDD),
//    while FB_SetWindow (0x0306547E) protects the 480x163 RAM framebuffer.
//    Hoists LcdSetWindow(x1, y1, x2, y2) once instead of per-row and caches
//    LcdSendData outside the pixel loop.
ui_fill_rect_fast:
    cmp  r0, r2
    it   gt
    bxgt lr
    cmp  r1, r3
    it   gt
    bxgt lr
    push {r4, r5, r6, lr}
    movw r4, #0x1df
    cmp  r2, r4
    it   gt
    movgt r2, r4
    cmp  r0, r2
    bgt  fill_rect_pop
    ldr  r6, =__LCD_VTABLE__
    subs r4, r2, r0
    adds r4, r4, #1
    subs r5, r3, r1
    adds r5, r5, #1
    mul  r4, r4, r5
    ldr  ip, [r6, #0x2c]
    blx  ip
    ldr  r5, [r6, #0x28]
    ldr  r6, [sp, #0x10]
fill_rect_loop:
    mov  r0, r6
    blx  r5
    subs r4, r4, #1
    bne  fill_rect_loop
fill_rect_pop:
    pop  {r4, r5, r6, pc}
.ltorg
.org __UI_FILL_RECT_END__

// 2. FB_FillRect_FG (0x03065A00) and FB_FillRect_18A5 (0x03065A42)
//    Hoists FB_SetWindow (0x0306540C) once outside the pixel loop.
.org __FB_FILL_FG__
fb_fill_fg_fast:
    cmp  r0, r2
    it   gt
    bxgt lr
    cmp  r1, r3
    it   gt
    bxgt lr
    push {r4, r5, lr}
    subs r4, r2, r0
    adds r4, r4, #1
    subs r5, r3, r1
    adds r5, r5, #1
    mul  r4, r4, r5
    uxth r3, r3
    uxth r2, r2
    uxth r1, r1
    uxth r0, r0
    bl   0x0306540C
    ldr  r5, =0x030228D4
    ldrh r5, [r5]
fb_fill_fg_loop:
    mov  r0, r5
    bl   0x0306535C
    subs r4, r4, #1
    bne  fb_fill_fg_loop
    pop  {r4, r5, pc}
.ltorg
.org __FB_FILL_18A5__
fb_fill_18a5_fast:
    cmp  r0, r2
    it   gt
    bxgt lr
    cmp  r1, r3
    it   gt
    bxgt lr
    push {r4, r5, lr}
    subs r4, r2, r0
    adds r4, r4, #1
    subs r5, r3, r1
    adds r5, r5, #1
    mul  r4, r4, r5
    uxth r3, r3
    uxth r2, r2
    uxth r1, r1
    uxth r0, r0
    bl   0x0306540C
    movw r5, #0x18a5
fb_fill_18a5_loop:
    mov  r0, r5
    bl   0x0306535C
    subs r4, r4, #1
    bne  fb_fill_18a5_loop
    pop  {r4, r5, pc}
.org __FB_FILL_END__

// 3. Interactive power-aware CPU boost hook (occupies verified dead slot
//    0x03068A40..0x03068ABC, hooked from GetKeyVal at 0x03062078).
//    Boosts ARM/AHB from 96/96 MHz to 200/150 MHz (unused FREQ ID 12, B-core
//    kept off) for 1.0 s after any key press while screen is ON and not in USB
//    mode; immediately drops back to stock 96 MHz when idle or screen turns off.
//    Input: sb = &SYS_TICK (0x03022330), r6 = KEY_STATE (0x03022254).
//    Output: r0 = SYS_TICK; preserves r4-r11.
.org __BOOST_SLOT__
ui_input_boost_hook:
    push {r4, r5, lr}
    ldr  r4, [sb]
    ldr  r5, =0x03022DF8
    ldr  r2, [r5]
    tst.w r2, #0x18
    bne  boost_ret
    ldr  r0, =0x500100E8
    ldr  r0, [r0]
    tst.w r0, #2
    bne  boost_off
    ldr  r0, =0x030229EC
    ldrb r0, [r0]
    cmp  r0, #0
    bne  boost_off
    ldr  r0, =0x030222AC
    ldrb r0, [r0]
    tst.w r0, #1
    bne  boost_on
    ldr  r1, [r6, #0x5c]
    subs r0, r4, r1
    cmp  r0, #100
    bhs  boost_off
boost_on:
    tst.w r2, #0x1000
    bne  boost_ret
    ldr  r0, =0x0300558C
    ldr  r0, [r0, #0x18]
    ldr  r1, =180000000
    cmp  r0, r1
    bhs  boost_ret
    movs r0, #12
    bl   __FN_FREQ_ENTER__
    b    boost_ret
boost_off:
    tst.w r2, #0x1000
    beq  boost_ret
    movs r0, #12
    bl   __FN_FREQ_EXIT__
boost_ret:
    mov  r0, r4
    pop  {r4, r5, pc}
.ltorg
.org __BOOST_SLOT_END__
