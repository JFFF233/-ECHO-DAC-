.syntax unified
.thumb

/*
 * SNOWSKY ECHO MINI V3.0.0 -- Seamless Gapless Playback Engine v3 (0327)
 * Deployed to unused overlay Mod 35 @ 0x03092300 (IRAM 0x03092300..0x03092EFF).
 *
 * Key features in v3 (0327):
 *   1. True 3-Buffer PCM DMA Ring FIFO (Buf0 0x03038740 + Buf1 0x03041740 +
 *      Buf2 0x03093000 [36 KB in free IRAM]) with LOCK-FREE Buf2 staging
 *      (DMA IRQ 0x16 masked for < 1 us instead of ~375 us during 32 KB copy,
 *      eliminating I2S TX 363 us hardware FIFO starvation!).
 *   2. Zero-SPI-Load & Zero-PLL-Switch Seamless Handoff (paired with Mod 78
 *      8 KB open-cache fix cutting FLAC_Open SD reads 10x: 100 -> 10 reads,
 *      and Mod 0 global SetSysFreq live-DMA guard).
 *   3. Smart Same-Album Consecutive-Track Gating: only engages gapless when
 *      Track N and Track N+1 are consecutive (non-shuffle, non-repeat-one,
 *      not wrapping last->first), in the same drive & album folder (DirClus),
 *      with matching DB Album tag (MediaType 0/1/3/4/5) and matching PCM
 *      format (same SR, CH, non-DSD).
 *   4. Clean Stock Fallback (no custom re-clock path): cross-album, cross-SR,
 *      cross-CH, DSD, shuffle, and end-of-album transitions drain Track N's
 *      3-buffer FIFO cleanly and invoke stock AudioStop + AudioStart (full
 *      hardware crystal oscillator GPIO2_1/GPIO2_14 switching, zero pitch-down).
 *   5. 24-bit odd-sample FLAC M2M DMA word-count fix + 0-length frame guard.
 *
 * Fixed 7-slot entry-point vector table at 0x03092300:
 *   0x03092300: gapless_start_init      (AudioStart: reset FIFO + exit FREQ 12 + FREQ 4 + Mod 34)
 *   0x03092304: gapless_time_eof_guard  (+1500 ms guard on CurrentTime >= TotalTime)
 *   0x03092308: gapless_on_eof          (Smart same-album zero-gap EOF handoff)
 *   0x0309230C: gapless_dma_isr         (3-buffer PCM FIFO DMA ch 5 completion ISR)
 *   0x03092310: gapless_decode_wrapper  (Lock-free {Buf0,Buf1} picker + Buf2 stage)
 *   0x03092314: gapless_post_decode     (Enqueue decoded PCM & guard 0-len frames)
 *   0x03092318: gapless_mod54_dma_start (24-bit odd-sample word round-up + 0-byte guard)
 */

/* --- Fixed V3.0.0 ROM / RAM symbols --- */
.equ FN_I2S_STOP,             0x03050A00
.equ FN_SCU_CLK_GATE,         0x030526F8
.equ FN_MEMSET_ZERO,          0x030552EC
.equ FN_DMA_IS_BUSY,          0x03055E98
.equ FN_INT_ENABLE,           0x03056F54
.equ FN_INT_DISABLE,          0x03056FB0
.equ FN_INT_PEND_CLR,         0x0305705A
.equ FN_FILE_OPEN_DIRECT,     0x03058C82
.equ FN_FILE_CLOSE,           0x03059150
.equ FN_FILE_GET_NAME,        0x0305B4C4
.equ FN_FILE_NEXT,            0x0305DD6C
.equ FN_DMA_START,            0x0306048C
.equ FN_DAC_SET_VOL,          0x030614CE
.equ FN_WDT_FEED,             0x03061880
.equ FN_DELAY_MS,             0x03065D48
.equ FN_AUDIO_DMA_ISR,        0x030663E1
.equ FN_TRIGGER_DECODE,       0x03068146
.equ FN_FREQ_ENTER,           0x03068ABC
.equ FN_FREQ_EXIT,            0x03068B08
.equ FN_SEND_MSG,             0x03068C18
.equ FN_CLEAR_MSG,            0x03068C5A
.equ FN_CHECK_MSG,            0x03068C78
.equ FN_MOD_LOAD,             0x03069264

.equ FN_EQ_SET_VOL,           0x0308D24C
.equ FN_AUDIO_SET_FREQ,       0x0308D290
.equ FN_AUDIO_CUE_SEEK,       0x0308D3C0
.equ FN_AUDIO_CODEC_OPEN,     0x0308D45A
.equ FN_BCORE_FILE_SYNC,      0x0308D538
.equ FN_CODEC_LOADER,         0x0308D582
.equ FN_PARSE_ID3,            0x0308DA1C
.equ FN_AUDIO_START,          0x0308DAE8
.equ FN_BCORE_STOP,           0x0308E2C0
.equ FN_AUDIO_STOP,           0x0308E9FE
.equ FN_CODEC_CLOSE,          0x0308FE20
.equ FN_CODEC_DECODE,         0x0308FF50
.equ FN_EQ_LOAD_MOD37,        0x0309067E
.equ FN_EQ_DEINIT,            0x0309068C

.equ FN_MOD34_FILE_OPEN,      0x03091824
.equ FN_MOD37_EQ_INIT,        0x030918C4
.equ FN_MOD34_FILE_CLOSE,     0x03091C32
.equ FN_MOD34_EXIT_FREQ,      0x03091CAA

.equ ADDR_STALL_STATE,        0x030045A8
.equ ADDR_FILE_LEN_FN,        0x030045CC
.equ ADDR_FILE_CLOSE_FN,      0x030045D0
.equ ADDR_MAIN_FD,            0x030045D8
.equ ADDR_READ_MODE_STR,      0x030046F4
.equ ADDR_DMA_CFG_TX,         0x03004804
.equ ADDR_LAST_TICK_UI,       0x030222F8
.equ ADDR_SYS_CFG,            0x0302234C
.equ ADDR_CUR_DRIVE,          0x03022718
.equ ADDR_FADE_FLAG,          0x0302284B
.equ ADDR_AUDIO_CTRL,         0x03022A18
.equ ADDR_AUDIO_DEC_RETRY,    0x03022A34
.equ ADDR_FILE_INFO,          0x03022A8C
.equ ADDR_EXTRA_FD_FLAG,      0x03022DD4
.equ ADDR_EXTRA_FD,           0x03022DD8
.equ ADDR_PCM_BUF0,           0x03038740
.equ ADDR_PCM_BUF1,           0x03041740
.equ ADDR_PCM_IDX,            0x0304A740
.equ ADDR_AUDIO_SVC,          0x0304C2F8
.equ ADDR_LFN_BUF,            0x0304C380
.equ ADDR_VOL_CTRL,           0x0304C49C
.equ ADDR_ID3_ALBUM,          0x0304C70C   /* ADDR_ID3_INFO (0x0304C4B0) + 0x25C */
.equ ADDR_MAILBOX_INFO,       0x0304CA08
.equ ADDR_BCORE_FILE_DESC,    0x0304CA38
.equ ADDR_CUR_CODEC,          0x0304CA84
.equ ADDR_MOD54_STATE,        0x0304F6E4
.equ ADDR_DMA_FRAME_CNT,      0x0304F718
.equ ADDR_FATFS_MODE,         0x0307BFD0
.equ ADDR_FATFS_CLUSTER_BASE, 0x0307BFDC
.equ ADDR_FILE_TABLE,         0x0307CB14
.equ ADDR_I2S_TX_FIFO,        0x40030024

/* 3-Buffer PCM Ring FIFO state (32 B) + 3rd 36 KB PCM buffer in free IRAM */
.equ ADDR_FIFO_STATE,         0x03092F00
.equ ADDR_PCM_BUF2,           0x03093000
.equ FIFO_MAGIC,              0x47415032

