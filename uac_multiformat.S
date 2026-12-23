.syntax unified
.cpu cortex-m3
.thumb

.equ STATE,            __STATE__
.equ CONFIGURED,       __CONFIGURED__
.equ STAGING,          __STAGING__
.equ STREAM,           __STREAM__
.equ REQUESTED,         0
.equ APPLIED,           4
.equ PACKET_SIZE,      __PACKET_SIZE__
.equ PCM_INFO,         __PCM_INFO__
.equ DMA_BUFFER,       __DMA_BUFFER__
.equ DMA_HALF_SHIFT,   __DMA_HALF_SHIFT__
.equ USB,              0x60080000
.equ DCTL,              0x804
.equ DAINTMSK,          0x81c
.equ DIEPCTL0,          0x900
.equ DOEPCTL2,          0xb40
.equ DOEPINT2,          0xb48
.equ DOEPTSIZ2,         0xb50
.equ FIFO2,            0x60083000
.equ HID_EP_IN,        __HID_EP_IN__
.equ MODES,            __MODE_TABLE__
.equ MAX_ALTERNATE,    __MAX_ALTERNATE__
.equ DIAGNOSTICS,      __DIAGNOSTICS__
.equ CLOCK_FIX,        __CLOCK_FIX__
.equ I2S1_CKR,         0x40030008
.equ HIGH_SPEED,       __HIGH_SPEED__
.equ DMA_PIPELINE,     __DMA_PIPELINE__
.equ REVISED,          __REVISED__
.equ MODE_SHIFT,       __MODE_SHIFT__
.equ RECOVERY,         __RECOVERY__
.equ RATE_192,         __RATE_192__
.equ PACKED_192,       __PACKED_192__
.equ PCM_32,           __PCM_32__
.equ HOST_VOLUME,      __HOST_VOLUME__
.equ RATE_441,         __RATE_441__
.equ STABLE_AUDIO,     __STABLE_AUDIO__
.equ OPT_AUDIO,        __OPT_AUDIO__
.equ FEATURES,         __FEATURES__
.equ ALT_24IN32,       __ALT_24IN32__
.equ OUTPUT_ENABLE,    __OUTPUT_ENABLE__
.equ SYS_TICK,         __SYS_TICK__
.equ DISPLAY_CACHE,    __DISPLAY_CACHE__
.equ HUD_CACHE,        DISPLAY_CACHE + 12
.equ VU_PEAK_LR,       DISPLAY_CACHE + 16
.equ HID_STATE,        DISPLAY_CACHE + 32
.equ HID_RELEASE_TICK, DISPLAY_CACHE + 36
.equ HID_TOAST_TICK,   DISPLAY_CACHE + 40
.if REVISED
.equ RING,            __RING__
.equ RX_DROPPED,       32
.equ DMA_SHORT,        36
.equ DMA_MASK,         40
.equ RING_LEVEL,       44
.equ DETAIL_STRING,   STREAM + 128
.endif

.if HIGH_SPEED
.equ USB_CLASS,       __USB_CLASS__
.equ DSTS,             0x808
.equ HS_MODES,         __HS_MODE_TABLE__
.equ RATE_OFFSET,      28
.if RATE_192
.equ HOST_ALTERNATE,   29
.endif
.if RATE_441
.equ CLOCK_RATES,      __CLOCK_RATES__
.equ HS_PACKET_LIMITS, __HS_PACKET_LIMITS_ADDR__
.equ CLOCK_RATE_COUNT, __CLOCK_RATE_COUNT__
.equ CLOCK_RANGE_LEN,  2 + CLOCK_RATE_COUNT * 12
.endif
.endif

.if DIAGNOSTICS
.equ DIAG_STRING,      __DIAG_STRING__
.equ DIAG_ENABLED,     8
.equ DIAG_ALTERNATE,   9
.equ DIAG_CLOCKED,     10
.equ DIAG_RX,          12
.equ DIAG_MAX,         16
.equ DIAG_READY,       20
.equ DIAG_DMA,         24
.if RATE_441
.equ DIAG_MODE_BITS,   5
.equ DIAG_CLOCK_SHIFT, 10
.elseif PCM_32
.equ DIAG_MODE_BITS,   4
.equ DIAG_CLOCK_SHIFT, 8
.else
.equ DIAG_MODE_BITS,   3
.equ DIAG_CLOCK_SHIFT, 9
.endif
.endif

// Fixed four-byte entry points. The image builder binds these to module 11.
b.w setup_request
b.w receive_event
b.w reset_event
b.w disconnect_event
b.w poll_audio
b.w monitor_audio
b.w initialise_pcm
b.w elapsed_ms
b.w dma_start_gate
b.w fill_dma
.if CLOCK_FIX
b.w configure_i2s
.endif
.if DMA_PIPELINE
b.w dma_complete
b.w prime_recovery
.endif
.if REVISED
b.w read_ring_words
b.w out_token_disabled
.endif
.if RECOVERY
.if RATE_192
b.w arm_current_endpoint
.else
b.w arm_endpoint
.endif
.endif

