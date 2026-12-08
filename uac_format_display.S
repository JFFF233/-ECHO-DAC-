.syntax unified
.cpu cortex-m3
.thumb

.equ STATE,            __STATE__
.equ PCM_INFO,         __PCM_INFO__
.equ SYS_TICK,         __SYS_TICK__
.equ LCD_CTX,          __LCD_CTX__
.equ HDR_FG_PTR,       __HDR_FG_PTR__
.equ HDR_BG_PTR,       __HDR_BG_PTR__
.equ DRAW_TXT_FLAG,    __DRAW_TXT_FLAG__

.equ DISPLAY_CACHE,    __DISPLAY_CACHE__
.equ LAST_ACTIVE_TICK, __DISPLAY_CACHE__ + 4
.equ HOLD_ACTIVE,      __DISPLAY_CACHE__ + 8
.equ SILENCE_HOLD_TICKS, 100

// Fixed four-byte branch slots patched into module 9 (USBWin).
b.w ui_vol_check_hook
b.w ui_full_redraw_title_hook
b.w ui_tick_hook

// Hooked at 0x03081c1a (replaces bl 0x0306897c with r0=1).
// When the UAC volume overlay is active, invalidate DISPLAY_CACHE so the
// title redraws immediately once the volume overlay closes.
ui_vol_check_hook:
    push {r4, lr}
    bl __FN_UI_CHECK_FLAG__
    cbz  r0, vol_check_done
    ldr  r1, =DISPLAY_CACHE
    mov.w r2, #0xffffffff
    str  r2, [r1]
vol_check_done:
    pop  {r4, pc}

// Hooked at 0x03081f3a (replaces bl 0x03063dcc inside DAC full redraw).
// Top bar was just cleared by 0x03081f1c, so draw without clearing again.
ui_full_redraw_title_hook:
    push {r4, lr}
    ldr  r1, =DISPLAY_CACHE
    mov.w r2, #0xffffffff
    str  r2, [r1]
    movs r0, #0
    bl   ui_sync_dac_title
    pop  {r4, pc}

// Hooked at 0x03081fb6 (replaces bl 0x030802b8 inside DAC tick loop).
// Synchronizes top-bar title and returns is_playing in r0.
ui_tick_hook:
    movs r0, #1
    b    ui_sync_dac_title

