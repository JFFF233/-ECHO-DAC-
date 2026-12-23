.syntax unified
.thumb

/*
 * SNOWSKY ECHO MINI V3.0.0 -- Zero-Interrupt CUE Seamless Engine (0328)
 * Deployed to unused overlay Mod 35 @ 0x03092300.
 *
 * Architecture:
 *   - All single-track, multi-file, and cross-sample-rate playback executes
 *     100% UNMODIFIED stock V3.0.0 (AudioDMA_ISR, AudioDecode, Mod 54,
 *     AudioStart, AudioStop) -> ZERO cross-SR pitch-down, ZERO periodic clicks!
 *   - For single-file Album FLAC + CUE (CueMode == 1), the audio stream is
 *     physically ONE continuous FLAC file. At each CUE track boundary
 *     (CurrentTime >= CueEndTime), instead of stopping playback and reopening
 *     the file, Mod 35 advances ONLY the Media Library DB metadata (Title,
 *     Artist, Track index, CueStartTime, CueEndTime) and refreshes the UI
 *     (MSG 0xFA) while B-core, Mod 54, AudioDecode, DMA ch 5, I2S TX, and
 *     CS43198 keep streaming continuously without dropping a single sample!
 *   - Paired with Mod 0 global SetSysFreq live-DMA guard so UI refresh /
 *     FN_FILE_NEXT never trigger DmaSuspend(ch=5) + SysPLL re-lock.
 *
 * Fixed 3-slot entry-point vector table at 0x03092300:
 *   0x03092300: cue_start_init            (AudioStart: reset CUE latch + FREQ 12 exit + FREQ 4 + Mod 34)
 *   0x03092304: cue_decode_boundary_check (AudioDecode 0x03066686: keep streaming at CUE boundary!)
 *   0x03092308: cue_on_eof                (AudioControlService 0x0308F8C4: seamless CUE metadata swap or stock AudioStop(0))
 */

/* --- Profile-parameterized V3.x ROM / RAM symbols --- */
.equ FN_MEMSET_ZERO,          __FN_MEMSET_ZERO__
.equ FN_FILE_NEXT,            0x0305DD6C
.equ FN_FREQ_ENTER,           __FN_FREQ_ENTER__
.equ FN_FREQ_EXIT,            __FN_FREQ_EXIT__
.equ FN_SEND_MSG,             __FN_SEND_MSG__
.equ FN_CLEAR_MSG,            __FN_CLEAR_MSG__
.equ FN_CHECK_MSG,            __FN_UI_CHECK_FLAG__
.equ FN_MOD_LOAD,             __FN_MOD_LOAD__
.equ FN_AUDIO_START,          __FN_AUDIO_START__
.equ FN_AUDIO_STOP,           __FN_AUDIO_STOP__

.equ ADDR_LAST_TICK_UI,       0x030222F8
.equ ADDR_SYS_CFG,            0x0302234C
.equ ADDR_AUDIO_CTRL,         0x03022A18
.equ ADDR_FILE_INFO,          0x03022A8C
.equ ADDR_AUDIO_SVC,          0x0304C2F8
.equ ADDR_MAILBOX_INFO,       0x0304CA08
.equ ADDR_FATFS_MODE,         __ADDR_FATFS_MODE__
.equ ADDR_FATFS_CLUSTER_BASE, __ADDR_FATFS_CLUSTER_BASE__

/* Small 8-byte CUE seamless runtime state in free IRAM:
 *   [0x03092F00 + 0x00]: cue_pending_end (latched CueEndTime ms awaiting UI swap, 0=none)
 *   [0x03092F00 + 0x04]: cue_updating    (1 while FN_FILE_NEXT is updating ADDR_FILE_INFO) */
.equ ADDR_CUE_STATE,          0x03092F00

/* --- Fixed 3-slot vector table at 0x03092300 --- */
_start:
    b.w     cue_start_init
    b.w     cue_decode_boundary_check
    b.w     cue_on_eof

/* =========================================================================
 * Entry 0 (0x03092300): cue_start_init
 * Called from AudioStart (0x0308DAFE) right after ModuleOverlayLoad(35, 7).
 * Resets CUE seamless latch, exits any UI key-boost FREQ(12) before audio
 * DMA starts, and runs stock FREQ_Enter(4) + ModuleOverlayLoad(34, 7).
 * ========================================================================= */
