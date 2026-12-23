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
.equ FEATURES,         __FEATURES__
.if FEATURES
.equ IS_V300,          __IS_V300__
.equ SYS_CFG,          __SYS_CFG__
.equ KEY_LONG_MENU,    0x20000002
.equ KEY_LONG_PLAY,    0x20000040
.equ HUD_TOAST_TICKS,  100
.equ VU_INTERVAL_TICKS, 3
.equ VU_DECAY_STEP,    1
.equ VU_STEPS,         22
.equ VU_BG_COLOR,      0x0841
.equ VU_MARK_COLOR,    0xBDF7
.equ VU_TRACK_COLOR,   0x2104
.equ VU_GREEN_COLOR,   0x07E0
.equ VU_AMBER_COLOR,   0xFFE0
.equ VU_RED_COLOR,     0xF800
.endif

// Fixed four-byte branch slots patched into module 9 (USBWin).
b.w ui_vol_check_hook
b.w ui_full_redraw_title_hook
b.w ui_tick_hook
.if FEATURES
b.w ui_key_hook
b.w ui_sync_wbf_on_rate
b.w update_vu_peaks
b.w hid_press_media
.endif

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
.if FEATURES
    str  r2, [r1, #12]
    str  r2, [r1, #20]
.endif
vol_check_done:
    pop  {r4, pc}

// Hooked at 0x03081f3a (replaces bl 0x03063dcc inside DAC full redraw).
// Top bar was just cleared by 0x03081f1c, so draw without clearing again.
ui_full_redraw_title_hook:
    push {r4, lr}
    ldr  r1, =DISPLAY_CACHE
    mov.w r2, #0xffffffff
    str  r2, [r1]
.if FEATURES
    str  r2, [r1, #12]
    str  r2, [r1, #20]
.endif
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
.if FEATURES
    push.w {r4, r5, r6, r7, r8, r9, r10, r11, lr}
    sub  sp, #68
.else
    push.w {r4, r5, r6, r7, r8, r9, r10, lr}
    sub  sp, #56
.endif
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
.if FEATURES
    // Compute hud_key in r11: 0x100|toast_cmd when 1 s toast is active,
    // otherwise (gain << 4) | (wbf_on << 3) | filter_mode.
    ldrb r0, [r5, #33]
    cbz  r0, hud_compute_status_key
    ldr  r1, =SYS_TICK
    ldr  r1, [r1]
    ldr  r2, [r5, #40]
    subs r1, r1, r2
    cmp  r1, #HUD_TOAST_TICKS
    blo  hud_use_toast_key
    movs r0, #0
    strb r0, [r5, #33]
    b    hud_compute_status_key
hud_use_toast_key:
    orr.w r11, r0, #0x100
    b    hud_compare_both
hud_compute_status_key:
    bl   ensure_filter_inited
    ldr  r0, =SYS_CFG
    ldrb r0, [r0, #0x355]
    ands r0, r0, #1
    ldrb r1, [r5, #28]
    ldrb r2, [r5, #30]
    ands r2, r2, #1
    lsls r0, r0, #4
    orr.w r0, r0, r2, lsl #3
    orr.w r11, r0, r1

hud_compare_both:
    ldr  r0, [r5]
    cmp  r0, r9
    bne  hud_redraw_top
    ldr  r0, [r5, #12]
    cmp  r0, r11
    beq  sync_done
hud_redraw_top:
    str  r9, [r5]
    str  r11, [r5, #12]
.else
    ldr  r0, [r5]
    cmp  r0, r9
    beq  sync_done
    str  r9, [r5]
.endif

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

.if FEATURES
    add  r2, sp, #16
    tst.w r11, #0x100
    bne  top_fmt_toast
    cmp.w r9, #0
    bne  top_fmt_pcm

    // Idle state: "USB DAC  G|FFF[-]"
    adr  r3, hud_idle_prefix
top_copy_idle:
    ldrb r0, [r3], #1
    cmp  r0, #0
    beq  top_append_gain_filter
    strh r0, [r2], #2
    b    top_copy_idle

top_fmt_toast:
    and.w r1, r11, #0xff
    subs r1, r1, #3
    cmp  r1, #2
    it   hi
    movhi r1, #0
    adr  r3, hud_toast_tags
    add.w r3, r3, r1, lsl #3
    movs r1, #8
top_copy_toast:
    ldrb r0, [r3], #1
    cmp  r0, #0
    beq  top_null_term
    strh r0, [r2], #2
    subs r1, r1, #1
    bne  top_copy_toast
    b    top_null_term

top_fmt_pcm:
.else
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
.endif

draw_format_text:
.if !FEATURES
    add  r2, sp, #16
.endif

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
.if FEATURES
    movs r0, #' '
    strh r0, [r2], #2
    strh r0, [r2], #2

top_append_gain_filter:
    movs r0, #'L'
    tst.w r11, #0x10
    it   ne
    movne r0, #'H'
    strh r0, [r2], #2
    movs r0, #'|'
    strh r0, [r2], #2

    and.w r1, r11, #7
    cmp  r1, #5
    it   hi
    movhi r1, #0
    adr  r3, hud_filter_tags
    add.w r3, r3, r1, lsl #2
    ldrb r0, [r3, #0]
    strh r0, [r2], #2
    ldrb r0, [r3, #1]
    strh r0, [r2], #2
    ldrb r0, [r3, #2]
    strh r0, [r2], #2
    cmp  r1, #5
    bne  top_null_term
    tst.w r11, #8
    bne  top_null_term
    movs r0, #'-'
    strh r0, [r2], #2

top_null_term:
    movs r0, #0
    strh r0, [r2]

    // RECT = {0x0064, 0x0006, 0x016c, 0x0015} at sp + 8.
    movs r0, #0x64
    strh r0, [sp, #8]
    movs r0, #6
    strh r0, [sp, #10]
    movw r0, #0x16c
    strh r0, [sp, #12]
    movs r0, #0x15
    strh r0, [sp, #14]
.else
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
.endif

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
.if FEATURES
    cmp.w r8, #0
    beq  sync_features_done
.if IS_V300
    movs r0, #0x89
    bl   __FN_UI_CHECK_FLAG__
    cmp  r0, #0
    beq  sync_vu_now
    mov.w r0, #0xffffffff
    str  r0, [r5, #12]
    str  r0, [r5, #20]
    b    sync_features_done
sync_vu_now:
.endif
    mov  r0, r4
    bl   ui_sync_vu_meter
sync_features_done:
.endif
    mov  r0, r4
.if FEATURES
    add  sp, #68
    pop.w {r4, r5, r6, r7, r8, r9, r10, r11, pc}
.else
    add  sp, #56
    pop.w {r4, r5, r6, r7, r8, r9, r10, pc}
.endif

.if FEATURES
.ltorg
// Lazy-initialize FILTER_MODE (+28) and FILTER_FALLBACK (+29) from
// SYS_CFG+0x354 once per DAC session. Preserves r4-r11.
ensure_filter_inited:
    ldr  r1, =DISPLAY_CACHE
    ldrb r0, [r1, #31]
    cmp  r0, #0
    bne  filter_init_done
    ldr  r2, =SYS_CFG
    ldrb r0, [r2, #0x354]
    cmp  r0, #5
    it   hs
    movhs r0, #0
    strb r0, [r1, #28]
    strb r0, [r1, #29]
    movs r0, #1
    strb r0, [r1, #31]
filter_init_done:
    bx   lr

// Hooked at USBWinKey's GetKeyVal() call site.
// Long-press PLAY (0x20000040): toggle CS43198 High/Low gain live.
// Long-press MENU (0x20000002): cycle 6 digital filters (incl. 192kHz WBF).
ui_key_hook:
    push {r4, r5, lr}
    bl   __FN_GET_KEY__
    mov  r4, r0
    cmp  r4, #0
    beq  key_ret
    ldr  r1, =KEY_LONG_MENU
    cmp  r4, r1
    beq  key_check_dac
    ldr  r1, =KEY_LONG_PLAY
    cmp  r4, r1
    bne  key_ret

key_check_dac:
    ldr  r5, =SYS_CFG
    ldrb r0, [r5, #0x35b]
    cmp  r0, #1
    bne  key_ret
    movs r0, #1
    bl   __FN_UI_CHECK_FLAG__
    cmp  r0, #0
    bne  key_ret
.if IS_V300
    movs r0, #0x89
    bl   __FN_UI_CHECK_FLAG__
    cmp  r0, #0
    bne  key_ret
.endif
    ldr  r1, =KEY_LONG_PLAY
    cmp  r4, r1
    beq  key_toggle_gain

    // Long-press MENU: advance FILTER_MODE (0..5) and apply safely.
    bl   ensure_filter_inited
    ldr  r4, =DISPLAY_CACHE
    ldrb r0, [r4, #28]
    adds r0, r0, #1
    cmp  r0, #6
    it   hs
    movhs r0, #0
    strb r0, [r4, #28]
    cmp  r0, #5
    bhs  key_apply_filter
    strb r0, [r4, #29]
    strb r0, [r5, #0x354]
key_apply_filter:
    movs r1, #1
    bl   dac_apply_filter
    movs r0, #0
    strb r0, [r4, #33]
    mov.w r1, #0xffffffff
    str  r1, [r4, #12]
    pop  {r4, r5, pc}

key_toggle_gain:
    ldrb r0, [r5, #0x355]
    eors r0, r0, #1
    strb r0, [r5, #0x355]
    bl   __FN_DAC_SET_GAIN__
    ldr  r4, =DISPLAY_CACHE
    movs r0, #0
    strb r0, [r4, #33]
    mov.w r1, #0xffffffff
    str  r1, [r4, #12]
    pop  {r4, r5, pc}

key_ret:
    mov  r0, r4
    pop  {r4, r5, pc}

// Called from module 11 clock_switch right after CS43198_SET_RATE.
// Automatically engages/disengages 192 kHz Wideband Flatness (PCM_WBF_EN)
// under PDN_HP=1 while clock_switch holds the DAC muted, and keeps the 10 ms
// settle delay.
ui_sync_wbf_on_rate:
    push {r4, lr}
    ldr  r4, =DISPLAY_CACHE
    mov.w r0, #0xffffffff
    str  r0, [r4, #12]
    ldrb r0, [r4, #28]
    ldrb r1, [r4, #30]
    cmp  r0, #5
    beq  sync_wbf_apply
    cmp  r1, #0
    bne  sync_wbf_apply
    movs r0, #1
    bl   __FN_DELAY_10MS__
    pop  {r4, pc}
sync_wbf_apply:
    movs r1, #0
    bl   dac_apply_filter
    pop  {r4, pc}

// dac_apply_filter(r0 = mode 0..5, r1 = restore_vol 0/1)
// CS43198 datasheet requirement: PCM_WBF_EN (reg 0x90000 bit 2) may only be
// enabled at 192 kHz and may only be changed while muted with PDN_HP=1
// (reg 0x20000 bit 4).
dac_apply_filter:
    push.w {r4, r5, r6, r7, r8, r9, r10, lr}
    sub  sp, #8
    mov  r4, r0
    mov  r5, r1
    ldr  r6, =DISPLAY_CACHE
    ldrb r7, [r6, #30]

    ldr  r0, =PCM_INFO
    ldr  r0, [r0, #8]
    ldr  r1, =192000
    cmp  r4, #5
    bne  filt_use_std
    cmp  r0, r1
    bne  filt_use_fallback

    // Engage 192 kHz Wideband Flatness (PCM_WBF_EN=1, HIGH_PASS=1 -> 0x06).
    mov.w r8, #1
    mov.w r9, #0x06
    b    filt_check_pdn

filt_use_fallback:
    ldrb r4, [r6, #29]
filt_use_std:
    cmp  r4, #5
    it   hs
    movhs r4, #0
    mov.w r8, #0
    adr  r0, cs43198_filt_regs
    ldrb r9, [r0, r4]

filt_check_pdn:
    cmp.w r8, #0
    bne  filt_pdn_sequence
    cmp  r7, #0
    bne  filt_pdn_sequence

    // Standard filter transition without touching PCM_WBF_EN.
    cmp  r5, #0
    beq  filt_only_delay
    mov  r0, r4
    bl   __FN_DAC_SET_FILTER__
    b    filt_done
filt_only_delay:
    movs r0, #1
    bl   __FN_DELAY_10MS__
    b    filt_done

filt_pdn_sequence:
    cmp  r5, #0
    beq  filt_skip_mute
    movs r0, #0
    bl   __FN_DAC_SET_VOLUME__
filt_skip_mute:
    mov.w r0, #0x20000
    mov  r1, sp
    bl   __FN_DAC_I2C_READ__
    ldrb r10, [sp]
    mov.w r0, #0x20000
    orr.w r1, r10, #0x10
    bl   __FN_DAC_I2C_WRITE__
    mov.w r0, #0x90000
    mov  r1, r9
    bl   __FN_DAC_I2C_WRITE__
    mov.w r0, #0x20000
    bic.w r1, r10, #0x10
    bl   __FN_DAC_I2C_WRITE__
    strb r8, [r6, #30]
    movs r0, #1
    bl   __FN_DELAY_10MS__
    cmp  r5, #0
    beq  filt_done
    ldr  r0, =SYS_CFG
    ldrb r0, [r0, #0x12]
    bl   __FN_DAC_SET_VOLUME__

filt_done:
    add  sp, #8
    pop.w {r4, r5, r6, r7, r8, r9, r10, pc}

.balign 4
cs43198_filt_regs:
    .byte 0x02, 0x42, 0x82, 0xC2, 0x22, 0x06, 0x00, 0x00

.balign 4
hud_idle_prefix:
    .ascii "USB DAC  \0"
.balign 4
hud_filter_tags:
    .ascii "FLL\0"
    .ascii "FLN\0"
    .ascii "SLL\0"
    .ascii "SLN\0"
    .ascii "NOS\0"
    .ascii "WBF\0"
hud_toast_tags:
    .ascii ">|| PLAY"
    .ascii ">> NEXT\0"
    .ascii "<< PREV\0"

// Right-faceplate 22-step vertical dual-column Walkman stereo peak VU meter
// (x = 414..443, y = 34..129, safely inside the 480x163 framebuffer across all 3 themes).
// r0 = is_playing (0 -> smoothly decay to zero; 1 -> track VU_PEAK_LR).
ui_sync_vu_meter:
    push.w {r4, r5, r6, r7, r8, r9, r10, r11, lr}
    sub  sp, #8
    mov  r8, r0
    ldr  r4, =DISPLAY_CACHE
    ldr  r5, [r4, #20]
    ldr  r0, =SYS_TICK
    ldr  r6, [r0]

    // Rate-limit incremental updates to ~33 fps unless full redraw is pending.
    cmn.w r5, #1
    beq  vu_force_redraw
    ldr  r1, [r4, #24]
    subs r0, r6, r1
    cmp  r0, #VU_INTERVAL_TICKS
    blo  vu_done
    mov.w r11, #0
    b    vu_compute_targets

vu_force_redraw:
    mov.w r11, #1

vu_compute_targets:
    str  r6, [r4, #24]
    movs r6, #0
    movs r7, #0
    cmp.w r8, #0
    beq  vu_apply_ballistics
    ldr  r0, [r4, #16]
    uxth r6, r0
    lsrs r7, r0, #16
    cmp  r6, #VU_STEPS
    it   hi
    movhi r6, #VU_STEPS
    cmp  r7, #VU_STEPS
    it   hi
    movhi r7, #VU_STEPS

vu_apply_ballistics:
    cmp.w r11, #0
    beq  vu_smooth
    mov.w r9, #0
    mov.w r10, #0
    b    vu_check_delta

vu_smooth:
    uxth r9, r5
    lsrs r10, r5, #16
    cmp  r6, r9
    bhs  vu_l_ok
    sub.w r0, r9, #VU_DECAY_STEP
    cmp  r0, r6
    it   gt
    movgt r6, r0
vu_l_ok:
    cmp  r7, r10
    bhs  vu_check_delta
    sub.w r0, r10, #VU_DECAY_STEP
    cmp  r0, r7
    it   gt
    movgt r7, r0

vu_check_delta:
    orr.w r0, r6, r7, lsl #16
    cmp.w r11, #0
    bne  vu_draw_all
    cmp  r0, r5
    beq  vu_done
vu_draw_all:
    str  r0, [r4, #20]
    cmp.w r11, #0
    beq  vu_draw_cols

    // Recessed dark VU bezel + silver L/R base markers (x=414..443, y=34..129).
    movw r0, #VU_BG_COLOR
    str  r0, [sp]
    movs r3, #129
    movw r2, #443
    movs r1, #34
    movw r0, #414
    bl   __FN_UI_FILL_RECT__

    movw r0, #VU_MARK_COLOR
    str  r0, [sp]
    movs r3, #126
    movw r2, #426
    movs r1, #125
    movw r0, #418
    bl   __FN_UI_FILL_RECT__

    movw r0, #VU_MARK_COLOR
    str  r0, [sp]
    movs r3, #126
    movw r2, #439
    movs r1, #125
    movw r0, #431
    bl   __FN_UI_FILL_RECT__

vu_draw_cols:
    mov  r0, r9
    mov  r1, r6
    movw r2, #418
    mov  r3, r11
    bl   ui_draw_vu_col

    mov  r0, r10
    mov  r1, r7
    movw r2, #431
    mov  r3, r11
    bl   ui_draw_vu_col

vu_done:
    add  sp, #8
    pop.w {r4, r5, r6, r7, r8, r9, r10, r11, pc}

// ui_draw_vu_col(r0 = old_lv, r1 = new_lv, r2 = x1, r3 = force)
ui_draw_vu_col:
    push.w {r4, r5, r6, r7, r8, lr}
    sub  sp, #8
    mov  r7, r1
    mov  r6, r2
    cmp  r3, #0
    bne  vu_col_full
    cmp  r0, r1
    beq  vu_col_done
    cmp  r0, r1
    ite  lo
    movlo r4, r0
    movhs r4, r1
    cmp  r0, r1
    ite  lo
    movlo r5, r1
    movhs r5, r0
    b    vu_col_loop

vu_col_full:
    movs r4, #0
    movs r5, #VU_STEPS

vu_col_loop:
    cmp  r4, r5
    bhs  vu_col_done
    cmp  r4, r7
    bhs  vu_seg_off
    cmp  r4, #19
    bhs  vu_seg_red
    cmp  r4, #14
    bhs  vu_seg_amber
    movw r8, #VU_GREEN_COLOR
    b    vu_seg_draw
vu_seg_red:
    movw r8, #VU_RED_COLOR
    b    vu_seg_draw
vu_seg_amber:
    movw r8, #VU_AMBER_COLOR
    b    vu_seg_draw
vu_seg_off:
    movw r8, #VU_TRACK_COLOR

vu_seg_draw:
    str.w r8, [sp]
    movs r1, #121
    sub.w r1, r1, r4, lsl #2
    adds r3, r1, #2
    mov  r0, r6
    adds r2, r6, #8
    bl   __FN_UI_FILL_RECT__
    adds r4, r4, #1
    b    vu_col_loop

vu_col_done:
    add  sp, #8
    pop.w {r4, r5, r6, r7, r8, pc}

// Sample 16 evenly spaced 8-byte-aligned stereo frames from DMA_BUFFER
// (r0 = buf, r1 = block_bytes) and publish 0..22 logarithmic dB peaks
// (-48..0 dBFS; (level_r << 16) | level_l) to VU_PEAK_LR.
update_vu_peaks:
    push {r4, r5, r6, r7, lr}
    lsrs r5, r1, #4
    bic  r5, r5, #7
    cmp  r5, #0
    beq  vu_zero_out
    movs r6, #0
    movs r7, #0
    movs r4, #16
vu_sample_loop:
    ldrd r2, r3, [r0]
    adds r0, r0, r5
    cmp  r2, #0
    it   lt
    rsblt r2, r2, #0
    cmp  r2, r6
    it   hi
    movhi r6, r2
    cmp  r3, #0
    it   lt
    rsblt r3, r3, #0
    cmp  r3, r7
    it   hi
    movhi r7, r3
    subs r4, #1
    bne  vu_sample_loop
    mov  r0, r6
    bl   vu_peak_to_level
    mov  r6, r0
    mov  r0, r7
    bl   vu_peak_to_level
    orr.w r0, r6, r0, lsl #16
    b    vu_store_out
vu_zero_out:
    movs r0, #0
vu_store_out:
    ldr  r1, =DISPLAY_CACHE
    str  r0, [r1, #16]
    pop  {r4, r5, r6, r7, pc}

vu_peak_to_level:
    cmp  r0, #0
    beq  vu_lv_done
    clz  r1, r0
    cmp  r1, #9
    itt  hs
    movhs r0, #0
    bxhs lr
    lsl.w r2, r0, r1
    ubfx r2, r2, #29, #2
    rsbs r0, r1, #8
    lsls r0, r0, #2
    adds r0, r0, r2
    adds r0, r0, #1
    movs r1, #11
    muls r0, r1, r0
    adds r0, r0, #15
    lsrs r0, r0, #4
    cmp  r0, #VU_STEPS
    it   hi
    movhi r0, #VU_STEPS
vu_lv_done:
    bx   lr

// Non-blocking HID media key press (r0 = 3 Play/Pause, 4 Next, 5 Prev).
// Schedules release (cmd 8) in poll_audio 3 ticks (~30 ms) later and triggers
// a 1-second bottom HUD toast in module 9.
hid_press_media:
    mov  r4, r0
    bl   __FN_HID_SEND__
    ldr  r1, =DISPLAY_CACHE
    ldr  r2, =SYS_TICK
    ldr  r2, [r2]
    str  r2, [r1, #40]
    adds r2, r2, #3
    str  r2, [r1, #36]
    movs r0, #1
    strb r0, [r1, #32]
    strb r4, [r1, #33]
    mov.w r0, #0xffffffff
    str  r0, [r1, #12]
    b.w  __FN_KEY_RET__
.endif

.ltorg