/* --- Fixed 7-slot vector table at 0x03092300 --- */
_start:
    b.w     gapless_start_init
    b.w     gapless_time_eof_guard
    b.w     gapless_on_eof
    b.w     gapless_dma_isr
    b.w     gapless_decode_wrapper
    b.w     gapless_post_decode
    b.w     gapless_mod54_dma_start

/* =========================================================================
 * Entry 0 (0x03092300): gapless_start_init
 * Called from AudioStart (0x0308DAFE) right after ModuleOverlayLoad(35, 7).
 * Resets 3-buffer PCM FIFO state, exits any active UI key-boost FREQ(12)
 * before DMA starts, enters FREQ(4), and loads Mod 34.
 * ========================================================================= */
gapless_start_init:
    push    {r4, lr}
    ldr     r0, =ADDR_FIFO_STATE
    movs    r1, #0
    ldr     r2, =FIFO_MAGIC
    str     r2, [r0, #0x00]         /* magic = "GAP2" */
    str     r1, [r0, #0x04]         /* q_cnt = 0 */
    str     r1, [r0, #0x08]         /* dma_ptr = 0 */
    str     r1, [r0, #0x0C]         /* q0_ptr = 0 */
    str     r1, [r0, #0x10]         /* q0_len = 0 */
    str     r1, [r0, #0x14]         /* q1_ptr = 0 */
    str     r1, [r0, #0x18]         /* q1_len = 0 */
    str     r1, [r0, #0x1C]         /* t2_queued_cnt = 0 */

    movs    r0, #12
    bl      FN_FREQ_EXIT            /* clear UI boost before audio DMA runs */
    movs    r0, #4
    bl      FN_FREQ_ENTER
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    pop     {r4, pc}

/* =========================================================================
 * Entry 6 (0x03092318): gapless_mod54_dma_start
 * Hooked at Mod 54 M2M DMA calls (0x0309202C, 0x03092114).
 * In:  r0..r3 = DMA_Start args, r5 = byte count, r7 = &Mod54.dma_done_flag.
 * Fixes 24-bit odd-sample final FLAC frame truncation (rounds up to 32-bit
 * word boundary when r5 % 4 != 0) and guards against illegal 0-byte DMA.
 * ========================================================================= */
gapless_mod54_dma_start:
    cmp     r5, #0
    beq     .Lm54_zero_done
    tst     r5, #3
    it      ne
    addne   r3, r3, #1
    b.w     FN_DMA_START
.Lm54_zero_done:
    movs    r0, #1
    strh    r0, [r7]                /* mark M2M DMA complete for 0-byte frame */
    bx      lr

/* =========================================================================
 * Entry 1 (0x03092304): gapless_time_eof_guard
 * In:  r0 = TotalTime (ms), r1 = CurrentTime (ms)  (already r1 >= r0)
 * Out: r0 = 1 if CurrentTime >= TotalTime + 1500 && CueMode == 0 && Playing,
 *      else 0 (wait for exact sample-level decoder EOF 0xF6).
 * ========================================================================= */
gapless_time_eof_guard:
    cmp     r0, #0
    beq     .Lguard_no
    ldr     r2, =ADDR_AUDIO_CTRL
    ldrh    r3, [r2, #0x0C]         /* AudioPlayState */
    cmp     r3, #0
    bne     .Lguard_no
    ldr     r3, [r2, #0xB8]         /* FileInfo (+0x74) + CueMode (+0x44) */
    cmp     r3, #0
    bne     .Lguard_no
    /* If user disabled Gapless in Loop Setting ([SYS_CFG + 0x1A2] != 0),
     * return 1 immediately (stock CurrentTime >= TotalTime behavior). */
    ldr     r2, =ADDR_SYS_CFG
    ldrb.w  r2, [r2, #0x1A2]
    cmp     r2, #0
    bne     .Lguard_yes
    movw    r3, #1500
    adds    r2, r0, r3
    cmp     r1, r2
    blo     .Lguard_no
.Lguard_yes:
    movs    r0, #1
    bx      lr
.Lguard_no:
    movs    r0, #0
    bx      lr

/* =========================================================================
 * Entry 3 (0x0309230C): gapless_dma_isr
 * Hooked at Mod 0 AudioDMA_ISR (0x030663E0).
 * Drains the 3-buffer PCM FIFO cleanly: pops q[0] -> DMA ch 5, shifts q[1]
 * -> q[0], and triggers AudioDecode to refill the freed slot.
 * ========================================================================= */
gapless_dma_isr:
    push    {r4, r5, lr}
    sub     sp, #8

    /* Increment stock DMA frame counter [0x0304F718] */
    ldr     r0, =ADDR_DMA_FRAME_CNT
    ldr     r1, [r0]
    adds    r1, r1, #1
    str     r1, [r0]

    ldr     r4, =ADDR_AUDIO_CTRL
    ldr     r5, =ADDR_FIFO_STATE

    /* If AudioStopFlag != 0 (Pause / Stop / Seek): stop DMA & clear FIFO */
    ldrh    r0, [r4, #0x0A]
    cmp     r0, #0
    bne     .Ldma_stop_clear

    /* Pop next buffer from FIFO if q_cnt > 0 */
    ldr     r0, [r5, #0x04]         /* q_cnt */
    cmp     r0, #0
    beq     .Ldma_empty_stop

    ldr     r1, [r5, #0x0C]         /* next_ptr = q0_ptr */
    ldr     r3, [r5, #0x10]         /* next_len = q0_len */
    ldr     r2, [r5, #0x14]         /* shift q1 -> q0 */
    str     r2, [r5, #0x0C]
    ldr     r2, [r5, #0x18]
    str     r2, [r5, #0x10]
    subs    r0, r0, #1              /* q_cnt-- */
    str     r0, [r5, #0x04]
    str     r1, [r5, #0x08]         /* dma_ptr = next_ptr */

    /* AudioBufEmpty = (q_cnt == 0) ? 1 : 0 */
    movs    r2, #0
    cmp     r0, #0
    it      eq
    moveq   r2, #1
    str     r2, [r4, #0x14]

    /* DMA_Start(5, next_ptr, I2S_TX_FIFO, next_len, &DMA_CFG_TX, AudioDMA_ISR) */
    ldr     r0, =ADDR_DMA_CFG_TX
    ldr     r2, =FN_AUDIO_DMA_ISR
    strd    r0, r2, [sp]
    ldr     r2, =ADDR_I2S_TX_FIFO
    movs    r0, #5
    bl      FN_DMA_START

    add     sp, #8
    pop.w   {r4, r5, lr}
    b.w     FN_TRIGGER_DECODE

.Ldma_stop_clear:
    movs    r0, #0
    str     r0, [r5, #0x04]         /* q_cnt = 0 */
    str     r0, [r5, #0x08]         /* dma_ptr = 0 */
    str     r0, [r4, #0x18]         /* AudioDmaRun = 0 */
    add     sp, #8
    pop     {r4, r5, pc}

.Ldma_empty_stop:
    movs    r0, #0
    str     r0, [r5, #0x08]         /* dma_ptr = 0 */
    str     r0, [r4, #0x18]         /* AudioDmaRun = 0 */
    movs    r0, #1
    str     r0, [r4, #0x14]         /* AudioBufEmpty = 1 */
    add     sp, #8
    pop     {r4, r5, pc}

/* =========================================================================
 * Entry 4 (0x03092310): gapless_decode_wrapper
 * Hooked at Mod 0 AudioDecode (0x03066598), replacing `bl CodecDecode`.
 * In:  r0 = &AudioOutPtr, r1 = &AudioOutLen
 * Out: CodecDecode return value (0=EOF, 1=OK, 2=BUSY/FULL)
 *
 * Ensures [0x0304A740] points to a buffer in {Buf0, Buf1} that is neither
 * currently streaming in DMA ch 5 nor queued in q[0]. When both Buf0 & Buf1
 * are occupied, copies q[0] -> Buf2 (0x03093000) WITH DMA IRQ 0x16 ENABLED
 * (lock-free!) and atomically re-verifies before committing q0_ptr = Buf2.
 * Maximum IRQ 0x16 masked window is < 1 us (well below the 363 us I2S FIFO!).
 * ========================================================================= */
gapless_decode_wrapper:
    push.w  {r4, r5, r6, r7, r8, r9, r10, lr}
    mov     r4, r0
    mov     r5, r1
    ldr     r6, =ADDR_FIFO_STATE
    ldr     r7, =ADDR_AUDIO_CTRL

    /* If AudioStopFlag != 0: reset FIFO and fall straight to CodecDecode */
    ldrh    r0, [r7, #0x0A]
    cmp     r0, #0
    beq     .Lwrap_lock
    movs    r0, #0
    str     r0, [r6, #0x04]
    str     r0, [r6, #0x08]
    b       .Lwrap_call_codec

.Lwrap_lock:
    movs    r0, #0x16
    bl      FN_INT_DISABLE          /* DMA IRQ off (< 1 us arbitration) */

.Lwrap_check_dma:
    ldr     r0, [r7, #0x18]         /* AudioDmaRun */
    cmp     r0, #0
    bne     .Lwrap_dma_active
    /* DMA idle -> clean FIFO */
    str     r0, [r6, #0x04]         /* q_cnt = 0 */
    str     r0, [r6, #0x08]         /* dma_ptr = 0 */
    b       .Lwrap_pick_buf

.Lwrap_dma_active:
    /* If AudioStart launched Frame 1 directly without gapless_post_decode,
     * sync dma_ptr from AudioOutPtr so we never overwrite the live DMA buf. */
    ldr     r0, [r6, #0x08]
    cmp     r0, #0
    bne     .Lwrap_check_full
    ldr     r0, [r7, #0x10]
    str     r0, [r6, #0x08]

.Lwrap_check_full:
    ldr     r0, [r6, #0x04]         /* q_cnt */
    cmp     r0, #2
    blo     .Lwrap_pick_buf
    /* FIFO already full (1 playing + 2 queued): skip decode cleanly */
    ldr     r1, =ADDR_AUDIO_DEC_RETRY
    movs    r0, #0
    str     r0, [r1]
    movs    r0, #0x16
    bl      FN_INT_ENABLE
    movs    r0, #2
    pop.w   {r4, r5, r6, r7, r8, r9, r10, pc}

.Lwrap_pick_buf:
    ldr     r1, [r6, #0x08]         /* r1 = dma_ptr */
    ldr     r0, [r6, #0x04]         /* r0 = q_cnt (0 or 1) */
    movs    r2, #0
    cmp     r0, #0
    it      ne
    ldrne   r2, [r6, #0x0C]         /* r2 = q0_ptr (0 if q_cnt == 0) */

    ldr     r3, =ADDR_PCM_BUF0
    cmp     r1, r3
    beq     .Lwrap_try_buf1
    cmp     r2, r3
    beq     .Lwrap_try_buf1
    /* Buf0 is FREE */
    ldr     r0, =ADDR_PCM_IDX
    movs    r1, #0
    strb    r1, [r0]
    b       .Lwrap_unlock

.Lwrap_try_buf1:
    ldr     r3, =ADDR_PCM_BUF1
    cmp     r1, r3
    beq     .Lwrap_stage_buf2
    cmp     r2, r3
    beq     .Lwrap_stage_buf2
    /* Buf1 is FREE */
    ldr     r0, =ADDR_PCM_IDX
    movs    r1, #1
    strb    r1, [r0]
    b       .Lwrap_unlock

.Lwrap_stage_buf2:
    /* Both Buf0 & Buf1 are occupied ({dma_ptr, q0_ptr}) -> Buf2 is FREE!
     * Snapshot (q0_ptr, q0_len), RE-ENABLE IRQ 0x16 IMMEDIATELY, copy to Buf2
     * lock-free (DMA ISR only reads q0_ptr and never mutates q0_ptr or Buf2),
     * then briefly re-lock and verify q_cnt == 1 && q0_ptr == src before swap. */
    ldr     r3, [r6, #0x10]         /* q0_len (32-bit words) */
    movw    r0, #0x2400
    cmp     r3, r0
    bls     .Lwrap_copy_ok
    /* Safety cap: unexpected oversized buffer (>36 KB) -> wait for DMA */
    movs    r0, #0x16
    bl      FN_INT_ENABLE
    movs    r0, #2
    pop.w   {r4, r5, r6, r7, r8, r9, r10, pc}

.Lwrap_copy_ok:
    mov     r9, r2                  /* save snapshot src = q0_ptr */
    mov     r8, r3                  /* save snapshot len = q0_len */
    movs    r0, #0x16
    bl      FN_INT_ENABLE           /* UNLOCK DMA IRQ 0x16 BEFORE 32 KB COPY! */

    and     r10, r8, #3             /* tail word count (0..3) */
    lsrs    r8, r8, #2              /* quad-word count */
    ldr     r0, =ADDR_PCM_BUF2
    mov     r1, r9                  /* src = snapshot q0_ptr */
    cmp     r8, #0
    beq     .Lwrap_copy_tail
.Lwrap_copy4:
    ldmia.w r1!, {r2, r3, ip}
    stmia.w r0!, {r2, r3, ip}
    ldr     r2, [r1], #4
    str     r2, [r0], #4
    subs    r8, r8, #1
    bne     .Lwrap_copy4
.Lwrap_copy_tail:
    cmp     r10, #0
    beq     .Lwrap_copy_commit
.Lwrap_copy1:
    ldr     r2, [r1], #4
    str     r2, [r0], #4
    subs    r10, r10, #1
    bne     .Lwrap_copy1

.Lwrap_copy_commit:
    /* Re-lock (< 1 us) and verify DMA ISR did not pop src during our copy */
    movs    r0, #0x16
    bl      FN_INT_DISABLE
    ldrh    r0, [r7, #0x0A]         /* AudioStopFlag */
    cmp     r0, #0
    bne     .Lwrap_unlock
    ldr     r0, [r6, #0x04]         /* current q_cnt */
    cmp     r0, #1
    bne     .Lwrap_check_dma        /* DMA popped src -> old dma_ptr is FREE! */
    ldr     r0, [r6, #0x0C]         /* current q0_ptr */
    cmp     r0, r9
    bne     .Lwrap_check_dma        /* queue changed -> re-pick cleanly! */

    ldr     r0, =ADDR_PCM_BUF2
    str     r0, [r6, #0x0C]         /* atomic swap: q0_ptr = Buf2 */
    ldr     r1, =ADDR_PCM_BUF0
    movs    r0, #1
    cmp     r9, r1
    it      eq
    moveq   r0, #0                  /* old q0_ptr was Buf0 -> pick 0, else 1 */
    ldr     r1, =ADDR_PCM_IDX
    strb    r0, [r1]

.Lwrap_unlock:
    movs    r0, #0x16
    bl      FN_INT_ENABLE

.Lwrap_call_codec:
    mov     r0, r4
    mov     r1, r5
    pop.w   {r4, r5, r6, r7, r8, r9, r10, lr}
    b.w     FN_CODEC_DECODE

/* =========================================================================
 * Entry 5 (0x03092314): gapless_post_decode
 * Hooked at Mod 0 AudioDecode (0x03066824), replacing DMA enqueue block.
 * Leaves IRQ 0x16 DISABLED upon return (Mod 0 epilogue at 0x0306685A enables).
 * ========================================================================= */
gapless_post_decode:
    push    {r4, r5, r6, lr}
    sub     sp, #8

    movs    r0, #0x16
    bl      FN_INT_DISABLE

    ldr     r4, =ADDR_AUDIO_CTRL
    ldr     r5, =ADDR_FIFO_STATE

    /* Mark that a freshly decoded frame reached the output stage */
    ldr     r0, [r5, #0x1C]
    adds    r0, r0, #1
    str     r0, [r5, #0x1C]

    /* If AudioStopFlag != 0: reset FIFO and exit */
    ldrh    r0, [r4, #0x0A]
    cmp     r0, #0
    beq     .Lpost_active
    movs    r0, #0
    str     r0, [r5, #0x04]
    str     r0, [r5, #0x08]
    str     r0, [r4, #0x14]
    b       .Lpost_ret

.Lpost_active:
    ldr     r1, [r4, #0x10]         /* AudioOutPtr */
    ldr     r3, [r4, #0x20]         /* AudioOutLen (32-bit words) */
    cmp     r3, #0                  /* guard 0-sample trailing-padding frames */
    bne     .Lpost_len_ok
    bl      FN_TRIGGER_DECODE
    b       .Lpost_ret
.Lpost_len_ok:
    ldr     r0, [r4, #0x18]         /* AudioDmaRun */
    cmp     r0, #0
    bne     .Lpost_enqueue

    /* DMA idle -> start DMA ch 5 directly on this buffer & kick next decode */
    ldr     r0, =ADDR_DMA_FRAME_CNT
    ldr     r2, [r0]
    adds    r2, r2, #1
    str     r2, [r0]

    movs    r0, #0
    str     r0, [r5, #0x04]         /* q_cnt = 0 */
    str     r1, [r5, #0x08]         /* dma_ptr = AudioOutPtr */
    movs    r0, #1
    str     r0, [r4, #0x18]         /* AudioDmaRun = 1 */
    str     r0, [r4, #0x14]         /* AudioBufEmpty = 1 */

    ldr     r0, =ADDR_DMA_CFG_TX
    ldr     r2, =FN_AUDIO_DMA_ISR
    strd    r0, r2, [sp]
    ldr     r2, =ADDR_I2S_TX_FIFO
    movs    r0, #5
    bl      FN_DMA_START

    bl      FN_TRIGGER_DECODE
    b       .Lpost_ret

.Lpost_enqueue:
    /* DMA is actively playing dma_ptr -> push (ptr, len) into q[0] or q[1] */
    ldr     r0, [r5, #0x04]         /* q_cnt */
    cmp     r0, #0
    bne     .Lpost_slot1
    str     r1, [r5, #0x0C]         /* q0_ptr = ptr */
    str     r3, [r5, #0x10]         /* q0_len = len */
    movs    r0, #1
    str     r0, [r5, #0x04]         /* q_cnt = 1 */
    movs    r2, #0
    str     r2, [r4, #0x14]         /* AudioBufEmpty = 0 */
    bl      FN_TRIGGER_DECODE       /* Immediately pre-decode 2nd queued buf! */
    b       .Lpost_ret

.Lpost_slot1:
    str     r1, [r5, #0x14]         /* q1_ptr = ptr */
    str     r3, [r5, #0x18]         /* q1_len = len */
    movs    r0, #2
    str     r0, [r5, #0x04]         /* q_cnt = 2 (FULL: 1 playing + 2 queued!) */
    movs    r2, #0
    str     r2, [r4, #0x14]         /* AudioBufEmpty = 0 */

.Lpost_ret:
    add     sp, #8
    pop     {r4, r5, r6, pc}

/* =========================================================================
 * Helper: hash_album_tag (no args)
 * Computes 32-bit FNV-1a hash of UTF-16LE ID3 Album string at ADDR_ID3_ALBUM
 * (0x0304C70C, max 120 chars). Returns 0 if empty, non-zero (>=1) otherwise.
 * ========================================================================= */
hash_album_tag:
    ldr     r1, =ADDR_ID3_ALBUM
    ldrh    r2, [r1]
    cmp     r2, #0
    bne     .Lha_nonempty
    movs    r0, #0
    bx      lr
.Lha_nonempty:
    push    {r4}
    ldr     r0, =0x811C9DC5         /* FNV-1a offset basis */
    ldr     r3, =0x01000193         /* FNV-1a prime */
    movs    r4, #120
.Lha_loop:
    ldrh    r2, [r1], #2
    cmp     r2, #0
    beq     .Lha_done
    eors    r0, r0, r2
    muls    r0, r3, r0
    subs    r4, r4, #1
    bne     .Lha_loop
.Lha_done:
    cmp     r0, #0
    it      eq
    moveq   r0, #1                  /* reserve 0 strictly for empty string */
    pop     {r4}
    bx      lr

/* =========================================================================
 * Helper: fix_dir_cluster (r0 = ADDR_FILE_INFO)
 * Exact match to AudioStart 0x0308DB3A..0x0308DB7C.
 * ========================================================================= */
fix_dir_cluster:
    ldrh.w  r1, [r0, #0xF2]
    cmp     r1, #0x0A
    beq     .Lfdc_done
    ldr     r1, [r0, #0x34]
    cmp     r1, #0
    bne     .Lfdc_done
    ldr     r2, =ADDR_FATFS_MODE
    ldrb    r1, [r2]
    cmp     r1, #2
    beq     .Lfdc_apply
    cmp     r1, #3
    bne     .Lfdc_done
.Lfdc_apply:
    ldr     r2, =ADDR_FATFS_CLUSTER_BASE
    ldr     r1, [r2, #0x0D]
    str     r1, [r0, #0x34]
.Lfdc_done:
    bx      lr

/* =========================================================================
 * Helper: update_lfn_and_id3 (r0 = fast_direct_used)
 * Updates LFN (when deferred from fast direct open) and calls ParseID3.
 * ========================================================================= */
update_lfn_and_id3:
    push    {r4, lr}
    ldr     r4, =ADDR_FILE_INFO
    cmp     r0, #0
    beq     .Luli_id3
    ldr     r0, [r4, #0x44]         /* CueMode */
    cmp     r0, #0
    bne     .Luli_id3
    ldrh.w  r0, [r4, #0xF2]         /* MediaType */
    cmp     r0, #0x0E               /* M3U FileNext already populated LFN */
    beq     .Luli_id3
    cmp     r0, #0x0A
    ite     eq
    moveq   r2, #1
    movne   r2, #3
    ldr     r3, =ADDR_LFN_BUF
    ldr     r1, [r4, #0x38]
    subs    r1, r1, #1
    ldr     r0, [r4, #0x34]
    bl      FN_FILE_GET_NAME
.Luli_id3:
    ldr     r0, [r4, #0x44]
    cmp     r0, #1
    beq     .Luli_done
    bl      FN_PARSE_ID3
.Luli_done:
    pop     {r4, pc}

/* =========================================================================
 * Helper: drain_fifo_and_dma
 * Waits (up to 300 ms, feeding WDT) until q_cnt == 0 AND DMA ch 5 is idle
 * so Track N's final 2 queued buffers finish playing to the very last sample.
 * ========================================================================= */
drain_fifo_and_dma:
    push    {r4, r5, lr}
    movw    r4, #300
    ldr     r5, =ADDR_FIFO_STATE
.Ldrain_loop:
    ldr     r0, [r5, #0x04]         /* q_cnt */
    cmp     r0, #0
    bne     .Ldrain_wait
    movs    r0, #5
    bl      FN_DMA_IS_BUSY
    cmp     r0, #1
    bne     .Ldrain_done
.Ldrain_wait:
    bl      FN_WDT_FEED
    movs    r0, #1
    bl      FN_DELAY_MS
    subs    r4, r4, #1
    bne     .Ldrain_loop
.Ldrain_done:
    pop     {r4, r5, pc}

/* =========================================================================
 * Entry 2 (0x03092308): gapless_on_eof
 * Called from AudioControlService (0x0308F8C6) when MSG_AUDIO_FILE_END (0xF6)
 * fires on natural track end.
 *
 * Local stack frame (sp + 0..0x33, 52 bytes):
 *   [sp + 0x00..0x0B]: scratch / FileOpen args
 *   [sp + 0x0C]: old_codec
 *   [sp + 0x10]: old_sr
 *   [sp + 0x14]: old_ch
 *   [sp + 0x18]: old_bps
 *   [sp + 0x1C]: old_eq_on (0/1)
 *   [sp + 0x20]: play_mode
 *   [sp + 0x24]: new_codec
 *   [sp + 0x28]: fast_direct_used (1 if Mod 34/EQ/freq stayed live, else 0)
 *   [sp + 0x2C]: old_dir_clus (FAT32 album folder cluster of Track N)
 *   [sp + 0x30]: old_album_hash (FNV-1a of Track N's ID3 Album string)
 * ========================================================================= */
gapless_on_eof:
    push.w  {r4, r5, r6, r7, r8, r9, r10, r11, lr}
    sub     sp, #0x34

    /* --- Phase 1: Eligibility & Consecutive-Track Pre-Checks --- */
    /* Respect user toggle in Settings -> Music -> Loop Setting -> Gapless:
     * [SYS_CFG + 0x1A2] == 0 -> ON (default), != 0 -> OFF (stock stop). */
    ldr     r0, =ADDR_SYS_CFG
    ldrb.w  r0, [r0, #0x1A2]
    cmp     r0, #0
    bne     .Lfallback_stock

    ldr     r11, =ADDR_AUDIO_CTRL   /* r11 = 0x03022A18 base for audio globals */
    ldrh    r0, [r11, #0x0C]        /* AudioPlayState (0x03022A24) */
    cmp     r0, #0                  /* must be PLAYING (0) */
    bne     .Lfallback_stock

    mov.w   r0, #0x1DA              /* reverse-end message -> stock */
    bl      FN_CHECK_MSG
    cmp     r0, #0
    bne     .Lfallback_stock

    ldr     r0, =ADDR_CUR_CODEC
    ldr     r4, [r0]                /* r4 = old_codec */
    cmp     r4, #8                  /* DSD (8,9) or invalid (0xFF) -> stock */
    bhs     .Lfallback_stock

    ldr     r5, =ADDR_AUDIO_SVC     /* r5 = AudioControlService struct */
    ldr     r6, [r5, #0x0C]         /* r6 = AudioPlayInfo */
    cmp     r6, #0
    beq     .Lfallback_stock

    ldr     r7, [r6, #0x1C]         /* r7 = PlayMode (0..9) */
    cmp     r7, #10
    bhs     .Lfallback_stock
    cmp     r7, #8                  /* Single Play Once -> stock stop */
    beq     .Lfallback_stock
    cmp     r7, #1                  /* Repeat One -> same track, not consecutive */
    beq     .Lfallback_stock
    cmp     r7, #5                  /* Repeat One -> same track, not consecutive */
    beq     .Lfallback_stock

    /* Smart Consecutive-Album Gate #1: Shuffle is never consecutive! */
    ldr     r0, [r6, #0x20]         /* shuffle_flag */
    cmp     r0, #0
    bne     .Lfallback_stock

    /* Smart Consecutive-Album Gate #2: Do NOT gapless-wrap last track -> Track 1! */
    add.w   r8, r11, #0x74          /* r8 = ADDR_FILE_INFO = 0x03022A8C */
    ldrh    r0, [r8, #0x00]         /* total_files */
    ldrh    r1, [r8, #0x02]         /* cur_file_idx (1-based) */
    cmp     r1, r0
    bhs     .Lfallback_stock        /* cur_idx >= total_files -> end of album! */

    /* Save Track N parameters & album identity BEFORE advancing FN_FILE_NEXT */
    str     r4, [sp, #0x0C]         /* old_codec */
    ldr     r0, [r6, #0x08]         /* old_sr */
    str     r0, [sp, #0x10]
    ldr     r1, [r6, #0x10]         /* old_ch */
    str     r1, [sp, #0x14]
    ldr     r2, [r6, #0x9C]         /* old_bps */
    str     r2, [sp, #0x18]
    str     r7, [sp, #0x20]         /* play_mode */
    movs    r3, #0
    str     r3, [sp, #0x28]         /* fast_direct_used = 0 */

    /* Compute old_eq_on = (old_sr != 192000 && old_codec < 8 && old_bps < 24) */
    ldr     r1, =192000
    cmp     r0, r1
    beq     .Lsave_old_eq
    cmp     r2, #0x18
    bge     .Lsave_old_eq
    movs    r3, #1
.Lsave_old_eq:
    str     r3, [sp, #0x1C]         /* old_eq_on */

    ldr     r0, [r8, #0x34]         /* Track N DirClus */
    str     r0, [sp, #0x2C]
    ldrb.w  r10, [r8, #0x5C]        /* r10 = Track N drive byte (0/1) */
    bl      hash_album_tag          /* FNV-1a of Track N ID3 Album string */
    str     r0, [sp, #0x30]         /* old_album_hash */

    /* --- Phase 2: Advance FN_FILE_NEXT while Track N is still open & live! --- */
    /* Disable AudioDecode IRQ 0x0E first so it cannot race with FN_FILE_NEXT
     * or emit duplicate MSG 0xF6 while DMA ch 5 continues draining Track N. */
    movs    r0, #0x0E
    bl      FN_INT_DISABLE
    movs    r0, #0x0E
    bl      FN_INT_PEND_CLR

    /* Set scope in [file_info + 0x0A] according to PlayMode */
    cmp     r7, #4                  /* All Repeat -> scope = 3 */
    beq     .Lset_scope_3
    cmp     r7, #7
    beq     .Lset_scope_3
    cmp     r7, #0                  /* Folder/Album Repeat or Once -> scope = 2 */
    beq     .Lset_scope_2
    cmp     r7, #2
    beq     .Lset_scope_2
    cmp     r7, #3
    beq     .Lset_scope_2
    b       .Lcall_file_next
.Lset_scope_3:
    movs    r0, #3
    strh    r0, [r8, #0x0A]
    b       .Lcall_file_next
.Lset_scope_2:
    movs    r0, #2
    strh    r0, [r8, #0x0A]
.Lcall_file_next:
    mov     r0, r8
    movs    r1, #1
    bl      FN_FILE_NEXT

    /* Normalize new DirClus (handles FAT32 root cluster == 0) */
    mov     r0, r8
    bl      fix_dir_cluster

    /* --- Phase 3: Smart Same-Album Gate (BEFORE closing Track N!) --- */
    /* Gate #3: Must be on the same drive AND in the same album folder (DirClus)! */
    ldrb.w  r0, [r8, #0x5C]         /* new_drive */
    cmp     r0, r10
    bne     .Lfallback_already_next
    ldr     r0, [r8, #0x34]         /* new_dir_clus */
    ldr     r1, [sp, #0x2C]         /* old_dir_clus */
    cmp     r0, r1
    bne     .Lfallback_already_next

    /* Gate #4: In Media Library DB modes (MediaType 0, 1, 3, 4, 5), FN_FILE_NEXT
     * just loaded Track N+1's Album string into ADDR_ID3_ALBUM (0x0304C70C).
     * Verify Album tag matches (catches different albums in a flat /Music/ dir!). */
    ldrh.w  r0, [r8, #0xF2]         /* MediaType */
    cmp     r0, #5
    bhi     .Lsame_album_confirmed
    cmp     r0, #2                  /* MediaType 2 = Favorites (no DB album load) */
    beq     .Lsame_album_confirmed
    bl      hash_album_tag          /* new_album_hash */
    ldr     r1, [sp, #0x30]         /* old_album_hash */
    cmp     r0, r1
    bne     .Lfallback_already_next

.Lsame_album_confirmed:
    /* --- Phase 4: Close Track N (DMA ch 5, I2S TX, DAC, 3-buf FIFO stay LIVE!) --- */
    bl      FN_CODEC_CLOSE

    ldr     r8, =ADDR_MAIN_FD
    ldr     r0, [r8]
    cmp     r0, #0
    blt     .Lmain_fd_closed
    ldr     r1, =ADDR_FILE_CLOSE_FN
    ldr     r1, [r1]
    blx     r1
    mov.w   r0, #-1
    str     r0, [r8]
.Lmain_fd_closed:
    ldr     r8, =ADDR_EXTRA_FD_FLAG
    ldr     r0, [r8]
    cmp     r0, #0
    beq     .Lno_extra_fd
    ldr     r9, =ADDR_EXTRA_FD
    ldrsb   r0, [r9]
    bl      FN_FILE_CLOSE
    movs    r0, #0
    str     r0, [r8]
    mov.w   r0, #-1
    strb    r0, [r9]
.Lno_extra_fd:
    /* Clear stale per-track messages */
    movs    r0, #0x4F
    bl      FN_CLEAR_MSG
    movs    r0, #0x3F
    bl      FN_CLEAR_MSG
    movs    r0, #0xFB
    bl      FN_CLEAR_MSG
    movs    r0, #0x4A
    bl      FN_CLEAR_MSG
    movs    r0, #0xF6
    bl      FN_CLEAR_MSG
    movs    r0, #0x5B
    bl      FN_CLEAR_MSG

    /* Reset per-track vars & mailbox */
    movs    r0, #0
    str     r0, [r5, #0x08]         /* IsManualSkip = 0 */
    str     r0, [r5, #0x10]         /* stall offset = 0 */
    movs    r1, #1
    str     r1, [r6, #0x00]         /* TotalTime = 1 */
    str     r0, [r6, #0x04]         /* CurrentTime = 0 */
    str     r0, [r6, #0x98]
    ldr     r2, =ADDR_FADE_FLAG
    strb    r0, [r2]
    movs    r2, #4
    str     r2, [r5, #0x1C]         /* [0x0304C314] = 4 -> no zeroed startup frames */
    str     r0, [r5, #0x20]
    str     r0, [r5, #0x24]
    str     r0, [r5, #0x28]
    str     r0, [r5, #0x2C]
    str     r0, [r5, #0x34]
    str     r0, [r5, #0x38]
    str     r0, [r5, #0x3C]
    str     r0, [r5, #0x40]
    mov.w   r2, #-1
    str     r2, [r5, #0x30]
    str     r2, [r5, #0x44]
    str     r0, [r11, #0x24]        /* ADDR_AUDIO_DEC_CNT = 0 */
    ldr     r2, =ADDR_STALL_STATE
    str     r0, [r2, #0x00]
    str     r0, [r2, #0x08]

    ldr     r0, =ADDR_MAILBOX_INFO
    movs    r1, #0x30
    bl      FN_MEMSET_ZERO

    add.w   r8, r11, #0x74          /* restore r8 = ADDR_FILE_INFO */

    /* --- Phase 5A: Zero-SPI-Load Fast Direct Open (FLAC->FLAC or WAV->WAV) --- */
    ldr     r4, [sp, #0x0C]         /* old_codec */
    cmp     r4, #6                  /* FLAC */
    beq     .Ldirect_open_exec
    cmp     r4, #3                  /* WAV */
    bne     .Lslow_mod34_open

.Ldirect_open_exec:
    ldrb.w  r0, [r8, #0x5C]
    ldr     r1, =ADDR_CUR_DRIVE
    strb    r0, [r1]

    ldrh.w  r0, [r8, #0xF2]
    cmp     r0, #0x0A
    ite     eq
    moveq   r3, #1
    movne   r3, #3

    ldr     r0, =ADDR_READ_MODE_STR
    str     r0, [sp, #0x00]
    ldr     r2, [r8, #0x38]         /* FileNum (1-based) */
    subs    r2, r2, #1
    ldr     r1, [r8, #0x34]         /* DirClus */
    add.w   r0, r8, #0x14           /* 8.3 shortname output buffer */
    bl      FN_FILE_OPEN_DIRECT
    cmp     r0, #8
    bhi     .Labort_file_err
    ldr     r1, =ADDR_MAIN_FD
    str     r0, [r1]

    /* Verify 3-char extension at [file_info + 0x1C..0x1E] matches old_codec */
    ldrb    r0, [r8, #0x1C]
    ldrb    r1, [r8, #0x1D]
    ldrb    r2, [r8, #0x1E]
    bic     r0, r0, #0x20
    bic     r1, r1, #0x20
    bic     r2, r2, #0x20
    cmp     r4, #6
    beq     .Lchk_ext_fla
    cmp     r0, #0x57               /* 'W' */
    bne     .Lfast_ext_mismatch
    cmp     r1, #0x41               /* 'A' */
    bne     .Lfast_ext_mismatch
    cmp     r2, #0x56               /* 'V' */
    beq     .Lfast_ext_ok
    b       .Lfast_ext_mismatch

.Lchk_ext_fla:
    cmp     r0, #0x46               /* 'F' */
    bne     .Lfast_ext_mismatch
    cmp     r1, #0x4C               /* 'L' */
    bne     .Lfast_ext_mismatch
    cmp     r2, #0x41               /* 'A' */
    bne     .Lfast_ext_mismatch

.Lfast_ext_ok:
    movs    r0, #1
    str     r0, [sp, #0x28]         /* fast_direct_used = 1 */
    str     r4, [sp, #0x24]         /* new_codec = old_codec */
    ldr     r0, =ADDR_CUR_CODEC
    str     r4, [r0]
    ldrh    r0, [r8, #0x02]
    strh    r0, [r11, #0x5A]        /* ADDR_CUR_FILE_SAVED */

    /* Reset Mod 54 runtime state words [0x0304F6E4..+0x17] without SPI reload */
    cmp     r4, #6
    bne     .Lfast_sync_bcore
    ldr     r0, =ADDR_MOD54_STATE
    movs    r1, #0x18
    bl      FN_MEMSET_ZERO

.Lfast_sync_bcore:
    ldr     r0, =ADDR_BCORE_FILE_DESC
    movs    r1, #0x18
    bl      FN_MEMSET_ZERO

    ldr     r4, =ADDR_BCORE_FILE_DESC
    ldr     r0, =ADDR_MAIN_FD
    ldr     r0, [r0]
    strb    r0, [r4, #0x00]
    ldr     r1, =ADDR_FILE_LEN_FN
    ldr     r1, [r1]
    blx     r1
    str     r0, [r4, #0x04]

    ldrb    r0, [r4, #0x00]
    rsb     r1, r0, r0, lsl #6      /* fd * 63 */
    add.w   r0, r1, r0, lsl #8      /* fd * 319 */
    ldr     r1, =ADDR_FILE_TABLE
    add.w   r0, r1, r0, lsl #1
    ldr     r0, [r0, #0x20]         /* cur_pos */
    str     r0, [r4, #0x08]

    bl      FN_BCORE_FILE_SYNC      /* cmd 0x65 -> Mod 78 8 KB open-cache! */

    movs    r1, #0
    strh    r1, [r11, #0x0E]        /* ADDR_AUDIO_OPEN_ERR = 0 */
    bl      FN_AUDIO_CODEC_OPEN
    adds    r0, r0, #1
    beq     .Labort_codec_err

    bl      FN_AUDIO_CUE_SEEK

    /* Require exact SR & CH match for seamless handoff; if SR or CH changed,
     * cleanly drain Track N & fall back to stock AudioStart (full crystal switch!). */
    ldr     r0, [r6, #0x08]         /* new_sr */
    ldr     r1, [sp, #0x10]         /* old_sr */
    cmp     r0, r1
    bne     .Lfallback_after_open

    ldr     r2, [r6, #0x10]         /* new_ch */
    ldr     r3, [sp, #0x14]         /* old_ch */
    cmp     r2, r3
    bne     .Lfallback_after_open

    ldr     r2, [r6, #0x9C]         /* new_bps */
    ldr     r3, [sp, #0x18]         /* old_bps */
    cmp     r2, r3
    beq     .Lseamless_kick

    /* Same SR & CH, bit depth changed (16 <-> 24-bit): reconcile EQ */
    movs    r3, #0
    ldr     r1, =192000
    cmp     r0, r1
    beq     .Lfast_cmp_eq
    cmp     r2, #0x18
    bge     .Lfast_cmp_eq
    movs    r3, #1
.Lfast_cmp_eq:
    ldr     r1, [sp, #0x1C]         /* old_eq_on */
    cmp     r1, r3
    beq     .Lseamless_kick
    cmp     r1, #1
    bne     .Lfast_enable_eq
    bl      FN_EQ_DEINIT
    b       .Lseamless_kick
.Lfast_enable_eq:
    bl      FN_EQ_LOAD_MOD37
    bl      FN_MOD37_EQ_INIT
    ldr     r0, =ADDR_VOL_CTRL
    ldrb    r0, [r0, #0x10]
    bl      FN_EQ_SET_VOL
    b       .Lseamless_kick

    /* --- Phase 5B: General Path (MP3/APE/OGG/M4A/ALAC or mixed codecs) --- */
.Lfast_ext_mismatch:
    ldr     r8, =ADDR_MAIN_FD
    ldr     r0, [r8]
    ldr     r1, =ADDR_FILE_CLOSE_FN
    ldr     r1, [r1]
    blx     r1
    mov.w   r0, #-1
    str     r0, [r8]
    add.w   r8, r11, #0x74          /* restore r8 = ADDR_FILE_INFO */

.Lslow_mod34_open:
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    ldr     r0, [sp, #0x1C]         /* old_eq_on */
    cmp     r0, #0
    beq     .Lslow_open_file
    bl      FN_EQ_DEINIT

.Lslow_open_file:
    ldr     r2, =ADDR_CUR_CODEC
    movs    r1, #0xFF
    str     r1, [r2]

    bl      FN_MOD34_FILE_OPEN
    adds    r0, r0, #1
    beq     .Labort_file_err

    mov     r0, r8
    bl      fix_dir_cluster

    ldr     r0, =ADDR_CUR_CODEC
    ldr     r9, [r0]                /* new_codec */
    str     r9, [sp, #0x24]
    ldr     r4, [sp, #0x0C]         /* old_codec */

    /* If new_codec is DSD (>= 8): drain & stock AudioStart cleanly! */
    cmp     r9, #8
    bhs     .Lfallback_before_bcore_swap

    /* Reload B-core for new_codec (DMA ch 5 + 3-buf FIFO STILL LIVE!) */
    str     r4, [r0]
    bl      FN_BCORE_STOP
    ldr     r0, =ADDR_CUR_CODEC
    str     r9, [r0]
    bl      FN_CODEC_LOADER

    movs    r1, #0
    strh    r1, [r11, #0x0E]        /* ADDR_AUDIO_OPEN_ERR = 0 */
    bl      FN_AUDIO_CODEC_OPEN
    adds    r0, r0, #1
    beq     .Labort_codec_err

    bl      FN_AUDIO_CUE_SEEK

    /* Check SR & CH match; any mismatch -> clean drain + stock AudioStart! */
    ldr     r0, [r6, #0x08]         /* new_sr */
    ldr     r1, [sp, #0x10]         /* old_sr */
    cmp     r0, r1
    bne     .Lfallback_after_open
    ldr     r2, [r6, #0x10]         /* new_ch */
    ldr     r3, [sp, #0x14]         /* old_ch */
    cmp     r2, r3
    bne     .Lfallback_after_open

    /* If codec or bps changed (still same SR & CH), update audio freq entry
     * (SetSysFreq live-DMA guard keeps SysPLL/DMA ch 5 completely undisturbed!). */
    ldr     r9, [sp, #0x24]
    ldr     r4, [sp, #0x0C]
    cmp     r9, r4
    bne     .Lslow_swap_freq
    ldr     r2, [r6, #0x9C]
    ldr     r3, [sp, #0x18]
    cmp     r2, r3
    beq     .Lslow_check_eq

.Lslow_swap_freq:
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    ldr     r8, [r6, #0x08]
    ldr     r10, [r6, #0x9C]
    ldr     r0, [sp, #0x10]
    str     r0, [r6, #0x08]
    ldr     r0, [sp, #0x18]
    str     r0, [r6, #0x9C]
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r0, [sp, #0x0C]
    str     r0, [r2]
    bl      FN_MOD34_EXIT_FREQ
    str     r8, [r6, #0x08]
    str     r10, [r6, #0x9C]
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r9, [sp, #0x24]
    str     r9, [r2]
    bl      FN_AUDIO_SET_FREQ

.Lslow_check_eq:
    /* Re-init EQ on general path (Mod 34 overwrote Mod 37) */
    ldr     r0, [r6, #0x08]
    ldr     r1, =192000
    cmp     r0, r1
    beq     .Lseamless_kick
    ldr     r2, [r6, #0x9C]
    cmp     r2, #0x18
    bge     .Lseamless_kick
    bl      FN_EQ_LOAD_MOD37
    bl      FN_MOD37_EQ_INIT
    ldr     r0, =ADDR_VOL_CTRL
    ldrb    r0, [r0, #0x10]
    bl      FN_EQ_SET_VOL

    /* === TRUE 0-MS SEAMLESS GAPLESS HANDOFF! === */
.Lseamless_kick:
    /* Clear CodecOpen's un-decoded ready flag so CodecDecode decodes REAL
     * Frame 1 of Track N+1 immediately. */
    ldr     r2, =ADDR_MAILBOX_INFO
    movs    r0, #0
    str     r0, [r2, #0x24]         /* ready = 0 */
    str     r0, [r2, #0x28]         /* busy  = 0 */
    str     r0, [r2, #0x2C]         /* eof   = 0 */

    str     r0, [r11, #0x1C]        /* ADDR_AUDIO_DEC_RETRY = 0 */
    strh    r0, [r11, #0x0A]        /* ADDR_AUDIO_STOP_FLAG = 0 */
    strb    r0, [r11, #0x54]        /* ADDR_DECODE_DEFER_LOCK = 0 */

    ldr     r9, =ADDR_FIFO_STATE
    str     r0, [r9, #0x1C]         /* t2_queued_cnt = 0 */

    movs    r1, #4
    str     r1, [r5, #0x1C]         /* ADDR_START_FRAME_CNT = 4 */

    movs    r0, #0x0E
    bl      FN_INT_ENABLE           /* re-enable AudioDecode IRQ 0x0E */
    bl      FN_TRIGGER_DECODE       /* decode Track N+1 Frame 1 RIGHT NOW! */

    /* Wait (typically 2-4 ms, max 60 ms) until Track N+1 is queued AND the
     * 3-buffer FIFO is completely full (~186 ms RAM runway) BEFORE ID3/cover! */
    movs    r4, #60
.Lwait_first_blk:
    ldr     r0, [r9, #0x1C]         /* t2_queued_cnt */
    cmp     r0, #2
    bhs     .Lfirst_blk_ready
    cmp     r0, #0
    beq     .Lwait_chk_eof
    ldr     r0, [r9, #0x04]         /* q_cnt */
    cmp     r0, #2
    bhs     .Lfirst_blk_ready
.Lwait_chk_eof:
    ldr     r0, =ADDR_MAILBOX_INFO
    ldr     r0, [r0, #0x2C]         /* EOF on tiny file */
    cmp     r0, #0
    bne     .Lfirst_blk_ready
    bl      FN_WDT_FEED
    movs    r0, #1
    bl      FN_DELAY_MS
    subs    r4, r4, #1
    bne     .Lwait_first_blk

.Lfirst_blk_ready:
    ldr     r0, [sp, #0x28]
    bl      update_lfn_and_id3
    ldr     r2, =ADDR_LAST_TICK_UI
    movs    r1, #2
    str     r1, [r2, #0x04]
    ldr     r0, [r2, #0x38]
    str     r0, [r2, #0x00]

    movs    r0, #0xFA
    bl      FN_SEND_MSG
    mov.w   r0, #0x110
    bl      FN_SEND_MSG
    movs    r0, #0x23
    bl      FN_SEND_MSG

    movs    r0, #0
    add     sp, #0x34
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}

/* =========================================================================
 * Clean Stock Fallback Paths (100% stock crystal GPIO switch + I2S + DAC!)
 * ========================================================================= */

/* Case A: Different album / folder detected right after FN_FILE_NEXT
 * (Track N's file, codec, B-core, EQ, and audio freq are still untouched!) */
.Lfallback_already_next:
    bl      drain_fifo_and_dma      /* Play Track N cleanly to the last sample! */
    movs    r0, #1
    bl      FN_AUDIO_STOP           /* 100% stock Track N teardown (no FileNext) */
    movs    r0, #0xF6
    bl      FN_CLEAR_MSG            /* discard any stale Track N EOF message */
    movs    r0, #0
    str     r0, [r5, #0x08]         /* IsManualSkip = 0 */
    str     r0, [r5, #0x10]         /* stall offset = 0 */
    bl      FN_AUDIO_START          /* 100% stock Track N+1 startup! */
    mov.w   r0, #0x110
    bl      FN_SEND_MSG
    movs    r0, #0
    add     sp, #0x34
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}

/* Case B: DSD detected on slow path BEFORE B-core was swapped */
.Lfallback_before_bcore_swap:
    ldr     r0, [sp, #0x0C]         /* B-core still holds old_codec! */
    str     r0, [sp, #0x24]
    b       .Lfallback_after_open_noclose

/* Case C: SR or CH changed AFTER Track N+1 was opened in B-core
 * Drain Track N cleanly, tear down Track N+1 open + Track N HW cleanly,
 * then invoke 100% stock FN_AUDIO_START (full crystal GPIO switch!). */
.Lfallback_after_open:
    bl      FN_CODEC_CLOSE
.Lfallback_after_open_noclose:
    bl      drain_fifo_and_dma
    movs    r0, #0
    bl      FN_DAC_SET_VOL
    movs    r1, #4
    strh    r1, [r11, #0x0A]        /* AudioStopFlag = 4 */
    ldr     r0, =ADDR_FIFO_STATE
    movs    r1, #0
    str     r1, [r0, #0x04]         /* q_cnt = 0 */
    str     r1, [r0, #0x08]         /* dma_ptr = 0 */
    str     r1, [r11, #0x14]        /* AudioBufEmpty = 0 */
    str     r1, [r11, #0x18]        /* AudioDmaRun = 0 (unblocks SetSysFreq!) */
    movs    r1, #4
    movs    r0, #1
    bl      FN_I2S_STOP
    movs    r1, #1
    movs    r0, #4
    bl      FN_SCU_CLK_GATE

    /* De-init EQ if still active on fast path */
    ldr     r0, [sp, #0x28]
    cmp     r0, #0
    beq     .Lfao_exit_freq
    ldr     r0, [sp, #0x1C]
    cmp     r0, #0
    beq     .Lfao_exit_freq
    bl      FN_EQ_DEINIT
.Lfao_exit_freq:
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    ldr     r0, [sp, #0x10]         /* restore old_sr/old_bps/old_codec for ExitFreq */
    str     r0, [r6, #0x08]
    ldr     r0, [sp, #0x18]
    str     r0, [r6, #0x9C]
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r0, [sp, #0x0C]
    str     r0, [r2]
    bl      FN_MOD34_EXIT_FREQ
    bl      FN_MOD34_FILE_CLOSE     /* close Track N+1 fd cleanly */
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r0, [sp, #0x24]         /* stop whichever codec is loaded in B-core */
    str     r0, [r2]
    bl      FN_BCORE_STOP
    bl      FN_AUDIO_START          /* 100% stock Track N+1 startup! */
    mov.w   r0, #0x110
    bl      FN_SEND_MSG
    movs    r0, #0
    add     sp, #0x34
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}

/* =========================================================================
 * Error abort paths (fast & general)
 * ========================================================================= */
.Labort_codec_err:
    bl      drain_fifo_and_dma
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    ldr     r0, [sp, #0x10]
    str     r0, [r6, #0x08]
    ldr     r0, [sp, #0x18]
    str     r0, [r6, #0x9C]
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r0, [sp, #0x0C]
    str     r0, [r2]
    bl      FN_MOD34_EXIT_FREQ
    ldr     r0, [sp, #0x28]         /* EQ still live only on fast path */
    cmp     r0, #0
    beq     .Labort_codec_close
    ldr     r0, [sp, #0x1C]
    cmp     r0, #0
    beq     .Labort_codec_close
    bl      FN_EQ_DEINIT
.Labort_codec_close:
    movs    r1, #1
    strh    r1, [r11, #0x0E]        /* ADDR_AUDIO_OPEN_ERR = 1 */
    bl      FN_MOD34_FILE_CLOSE
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r0, [sp, #0x24]
    str     r0, [r2]
    bl      FN_BCORE_STOP
    b       .Labort_common

.Labort_file_err:
    bl      drain_fifo_and_dma
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    ldr     r2, =ADDR_CUR_CODEC
    ldr     r4, [sp, #0x0C]
    str     r4, [r2]
    bl      FN_MOD34_EXIT_FREQ
    ldr     r0, [sp, #0x28]
    cmp     r0, #0
    beq     .Labort_file_stop
    ldr     r0, [sp, #0x1C]
    cmp     r0, #0
    beq     .Labort_file_stop
    bl      FN_EQ_DEINIT
.Labort_file_stop:
    bl      FN_BCORE_STOP

.Labort_common:
    movs    r0, #0
    bl      FN_DAC_SET_VOL
    movs    r1, #4
    strh    r1, [r11, #0x0A]        /* AudioStopFlag = 4 */
    ldr     r0, =ADDR_FIFO_STATE
    movs    r1, #0
    str     r1, [r0, #0x04]
    str     r1, [r0, #0x08]
    movs    r1, #4
    movs    r0, #1
    bl      FN_I2S_STOP
    movs    r1, #1
    movs    r0, #4
    bl      FN_SCU_CLK_GATE
    movs    r0, #0x58
    bl      FN_SEND_MSG
    movs    r0, #0
    add     sp, #0x34
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}

/* =========================================================================
 * Stock fallback BEFORE FN_FILE_NEXT (Gapless OFF, Shuffle, Repeat-One,
 * Single-Once, last track of album, DSD, reverse-end).
 * Drain remaining 3-buffer FIFO cleanly first so final samples are not cut!
 * ========================================================================= */
.Lfallback_stock:
    bl      drain_fifo_and_dma
    movs    r0, #0
    bl      FN_AUDIO_STOP
    add     sp, #0x34
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}