// ui_sync_dac_title(r0 = clear_first) -> r0 = is_playing (0 or 1)
ui_sync_dac_title:
    push.w {r4, r5, r6, r7, r8, r9, r10, lr}
    sub  sp, #56
    mov  r8, r0

    bl __FN_IS_PLAYING__
    uxtb r4, r0

    ldr  r5, =DISPLAY_CACHE
    ldr  r6, =SYS_TICK
    ldr  r6, [r6]

    cbz  r4, check_hold_state
    str  r6, [r5, #4]
    movs r0, #1
    str  r0, [r5, #8]
    movs r7, #1
    b    compute_display_key

check_hold_state:
    ldr  r0, =STATE
    ldrb r0, [r0]
    cmp  r0, #1
    beq  check_silence_hold
    movs r0, #0
    str  r0, [r5, #8]
    movs r7, #0
    b    compute_display_key

check_silence_hold:
    ldr  r0, [r5, #8]
    cbz  r0, silence_expired
    ldr  r1, [r5, #4]
    subs r0, r6, r1
    cmp  r0, #SILENCE_HOLD_TICKS
    bhs  clear_silence_hold
    movs r7, #1
    b    compute_display_key

clear_silence_hold:
    movs r0, #0
    str  r0, [r5, #8]
silence_expired:
    movs r7, #0

compute_display_key:
    cbz  r7, use_idle_key
    ldr  r0, =PCM_INFO
    ldr  r6, [r0, #8]
    ldr  r10, [r0, #0x9c]
    cbz  r6, use_idle_key
    cmp.w r10, #0
    beq  use_idle_key
    cmp.w r10, #32
    bhi  use_idle_key
    orr.w r9, r6, r10, lsl #24
    b    compare_cache

use_idle_key:
    mov.w r9, #0

compare_cache:
    ldr  r0, [r5]
    cmp  r0, r9
    beq  sync_done
    str  r9, [r5]

    ldr  r0, =LCD_CTX
    ldr  r7, [r0]

    cmp.w r8, #0
    beq  skip_clear_bar
    ldr  r1, =HDR_BG_PTR
    ldrh r1, [r1]
    str  r1, [sp]
    movs r3, #0x16
    mov.w r2, #0x16c
    movs r1, #6
    movs r0, #0x64
    bl __FN_UI_FILL_RECT__

skip_clear_bar:
    ldr  r0, =LCD_CTX
    ldr  r1, =HDR_FG_PTR
    ldrh r1, [r1]
    strh r1, [r0]
    ldr  r1, =HDR_BG_PTR
    ldrh r1, [r1]
    strh r1, [r0, #2]

    cmp.w r9, #0
    bne  draw_format_text

    movs r0, #2
    movs r1, #0xe3
    strd r0, r1, [sp]
    movs r3, #0x10
    mov.w r2, #0x108
    movs r1, #6
    movs r0, #0x70
    bl __FN_UI_DRAW_LOC_TEXT__
    b    restore_lcd_ctx

draw_format_text:
    add  r2, sp, #16

    // Two-digit bit depth (16, 24, 32).
    movs r1, #10
    udiv r0, r10, r1
    mls  r1, r0, r1, r10
    adds r0, #'0'
    strh r0, [r2], #2
    adds r1, #'0'
    strh r1, [r2], #2

    // Literal "bit / " in UTF-16LE.
    movs r0, #'b'
    strh r0, [r2], #2
    movs r0, #'i'
    strh r0, [r2], #2
    movs r0, #'t'
    strh r0, [r2], #2
    movs r0, #' '
    strh r0, [r2], #2
    movs r0, #'/'
    strh r0, [r2], #2
    movs r0, #' '
    strh r0, [r2], #2

    // Sample rate in kHz with optional single decimal digit (44.1, 48, 88.2, 96, 192).
    mov.w r3, #1000
    udiv r0, r6, r3
    mls  r6, r0, r3, r6

    movs r3, #100
    cmp  r0, r3
    blo  check_tens
    udiv r1, r0, r3
    mls  r0, r1, r3, r0
    adds r1, #'0'
    strh r1, [r2], #2
    b    emit_tens_and_ones

check_tens:
    cmp  r0, #10
    blo  emit_ones
emit_tens_and_ones:
    movs r3, #10
    udiv r1, r0, r3
    mls  r0, r1, r3, r0
    adds r1, #'0'
    strh r1, [r2], #2
emit_ones:
    adds r0, #'0'
    strh r0, [r2], #2

    movs r3, #100
    udiv r0, r6, r3
    cbz  r0, emit_khz_suffix
    movs r1, #'.'
    strh r1, [r2], #2
    adds r0, #'0'
    strh r0, [r2], #2

emit_khz_suffix:
    movs r0, #'k'
    strh r0, [r2], #2
    movs r0, #'H'
    strh r0, [r2], #2
    movs r0, #'z'
    strh r0, [r2], #2
    movs r0, #0
    strh r0, [r2]

    // RECT = {0x0070, 0x0006, 0x0177, 0x0015} at sp + 8.
    movs r0, #0x70
    strh r0, [sp, #8]
    movs r0, #6
    strh r0, [sp, #10]
    movw r0, #0x177
    strh r0, [sp, #12]
    movs r0, #0x15
    strh r0, [sp, #14]

    ldr  r0, =DRAW_TXT_FLAG
    movs r1, #1
    strb r1, [r0]

    add  r0, sp, #8
    mov  r1, r0
    add  r2, sp, #16
    movs r3, #2
    bl __FN_UI_DRAW_UTF16_TEXT__

restore_lcd_ctx:
    ldr  r0, =LCD_CTX
    str  r7, [r0]

sync_done:
    mov  r0, r4
    add  sp, #56
    pop.w {r4, r5, r6, r7, r8, r9, r10, pc}

.ltorg