// Shape: a generation in bits 31:8 and the selected alternate in bits 7:0.
// USB callbacks publish a generation. The audio task applies it after DMA
// has stopped. While these words differ incoming samples are discarded.
publish_alternate:
    ldr  r1, =STREAM
    ldr  r2, [r1, #REQUESTED]
    uxtb r3, r2
    cmp  r0, r3
    beq  publish_done
    add.w r2, r2, #256
    bic  r2, r2, #255
    orrs r2, r0
    ldr  r3, =STATE
    movs r0, #4
    strh r0, [r3, #6]
    str  r2, [r1, #REQUESTED]
publish_done:
    bx   lr

setup_request:
    ldrb r2, [r0]
    ldrb r3, [r0, #1]
    cmp  r2, #0x01
    bne  check_get_interface
    cmp  r3, #11
    beq  set_interface
check_get_interface:
    cmp  r2, #0x81
    bne  check_configuration
    cmp  r3, #10
    beq  get_interface
check_configuration:
    cmp  r2, #0x00
    bne  stock_setup
    cmp  r3, #9
    beq  set_configuration
stock_setup:
.if HIGH_SPEED
    cmp  r2, #0x80
    it   eq
    cmpeq r3, #6
    beq.w dual_speed_descriptor
    cmp  r2, #0xa1
    it   ne
    cmpne r2, #0x21
    bne  stock_setup_request
    ldr  ip, =USB_CLASS
    ldrb ip, [ip]
    cmp  ip, #3
    beq.w uac2_control
stock_setup_request:
.endif
    b.w  __FN_STOCK_SETUP__

set_interface:
    ldrh r2, [r0, #6]
    cmp  r2, #0
    bne.w reject_setup
    ldrh r2, [r0, #4]
    ldrh r0, [r0, #2]
    cmp  r2, #1
    beq  change_streaming
    cmp  r2, #2
    bhi  reject_setup
    cmp  r0, #0
    bne.w reject_setup
    b    acknowledge_setup
change_streaming:
.if HIGH_SPEED
    ldr  r1, =USB_CLASS
    ldrb r1, [r1]
    cmp  r1, #3
    bne  full_speed_alternate
.if RATE_192
.if ALT_24IN32
    cmp  r0, #4
.elseif PCM_32
    cmp  r0, #5
.else
    cmp  r0, #4
.endif
    bhi  reject_setup
.else
    cmp  r0, #2
    bhi  reject_setup
    cbz  r0, check_configured
    ldr  r1, =STREAM
    ldrb r1, [r1, #RATE_OFFSET]
    adds r0, r0, r1
.endif
    b    check_configured
full_speed_alternate:
.endif
    cmp  r0, #MAX_ALTERNATE
    bhi  reject_setup
check_configured:
    ldr  r1, =STATE
    ldrb r1, [r1, #2]
    cbz  r1, reject_setup
    push {r4, lr}
    bl   select_alternate
    pop.w {r4, lr}
    cbz  r0, reject_setup
    b    acknowledge_setup

get_interface:
    ldrh r2, [r0, #2]
    cbnz r2, reject_setup
    ldrh r2, [r0, #6]
    cmp  r2, #1
    bne  reject_setup
    ldrh r2, [r0, #4]
    cmp  r2, #2
    bhi  reject_setup
    movs r3, #0
    cmp  r2, #1
    bne  reply_interface
    ldr  r3, =STREAM
.if RATE_192
    ldrb r3, [r3, #HOST_ALTERNATE]
.else
    ldr  r3, [r3, #REQUESTED]
.if HIGH_SPEED
    uxtb r3, r3
    cbz  r3, reply_interface
    ldr  r2, =USB_CLASS
    ldrb r2, [r2]
    cmp  r2, #3
    itt  eq
    subeq r3, #1
    andeq r3, r3, #1
    it   eq
    addeq r3, #1
.endif
.endif
reply_interface:
    push {r3, lr}
    movs r0, #1
    mov  r1, sp
    bl   __FN_USB_EP0_SEND__
    movs r0, #0
    pop  {r3, pc}

set_configuration:
    ldrh r2, [r0, #4]
    cbnz r2, reject_setup
    ldrh r2, [r0, #6]
    cbnz r2, reject_setup
    ldrh r0, [r0, #2]
    cmp  r0, #1
    bhi  reject_setup
    push {r4, lr}
    mov  r4, r0
    movs r0, #0
    bl   select_alternate
    cbz  r0, config_failed
    ldr  r0, =STATE
    strb r4, [r0, #2]
    ldr  r0, =CONFIGURED
    strb r4, [r0]
    cbz  r4, config_ack
    movs r0, #0x83
    ldr  r1, =HID_EP_IN
    bl   __FN_USB_EP_ENABLE__
config_ack:
    pop.w {r4, lr}
acknowledge_setup:
    push {r4, lr}
    bl   __FN_USB_EP0_ACK__
    movs r0, #0
    pop  {r4, pc}
config_failed:
    pop.w {r4, lr}
reject_setup:
    ldr  r0, =USB
    ldr  r1, [r0, #DIEPCTL0]
    orr  r1, r1, #0x200000
    str  r1, [r0, #DIEPCTL0]
    movs r0, #0
    bx   lr

select_alternate:
    push {r4, r5, r6, lr}
    mov  r4, r0
.if RATE_192
    ldr  r6, =STREAM
    ldrb r5, [r6, #HOST_ALTERNATE]
.else
    ldr  r0, =STREAM
    ldrb r5, [r0, #REQUESTED]
.endif
    cmp  r4, r5
    beq  alternate_selected
    bl   stop_endpoint
    cbz  r0, alternate_failed
.if RATE_192
    strb r4, [r6, #HOST_ALTERNATE]
.endif
    mov  r0, r4
    bl   arm_endpoint
.if RATE_192
    ldr  r1, =USB_CLASS
    ldrb r1, [r1]
    mov  r0, r4
    cmp  r1, #3
    bne  publish_selection
    mov  r1, r6
    bl   high_speed_mode
publish_selection:
    mov  r4, r0
.else
    mov  r0, r4
.endif
    bl   publish_alternate
.if DIAGNOSTICS
    mov  r0, r4
    bl   diag_select
.endif
alternate_selected:
    movs r0, #1
    pop  {r4, r5, r6, pc}
alternate_failed:
    mov  r0, r5
    bl   arm_endpoint
    movs r0, #0
    pop  {r4, r5, r6, pc}

.if RATE_192
arm_current_endpoint:
    ldr  r0, =STREAM
    ldrb r0, [r0, #HOST_ALTERNATE]
.endif
arm_endpoint:
.if HIGH_SPEED
    ldr  r1, =USB_CLASS
    ldrb r1, [r1]
    cmp  r1, #3
.if RATE_192
    beq  arm_high_speed_alternate
    ldr  r1, =MODES
.else
    ite  eq
    ldreq r1, =HS_MODES
    ldrne r1, =MODES
.endif
.else
    ldr  r1, =MODES
.endif
    add.w r1, r1, r0, lsl #MODE_SHIFT
    ldrh r2, [r1, #4]
    ldr  r3, =PACKET_SIZE
    strh r2, [r3]
    cbz  r0, no_endpoint
.if HIGH_SPEED && !RATE_192
    beq  arm_endpoint_high
.endif
.if RATE_441
    push {r2, r3, r4, lr}
    mov.w r3, #0x09000000
    strd r3, r2, [sp]
    movs r0, #2
    mov  r1, sp
    bl   __FN_USB_EP_ENABLE__
    pop  {r2, r3, r4, pc}
.else
    adds r1, #8
    movs r0, #2
    b.w  __FN_USB_EP_ENABLE__
.endif
no_endpoint:
    bx   lr

.if RATE_192
arm_high_speed_alternate:
.if RATE_441
    ldr  r1, =HS_PACKET_LIMITS
.else
    adr  r1, high_speed_packet_limits
.endif
    ldrh r2, [r1, r0, lsl #1]
    ldr  r3, =PACKET_SIZE
    strh r2, [r3]
    cbz  r0, no_high_speed_endpoint
    b    arm_endpoint_high
no_high_speed_endpoint:
    bx   lr

// Map host alternate and clock to the internal PCM format. Hosts can
// issue clock and interface requests in either order during a transition.
high_speed_mode:
    cbz  r0, high_speed_mode_done
    ldrb r2, [r1, #RATE_OFFSET]
.if ALT_24IN32
    cmp  r0, #3
    it   hi
    movhi r0, #3
    orr.w r0, r2, r0, lsl #3
high_speed_mode_done:
    bx   lr
.elseif RATE_441
    cmp  r0, #5
    beq  high_speed_32_mode
    cmp  r0, #2
    bhi  high_speed_bit_code
    cmp  r2, #4
    itt  hs
    movhs r0, #0
    bxhs lr
high_speed_bit_code:
    subs r0, #1
    and  r0, r0, #1
    adds r0, #1
    b    high_speed_pack_mode
high_speed_32_mode:
    movs r0, #3
high_speed_pack_mode:
    orr.w r0, r2, r0, lsl #3
high_speed_mode_done:
    bx   lr
.else
.if PCM_32
    cmp  r0, #5
    bne  high_speed_legacy_mode
    lsrs r0, r2, #1
    adds r0, #7
    bx   lr
high_speed_legacy_mode:
.endif
    cmp  r0, #2
    bhi  high_speed_mode_index
    cmp  r2, #4
    itt  eq
    moveq r0, #0
    bxeq lr
high_speed_mode_index:
    subs r0, #1
    and  r0, r0, #1
    adds r0, #1
    adds r0, r0, r2
high_speed_mode_done:
    bx   lr
.endif
.endif

.if HIGH_SPEED
arm_endpoint_high:
    ldr  r0, =USB
    ldr  r1, [r0, #DAINTMSK]
    orr  r1, r1, #0x40000
    str  r1, [r0, #DAINTMSK]
.if REVISED
    ldr  r1, [r0, #0x814]
    orr  r1, r1, #0x10
    str  r1, [r0, #0x814]
.endif
    movs r1, #0xff
    str  r1, [r0, #DOEPINT2]
    orr  r1, r2, #0x80000
    str  r1, [r0, #DOEPTSIZ2]
.if REVISED
    // The first host OUT token selects the service-interval parity.
    ldr  r1, =0x00048000
    orrs r1, r2
    str  r1, [r0, #DOEPCTL2]
    bx   lr
.else
    ldr  r1, =0x84048000
    orrs r1, r2
    b    next_microframe

// DSTS carries the current microframe parity at HS. An empty or missed
// transaction must not leave the software parity permanently inverted.
next_microframe:
    ldr  ip, [r0, #DSTS]
    tst.w ip, #0x100
    ite  eq
    orreq r1, r1, #0x20000000
    orrne r1, r1, #0x10000000
    str  r1, [r0, #DOEPCTL2]
    bx   lr
.endif
.endif

// Disarm EP2 OUT before changing MPS. Only its own stale FIFO entries and
// the controller's global OUT NAK notification can be drained here.
stop_endpoint:
    push {r4, r5, r6, lr}
    ldr  r4, =USB
    ldr  r0, [r4, #DAINTMSK]
    bic  r0, r0, #0x40000
    str  r0, [r4, #DAINTMSK]
    ldr  r0, [r4, #DOEPCTL2]
    tst  r0, #0x80000000
    beq  endpoint_stopped
    ldr  r0, [r4, #DCTL]
    bic  r0, r0, #0x600
    orr  r0, r0, #0x200
    str  r0, [r4, #DCTL]
    movw r5, #12000
wait_out_nak:
    ldr  r0, [r4, #0x14]
    tst  r0, #0x80
    bne  disable_out
    tst  r0, #0x10
    beq  next_out_nak
    ldr  r0, [r4, #0x1c]
    ubfx r1, r0, #17, #4
    cmp  r1, #1
    beq  pop_out_nak
    and  r2, r0, #15
    cmp  r2, #2
    bne  next_out_nak
    cmp  r1, #3
    beq  pop_out_nak
    cmp  r1, #2
    bne  next_out_nak
    ldr  r0, [r4, #0x20]
    ubfx r1, r0, #4, #11
    adds r1, #3
    lsrs r1, #2
    ldr  r2, =FIFO2
drain_old:
    cbz  r1, next_out_nak
    ldr  r0, [r2]
    subs r1, #1
    bne  drain_old
    b    next_out_nak
pop_out_nak:
    ldr  r0, [r4, #0x20]
next_out_nak:
    subs r5, #1
    bne  wait_out_nak
    b    endpoint_timeout
disable_out:
    ldr  r0, [r4, #DOEPCTL2]
    orr  r0, r0, #0x48000000
    str  r0, [r4, #DOEPCTL2]
    movw r5, #12000
wait_disabled:
    ldr  r0, [r4, #DOEPINT2]
    tst  r0, #2
    bne  clear_out_nak
    subs r5, #1
    bne  wait_disabled
endpoint_timeout:
    movs r6, #0
    b    finish_out_nak
clear_out_nak:
    movs r6, #1
finish_out_nak:
    ldr  r0, [r4, #DCTL]
    bic  r0, r0, #0x600
    orr  r0, r0, #0x400
    str  r0, [r4, #DCTL]
    cbz  r6, stop_failed
endpoint_stopped:
    ldr  r0, [r4, #DOEPCTL2]
    bic  r0, r0, #0x8000
    str  r0, [r4, #DOEPCTL2]
    movs r0, #0xff
    str  r0, [r4, #DOEPINT2]
    movs r0, #1
    pop  {r4, r5, r6, pc}
stop_failed:
    movs r0, #0
    pop  {r4, r5, r6, pc}

reset_event:
    push {r4, lr}
    mov  r4, r0
    movs r0, #0
.if RATE_192
    ldr  r1, =STREAM
    strb r0, [r1, #HOST_ALTERNATE]
.endif
.if FEATURES
    ldr  r1, =DISPLAY_CACHE
    str  r0, [r1, #16]
    strb r0, [r1, #32]
.endif
    bl   publish_alternate
    mov  r0, r4
    pop.w {r4, lr}
    b.w  __FN_STOCK_RESET__

disconnect_event:
    push {r4, lr}
    mov  r4, r0
    movs r0, #0
.if RATE_192
    ldr  r1, =STREAM
    strb r0, [r1, #HOST_ALTERNATE]
.endif
.if FEATURES
    ldr  r1, =DISPLAY_CACHE
    str  r0, [r1, #16]
    strb r0, [r1, #32]
.endif
    bl   publish_alternate
.if DIAGNOSTICS
    bl   diag_disconnect
.endif
    mov  r0, r4
    pop.w {r4, lr}
    b.w  __FN_STOCK_DISCONNECT__

receive_event:
.if DIAGNOSTICS
    cmp  r1, #0x10
    bne  diag_rx_dispatch
    push {r0, r1, r2, r3, r4, lr}
    bl   diag_connect
    pop.w {r0, r1, r2, r3, r4, lr}
diag_rx_dispatch:
.endif
    cmp  r0, #2
    bne  stock_event
    cmp  r1, #1
    beq  receive_audio
stock_event:
    b.w  __FN_STOCK_EVENT__

receive_audio:
.if OPT_AUDIO
    push.w {r4, r5, r6, r7, r8, lr}
    ldr  r6, =STATE
    uxth r7, r2
    ldr  r5, =STREAM
    ldr  r8, [r5, #REQUESTED]
    uxtb r3, r8
    cmp  r3, #0
    beq  rx_drain_discard
    ldr  r0, =USB_CLASS
    ldrb r0, [r0]
    cmp  r0, #3
    bne  rx_size_fs
    lsrs r4, r3, #3
    adds r4, #1
    lsls r4, #3
    ldr  r0, =PACKET_SIZE
    ldrh r2, [r0]
    b    rx_check_packet
rx_size_fs:
    ldr  r0, =MODES
    add.w r3, r0, r3, lsl #MODE_SHIFT
    ldrh r2, [r3, #4]
    ldrb r4, [r3, #7]
    ldr  r0, =USB
    orr  r1, r2, #0x80000
    str  r1, [r0, #DOEPTSIZ2]
    ldrb r1, [r6, #3]
    eor  r1, r1, #1
    strb r1, [r6, #3]
    ldr  r1, [r0, #DOEPCTL2]
    bic  r1, r1, #0x30000000
    ldrb.w ip, [r6, #3]
    tst.w ip, #1
    ite  ne
    orrne r1, r1, #0x20000000
    orreq r1, r1, #0x10000000
    orr  r1, r1, #0x04000000
    str  r1, [r0, #DOEPCTL2]
rx_check_packet:
.if DIAGNOSTICS
    ldr  r0, [r5, #DIAG_RX]
    adds r0, #1
    str  r0, [r5, #DIAG_RX]
    ldr  r0, [r5, #DIAG_MAX]
    cmp  r7, r0
    it   hi
    strhi r7, [r5, #DIAG_MAX]
.endif
    cmp  r7, r2
    bhi  rx_drain_discard
    ldr  r1, [r5, #APPLIED]
    cmp  r1, r8
    bne  rx_drain_discard
    lsrs r1, r4, #2
    udiv r3, r7, r1
    cmp  r3, #0
    beq  rx_drain_discard
    ldrd r0, r2, [r6, #0x14]
    subs r2, r2, r0
    it   le
    addle.w r2, r2, #0x9000
    subs r2, #8
    lsls r1, r3, #3
    cmp  r2, r1
    blo  rx_ring_full
.if DIAGNOSTICS
    ldr  r1, [r5, #DIAG_READY]
    adds r1, #1
    str  r1, [r5, #DIAG_READY]
.endif
    add.w r8, r7, #3
    lsr.w r8, r8, #2
    mov  r7, r3
    ldr  r1, =FIFO2
    ldr  r2, =RING
    cmp  r4, #24
    beq  rx_go_24
    bhi  rx_go_32
    sub.w r8, r8, r7
    bl   __OPT_RX16__
    b    rx_finish
rx_go_24:
    add.w r3, r7, r7, lsl #1
    adds r3, #1
    lsrs r3, r3, #1
    sub.w r8, r8, r3
    bl   __OPT_RX24__
    b    rx_finish
rx_go_32:
    sub.w r8, r8, r7, lsl #1
    bl   __OPT_RX32__
rx_finish:
    str  r0, [r6, #0x14]
    cmp.w r8, #0
    beq  rx_done
    mov  r2, r8
    b    rx_drain_words
rx_ring_full:
    ldr  r0, [r5, #RX_DROPPED]
    adds r0, #1
    str  r0, [r5, #RX_DROPPED]
rx_drain_discard:
    adds r2, r7, #3
    lsrs r2, r2, #2
    cbz  r2, rx_done
    ldr  r1, =FIFO2
rx_drain_words:
    ldr  r3, [r1]
    subs r2, #1
    bne  rx_drain_words
rx_done:
    pop.w {r4, r5, r6, r7, r8, pc}
.else
    push.w {r4, r5, r6, r7, r8, lr}
.if !PACKED_192
    movs r4, #1
.endif
    ldr  r6, =STATE
    uxth r7, r2
    ldr  r0, =FIFO2
    ldr  r1, =STAGING
    adds r2, r7, #3
    lsrs r2, #2
    cbz  r2, packet_read
read_fifo:
    ldr  r5, [r0]
    str  r5, [r1], #4
    subs r2, #1
    bne  read_fifo
packet_read:
.if DIAGNOSTICS
    bl   diag_packet
.endif
    ldr  r5, =STREAM
    ldr  r8, [r5, #REQUESTED]
.if RATE_441
    uxtb r3, r8
    cmp  r3, #0
    beq  discard_packet
    ldr  r0, =USB_CLASS
    ldrb r0, [r0]
    cmp  r0, #3
    bne  size_full_speed
    lsrs r4, r3, #3
    adds r4, #1
    lsls r4, #3
    ldr  r0, =PACKET_SIZE
    ldrh r2, [r0]
    b    unpack_packet
size_full_speed:
    ldr  r0, =MODES
    add.w r3, r0, r3, lsl #MODE_SHIFT
    ldrh r2, [r3, #4]
    ldrb r4, [r3, #7]
.else
.if PACKED_192
    uxtb r4, r8
    mov  r3, r4
.else
    uxtb r3, r8
.endif
.if HIGH_SPEED
    cmp  r3, #0
    beq  discard_packet
    ldr  r0, =USB_CLASS
    ldrb r0, [r0]
    cmp  r0, #3
    ite  eq
    ldreq r0, =HS_MODES
    ldrne r0, =MODES
.else
    cbz  r3, discard_packet
    ldr  r0, =MODES
.endif
.if RATE_192
    ite  eq
    addeq.w r3, r0, r3, lsl #3
    addne.w r3, r0, r3, lsl #MODE_SHIFT
    bne  size_full_speed
    ldr  r0, =PACKET_SIZE
    ldrh r2, [r0]
    b    unpack_packet
size_full_speed:
    ldrh r2, [r3, #4]
.else
    add.w r3, r0, r3, lsl #MODE_SHIFT
    ldrh r2, [r3, #4]
.if REVISED
    beq  unpack_packet
.endif
.endif
.endif
    ldr  r0, =USB
    orr  r1, r2, #0x80000
    str  r1, [r0, #DOEPTSIZ2]
.if HIGH_SPEED
.if !REVISED
    beq  rearm_high_speed
.endif
.endif
    ldrb r1, [r6, #3]
    eor  r1, r1, #1
    strb r1, [r6, #3]
    ldr  r1, [r0, #DOEPCTL2]
    bic  r1, r1, #0x30000000
    ldrb.w ip, [r6, #3]
    tst.w ip, #1
    ite  ne
    orrne r1, r1, #0x20000000
    orreq r1, r1, #0x10000000
    orr  r1, r1, #0x04000000
    str  r1, [r0, #DOEPCTL2]
.if HIGH_SPEED
.if !REVISED
    b    unpack_packet
rearm_high_speed:
    ldr  r1, [r0, #DOEPCTL2]
    bic  r1, r1, #0x30000000
    orr  r1, r1, #0x04000000
    bl   next_microframe
.endif
unpack_packet:
.endif
    cmp  r7, r2
    bhi  discard_packet
    ldr  r1, [r5, #APPLIED]
    cmp  r1, r8
    bne  discard_packet
.if RATE_441
    lsrs r1, r4, #2
    udiv r7, r7, r1
    cbz  r7, discard_packet
    cmp  r4, #16
    beq  expand_pcm
    lsls r7, #3
    b    samples_ready
expand_pcm:
    sub  sp, #8
    str  r7, [sp]
    lsls r7, #3
    ldr  r0, [r6, #0x4c]
    mov  r1, sp
    mov  r2, r4
    bl   __FN_PCM_EXPAND_LJ__
    add  sp, #8
samples_ready:
.else
    ldrb r1, [r3, #6]
    udiv r7, r7, r1
    cbz  r7, discard_packet
.if PACKED_192
    cmp  r4, #6
.if PCM_32
    blo  expand_pcm
.else
    bne  expand_pcm
.endif
    lsls r7, #3
    b    samples_ready
expand_pcm:
.endif
    sub  sp, #8
    str  r7, [sp]
    lsls r7, #3
    ldr  r0, [r6, #0x4c]
    mov  r1, sp
    ldrb r2, [r3, #7]
    bl   __FN_PCM_EXPAND_LJ__
    add  sp, #8
.if PACKED_192
samples_ready:
.endif
.endif
.if DIAGNOSTICS
    bl   diag_ready
.endif
.if REVISED
    b    write_ring_words
.else
    // Original ring writer receives r7 bytes in its own staging area.
    b.w  __FN_STOCK_RING_WRITE__
.endif
discard_packet:
    pop.w {r4, r5, r6, r7, r8, pc}
.endif

poll_audio:
    push {r4, r5, r6, lr}
    ldr  r4, =STATE
    ldr  r5, =STREAM
.if RECOVERY
    bl   __FN_WATCH_USB__
.endif
.if FEATURES
    // Non-blocking HID media key release: wait 3 ticks (~30 ms) so the host
    // polls EP3 IN (2 ms interval) and sees the press before releasing.
    ldr  r0, =DISPLAY_CACHE
    ldrb r1, [r0, #32]
    cbz  r1, poll_hid_done
    ldr  r2, =SYS_TICK
    ldr  r2, [r2]
    ldr  r3, [r0, #36]
    subs r2, r2, r3
    bmi  poll_hid_done
    movs r1, #0
    strb r1, [r0, #32]
    movs r0, #8
    bl   __FN_HID_SEND__
poll_hid_done:
.endif
    ldr  r2, [r5, #REQUESTED]
    ldr  r3, [r5, #APPLIED]
    cmp  r2, r3
    beq  stream_ready
    ldr  r0, [r4, #0x2c]
    ldr  r1, [r4, #0x30]
    orrs r0, r1
    beq  reset_ring
.if REVISED
    movs r0, #4
    strh r0, [r4, #6]
    movs r0, #3
    strh r0, [r4, #8]
.else
    bl   __FN_STOCK_STOP_DMA__
.endif
    movs r0, #5
    bl   __FN_DMA_IS_BUSY__
    cbnz r0, audio_idle
.if REVISED
    bl   __FN_AUDIO_STOP_HELPER__
.endif
reset_ring:
    mrs  r6, primask
    cpsid i
    movs r0, #0
    strb r0, [r4]
    strb r0, [r4, #1]
    strh r0, [r4, #8]
    str  r0, [r4, #0x10]
    str  r0, [r4, #0x14]
    str  r0, [r4, #0x18]
    str  r0, [r4, #0x1c]
    str  r0, [r4, #0x28]
    str  r0, [r4, #0x2c]
    str  r0, [r4, #0x30]
    str  r0, [r4, #0x38]
    str  r0, [r4, #0x44]
    ldr  r3, [r5, #REQUESTED]
    str  r3, [r5, #APPLIED]
    msr  primask, r6
.if DIAGNOSTICS
    bl   diag_report
    ldr  r3, [r5, #APPLIED]
.endif
stream_ready:
    uxtb r3, r3
    cbz  r3, audio_idle
    pop.w {r4, r5, r6, lr}
    push.w {r4, r5, r6, r7, r8, lr}
    b.w  __FN_STOCK_POLL_CONT__
audio_idle:
    movs r0, #0
    pop  {r4, r5, r6, pc}

monitor_audio:
    ldr  r1, =STREAM
    ldr  r2, [r1, #REQUESTED]
    ldr  r3, [r1, #APPLIED]
    cmp  r2, r3
    bne  skip_monitor
    uxtb r3, r3
    cbz  r3, skip_monitor
    push {r4, lr}
    ldr  r4, =STATE
.if REVISED
    ldrb r0, [r4]
    cmp  r0, #1
    bne  check_resume
    bl   __FN_RING_AVAIL__
.if STABLE_AUDIO
    cmp.w r0, #0x1000
    bhs  monitor_done
    movs r0, #3
    strb r0, [r4]
    movs r0, #4
    strh r0, [r4, #6]
    movs r0, #3
    strh r0, [r4, #8]
    movs r0, #0
    bl   __FN_DAC_SET_VOLUME__
    b    monitor_done
check_resume:
    cmp  r0, #3
    bne  check_paused
    movs r0, #5
    bl   __FN_DMA_IS_BUSY__
    cbnz r0, monitor_done
    // Discard the pre-pause audio tail once DMA is idle so pressing Play
    // never replays stale samples from before the pause.
    mrs  r2, primask
    cpsid i
    movs r0, #0
    str  r0, [r4, #0x14]
    str  r0, [r4, #0x18]
    str  r0, [r4, #0x1c]
    movs r0, #2
    strb r0, [r4]
    msr  primask, r2
    b    monitor_done
check_paused:
    cmp  r0, #2
    bne  monitor_done
    bl   __FN_RING_AVAIL__
    cmp.w r0, #0x4800
    bls  monitor_done
    movs r0, #1
    strb r0, [r4]
    bl   __FN_STOCK_RESUME_DMA__
.else
    cmp.w r0, #0x3000
    bhs  monitor_done
    movs r0, #2
    strb r0, [r4]
    movs r0, #4
    strh r0, [r4, #6]
    movs r0, #3
    strh r0, [r4, #8]
    b    monitor_done
check_resume:
    cmp  r0, #2
    bne  monitor_done
    movs r0, #5
    bl   __FN_DMA_IS_BUSY__
    cbnz r0, monitor_done
    bl   __FN_RING_AVAIL__
    cmp.w r0, #0x6c00
    bls  monitor_done
    movs r0, #1
    strb r0, [r4]
    bl   __FN_STOCK_RESUME_DMA__
.endif
monitor_done:
    movs r0, #0
    pop  {r4, pc}
.else
    b.w  __FN_STOCK_MONITOR__
.endif
skip_monitor:
    movs r0, #0
    bx   lr

initialise_pcm:
    ldr  r0, =STREAM
    ldrb r1, [r0, #APPLIED]
.if RATE_441
    ldr  r0, =USB_CLASS
    ldrb r0, [r0]
    cmp  r0, #3
    bne  initialise_pcm_fs
    and  r2, r1, #7
    ldr  r0, =CLOCK_RATES
    ldr  r2, [r0, r2, lsl #2]
    lsrs r1, r1, #3
    adds r1, #1
    lsls r1, #3
.if ALT_24IN32
    ldr  r0, =STREAM
    ldrb r0, [r0, #HOST_ALTERNATE]
    cmp  r0, #3
    it   eq
    moveq r1, #24
.endif
    b    initialise_pcm_apply
initialise_pcm_fs:
    ldr  r0, =MODES
    add.w r0, r0, r1, lsl #MODE_SHIFT
    ldr  r2, [r0]
    ldrb r1, [r0, #7]
initialise_pcm_apply:
    lsls r3, r2, #3
    ldr  r0, =PCM_INFO
    strd r2, r3, [r0, #8]
    ldr  r3, =176400
    cmp  r2, r3
    ittt hs
    ldrhs r2, =STATE
    movhs.w r3, #1024
    strhs r3, [r2, #0x40]
.else
.if HIGH_SPEED
    ldr  r0, =USB_CLASS
    ldrb r0, [r0]
    cmp  r0, #3
    ite  eq
    ldreq r0, =HS_MODES
    ldrne r0, =MODES
.else
    ldr  r0, =MODES
.endif
.if RATE_192
    ite  eq
    addeq.w r0, r0, r1, lsl #3
    addne.w r0, r0, r1, lsl #MODE_SHIFT
.else
    add.w r0, r0, r1, lsl #MODE_SHIFT
.endif
    ldr  r2, [r0]
    ldrb r1, [r0, #7]
    lsls r3, r2, #3
    ldr  r0, =PCM_INFO
    strd r2, r3, [r0, #8]
.if RATE_192
    ldr  r3, =192000
    cmp  r2, r3
    ittt eq
    ldreq r2, =STATE
    moveq.w r3, #1024
    streq r3, [r2, #0x40]
.endif
.endif
    movs r2, #2
    str  r2, [r0, #0x10]
    str  r1, [r0, #0x9c]
    bx   lr

.if CLOCK_FIX
// Reuse the 48 kHz PLL and MCLK. At 96 kHz halve the I2S master
// divider from four to two, keeping 64 SCLK periods per stereo frame.
// The jump from the stock caller keeps its three stacked arguments intact.
configure_i2s:
    movw r3, #48000
    bl   __FN_I2S_SET_RATE__
    ldr  r0, [r5, #8]
    movw r1, #48000
    cmp  r0, r1
    beq  i2s_configured
    ldr  r0, =I2S1_CKR
    ldr  r1, [r0]
    bic  r1, r1, #0xff0000
    orr  r1, r1, #0x10000
    str  r1, [r0]
i2s_configured:
    b.w  __FN_CLOCK_SWITCH_RET__
.endif

.if HIGH_SPEED
dual_speed_descriptor:
    ldrh r2, [r0, #2]
.if REVISED
.if RECOVERY
    subw ip, r2, #0x304
    cmp  ip, #1
    bls.w diagnostic_detail
.else
    cmp.w r2, #0x304
    beq.w diagnostic_detail
.endif
    movw ip, #0x303
    cmp  r2, ip
    bne  check_device_descriptor
    push {r0, r1, r4, lr}
    bl   diag_report
    pop  {r0, r1, r4, lr}
    b.w  stock_setup_request
check_device_descriptor:
.endif
    cmp.w r2, #0x100
    beq  device_descriptor
    cmp.w r2, #0x600
    bne  stock_setup_request
    ldrb r2, [r1]
    cmp  r2, #3
    ite  eq
    adreq r1, fs_qualifier
    adrne r1, hs_qualifier
    movs r2, #10
    b    send_control
device_descriptor:
    ldr  r1, [r1, #8]
    movs r2, #18
    b    send_control

uac2_control:
    ldrh r3, [r0, #4]
    cmp  r3, #2                  // HID still uses the stock class handler.
    beq  stock_setup_request
    cmp.w r3, #0x400
.if HOST_VOLUME
    bne.w stock_setup_request   // Feature Unit and HID share the class handler.
.else
    bne.w reject_setup
.endif
    ldrh r3, [r0, #2]
    cmp.w r3, #0x100
    bne  check_clock_valid
    ldrb r3, [r0, #1]
    cmp  r2, #0xa1
    beq  get_clock_rate
    cmp  r3, #1                  // SET_CUR, uint32 sample rate
    bne.w reject_setup
    ldrh r3, [r0, #6]
    cmp  r3, #4
    bne.w reject_setup
    push {r4, lr}
    bl   __FN_USB_EP0_GET_REQ__
    movs r1, #4
    strh r1, [r0]
    movs r1, #0
    strb r1, [r0, #12]
    adr  r1, clock_set_complete
    orr  r1, r1, #1
    str  r1, [r0, #8]
    bl   __FN_USB_EP0_XFER__
    movs r0, #0
    pop  {r4, pc}

check_clock_valid:
    cmp.w r3, #0x200
    bne.w reject_setup
    cmp  r2, #0xa1
    bne.w reject_setup
    ldrb r3, [r0, #1]
    cmp  r3, #1
    bne.w reject_setup
    adr  r1, clock_valid
    movs r2, #1
    b    send_control
get_clock_rate:
    cmp  r3, #2                  // GET_RANGE
    beq  clock_range_reply
    cmp  r3, #1                  // GET_CUR
    bne.w reject_setup
    ldr  r3, =STREAM
    ldrb r3, [r3, #RATE_OFFSET]
.if RATE_441
    ldr  r1, =CLOCK_RATES
    add.w r1, r1, r3, lsl #2
.else
    adr  r1, clock_rates
    add.w r1, r1, r3, lsl #1
.endif
    movs r2, #4
    b    send_control
clock_range_reply:
.if RATE_441
    // Populate the stock EP0 transfer buffer and send via USBStartEp0Xfer
    // so both single-packet (62 B) and multi-packet (74 B) replies work.
    push {r4, r5, r6, lr}
    ldrh r4, [r0, #6]
    cmp  r4, #CLOCK_RANGE_LEN
    it   hi
    movhi r4, #CLOCK_RANGE_LEN
    bl   __FN_USB_EP0_GET_REQ__
    strh r4, [r0]
    movs r1, #1
    strb r1, [r0, #12]
    ldr  r1, [r0, #4]
    movs r2, #CLOCK_RATE_COUNT
    strh r2, [r1], #2
    ldr  r3, =CLOCK_RATES
    movs r5, #0
fill_clock_range:
    ldr  r6, [r3], #4
    str  r6, [r1], #4
    str  r6, [r1], #4
    str  r5, [r1], #4
    subs r2, #1
    bne  fill_clock_range
    bl   __FN_USB_EP0_XFER__
    movs r0, #0
    pop  {r4, r5, r6, pc}
.else
    adr  r1, clock_range
.if RATE_192
    movs r2, #38
.else
    movs r2, #26
.endif
.endif
send_control:
    ldrh r0, [r0, #6]
    cmp  r0, r2
    it   hi
    movhi r0, r2
    push {r4, lr}
    bl   __FN_USB_EP0_SEND__
    movs r0, #0
    pop  {r4, pc}

clock_set_complete:
    push {r4, lr}
    bl   __FN_USB_EP0_GET_REQ__
    ldr  r0, [r0, #4]
    ldr  r0, [r0]
.if RATE_441
    ldr  r1, =CLOCK_RATES
    movs r2, #0
find_clock_rate:
    ldr  r3, [r1, r2, lsl #2]
    cmp  r0, r3
    beq  publish_clock_rate
    adds r2, #1
    cmp  r2, #CLOCK_RATE_COUNT
    blo  find_clock_rate
    b    clock_unchanged
.else
    movw r1, #48000
    movs r2, #0
    cmp  r0, r1
    beq  publish_clock_rate
    ldr  r1, =96000
.if RATE_192
    movs r2, #2
    cmp  r0, r1
    beq  publish_clock_rate
    ldr  r1, =192000
    cmp  r0, r1
    bne  clock_unchanged
    movs r2, #4
.else
    cmp  r0, r1
    bne  clock_unchanged
    movs r2, #2
.endif
.endif
publish_clock_rate:
    ldr  r1, =STREAM
.if RATE_192
    ldrb r3, [r1, #RATE_OFFSET]
    cmp  r2, r3
    beq  clock_unchanged
.endif
    strb r2, [r1, #RATE_OFFSET]
.if RATE_192
    ldrb r0, [r1, #HOST_ALTERNATE]
    bl   high_speed_mode
.else
    ldrb r0, [r1, #REQUESTED]
    cbz  r0, clock_unchanged
    subs r0, #1
    and  r0, r0, #1
    adds r0, #1
    adds r0, r0, r2
.endif
    mov  r4, r0
    bl   publish_alternate
    mov  r0, r4
    bl   diag_select
clock_unchanged:
    pop  {r4, pc}

.balign 4
fs_qualifier:
    .byte 10, 6, 0, 2, 0, 0, 0, 64, 1, 0, 0, 0
hs_qualifier:
    .byte 10, 6, 0, 2, 0xef, 2, 1, 64, 1, 0, 0, 0
clock_valid:
    .word 1
.if !RATE_441
clock_rates:
    .word 48000, 96000
.if RATE_192
    .word 192000
clock_range:
    .short 3
    .word 48000, 48000, 0, 96000, 96000, 0, 192000, 192000, 0
    .short 0
high_speed_packet_limits:
    .short __HS_PACKET_LIMITS__
.else
clock_range:
    .short 2
    .word 48000, 48000, 0, 96000, 96000, 0
    .short 0
.endif
.endif
.endif

elapsed_ms:
    ldr  r0, =STATE
    ldr  r0, [r0, #0x44]
    ldr  r1, =PCM_INFO
    ldr  r1, [r1, #8]
.if RATE_441
    movs r2, #100
    udiv r1, r1, r2
    udiv r0, r0, r1
    add.w r0, r0, r0, lsl #2
.elseif RATE_192
    movw r2, #500
    udiv r1, r1, r2
    udiv r0, r0, r1
.else
    movw r2, #48000
    cmp  r1, r2
    ite  hi
    movhi r1, #192
    movls r1, #96
    udiv r0, r0, r1
.endif
    bx   lr

dma_start_gate:
    ldrh r0, [r5, #8]
    cbnz r0, skip_dma_start
    ldr  r0, =STREAM
    ldr  r1, [r0, #REQUESTED]
    ldr  r0, [r0, #APPLIED]
    cmp  r0, r1
    bne  skip_dma_start
    uxtb r0, r0
    cbz  r0, skip_dma_start
.if STABLE_AUDIO
    // Re-center the ring at 50% (0x4800) after PLL/DAC setup settle so high
    // sample rates never begin playback pinned near ring overflow.
    mrs  r2, primask
    cpsid i
    ldrd r0, r1, [r5, #0x14]
    subs r3, r0, r1
    it   mi
    addmi.w r3, r3, #0x9000
    cmp.w r3, #0x4800
    bls  ring_centered
    sub.w r1, r0, #0x4800
    it   mi
    addmi.w r1, r1, #0x9000
    str  r1, [r5, #0x18]
ring_centered:
    msr  primask, r2
.endif
.if DMA_PIPELINE
    push {r4, lr}
    bl   prime_dma
    pop.w {r4, lr}
.endif
.if DIAGNOSTICS
    bl   diag_clock
.endif
    b.w  __FN_DMA_START_CONT__
skip_dma_start:
    b.w  __FN_DMA_START_SKIP__

.if DMA_PIPELINE
// Prepare one full block while the other half is free or playing.
prepare_dma:
.if OPT_AUDIO
    push.w {r4, r5, r6, r7, r8, r9, r10, r11, lr}
    ldr  r4, =STATE
    ldr  r8, =DMA_BUFFER
    ldr  r0, [r4, #0x3c]
    add.w r8, r8, r0, lsl #DMA_HALF_SHIFT
    ldr.w r11, [r4, #0x40]
    lsls r7, r11, #2
    ldrd r0, r1, [r4, #0x14]
    subs r2, r0, r1
    it   mi
    addmi.w r2, r2, #0x9000
    movs r6, #0
    cmp.w r2, #0x7000
    bhi  prep_drop_one
    cmp.w r2, #0x2000
    bhs  prep_drift_ok
    cmp.w r2, #0x1400
    blo  prep_drift_ok
    movs r6, #8
    b    prep_drift_ok
prep_drop_one:
    adds r1, #8
    cmp.w r1, #0x9000
    it   eq
    moveq r1, #0
    subs r2, #8
prep_drift_ok:
    subs r3, r7, r6
    cmp  r2, r3
    it   hi
    movhi r2, r3
    bhs  prep_no_short
    ldr  r0, =STREAM
    ldr.w ip, [r0, #DMA_SHORT]
    add.w ip, ip, #1
    str.w ip, [r0, #DMA_SHORT]
    movs r6, #0
prep_no_short:
    ldr  r0, =OUTPUT_ENABLE
    ldrb r0, [r0]
    cmp  r0, #0
    beq  prep_muted
    ldr  r0, =STREAM
    ldrb r3, [r0, #62]
    cmp  r3, #0
    bne  prep_muted
    ldr  r3, [r0, #64]
    add.w r5, r3, #(1 << 30)
    cmp  r5, #0
    beq  prep_muted

    push {r2, r6, r7}
    ldr  r9, =RING
    add.w r9, r9, r1
    movs r4, #0
    mov.w r10, #0
    cmp  r2, #0
    beq  prep_copy_done
    rsb.w r7, r1, #0x9000
    cmp  r7, r2
    it   hi
    movhi r7, r2
    subs r6, r2, r7
    cmp  r3, #0
    bne  prep_scale_start

prep_unity_seg:
    tst  r7, #8
    beq  prep_u16_chk
    ldrd r0, r1, [r9], #8
    strd r0, r1, [r8], #8
    orr.w r10, r10, r0
    orr.w r10, r10, r1
    cbnz r0, pu_z0
    adds r4, #1
pu_z0:
    cbnz r1, pu_z1
    adds r4, #1
pu_z1:
    subs r7, #8
prep_u16_chk:
    cbz  r7, prep_unity_next
prep_u16_loop:
    ldmia r9!, {r0, r1, r2, r3}
    stmia r8!, {r0, r1, r2, r3}
    orr.w r10, r10, r0
    orr.w r10, r10, r1
    orr.w r10, r10, r2
    orr.w r10, r10, r3
    cbnz r0, pu_z2
    adds r4, #1
pu_z2:
    cbnz r1, pu_z3
    adds r4, #1
pu_z3:
    cbnz r2, pu_z4
    adds r4, #1
pu_z4:
    cbnz r3, pu_z5
    adds r4, #1
pu_z5:
    subs r7, #16
    bne  prep_u16_loop
prep_unity_next:
    cmp  r6, #0
    beq  prep_copy_done
    ldr  r9, =RING
    mov  r7, r6
    movs r6, #0
    b    prep_unity_seg

prep_scale_start:
    lsls r5, r5, #1
prep_scale_seg:
    ldrd r0, r1, [r9], #8
    orr.w r10, r10, r0
    orr.w r10, r10, r1
    smull ip, r0, r0, r5
    adds.w ip, ip, #0x40000000
    adc  r0, r0, #0
    lsls.w ip, ip, #1
    adc.w r0, r0, r0
    smull ip, r1, r1, r5
    adds.w ip, ip, #0x40000000
    adc  r1, r1, #0
    lsls.w ip, ip, #1
    adc.w r1, r1, r1
    strd r0, r1, [r8], #8
    cbnz r0, ps_z0
    adds r4, #1
ps_z0:
    cbnz r1, ps_z1
    adds r4, #1
ps_z1:
    subs r7, #8
    bne  prep_scale_seg
    cbz  r6, prep_copy_done
    ldr  r9, =RING
    mov  r7, r6
    movs r6, #0
    b    prep_scale_seg

prep_copy_done:
    pop  {r2, r6, r7}
    ldr  r0, =RING
    subs r1, r9, r0
    cmp.w r1, #0x9000
    it   eq
    moveq r1, #0
    ldr  r5, =STATE
    str  r1, [r5, #0x18]
    ldr  r0, [r5, #0x1c]
    adds r0, r0, r2
    str  r0, [r5, #0x1c]
    ldr  r3, =STREAM
    str.w r10, [r3, #DMA_MASK]
    ldr  r0, [r5, #0x14]
    subs r0, r0, r1
    it   mi
    addmi.w r0, r0, #0x9000
    str  r0, [r3, #RING_LEVEL]
    cbz  r6, prep_check_tail
    ldrd r0, r1, [r8, #-8]
    strd r0, r1, [r8], #8
    cbnz r0, pd_z0
    adds r4, #1
pd_z0:
    cbnz r1, pd_z1
    adds r4, #1
pd_z1:
    adds r2, #8
prep_check_tail:
    subs r1, r7, r2
    beq  prep_publish_silence
    add.w r4, r4, r1, lsr #2
    mov  r0, r8
    bl   __OPT_MEMSET_ZERO__
prep_publish_silence:
    str  r4, [r5, #0x34]
    sub.w r0, r11, r4
    lsrs r0, r0, #1
    it   ne
    movne r0, #1
    str  r0, [r5, #0x38]
.if FEATURES
    ldr  r0, =DMA_BUFFER
    ldr  r1, [r5, #0x3c]
    add.w r0, r0, r1, lsl #DMA_HALF_SHIFT
    mov  r1, r7
    bl   __UI_VU_SAMPLER__
.endif
    pop.w {r4, r5, r6, r7, r8, r9, r10, r11, pc}

prep_muted:
    adds r1, r1, r2
    cmp.w r1, #0x9000
    it   hs
    subhs.w r1, r1, #0x9000
    str  r1, [r4, #0x18]
    ldr  r0, [r4, #0x1c]
    adds r0, r0, r2
    str  r0, [r4, #0x1c]
    ldr  r3, =STREAM
    movs r0, #0
    str  r0, [r3, #DMA_MASK]
    ldr  r2, [r4, #0x14]
    subs r2, r2, r1
    it   mi
    addmi.w r2, r2, #0x9000
    str  r2, [r3, #RING_LEVEL]
    str.w r11, [r4, #0x34]
    str  r0, [r4, #0x38]
.if FEATURES
    ldr  r1, =DISPLAY_CACHE
    str  r0, [r1, #16]
.endif
    mov  r0, r8
    mov  r1, r7
    bl   __OPT_MEMSET_ZERO__
    pop.w {r4, r5, r6, r7, r8, r9, r10, r11, pc}
.else
    push {r4, r5, r6, lr}
    ldr  r4, =STATE
    ldr  r5, =DMA_BUFFER
    ldr  r6, [r4, #0x3c]
    add.w r5, r5, r6, lsl #DMA_HALF_SHIFT
    mov  r0, r5
.if RATE_192
    ldr  r6, [r4, #0x40]
    lsls r6, #2
    mov  r1, r6
.if STABLE_AUDIO
    bl   read_ring_adaptive
.else
    bl   __FN_READ_RING__
.endif
    subs r1, r6, r0
.else
    mov.w r1, #0x800
    bl   __FN_READ_RING__
    rsbs.w r1, r0, #0x800
.endif
    beq  prepared_block
    add  r0, r5
    bl   __FN_MEMSET_ZERO__
prepared_block:
    mov  r0, r5
    add.w r1, r4, #0x24
    bl   __PCM_VOLUME__
    pop  {r4, r5, r6, pc}
.endif

prime_dma:
    ldr  r0, =PCM_INFO
    ldr  r0, [r0, #8]
.if RATE_441
    movw r1, #48000
    cmp  r0, r1
    bhi  prepare_dma
.else
    ldr  r1, =96000
    cmp  r0, r1
.if RATE_192
    bhs  prepare_dma
.else
    beq  prepare_dma
.endif
.endif
    bx   lr

prime_recovery:
    ldr  r0, =PCM_INFO
    ldr  r0, [r0, #8]
.if RATE_441
    movw r1, #48000
    cmp  r0, r1
    bhi  prepare_dma
.else
    ldr  r1, =96000
    cmp  r0, r1
.if RATE_192
    bhs  prepare_dma
.else
    beq  prepare_dma
.endif
.endif
    b.w  __FN_FILL_DMA_ENTRY__

dma_complete:
    ldr  r0, =PCM_INFO
    ldr  r0, [r0, #8]
.if RATE_441
    movw r1, #48000
    cmp  r0, r1
    bhi  dma_complete_high_rate
.else
    ldr  r1, =96000
    cmp  r0, r1
.if RATE_192
    bhs  dma_complete_high_rate
.else
    beq  dma_complete_high_rate
.endif
.endif
    push {r4, lr}
.if FEATURES
    ldr  r0, =STATE
    ldr  r1, [r0, #0x3c]
    eor  r1, r1, #1
    ldr  r0, =DMA_BUFFER
    add.w r0, r0, r1, lsl #DMA_HALF_SHIFT
    mov.w r1, #0x800
    bl   __UI_VU_SAMPLER__
.endif
    sub  sp, #8
    b.w  __FN_DMA_COMPLETE_CONT__
dma_complete_high_rate:
    push {r4, r5, r6, lr}
    sub  sp, #8
    ldr  r4, =STATE
    ldrh r0, [r4, #6]
    cbnz r0, dma_completion_done
    ldr  r5, [r4, #0x3c]
    ldr  r1, =DMA_BUFFER
    add.w r1, r1, r5, lsl #DMA_HALF_SHIFT
    str  r1, [r4, #0x20]
    ldr  r0, =__DMA_CH_CFG__
    ldr  r2, =__DMA_COMPLETE_THUMB__
    strd r0, r2, [sp]
    ldr  r2, =0x40030024
    ldr  r3, [r4, #0x40]
    str  r3, [r4, #0x24]
    movs r0, #5
    // Reuse the channel setup and hand the already prepared buffer to DMA.
    bl   __FN_DMA_REARM__
    ldrd r0, r1, [r4, #0x40]
    adds r0, r0, r1
    str  r0, [r4, #0x44]
    eor  r5, r5, #1
    str  r5, [r4, #0x3c]
    bl   prepare_dma
    bl   diag_dma
dma_completion_done:
    add  sp, #8
    pop  {r4, r5, r6, pc}
.endif

// Existing ring reader handles the wrap and counters. Clear a short block
// before DMA so the tail cannot replay samples from an earlier block.
fill_dma:
    push {r4, r5, r6, lr}
.if DIAGNOSTICS
    bl   diag_dma
.endif
    ldr  r4, =STATE
    ldr  r5, =DMA_BUFFER
    ldr  r6, [r4, #0x3c]
    add.w r5, r5, r6, lsl #DMA_HALF_SHIFT
    mov  r0, r5
    mov.w r1, #0x800
.if STABLE_AUDIO
    bl   read_ring_adaptive
.else
    bl   __FN_READ_RING__
.endif
    cbz  r0, no_ring_data
    rsbs.w r1, r0, #0x800
    beq  block_filled
    add  r0, r5
.if OPT_AUDIO
    bl   __OPT_MEMSET_ZERO__
.else
    bl   __FN_MEMSET_ZERO__
.endif
block_filled:
    ldrd r0, r1, [r4, #0x40]
    adds r0, r0, r1
    str  r0, [r4, #0x44]
    eor  r6, r6, #1
    str  r6, [r4, #0x3c]
    movs r0, #1
    pop  {r4, r5, r6, pc}
no_ring_data:
    ldr  r0, =DMA_BUFFER
.if RATE_192
    mov.w r1, #0x2000
.else
    mov.w r1, #0x1000
.endif
.if OPT_AUDIO
    bl   __OPT_MEMSET_ZERO__
.else
    bl   __FN_MEMSET_ZERO__
.endif
    movs r0, #0
    pop  {r4, r5, r6, pc}

.if DIAGNOSTICS
// String index 3 is unused by the UAC device descriptor. Its eight
// UTF-16 words carry bounded status counters, without any audio data.
diag_connect:
.if HIGH_SPEED
    // The HS configuration uses an IAD, with legacy device class at FS.
    ldr  r0, [r3, #8]
    movw r1, #0x0200
    strh r1, [r0, #2]
    cmp  r2, #3
    ite  eq
    ldreq r1, =0x400102ef
    movne r1, #0x40000000
    str  r1, [r0, #4]
.endif
    ldr  r1, =STREAM
.if HIGH_SPEED
.if RATE_441
    movs r0, #1
    strb r0, [r1, #RATE_OFFSET]
    movs r0, #0
.else
    movs r0, #0
    strb r0, [r1, #RATE_OFFSET]
.endif
.endif
.if HOST_VOLUME
    // Clear the controls and gain for a fresh enumeration. The two words
    // match HOST_STATE in uac_host_volume.S.
    str  r0, [r1, #60]
    str  r0, [r1, #64]
.endif
    movs r0, #1
    strb r0, [r1, #DIAG_ENABLED]
    b    diag_report

diag_disconnect:
    ldr  r1, =STREAM
    movs r0, #0
    strb r0, [r1, #DIAG_ENABLED]
    ldr  r1, =DIAG_STRING
    ldr  r0, =0x00530055
    str  r0, [r1]
    ldr  r0, =0x00560042
    str  r0, [r1, #4]
    ldr  r0, =0x002e0031
    str  r0, [r1, #8]
    ldr  r0, =0x00300030
    str  r0, [r1, #12]
    bx   lr

diag_select:
    cbz  r0, diag_report_gate
    ldr  r1, =STREAM
.if !PCM_32
    strb r0, [r1, #DIAG_ALTERNATE]
.endif
    movs r0, #0
    strb r0, [r1, #DIAG_CLOCKED]
    str  r0, [r1, #DIAG_RX]
    str  r0, [r1, #DIAG_MAX]
    str  r0, [r1, #DIAG_READY]
    str  r0, [r1, #DIAG_DMA]
diag_report_gate:
    b    diag_report

.if !OPT_AUDIO
diag_packet:
    ldr  r1, =STREAM
    ldrb r0, [r1, #REQUESTED]
    cmp  r0, #0
.if REVISED
    beq  diag_counter_done
.else
    beq  diag_report
.endif
    ldr  r0, [r1, #DIAG_RX]
    adds r0, #1
    str  r0, [r1, #DIAG_RX]
    ldr  r0, [r1, #DIAG_MAX]
    cmp  r7, r0
    it   hi
    strhi r7, [r1, #DIAG_MAX]
.if REVISED
diag_counter_done:
    bx   lr
.else
    b    diag_report
.endif

diag_ready:
    ldr  r1, =STREAM
    ldr  r0, [r1, #DIAG_READY]
    adds r0, #1
    str  r0, [r1, #DIAG_READY]
.if REVISED
    bx   lr
.else
    b    diag_report
.endif
.endif

diag_clock:
    ldr  r1, =STREAM
    movs r0, #1
    strb r0, [r1, #DIAG_CLOCKED]
.if REVISED
    bx   lr
.else
    b    diag_report
.endif

diag_dma:
    ldr  r1, =STREAM
    ldrb r0, [r1, #APPLIED]
    cmp  r0, #0
.if REVISED
.if OPT_AUDIO
    beq  diag_dma_done
.else
    beq  diag_counter_done
.endif
.else
    beq  diag_report
.endif
    ldr  r0, [r1, #DIAG_DMA]
    adds r0, #1
    str  r0, [r1, #DIAG_DMA]
.if REVISED
diag_dma_done:
    bx   lr
.endif

diag_report:
    ldr  r0, =STREAM
    ldrb r1, [r0, #DIAG_ENABLED]
    cbz  r1, report_done
    push {r4, r5, r6, lr}
    ldr  r4, =USB
    ldr  r5, =DIAG_STRING

    ldrb r1, [r0, #REQUESTED]
    ldrb r2, [r0, #APPLIED]
    orr.w r1, r1, r2, lsl #DIAG_MODE_BITS
.if !PCM_32
    ldrb r2, [r0, #DIAG_ALTERNATE]
    orr.w r1, r1, r2, lsl #6
.endif
    ldrb r2, [r0, #DIAG_CLOCKED]
    orr.w r1, r1, r2, lsl #DIAG_CLOCK_SHIFT
    ldr  r2, [r4, #0x48]
    ubfx r2, r2, #19, #1
    orr.w r1, r1, r2, lsl #(DIAG_CLOCK_SHIFT + 1)
.if RATE_441
    orr  r1, r1, #0xe000
.else
    orr  r1, r1, #0xe800
.endif
    strh r1, [r5], #2

    ldr  r1, [r4, #0x24]
    ubfx r1, r1, #0, #12
    orr  r1, r1, #0xe000
    strh r1, [r5], #2
    ldr  r1, [r4, #0x4c]
    ubfx r1, r1, #16, #12
    orr  r1, r1, #0xe000
    strh r1, [r5], #2
    ldr  r1, [r4, #0x28]
    ubfx r1, r1, #0, #12
    orr  r1, r1, #0xe000
    strh r1, [r5], #2

    add.w r4, r0, #DIAG_RX
    movs r6, #4
diag_counters:
    ldr  r1, [r4], #4
    ubfx r1, r1, #0, #12
    orr  r1, r1, #0xe000
    strh r1, [r5], #2
    subs r6, #1
    bne  diag_counters
    pop  {r4, r5, r6, pc}
report_done:
    bx   lr
.endif

.if REVISED
// A delayed 500 us service interval keeps its initial frame parity.
// The common IRQ handler reaches this entry only for OUTTKNEPDIS.
out_token_disabled:
    push {r1, r2}
    ldr  r2, [r0, #-0x38]
    ldr  r1, [r0, #0x300]
    bic  r1, r1, #0x30000000
    tst  r2, #0x100
    ite  ne
    orrne r1, r1, #0x20000000
    orreq r1, r1, #0x10000000
    orr  r1, r1, #0x84000000
    str  r1, [r0, #0x300]
    movs r1, #0x10
    str  r1, [r0, #0x308]
    pop  {r1, r2}
    b.w  __FN_USB_OUT_TOKEN_RET__

.if !OPT_AUDIO
write_ring_words:
    ldrd r0, r1, [r6, #0x14]
    subs r2, r1, r0
    it   le
    addle.w r2, r2, #0x9000
    subs r2, #8
    cmp  r2, r7
    blo  ring_full
    ldr  r1, =STAGING
    ldr  r2, =RING
.if PACKED_192
.if RATE_441
    cmp  r4, #24
.else
    cmp  r4, #6
.endif
    bne  write_word
    bl   __PACKED_192_WRITER__
    b    publish_ring_write
.endif
write_word:
.if STABLE_AUDIO
    // Copy one full stereo frame (8 bytes) per iteration.
    ldrd r4, ip, [r1], #8
    add.w r3, r2, r0
    strd r4, ip, [r3]
    adds r0, #8
    cmp.w r0, #0x9000
    it   eq
    moveq r0, #0
    subs r7, #8
    bne  write_word
.else
    ldr  ip, [r1], #4
    str  ip, [r2, r0]
    adds r0, #4
    cmp.w r0, #0x9000
    it   eq
    moveq r0, #0
    subs r7, #4
    bne  write_word
.endif
.if PACKED_192
publish_ring_write:
.endif
    str  r0, [r6, #0x14]
    b.w  discard_packet
ring_full:
    ldr  r1, =STREAM
    ldr  r0, [r1, #RX_DROPPED]
    adds r0, #1
    str  r0, [r1, #RX_DROPPED]
    b.w  discard_packet
.endif

.if STABLE_AUDIO
// Gently track host-vs-crystal clock drift by +/- 1 stereo frame (8 B) only
// outside the [0x2000, 0x7000] bit-perfect deadband.
read_ring_adaptive:
    ldr  r2, =STATE
    ldrd r3, ip, [r2, #0x14]
    subs r3, r3, ip
    it   mi
    addmi.w r3, r3, #0x9000
    cmp.w r3, #0x7000
    bhi  adaptive_drop_one
    cmp.w r3, #0x2000
    bhs  read_ring_words
    cmp.w r3, #0x1400
    blo  read_ring_words
    // Host slightly slower: read (block - 8) bytes and repeat the last frame.
    push {r4, r5, lr}
    mov  r4, r0
    mov  r5, r1
    subs r1, #8
    bl   read_ring_words
    add.w r1, r0, #8
    cmp  r1, r5
    bne  adaptive_dup_done
    add.w r2, r4, r0
    ldrd r1, r3, [r2, #-8]
    strd r1, r3, [r2]
    mov  r0, r5
adaptive_dup_done:
    pop  {r4, r5, pc}
adaptive_drop_one:
    // Host slightly faster: skip 1 stereo frame (8 bytes) before reading.
    add.w ip, ip, #8
    cmp.w ip, #0x9000
    it   eq
    moveq ip, #0
    str.w ip, [r2, #0x18]
.endif
read_ring_words:
    orr  r3, r0, r1
    tst  r3, #7
    beq  read_aligned
    push {r4, r5, lr}
    mov  r2, r1
    b.w  __FN_READ_RING_FALLBACK__
read_aligned:
.if OPT_AUDIO
    push.w {r4, r5, r6, r7, r8, r9, r10, lr}
    mov  r8, r0
    ldr  r4, =STATE
    ldrd r3, r5, [r4, #0x14]
    subs r3, r3, r5
    it   mi
    addmi.w r3, r3, #0x9000
    cmp  r3, r1
    it   hi
    movhi r3, r1
    ldr  r6, =STREAM
    bhs  rr_ready
    ldr  r2, [r6, #DMA_SHORT]
    adds r2, #1
    str  r2, [r6, #DMA_SHORT]
rr_ready:
    mov  r10, r3
    movs r7, #0
    cmp  r3, #0
    beq  rr_done
    ldr  r9, =RING
    add.w r9, r9, r5
    rsb.w r1, r5, #0x9000
    cmp  r1, r3
    it   hi
    movhi r1, r3
    subs r6, r3, r1
rr_seg:
    tst  r1, #8
    beq  rr_16_chk
    ldrd r0, r2, [r9], #8
    strd r0, r2, [r8], #8
    orrs r7, r0
    orrs r7, r2
    subs r1, #8
rr_16_chk:
    cbz  r1, rr_seg_next
rr_16_loop:
    ldmia r9!, {r0, r2, r3, ip}
    stmia r8!, {r0, r2, r3, ip}
    orrs r7, r0
    orrs r7, r2
    orrs r7, r3
    orr.w r7, r7, ip
    subs r1, #16
    bne  rr_16_loop
rr_seg_next:
    cbz  r6, rr_calc_pos
    ldr  r9, =RING
    mov  r1, r6
    movs r6, #0
    b    rr_seg
rr_calc_pos:
    ldr  r0, =RING
    subs r5, r9, r0
    cmp.w r5, #0x9000
    it   eq
    moveq r5, #0
rr_done:
    str  r5, [r4, #0x18]
    ldr  r1, [r4, #0x1c]
    add.w r1, r1, r10
    str  r1, [r4, #0x1c]
    ldr  r6, =STREAM
    str  r7, [r6, #DMA_MASK]
    ldr  r1, [r4, #0x14]
    subs r1, r1, r5
    it   mi
    addmi.w r1, r1, #0x9000
    str  r1, [r6, #RING_LEVEL]
    mov  r0, r10
    pop.w {r4, r5, r6, r7, r8, r9, r10, pc}
.elseif STABLE_AUDIO
    push.w {r4, r5, r6, r7, r8, lr}
    mov  ip, r0
    ldr  r4, =STATE
    ldrd r3, r5, [r4, #0x14]
    subs r3, r3, r5
    it   mi
    addmi.w r3, r3, #0x9000
    cmp  r3, r1
    it   hi
    movhi r3, r1
    ldr  r6, =STREAM
    bhs  read_block_ready
    ldr  r2, [r6, #DMA_SHORT]
    adds r2, #1
    str  r2, [r6, #DMA_SHORT]
read_block_ready:
    mov  r0, r3
    movs r2, #0
    cbz  r3, words_read
    ldr  r6, =RING
read_word:
    add.w r1, r6, r5
    ldrd r7, r8, [r1]
    orrs r2, r7
    orr.w r2, r2, r8
    strd r7, r8, [ip], #8
    adds r5, #8
    cmp.w r5, #0x9000
    it   eq
    moveq r5, #0
    subs r3, #8
    bne  read_word
words_read:
    str  r5, [r4, #0x18]
    ldr  r1, [r4, #0x1c]
    adds r1, r1, r0
    str  r1, [r4, #0x1c]
    ldr  r6, =STREAM
    str  r2, [r6, #DMA_MASK]
    ldr  r1, [r4, #0x14]
    subs r1, r1, r5
    it   mi
    addmi.w r1, r1, #0x9000
    str  r1, [r6, #RING_LEVEL]
    pop.w {r4, r5, r6, r7, r8, pc}
.else
    push {r4, r5, r6, lr}
    mov  ip, r0
    ldr  r4, =STATE
    ldrd r3, r5, [r4, #0x14]
    subs r3, r3, r5
    it   mi
    addmi.w r3, r3, #0x9000
    cmp  r3, r1
    it   hi
    movhi r3, r1
    ldr  r6, =STREAM
    bhs  read_block_ready
    ldr  r2, [r6, #DMA_SHORT]
    adds r2, #1
    str  r2, [r6, #DMA_SHORT]
read_block_ready:
    mov  r0, r3
    movs r2, #0
    cmp  r3, #0
    beq  words_read
    ldr  r6, =RING
read_word:
    ldr  r1, [r6, r5]
    orrs r2, r1
    str  r1, [ip], #4
    adds r5, #4
    cmp.w r5, #0x9000
    it   eq
    moveq r5, #0
    subs r3, #4
    bne  read_word
words_read:
    str  r5, [r4, #0x18]
    ldr  r1, [r4, #0x1c]
    adds r1, r1, r0
    str  r1, [r4, #0x1c]
    ldr  r6, =STREAM
    str  r2, [r6, #DMA_MASK]
    ldr  r1, [r4, #0x14]
    subs r1, r1, r5
    it   mi
    addmi.w r1, r1, #0x9000
    str  r1, [r6, #RING_LEVEL]
    pop  {r4, r5, r6, pc}
.endif

diagnostic_detail:
    push {r0, r4, r5, r6, r7, lr}
.if RECOVERY
    ldrb r1, [r0, #2]
    cmp  r1, #5
    ite  eq
    adreq r4, usb_detail_sources
    adrne r4, detail_sources
.else
    adr  r4, detail_sources
.endif
    ldr  r5, =DETAIL_STRING
    movw r1, #0x033e
    strh r1, [r5], #2
    movs r6, #10
detail_field:
    ldr  r1, [r4], #4
    ldr  r1, [r1]
    movs r7, #3
detail_digit:
    ubfx r2, r1, #0, #12
    orr  r2, r2, #0xe000
    strh r2, [r5], #2
    lsrs r1, #12
    subs r7, #1
    bne  detail_digit
    subs r6, #1
    bne  detail_field
    pop  {r0, r4, r5, r6, r7, lr}
    ldr  r1, =DETAIL_STRING
    movs r2, #62
    b.w  send_control
.balign 4
detail_sources:
    .word PCM_INFO + 8, PCM_INFO + 0x9c, I2S1_CKR, 0x40030000
    .word STREAM + RING_LEVEL, STREAM + RX_DROPPED, STREAM + DMA_SHORT
    .word STREAM + DMA_MASK, __STOCK_VOL_DATA__, USB + DOEPCTL2
.if RECOVERY
usb_detail_sources:
    .word USB + 0x14, USB + 0x18, USB + DOEPINT2, USB + 0x814
    .word USB + DOEPTSIZ2, USB + DSTS, USB + DCTL
    .word STREAM + 48, STREAM + 52, STREAM + 56
.endif
.endif

.if RATE_441
// Shared constant pool for frequently referenced MMIO and RAM addresses.
// Keystone emits a fresh literal for each =SYMBOL, so deduplicating these
// saves ~190 bytes while keeping every function within ldr.w range.
.balign 4
pool_stream:
    .word STREAM
pool_state:
    .word STATE
pool_usb_class:
    .word USB_CLASS
pool_usb:
    .word USB
pool_pcm_info:
    .word PCM_INFO
pool_clock_rates:
    .word CLOCK_RATES
.if STABLE_AUDIO
pool_dma_buffer:
    .word DMA_BUFFER
pool_ring:
    .word RING
pool_staging:
    .word STAGING
pool_fifo2:
    .word FIFO2
pool_modes:
    .word MODES
pool_packet_size:
    .word PACKET_SIZE
pool_diag_string:
    .word DIAG_STRING
pool_detail_string:
    .word DETAIL_STRING
.if OPT_AUDIO
pool_output_enable:
    .word OUTPUT_ENABLE
.endif
.if FEATURES
pool_display_cache:
    .word DISPLAY_CACHE
pool_sys_tick:
    .word SYS_TICK
.endif
.endif
.endif

.ltorg