cue_start_init:
    push    {r4, lr}
    ldr     r0, =ADDR_CUE_STATE
    movs    r1, #0
    str     r1, [r0, #0x00]         /* cue_pending_end = 0 */
    str     r1, [r0, #0x04]         /* cue_updating = 0 */

    movs    r0, #12
    bl      FN_FREQ_EXIT            /* clear UI boost before audio starts */
    movs    r0, #4
    bl      FN_FREQ_ENTER
    movs    r1, #7
    movs    r0, #0x22
    bl      FN_MOD_LOAD
    pop     {r4, pc}

/* =========================================================================
 * Entry 1 (0x03092304): cue_decode_boundary_check
 * Called from Mod 0 AudioDecode (0x03066686) ONLY when:
 *   CueMode == 1 && CurrentTime >= CueEndTime.
 *
 * In:  r0 = CodecDecode return value (1 or 2, MUST be preserved if seamless!)
 *      r1 = CueEndTime (ms)
 * Out: r0 = codec_ret (non-zero) -> keep decoding/streaming uninterrupted!
 *      r0 = 0 -> executed exact stock stop (AudioStopFlag=4, zero buf, 0xF6)
 * ========================================================================= */
cue_decode_boundary_check:
    push    {r4, r5, r6, lr}
    mov     r4, r0                  /* r4 = codec_ret (1 or 2) */
    mov     r5, r1                  /* r5 = cue_end_time */
    ldr     r6, =ADDR_CUE_STATE

    /* If cue_on_eof is mid-FN_FILE_NEXT (updating CueEndTime), keep streaming! */
    ldr     r0, [r6, #0x04]
    cmp     r0, #0
    bne     .Lcdb_continue

    /* Respect Loop Setting -> Gapless toggle ([SYS_CFG + 0x1A2] == 0 -> ON) */
    ldr     r0, =ADDR_SYS_CFG
    ldrb.w  r0, [r0, #0x1A2]
    cmp     r0, #0
    bne     .Lcdb_stock_stop

    /* Must be actively PLAYING (AudioPlayState == 0) */
    ldr     r2, =ADDR_AUDIO_CTRL
    ldrh    r0, [r2, #0x0C]
    cmp     r0, #0
    bne     .Lcdb_stock_stop

    /* Check PlayMode & Shuffle: must be sequential (not Single-Once 8,
     * not Repeat-One 1/5, not Shuffle == 1) */
    ldr     r3, =ADDR_AUDIO_SVC
    ldr     r3, [r3, #0x0C]         /* AudioPlayInfo */
    cmp     r3, #0
    beq     .Lcdb_stock_stop
    ldr     r0, [r3, #0x1C]         /* PlayMode */
    cmp     r0, #10
    bhs     .Lcdb_stock_stop
    cmp     r0, #8
    beq     .Lcdb_stock_stop
    cmp     r0, #1
    beq     .Lcdb_stock_stop
    cmp     r0, #5
    beq     .Lcdb_stock_stop
    ldr     r0, [r3, #0x20]         /* Shuffle */
    cmp     r0, #0
    bne     .Lcdb_stock_stop

    /* Must NOT be on the last track of the list (cur_idx < total_files) */
    add.w   r2, r2, #0x74           /* ADDR_FILE_INFO */
    ldrh    r0, [r2, #0x00]         /* total_files */
    ldrh    r1, [r2, #0x02]         /* cur_file_idx (1-based) */
    cmp     r1, r0
    bhs     .Lcdb_stock_stop

    /* Must NOT be at end of underlying file (CueEndTime < TotalTime) */
    cmp     r5, #0
    beq     .Lcdb_continue          /* CueEndTime not yet initialized -> keep going */
    ldr     r0, [r3, #0x00]         /* TotalTime of whole FLAC */
    cmp     r5, r0
    bhs     .Lcdb_stock_stop

    /* Seamless CUE boundary! Fire MSG 0xF6 ONCE for this CueEndTime */
    ldr     r0, [r6, #0x00]         /* cue_pending_end */
    cmp     r0, r5
    beq     .Lcdb_continue
    str     r5, [r6, #0x00]
    movs    r0, #0xF6
    bl      FN_SEND_MSG

.Lcdb_continue:
    mov     r0, r4                  /* return original codec_ret (1 or 2)! */
    pop     {r4, r5, r6, pc}

.Lcdb_stock_stop:
    /* Exact match to stock Mod 0 AudioDecode 0x03066686..0x0306669A */
    ldr     r2, =ADDR_AUDIO_CTRL
    movs    r0, #4
    strh    r0, [r2, #0x0A]         /* AudioStopFlag = 4 */
    ldr     r1, [r2, #0x20]         /* AudioOutLen */
    lsls    r1, r1, #2
    ldr     r0, [r2, #0x10]         /* AudioOutPtr */
    bl      FN_MEMSET_ZERO
    movs    r0, #0xF6
    bl      FN_SEND_MSG
    ldr     r2, =ADDR_AUDIO_CTRL
    movs    r0, #0
    str     r0, [r2, #0x14]         /* AudioBufEmpty = 0 */
    pop     {r4, r5, r6, pc}        /* return 0 -> AudioDecode exits */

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
 * Entry 2 (0x03092308): cue_on_eof
 * Called from AudioControlService (0x0308F8C4) when MSG_AUDIO_FILE_END (0xF6)
 * arrives.
 *   - For ALL non-CUE tracks, real decoder EOF, Shuffle, Repeat-One, or
 *     end-of-album: immediately runs 100% stock AudioStop(0)!
 *   - For a live contiguous CUE track boundary inside the SAME FLAC file:
 *     advances ONLY the DB track entry & UI (MSG 0xFA) with ZERO audio
 *     interruption!
 * ========================================================================= */
cue_on_eof:
    push.w  {r4, r5, r6, r7, r8, r9, r10, r11, lr}
    ldr     r10, =ADDR_CUE_STATE
    ldr     r11, =ADDR_AUDIO_CTRL
    add.w   r8, r11, #0x74          /* r8 = ADDR_FILE_INFO */

    /* Must be a latched seamless CUE boundary (NOT real EOF, NOT paused/stopped) */
    ldr     r0, [r10, #0x00]        /* cue_pending_end */
    cmp     r0, #0
    beq     .Lcoe_stock_stop0
    ldr     r0, [r8, #0x44]         /* CueMode */
    cmp     r0, #1
    bne     .Lcoe_stock_stop0
    ldrh    r0, [r11, #0x0A]        /* AudioStopFlag */
    cmp     r0, #0
    bne     .Lcoe_stock_stop0
    ldr     r0, =ADDR_MAILBOX_INFO
    ldr     r0, [r0, #0x2C]         /* mailbox.eof */
    cmp     r0, #0
    bne     .Lcoe_stock_stop0
    mov.w   r0, #0x1DA              /* reverse-end msg */
    bl      FN_CHECK_MSG
    cmp     r0, #0
    bne     .Lcoe_stock_stop0

    /* Save Track N's underlying file identity & CueEndTime */
    ldr     r4, [r8, #0x34]         /* r4 = old_dir_clus */
    ldr     r5, [r8, #0x38]         /* r5 = old_file_num */
    ldrb.w  r6, [r8, #0x5C]         /* r6 = old_drive */
    ldr     r7, [r8, #0x4C]         /* r7 = old_cue_end (ms) */

    /* Guard AudioDecode IRQ while FN_FILE_NEXT updates ADDR_FILE_INFO */
    movs    r0, #1
    str     r0, [r10, #0x04]        /* cue_updating = 1 */
    movs    r0, #0
    str     r0, [r10, #0x00]        /* clear cue_pending_end */

    /* Set scope in [file_info + 0x0A] according to PlayMode */
    ldr     r9, =ADDR_AUDIO_SVC
    ldr     r2, [r9, #0x0C]         /* AudioPlayInfo */
    ldr     r1, [r2, #0x1C]         /* PlayMode */
    cmp     r1, #4
    beq     .Lcoe_scope3
    cmp     r1, #7
    beq     .Lcoe_scope3
    cmp     r1, #0
    beq     .Lcoe_scope2
    cmp     r1, #2
    beq     .Lcoe_scope2
    cmp     r1, #3
    beq     .Lcoe_scope2
    b       .Lcoe_next
.Lcoe_scope3:
    movs    r0, #3
    strh    r0, [r8, #0x0A]
    b       .Lcoe_next
.Lcoe_scope2:
    movs    r0, #2
    strh    r0, [r8, #0x0A]
.Lcoe_next:
    mov     r0, r8
    movs    r1, #1
    bl      FN_FILE_NEXT

    mov     r0, r8
    bl      fix_dir_cluster

    /* Verify Track N+1 is a contiguous CUE track in the EXACT SAME FLAC file! */
    ldr     r0, [r8, #0x44]         /* new CueMode */
    cmp     r0, #1
    bne     .Lcoe_diff_file
    ldrb.w  r0, [r8, #0x5C]         /* new drive */
    cmp     r0, r6
    bne     .Lcoe_diff_file
    ldr     r0, [r8, #0x34]         /* new DirClus */
    cmp     r0, r4
    bne     .Lcoe_diff_file
    ldr     r0, [r8, #0x38]         /* new FileNum */
    cmp     r0, r5
    bne     .Lcoe_diff_file

    /* Verify contiguous timestamp: |new_cue_start - old_cue_end| <= 1000 ms */
    ldr     r0, [r8, #0x48]         /* new CueStartTime */
    subs    r0, r0, r7
    it      lt
    rsblt   r0, r0, #0
    movw    r1, #1000
    cmp     r0, r1
    bhi     .Lcoe_diff_file

    /* === SAME CONTINUOUS FLAC STREAM! ZERO AUDIO INTERRUPTION! === */
    /* If Track N+1 is the last CUE track (CueEndTime == 0), set it to TotalTime */
    ldr     r0, [r8, #0x4C]
    cmp     r0, #0
    bne     .Lcoe_end_ok
    ldr     r2, [r9, #0x0C]         /* AudioPlayInfo */
    ldr     r0, [r2, #0x00]         /* TotalTime of whole FLAC */
    str     r0, [r8, #0x4C]
.Lcoe_end_ok:
    /* Save updated track index for resume-after-power-off */
    ldrh    r0, [r8, #0x02]
    strh    r0, [r11, #0x5A]        /* ADDR_CUR_FILE_SAVED */

    /* Clear any queued duplicate 0xF6 & release AudioDecode IRQ guard */
    movs    r0, #0xF6
    bl      FN_CLEAR_MSG
    movs    r0, #0
    str     r0, [r10, #0x04]        /* cue_updating = 0 */

    /* Refresh MusicWin UI (Title, Artist, Track N+1/Total, Progress Bar!) */
    ldr     r2, =ADDR_LAST_TICK_UI
    movs    r1, #2
    str     r1, [r2, #0x04]         /* UiState = 2 */
    ldr     r0, [r2, #0x38]         /* SysTick */
    str     r0, [r2, #0x00]         /* LastTickUI = SysTick */

    movs    r0, #0xFA
    bl      FN_SEND_MSG
    mov.w   r0, #0x110
    bl      FN_SEND_MSG
    movs    r0, #0x23
    bl      FN_SEND_MSG

    movs    r0, #0
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}

.Lcoe_diff_file:
    /* Next track is a different file (e.g. All Songs / Playlist crossed out of CUE):
     * Stop current track cleanly and start next track with 100% stock AudioStart! */
    movs    r0, #0
    str     r0, [r10, #0x04]        /* cue_updating = 0 */
    movs    r0, #1
    bl      FN_AUDIO_STOP
    movs    r0, #0xF6
    bl      FN_CLEAR_MSG
    movs    r0, #0
    str     r0, [r9, #0x08]         /* IsManualSkip = 0 */
    str     r0, [r9, #0x10]         /* stall offset = 0 */
    bl      FN_AUDIO_START
    mov.w   r0, #0x110
    bl      FN_SEND_MSG
    movs    r0, #0
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}

.Lcoe_stock_stop0:
    /* 100% stock V3.0.0 AudioStop(0) for all non-CUE / cross-SR / end-of-album! */
    movs    r0, #0
    str     r0, [r10, #0x00]
    str     r0, [r10, #0x04]
    bl      FN_AUDIO_STOP
    pop.w   {r4, r5, r6, r7, r8, r9, r10, r11, pc}
