import argparse
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from struct import pack, pack_into, unpack_from
import sys

from extract_echo import rockchip_crc32
from patch_echo_uac24 import STOCK_SHA256, STOCK_SHA256_V300, STOCK_SHA256_V310, build_image


MODULE_RECORD = 0x208 + 11 * 32
CODE_OFFSET = 0x7FBA0
CODE_BASE = 0x0307F938
CODE_SIZE = 2972
EXTENSION_BASE = CODE_BASE + CODE_SIZE
CONFIG_BASE = EXTENSION_BASE + 0x800
RELOCATED_OFFSET = 0x560BC
PADDING_END = 0x590BC
USB_STORAGE_CODE_END = 0x03081340
USB_CODE_OFFSET = 0x7EAA4
USB_CODE_BASE = 0x0307E8C0
MODULE9_RECORD = 0x208 + 9 * 32
UI_CODE_OFFSET = 0x817D4
UI_CODE_BASE = 0x03081340
UI_CODE_SIZE = 3320
UI_EXTENSION_BASE = UI_CODE_BASE + UI_CODE_SIZE
UI_CODE_LIMIT = 0x03084254

FORMATS = ((16, 48_000), (24, 48_000), (24, 96_000))
DIAGNOSTIC_FORMATS = ((16, 48_000), (24, 48_000), (16, 96_000), (24, 96_000))
CLOCK_TEST_FORMATS = DIAGNOSTIC_FORMATS[:3]
FORMATS_441_FS = CLOCK_TEST_FORMATS + ((16, 44_100), (24, 44_100), (16, 88_200))
CLOCK_RATES_441 = (44_100, 48_000, 88_200, 96_000, 176_400, 192_000)
CLOCK_RATES_5 = (44_100, 48_000, 88_200, 96_000, 192_000)
FORMATS_192 = DIAGNOSTIC_FORMATS + ((16, 192_000), (24, 192_000))
FORMATS_32 = FORMATS_192 + tuple((32, rate) for rate in (48_000, 96_000, 192_000))
DMA_BUFFER_192 = 0x03030000
PACKED_192_WRITER = 0x0307F95C
PACKED_192_WRITER_END = 0x0307F9A8
OPT_RX32 = 0x0307F95C
OPT_RX32_END = 0x0307F9A8
OPT_RX16 = 0x0307FC40
OPT_RX16_END = 0x0307FC78
OPT_RX24 = 0x0308035C
OPT_MEMSET_ZERO = 0x030803C8
OPT_SLOT3_END = 0x030803F0
PCM_VOLUME = 0x0307FD7C
PCM_VOLUME_END = 0x0307FDFA
HOST_VOLUME_SET = 0x0307F9A8
HOST_VOLUME_SET_END = 0x0307FA48
HOST_VOLUME_SETUP = 0x0307FB04
HOST_VOLUME_SETUP_END = 0x0307FBBE
STOCK_FS_CONFIG_OFFSET = 0x80744
STOCK_FS_CONFIG_ADDRESS = 0x03024B68
STOCK_FS_AUDIO_ENDPOINT = 0x5E


@dataclass(frozen=True)
class V3PatchMap:
    data0_off: int
    lcd_vtable: int
    freq_table: int
    fn_setsysfreq: int
    boost_slot: int
    boost_slot_end: int
    setsysfreq_guard_va: int
    fn_freq_enter: int
    fn_freq_exit: int
    fn_send_msg: int
    fn_clear_msg: int
    fn_mod40_read: int
    fn_mod_load: int
    fatfs_mode: int
    fatfs_cluster_base: int
    mod18_freq_enter: tuple
    mod18_freq_exit: tuple
    audiodecode_cue_stop: tuple
    fn_audio_start: int
    fn_audio_stop: int
    mod33_start_hook: tuple
    mod33_cue_seek: tuple
    mod33_eof_hook: tuple
    mod40_helper_va: int
    mod40_helper_limit: int
    mod40_sort_bl: tuple
    menu_base: int
    mod32_init_va: int
    mod32_act_va: int
    mod32_dead_limit: int
    mod32_init_hook: int
    mod32_init_cont: int
    mod32_init_done: int
    mod32_jt_base: int
    mod32_act_ret: int
    mod27_cover_hook: tuple
    mod27_lrc_hooks: tuple
    about_ver_offsets: tuple
    about_old_ver: str
    about_new_ver: str
    gapless_revision: int


@dataclass(frozen=True)
class FirmwareProfile:
    name: str
    stock_sha256: str
    revision_major: int
    code_delta: int
    ram_delta: int
    dma_ram_delta: int
    file_delta: int
    relocated_offset: int
    relocated_offset_ext: int
    padding_end: int
    ui_code_offset: int
    ui_code_base: int
    ui_code_size: int
    ui_code_limit: int
    ui_hooks: tuple
    ui_key_hook: tuple
    is_v300: bool
    fn_memset_zero: int
    fn_dma_is_busy: int
    fn_i2s_set_rate: int
    fn_dma_rearm: int
    fn_dac_i2c_write: int
    fn_dac_i2c_read: int
    fn_dac_set_rate: int
    fn_dac_set_filter: int
    fn_dac_set_gain: int
    fn_dac_set_volume: int
    fn_get_key: int
    fn_ui_draw_utf16_text: int
    fn_ui_draw_loc_text: int
    fn_ui_fill_rect: int
    fn_delay_10ms: int
    fn_pcm_expand_lj: int
    fn_audio_stop_helper: int
    fn_ui_check_flag: int
    v3: V3PatchMap = None

    def m10(self, v2_addr):
        return v2_addr + self.code_delta

    def m11(self, v2_addr):
        return v2_addr + self.code_delta

    def ram(self, v2_addr):
        return v2_addr + self.ram_delta

    def dma_ram(self, v2_addr):
        return v2_addr + self.dma_ram_delta

    def foff(self, v2_offset):
        return v2_offset + self.file_delta

    @property
    def code_offset(self):
        return self.foff(CODE_OFFSET)

    @property
    def code_base(self):
        return self.m11(CODE_BASE)

    @property
    def extension_base(self):
        return self.code_base + CODE_SIZE

    @property
    def config_base(self):
        return self.extension_base + 0x800

    @property
    def usb_storage_code_end(self):
        return self.m11(USB_STORAGE_CODE_END)

    @property
    def usb_code_offset(self):
        return self.foff(USB_CODE_OFFSET)

    @property
    def usb_code_base(self):
        return self.m10(USB_CODE_BASE)

    @property
    def ui_extension_base(self):
        return self.ui_code_base + self.ui_code_size

    @property
    def stock_fs_config_offset(self):
        return self.foff(STOCK_FS_CONFIG_OFFSET)

    @property
    def stock_fs_config_address(self):
        return self.ram(STOCK_FS_CONFIG_ADDRESS)

    @property
    def stock_dma_buffer(self):
        return self.dma_ram(0x0302DD88)

    @property
    def packed_192_writer(self):
        return self.m11(PACKED_192_WRITER)

    @property
    def packed_192_writer_end(self):
        return self.m11(PACKED_192_WRITER_END)

    @property
    def pcm_volume(self):
        return self.m11(PCM_VOLUME)

    @property
    def pcm_volume_end(self):
        return self.m11(PCM_VOLUME_END)

    @property
    def host_volume_set(self):
        return self.m11(HOST_VOLUME_SET)

    @property
    def host_volume_set_end(self):
        return self.m11(HOST_VOLUME_SET_END)

    @property
    def host_volume_setup(self):
        return self.m11(HOST_VOLUME_SETUP)

    @property
    def host_volume_setup_end(self):
        return self.m11(HOST_VOLUME_SETUP_END)

    def symbols(self):
        return {
            "__STATE__": self.ram(0x03024C78),
            "__CONFIGURED__": self.ram(0x03024935),
            "__STAGING__": self.dma_ram(0x0302ED88),
            "__STREAM__": self.dma_ram(0x0302F588),
            "__PACKET_SIZE__": self.ram(0x03024B5C),
            "__PCM_INFO__": self.ram(0x0302DCE8),
            "__PCM_WIDTH__": self.ram(0x0302DD84),
            "__HID_EP_IN__": self.ram(0x03024BE8),
            "__RING__": self.ram(0x03024CE8),
            "__USB_CLASS__": self.ram(0x03024C1C),
            "__DIAG_STRING__": self.ram(0x03024900),
            "__DMA_CH_CFG__": self.ram(0x03024C54),
            "__STOCK_VOL_DATA__": self.ram(0x03024B60),
            "__OUTPUT_ENABLE__": 0x0302235E,
            "__SYS_CFG__": 0x0302234C,
            "__SYS_TICK__": 0x03022330,
            "__LCD_CTX__": 0x030228D4,
            "__HDR_FG_PTR__": 0x030222E8,
            "__HDR_BG_PTR__": 0x030222EC,
            "__DRAW_TXT_FLAG__": 0x03022846,
            "__DISPLAY_CACHE__": 0x0302F700,
            "__DMA_COMPLETE_THUMB__": self.m11(0x0307FEDE) | 1,
            "__HOST_VOLUME_SET_END__": self.host_volume_set_end,
            "__HOST_VOLUME_SETUP__": self.host_volume_setup,
            "__HOST_VOLUME_SETUP_END__": self.host_volume_setup_end,
            "__PCM_VOLUME__": self.pcm_volume,
            "__PCM_VOLUME_END__": self.pcm_volume_end,
            "__OPT_RX32__": self.m11(OPT_RX32),
            "__OPT_RX32_END__": self.m11(OPT_RX32_END),
            "__OPT_RX16__": self.m11(OPT_RX16),
            "__OPT_RX16_END__": self.m11(OPT_RX16_END),
            "__OPT_RX24__": self.m11(OPT_RX24),
            "__OPT_MEMSET_ZERO__": self.m11(OPT_MEMSET_ZERO),
            "__OPT_SLOT3_END__": self.m11(OPT_SLOT3_END),
            "__RECOVERY_FIRST_END__": self.m11(0x0307FC78),
            "__RECOVERY_SECOND_START__": self.m11(0x0307FE72),
            "__FN_ARM_CURRENT_EP__": self.extension_base + 56,
            "__FN_STOCK_SETUP__": self.m11(0x0307FA48),
            "__FN_STOCK_RESET__": self.m11(0x0307FCA0),
            "__FN_STOCK_DISCONNECT__": self.m11(0x0307FCA8),
            "__FN_STOCK_EVENT__": self.m11(0x0307FBBE),
            "__FN_STOCK_RING_WRITE__": self.m11(0x0307FC3A),
            "__FN_WATCH_USB__": self.m11(0x0307FBD4),
            "__FN_STOCK_STOP_DMA__": self.m11(0x03080382),
            "__FN_STOCK_POLL_CONT__": self.m11(0x03080200),
            "__FN_RING_AVAIL__": self.m11(0x0307FE14),
            "__FN_STOCK_RESUME_DMA__": self.m11(0x030803F0),
            "__FN_STOCK_MONITOR__": self.m11(0x03080464),
            "__FN_CLOCK_SWITCH_RET__": self.m11(0x030800AC),
            "__FN_DMA_START_CONT__": self.m11(0x0308011A),
            "__FN_DMA_START_SKIP__": self.m11(0x03080148),
            "__FN_READ_RING__": self.m11(0x0307FE2E),
            "__FN_READ_RING_FALLBACK__": self.m11(0x0307FE32),
            "__FN_FILL_DMA_ENTRY__": self.m11(0x0307FE6E),
            "__FN_DMA_COMPLETE_CONT__": self.m11(0x0307FEE2),
            "__FN_IS_PLAYING__": self.m11(0x030802B8),
            "__FN_HID_SEND__": self.m11(0x0307FCB4),
            "__FN_KEY_RET__": self.m11(0x03080348),
            "__UI_SYNC_WBF__": self.ui_extension_base + 16,
            "__UI_VU_SAMPLER__": self.ui_extension_base + 20,
            "__UI_HID_PRESS__": self.ui_extension_base + 24,
            "__FN_USB_EP_ENABLE__": self.m10(0x0307EB00),
            "__FN_USB_EP0_SEND__": self.m10(0x0307EB72),
            "__FN_USB_EP0_XFER__": self.m10(0x0307EE00),
            "__FN_USB_EP0_STALL__": self.m10(0x0307EE3C),
            "__FN_USB_EP0_ACK__": self.m10(0x0307EEAE),
            "__FN_USB_EP0_GET_REQ__": self.m10(0x0307F236),
            "__FN_USB_OUT_TOKEN_RET__": self.m10(0x0307F72E),
            "__FN_MEMSET_ZERO__": self.fn_memset_zero,
            "__FN_DMA_IS_BUSY__": self.fn_dma_is_busy,
            "__FN_I2S_SET_RATE__": self.fn_i2s_set_rate,
            "__FN_DMA_REARM__": self.fn_dma_rearm,
            "__FN_DAC_I2C_WRITE__": self.fn_dac_i2c_write,
            "__FN_DAC_I2C_READ__": self.fn_dac_i2c_read,
            "__FN_DAC_SET_RATE__": self.fn_dac_set_rate,
            "__FN_DAC_SET_FILTER__": self.fn_dac_set_filter,
            "__FN_DAC_SET_GAIN__": self.fn_dac_set_gain,
            "__FN_DAC_SET_VOLUME__": self.fn_dac_set_volume,
            "__FN_GET_KEY__": self.fn_get_key,
            "__FN_UI_DRAW_UTF16_TEXT__": self.fn_ui_draw_utf16_text,
            "__FN_UI_DRAW_LOC_TEXT__": self.fn_ui_draw_loc_text,
            "__FN_UI_FILL_RECT__": self.fn_ui_fill_rect,
            "__FN_DELAY_10MS__": self.fn_delay_10ms,
            "__FN_PCM_EXPAND_LJ__": self.fn_pcm_expand_lj,
            "__FN_AUDIO_STOP_HELPER__": self.fn_audio_stop_helper,
            "__FN_UI_CHECK_FLAG__": self.fn_ui_check_flag,
        }


PROFILE_V200 = FirmwareProfile(
    name="V2.0.0",
    stock_sha256=STOCK_SHA256,
    revision_major=0x0200,
    code_delta=0,
    ram_delta=0,
    dma_ram_delta=0,
    file_delta=0,
    relocated_offset=RELOCATED_OFFSET,
    relocated_offset_ext=0x550BC,
    padding_end=PADDING_END,
    ui_code_offset=UI_CODE_OFFSET,
    ui_code_base=UI_CODE_BASE,
    ui_code_size=UI_CODE_SIZE,
    ui_code_limit=UI_CODE_LIMIT,
    ui_hooks=(
        (0x03081C1A, "e6f7affe", 0),
        (0x03081F3A, "e1f747ff", 4),
        (0x03081FB6, "fef77ff9", 8),
    ),
    ui_key_hook=(0x03081918, "e0f772fa", 12),
    is_v300=False,
    fn_memset_zero=0x0305531C,
    fn_dma_is_busy=0x03055EBC,
    fn_i2s_set_rate=0x030560A8,
    fn_dma_rearm=0x030602F6,
    fn_dac_i2c_write=0x03060F00,
    fn_dac_i2c_read=0x0306101C,
    fn_dac_set_rate=0x030610D2,
    fn_dac_set_filter=0x030611C8,
    fn_dac_set_gain=0x03061206,
    fn_dac_set_volume=0x0306138A,
    fn_get_key=0x03061E00,
    fn_ui_draw_utf16_text=0x03063152,
    fn_ui_draw_loc_text=0x03063DCC,
    fn_ui_fill_rect=0x03064238,
    fn_delay_10ms=0x03065A54,
    fn_pcm_expand_lj=0x0306613C,
    fn_audio_stop_helper=0x0306656E,
    fn_ui_check_flag=0x0306897C,
)

V300_PATCH_MAP = V3PatchMap(
    data0_off=0x5938C,
    lcd_vtable=0x03070E54,
    freq_table=0x0307B7D0,
    fn_setsysfreq=0x030688D8,
    boost_slot=0x03068A40,
    boost_slot_end=0x03068ABC,
    setsysfreq_guard_va=0x03068A9A,
    fn_freq_enter=0x03068ABC,
    fn_freq_exit=0x03068B08,
    fn_send_msg=0x03068C18,
    fn_clear_msg=0x03068C5A,
    fn_mod40_read=0x03068F04,
    fn_mod_load=0x03069264,
    fatfs_mode=0x0307BFD0,
    fatfs_cluster_base=0x0307BFDC,
    mod18_freq_enter=(0x030848E6, "e4f7e9f8"),
    mod18_freq_exit=(0x03084976, "e4f7c7f8"),
    audiodecode_cue_stop=(
        0x03066686,
        0x030666A2,
        "a7f80a90386a81003869eef72cfef62002f0bffa7d6141b0bde8f083",
    ),
    fn_audio_start=0x0308DAE8,
    fn_audio_stop=0x0308E9FE,
    mod33_start_hook=(0x0308DAFE, "fca0e1f712fa0420daf7d9ff07212220dbf7a9fb"),
    mod33_cue_seek=(0x0308D428, 0x0308D44C),
    mod33_eof_hook=(0x0308F8C4, "0020fff79af8"),
    mod40_helper_va=0x0307F14A,
    mod40_helper_limit=0x0307F1E6,
    mod40_sort_bl=(0x0307F2D2, "e9f717fe"),
    menu_base=0x75A824,
    mod32_init_va=0x030838F4,
    mod32_act_va=0x03083918,
    mod32_dead_limit=0x0308393A,
    mod32_init_hook=0x03080D48,
    mod32_init_cont=0x03080D4C,
    mod32_init_done=0x03080E70,
    mod32_jt_base=0x03082CE4,
    mod32_act_ret=0x030833B2,
    mod27_cover_hook=(0x03082366, 0x0308277C),
    mod27_lrc_hooks=((0x03081704, "08d0"), (0x03081FD4, "10d0"), (0x03082E2C, "08d0")),
    about_ver_offsets=(0x9D0AE, 0x9D0C6),
    about_old_ver="3.0.0\x00\x00",
    about_new_ver="3.0.29\x00",
    gapless_revision=0x0329,
)

V310_PATCH_MAP = V3PatchMap(
    data0_off=0x593B8,
    lcd_vtable=0x03070E80,
    freq_table=0x0307B7FC,
    fn_setsysfreq=0x03068904,
    boost_slot=0x03068A6C,
    boost_slot_end=0x03068AE8,
    setsysfreq_guard_va=0x03068AC6,
    fn_freq_enter=0x03068AE8,
    fn_freq_exit=0x03068B34,
    fn_send_msg=0x03068C44,
    fn_clear_msg=0x03068C86,
    fn_mod40_read=0x03068F30,
    fn_mod_load=0x03069290,
    fatfs_mode=0x0307BFFC,
    fatfs_cluster_base=0x0307C008,
    mod18_freq_enter=(0x0308486A, "e4f73df9"),
    mod18_freq_exit=(0x030848FA, "e4f71bf9"),
    audiodecode_cue_stop=(
        0x0306668A,
        0x030666A6,
        "a7f80a90386a81003869eef72afef62002f0d3fa7d6141b0bde8f083",
    ),
    fn_audio_start=0x0308D9B8,
    fn_audio_stop=0x0308E908,
    mod33_start_hook=(0x0308D9CE, "22a0e1f7c0fa0420dbf787f807212220dbf757fc"),
    mod33_cue_seek=(0x0308D3AC, 0x0308D3D0),
    mod33_eof_hook=(0x0308F7B4, "0020fff7a7f8"),
    mod40_helper_va=0x0307F2E4,
    mod40_helper_limit=0x0307F380,
    mod40_sort_bl=(0x0307F46C, "e9f760fd"),
    menu_base=0x75A868,
    mod32_init_va=0x03083920,
    mod32_act_va=0x03083944,
    mod32_dead_limit=0x03083966,
    mod32_init_hook=0x03080D74,
    mod32_init_cont=0x03080D78,
    mod32_init_done=0x03080E9C,
    mod32_jt_base=0x03082D10,
    mod32_act_ret=0x030833DE,
    mod27_cover_hook=(0x030822EE, 0x03082704),
    mod27_lrc_hooks=((0x0308168C, "08d0"), (0x03081F5C, "10d0"), (0x03082DB4, "08d0")),
    about_ver_offsets=(0x9D186, 0x9D19E),
    about_old_ver="3.1.0\x00\x00",
    about_new_ver="3.1.30\x00",
    gapless_revision=0x0330,
)

PROFILE_V300 = FirmwareProfile(
    name="V3.0.0",
    stock_sha256=STOCK_SHA256_V300,
    revision_major=0x0300,
    code_delta=0x2D0,
    ram_delta=4,
    dma_ram_delta=8,
    file_delta=0x814B8 - 0x7FBA0,
    relocated_offset=0x5638C,
    relocated_offset_ext=0x5538C,
    padding_end=0x5938C,
    ui_code_offset=0x830EC,
    ui_code_base=0x03081610,
    ui_code_size=4604,
    ui_code_limit=0x03084668,
    ui_hooks=(
        # Invalidate top-bar cache on both the new V3.0.0 UAC charging mode
        # overlay (flag 0x89) and the UAC volume overlay (flag 1).
        (0x030820E6, "e6f7c7fd", 0),
        (0x030822D0, "e6f7d2fc", 0),
        (0x030826A2, "e1f7ebfc", 4),
        (0x0308276E, "fdf70bff", 8),
    ),
    ui_key_hook=(0x03081C64, "e0f702fa", 12),
    is_v300=True,
    fn_memset_zero=0x030552EC,
    fn_dma_is_busy=0x03055E98,
    fn_i2s_set_rate=0x03056084,
    fn_dma_rearm=0x03060562,
    fn_dac_i2c_write=0x0306116C,
    fn_dac_i2c_read=0x03061288,
    fn_dac_set_rate=0x0306133E,
    fn_dac_set_filter=0x03061434,
    fn_dac_set_gain=0x03061472,
    fn_dac_set_volume=0x030615F6,
    fn_get_key=0x0306206C,
    fn_ui_draw_utf16_text=0x03063402,
    fn_ui_draw_loc_text=0x0306407C,
    fn_ui_fill_rect=0x030644E8,
    fn_delay_10ms=0x03065D48,
    fn_pcm_expand_lj=0x0306642A,
    fn_audio_stop_helper=0x03066866,
    fn_ui_check_flag=0x03068C78,
    v3=V300_PATCH_MAP,
)

PROFILE_V310 = FirmwareProfile(
    name="V3.1.0",
    stock_sha256=STOCK_SHA256_V310,
    revision_major=0x0300,
    code_delta=0x2FC,
    ram_delta=4,
    dma_ram_delta=8,
    file_delta=0x81638 - 0x7FBA0,
    relocated_offset=0x563B8,
    relocated_offset_ext=0x553B8,
    padding_end=0x593B8,
    ui_code_offset=0x8326C,
    ui_code_base=0x0308163C,
    ui_code_size=4604,
    ui_code_limit=0x030845EC,
    ui_hooks=(
        (0x03082112, "e6f7c7fd", 0),
        (0x030822FC, "e6f7d2fc", 0),
        (0x030826CE, "e1f7d5fc", 4),
        (0x0308279A, "fdf70bff", 8),
    ),
    ui_key_hook=(0x03081C90, "e0f7ecf9", 12),
    is_v300=True,
    fn_memset_zero=0x030552EC,
    fn_dma_is_busy=0x03055E98,
    fn_i2s_set_rate=0x03056084,
    fn_dma_rearm=0x03060562,
    fn_dac_i2c_write=0x0306116C,
    fn_dac_i2c_read=0x03061288,
    fn_dac_set_rate=0x0306133E,
    fn_dac_set_filter=0x03061434,
    fn_dac_set_gain=0x03061472,
    fn_dac_set_volume=0x030615F6,
    fn_get_key=0x0306206C,
    fn_ui_draw_utf16_text=0x03063402,
    fn_ui_draw_loc_text=0x0306407C,
    fn_ui_fill_rect=0x030644E8,
    fn_delay_10ms=0x03065D48,
    fn_pcm_expand_lj=0x0306642E,
    fn_audio_stop_helper=0x0306686A,
    fn_ui_check_flag=0x03068CA4,
    v3=V310_PATCH_MAP,
)

PROFILES = {
    PROFILE_V200.stock_sha256: PROFILE_V200,
    PROFILE_V300.stock_sha256: PROFILE_V300,
    PROFILE_V310.stock_sha256: PROFILE_V310,
}


def detect_profile(source):
    digest = hashlib.sha256(source).hexdigest()
    profile = PROFILES.get(digest)
    if profile is None:
        raise ValueError(f"Unsupported stock firmware SHA-256: {digest}")
    return profile


def apply_profile_symbols(text, profile):
    for name, value in profile.symbols().items():
        text = text.replace(name, f"0x{value:08x}")
    return text


def assemble(text, address):
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB

    compiled, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm(
        text, addr=address, as_bytes=True
    )
    if not compiled:
        raise ValueError(f"Empty assembly at 0x{address:08X}")
    return compiled


def assemble_diagnostics(text, address=EXTENSION_BASE):
    # Keystone can calculate numeric Thumb branch targets from an
    # intermediate layout when the full source shrinks or expands. Resolve
    # external branches at their final addresses instead.
    relocations = {}

    def reserve(match):
        marker = 0xE7F0D000 + len(relocations)
        relocations[pack("<I", marker)] = match.group(1), int(match.group(2), 16)
        return f".word 0x{marker:08x}"

    text = re.sub(
        r"(?m)^[ \t]*(bl|b\.w)[ \t]+(0x[0-9a-fA-F]+)[ \t]*$", reserve, text
    )
    compiled = bytearray(assemble(text, address))
    for marker, (operation, destination) in relocations.items():
        offset = compiled.find(marker)
        if offset == -1:  # An assembly conditional can remove this branch.
            continue
        if compiled.find(marker, offset + 4) != -1:
            raise ValueError("Duplicated external branch marker")
        branch = assemble(f"{operation} 0x{destination:08x}", address + offset)
        if len(branch) != 4:
            raise ValueError("Invalid Thumb branch width")
        compiled[offset:offset + 4] = branch
    return compiled


def mode_record(bits, frequency, endpoint, size=32):
    frame_size = bits // 8 * 2
    packet_size = unpack_from("<H", endpoint, 4)[0]
    record = pack("<IHBB", frequency, packet_size, frame_size, bits)
    if size == 8:
        return record
    if size == 16:
        endpoint = endpoint[:7]
    return (record + endpoint).ljust(size, b"\0")


def make_descriptors(previous, formats=FORMATS, record_size=32,
                     stock_fs_config_offset=STOCK_FS_CONFIG_OFFSET):
    original = previous[stock_fs_config_offset:stock_fs_config_offset + 144]
    config = bytearray(original[:0x43])
    table = bytearray(pack("<IHBB", 48_000, 0, 4, 16).ljust(record_size, b"\0"))
    for alternate, (bits, frequency) in enumerate(formats, start=1):
        frame_size = bits // 8 * 2
        packet_size = (frequency + 999) // 1000 * frame_size
        interface = bytearray(original[0x43:0x6E])
        interface[3] = alternate
        interface[0x15] = bits // 8
        interface[0x16] = bits
        interface[0x18:0x1b] = frequency.to_bytes(3, "little")
        pack_into("<H", interface, 0x1f, packet_size)
        endpoint = interface[0x1b:0x24]
        config.extend(interface)
        table.extend(mode_record(bits, frequency, endpoint, record_size))

    config.extend(original[0x6E:])
    pack_into("<H", config, 2, len(config))
    if len(config) > 512:
        raise ValueError("Configuration exceeds the USB control buffer")
    return config, table


def make_high_speed_descriptors(previous, revised=False, rate_192=False, pcm_32=False,
                                host_volume=False,
                                stock_fs_config_offset=STOCK_FS_CONFIG_OFFSET,
                                alt_24in32=False):
    config = bytearray(previous[stock_fs_config_offset:stock_fs_config_offset + 9])
    # IAD and AudioControl interface. The clock, USB input terminal and
    # headphone output terminal share entity IDs 4, 1 and 2 respectively.
    config.extend(bytes((8, 11, 0, 2, 1, 0, 0x20, 0)))
    config.extend(bytes((9, 4, 0, 0, 0, 1, 1, 0x20, 0)))
    control = bytearray((
        8, 0x24, 0x0A, 4, 3, 7, 0, 0,
        17, 0x24, 2, 1, 1, 1, 0, 4, 2, 3, 0, 0, 0, 0, 0, 0, 0,
    ))
    if host_volume:
        # Feature Unit 3 provides read/write mute and volume on the master
        # channel. Connect it between the USB input and headphone output.
        control.extend(pack("<5B3IB", 18, 0x24, 6, 3, 1, 0x0F, 0, 0, 0))
    control.extend(bytes((12, 0x24, 3, 2, 2, 3, 0, 3 if host_volume else 1, 4, 0, 0, 0)))
    config.extend(pack("<BBBHBHB", 9, 0x24, 1, 0x0200, 3, 9 + len(control), 0))
    config.extend(control)
    config.extend(bytes((9, 4, 1, 0, 0, 1, 2, 0x20, 0)))

    endpoints = {}
    packet_limits = [0]
    if alt_24in32:
        # Four clean, zero-duplicate, full-rate alternates (up to 192 kHz):
        # 1: 16-bit, 2: 24-bit packed, 3: 24-in-32, 4: 32-bit.
        alternates = [
            (2, 16, 192_000, 3, 1),
            (3, 24, 192_000, 2, 2),
            (4, 24, 192_000, 2, 1),
            (4, 32, 192_000, 2, 1),
        ]
    else:
        interval = 3 if revised else 1
        alternates = [
            (2, 16, 96_000, interval, 1),
            (3, 24, 96_000, interval, 1),
        ]
        if rate_192:
            # Keep the existing alternates for the lower rates. Packed 24-bit
            # needs a shorter interval at 192 kHz to fit the fixed RX FIFO.
            # One extra frame above the old 294-byte limit gives the host an
            # unambiguous smaller alternate to select for 48 and 96 kHz.
            alternates.extend(((2, 16, 192_000, 3, 1), (3, 24, 192_000, 2, 2)))
        if pcm_32:
            alternates.append((4, 32, 192_000, 2, 1))
    for alternate, (subslot_size, bits, ceiling, interval, padding_frames) in enumerate(alternates, start=1):
        transfers_per_second = 8_000 >> (interval - 1)
        packet_size = (ceiling // transfers_per_second + padding_frames) * 2 * subslot_size
        endpoint = pack("<BBBBHB", 7, 5, 2, 0x09, packet_size, interval)
        packet_limits.append(packet_size)
        endpoints.setdefault(bits, endpoint)
        config.extend(bytes((9, 4, 1, alternate, 1, 1, 2, 0x20, 0)))
        config.extend(bytes((16, 0x24, 1, 1, 0, 1, 1, 0, 0, 0, 2, 3, 0, 0, 0, 0)))
        config.extend(bytes((6, 0x24, 2, 1, subslot_size, bits)))
        config.extend(endpoint)
        config.extend(bytes((8, 0x25, 1, 0, 0, 0, 0, 0)))

    # Reuse the media-key report and keep its 2 ms polling period at HS.
    hid = bytearray(previous[stock_fs_config_offset + 0x6E:stock_fs_config_offset + 0x88])
    hid[4] = 1
    hid.pop()  # The stock interrupt endpoint has an extra padding byte.
    hid[-7] = 7
    hid[-1] = 5
    config.extend(hid)
    pack_into("<H", config, 2, len(config))
    if rate_192:
        # USB limits are indexed by host alternate, PCM setup by format.
        table = bytearray(pack("<IHBB", 48_000, 0, 4, 16))
        for bits, frequency in FORMATS_32 if pcm_32 else FORMATS_192:
            table.extend(pack("<IHBB", frequency, 0, bits // 4, bits))
        return config, table, packet_limits

    record_size = 16 if revised else 32
    table = bytearray(pack("<IHBB", 48_000, 0, 4, 16).ljust(record_size, b"\0"))
    for bits, frequency in DIAGNOSTIC_FORMATS:
        table.extend(mode_record(bits, frequency, endpoints[bits], record_size))
    return config, table, packet_limits


def build_multiformat(source, assembly, *, diagnostics=False, clock_test=False,
                      dma_test=False, high_speed=False, revised=False, recovery=False,
                      rate_192=False, packed_192=False, pcm_32=False, volume_keys=False,
                      host_volume=False, rate_441=False, stable=False, five_rates=False,
                      format_display=False, opt=False, features=False, smooth=False,
                      gapless=False):
    profile = detect_profile(source)
    image, _ = build_image(source, packed_usb=True, compute_crc=False)
    image_base, module_count = unpack_from("<II", image, 0x200)
    load_address, run_address, length = unpack_from("<III", image, MODULE_RECORD)
    if (
        module_count != 91
        or load_address != image_base + profile.code_offset - 0x200
        or run_address != profile.code_base
        or length != CODE_SIZE
    ):
        raise ValueError("Unexpected module 11 layout")

    if (smooth or gapless) and not profile.is_v300:
        raise ValueError("--high-speed-smooth / --high-speed-gapless target official V3.0.0 / V3.1.0 firmware only")
    smooth = smooth or gapless
    alt_24in32 = smooth
    features = features or smooth
    opt = opt or features
    format_display = format_display or opt
    five_rates = five_rates or format_display
    stable = stable or five_rates
    rate_441 = rate_441 or stable
    host_volume = host_volume or rate_441
    volume_keys = volume_keys or host_volume
    pcm_32 = pcm_32 or volume_keys
    packed_192 = packed_192 or pcm_32
    rate_192 = rate_192 or packed_192
    recovery = recovery or rate_192
    revised = revised or recovery
    high_speed = high_speed or revised
    dma_pipeline = dma_test or high_speed
    if rate_441:
        formats = FORMATS_441_FS
    elif clock_test or dma_pipeline:
        formats = CLOCK_TEST_FORMATS
    else:
        formats = DIAGNOSTIC_FORMATS if diagnostics else FORMATS
    telemetry = diagnostics or clock_test or dma_pipeline
    fs_record_size = 8 if rate_441 else 16 if revised else 32
    config, table = make_descriptors(
        image, formats, fs_record_size, profile.stock_fs_config_offset
    )
    extension_base = profile.extension_base
    config_base = profile.config_base
    if opt:
        config_base = profile.usb_storage_code_end
    elif rate_441:
        config_base = extension_base + 0xBA0
    elif recovery:
        config_base = extension_base + 0xBE0
    elif revised:
        config_base = extension_base + 0xBC0
    elif high_speed:
        config_base = extension_base + 0xA00
    config_alignment = 4 if recovery else 64
    format_table = config_base + ((len(config) + config_alignment - 1) & -config_alignment)
    config_hs_base = config_base
    format_hs_table = format_table
    hs_packet_limits = []
    if high_speed:
        config_hs, table_hs, hs_packet_limits = make_high_speed_descriptors(
            image, revised, rate_192, pcm_32, host_volume, profile.stock_fs_config_offset,
            alt_24in32=alt_24in32,
        )
        config_hs_base = format_table if rate_441 else format_table + len(table)
        hs_alignment = 4 if recovery else 32
        format_hs_table = config_hs_base + ((len(config_hs) + hs_alignment - 1) & -hs_alignment)
    clock_rates_address = 0
    hs_packet_limits_address = 0
    clock_rates = CLOCK_RATES_5 if five_rates else CLOCK_RATES_441
    stock_fs_data = b""
    if rate_441:
        # Pack the compact 8-byte FS mode table, the UAC2 clock rates, and
        # the HS packet-limit table into the unused stock FS descriptor slot.
        format_table = profile.stock_fs_config_address
        clock_rates_address = format_table + len(table)
        hs_packet_limits_address = clock_rates_address + len(clock_rates) * 4
        stock_fs_data = (
            bytes(table)
            + pack(f"<{len(clock_rates)}I", *clock_rates)
            + pack(f"<{len(hs_packet_limits)}H", *hs_packet_limits)
        )
        if len(stock_fs_data) > STOCK_FS_AUDIO_ENDPOINT:
            raise ValueError("44.1 kHz tables overlap the stock audio endpoint")
        format_hs_table = profile.stock_fs_config_address
    elif pcm_32:
        # Both configuration pointers are redirected. The legacy setup
        # routine can still reference the original audio and HID endpoints.
        if len(table_hs) > STOCK_FS_AUDIO_ENDPOINT:
            raise ValueError("PCM table overlaps the stock audio endpoint")
        format_hs_table = profile.stock_fs_config_address
        stock_fs_data = bytes(table_hs)
    assembly = apply_profile_symbols(assembly, profile)
    assembly = (
        assembly.replace("__MODE_TABLE__", f"0x{format_table:08x}")
        .replace("__HS_MODE_TABLE__", f"0x{format_hs_table:08x}")
        .replace("__MAX_ALTERNATE__", str(len(formats)))
        .replace("__DIAGNOSTICS__", str(int(telemetry)))
        .replace("__CLOCK_FIX__", str(int(clock_test)))
        .replace("__HIGH_SPEED__", str(int(high_speed)))
        .replace("__DMA_PIPELINE__", str(int(dma_pipeline)))
        .replace("__REVISED__", str(int(revised)))
        .replace("__RECOVERY__", str(int(recovery)))
        .replace("__RATE_192__", str(int(rate_192)))
        .replace("__PACKED_192__", str(int(packed_192)))
        .replace("__PCM_32__", str(int(pcm_32)))
        .replace("__HOST_VOLUME__", str(int(host_volume)))
        .replace("__RATE_441__", str(int(rate_441)))
        .replace("__STABLE_AUDIO__", str(int(stable)))
        .replace("__OPT_AUDIO__", str(int(opt)))
        .replace("__FEATURES__", str(int(features)))
        .replace("__ALT_24IN32__", str(int(alt_24in32)))
        .replace("__CLOCK_RATES__", f"0x{clock_rates_address:08x}")
        .replace("__HS_PACKET_LIMITS_ADDR__", f"0x{hs_packet_limits_address:08x}")
        .replace("__CLOCK_RATE_COUNT__", str(len(clock_rates)))
        .replace("__PACKED_192_WRITER__", f"0x{profile.packed_192_writer:08x}")
        .replace("__HS_PACKET_LIMITS__", ", ".join(map(str, hs_packet_limits)))
        .replace("__DMA_BUFFER__", hex(DMA_BUFFER_192 if rate_192 else profile.stock_dma_buffer))
        .replace("__DMA_HALF_SHIFT__", "12" if rate_192 else "11")
        .replace("__MODE_SHIFT__", "3" if rate_441 else "4" if revised else "5")
    )
    if rate_441:
        pool_names = "STREAM|STATE|USB_CLASS|USB|PCM_INFO|CLOCK_RATES"
        if stable:
            pool_names += "|DMA_BUFFER|RING|STAGING|FIFO2|MODES|PACKET_SIZE|DIAG_STRING|DETAIL_STRING"
        if opt:
            pool_names += "|OUTPUT_ENABLE"
        if features:
            pool_names += "|DISPLAY_CACHE|SYS_TICK"
        assembly = re.sub(
            rf"\b(ldr(?:eq|ne|hs|lo)?)\s+(r\d+|ip),\s*=({pool_names})\b",
            lambda m: f"{m.group(1)} {m.group(2)}, pool_{m.group(3).lower()}"
            if stable and m.group(1) == "ldr" and m.group(2) != "ip"
            else f"{m.group(1)}.w {m.group(2)}, pool_{m.group(3).lower()}",
            assembly,
        )
    extension = (
        assemble_diagnostics(assembly, extension_base)
        if telemetry
        else assemble(assembly, extension_base)
    )
    if len(extension) > config_base - extension_base:
        raise ValueError("UAC extension overlaps its USB descriptor")
    overlay = bytearray(image[profile.code_offset:profile.code_offset + CODE_SIZE])

    def hook(address, size, target, call=False):
        operation = "bl" if call else "b.w"
        branch = assemble(f"{operation} 0x{target:08x}", address)
        if len(branch) != 4 or size < 4 or size % 2:
            raise ValueError(f"Bad hook span at 0x{address:08X}")
        p = address - profile.code_base
        overlay[p:p + size] = branch + b"\x00\xbf" * ((size - 4) // 2)

    # Entry slots emitted by uac_multiformat.S, each exactly four bytes.
    hook(profile.m11(0x030801FC), 4, extension_base + 16)
    hook(profile.m11(0x03080460), 4, extension_base + 20)
    hook(profile.m11(0x0307FF76), 0x18, extension_base + 24, call=True)
    hook(profile.m11(0x03080358), 0x14, extension_base + 28)
    hook(profile.m11(0x03080116), 4, extension_base + 32)
    hook(profile.m11(0x0307FE6E), 4, extension_base + 36)
    if clock_test:
        hook(profile.m11(0x030800A6), 6, extension_base + 40)
    if dma_pipeline:
        hook(profile.m11(0x0307FEDE), 4, extension_base + 40)
        hook(profile.m11(0x03080408), 4, extension_base + 44, call=True)
    if revised:
        hook(profile.m11(0x0307FE2E), 4, extension_base + 48)
    if rate_192:
        bss, bss_size = unpack_from("<2I", image, MODULE_RECORD + 24)
        if not bss <= DMA_BUFFER_192 < DMA_BUFFER_192 + 0x2000 <= bss + bss_size:
            raise ValueError("192 kHz DMA buffers exceed module 11 BSS")
        widen_dma_buffers(overlay, profile)
    if volume_keys:
        enable_high_speed_buttons(overlay, profile)
    if packed_192 and not opt:
        writer_source = Path(__file__).with_name("uac_packed192.S").read_text(encoding="utf-8")
        writer = assemble(writer_source, profile.packed_192_writer)
        if len(writer) > profile.packed_192_writer_end - profile.packed_192_writer:
            raise ValueError("Packed PCM writer overlaps live module 11 code")
        # The revised OUT callback and recovery code replace every caller
        # of the stock ring writer in this overlay.
        start = profile.packed_192_writer - profile.code_base
        overlay[start:start + len(writer)] = writer
    if host_volume:
        install_host_volume(overlay, profile, stable=stable, opt=opt)
    elif pcm_32:
        volume_source = Path(__file__).with_name("uac_volume32.S").read_text(encoding="utf-8")
        volume_source = apply_profile_symbols(volume_source, profile)
        volume = assemble(volume_source, profile.pcm_volume)
        if len(volume) > profile.pcm_volume_end - profile.pcm_volume:
            raise ValueError("PCM volume routine overlaps live module 11 code")
        start = profile.pcm_volume - profile.code_base
        overlay[start:start + len(volume)] = volume
    if stable:
        install_stable_audio(overlay, hook, profile, features=features)
    if features:
        # Replace stock back-to-back HID press+release (which stomped EP3 IN
        # FIFO before host poll) with non-blocking timed press + 30 ms release.
        for v2_addr in (0x03080304, 0x03080312, 0x03080320):
            address = profile.m11(v2_addr)
            expected = assemble(f"bl 0x{profile.m11(0x0307FCB4):08x}", address)
            offset = address - profile.code_base
            if overlay[offset:offset + 4] != expected:
                raise ValueError(f"Unexpected HID send call at 0x{address:08X}")
            hook(address, 12, profile.ui_extension_base + 24)
    if recovery:
        recovery_source = Path(__file__).with_name("uac_recovery.S").read_text(encoding="utf-8")
        recovery_source = apply_profile_symbols(recovery_source, profile)
        recovery_start = profile.m11(0x0307FBD4)
        recovery_code = assemble_diagnostics(recovery_source, recovery_start)
        second_offset = 0x0307FE72 - 0x0307FBD4
        if len(recovery_code) > second_offset + 0x6C:
            raise ValueError("Recovery code overlaps the original DMA callback")
        # Both overwritten blocks are unreachable stock receive/fill bodies.
        # Their live dispatch entries are redirected to the extension above.
        first_start = recovery_start - profile.code_base
        second_start = profile.m11(0x0307FE72) - profile.code_base
        second_body = recovery_code[second_offset:]
        overlay[first_start:first_start + 0xA4] = recovery_code[:0xA4]
        overlay[second_start:second_start + len(second_body)] = second_body
    if opt:
        install_opt_helpers(overlay, profile)

    overlay.extend(extension)
    if opt:
        overlay.extend(bytes(-len(overlay) % 4))
    else:
        overlay.extend(bytes(config_base - profile.code_base - len(overlay)))
        overlay.extend(config)
        if rate_441:
            overlay.extend(bytes(config_hs_base - profile.code_base - len(overlay)))
            overlay.extend(config_hs)
        else:
            overlay.extend(bytes(format_table - profile.code_base - len(overlay)))
            overlay.extend(table)
            if high_speed:
                overlay.extend(config_hs)
            if high_speed and not pcm_32:
                overlay.extend(bytes(format_hs_table - profile.code_base - len(overlay)))
                overlay.extend(table_hs)
        if host_volume:
            # Keep the load size word-aligned after adding the 18-byte descriptor.
            overlay.extend(bytes(-len(overlay) % 4))

    # The firmware's two USB modes load module 11 or 12 in isolation.
    # Keep all original entry addresses and bound the extended UAC code
    # to the end of the USB storage overlay. The storage record is unchanged.
    if profile.code_base + len(overlay) > profile.usb_storage_code_end:
        raise ValueError("UAC extension exceeds the USB overlay range")
    reloc_offset = profile.relocated_offset_ext if features else profile.relocated_offset
    end = reloc_offset + len(overlay)
    if end > profile.padding_end or any(image[reloc_offset:end]):
        raise ValueError("Module 11 relocation requires zero padding")

    image[reloc_offset:end] = overlay
    pack_into("<III", image, MODULE_RECORD,
              image_base + reloc_offset - 0x200, profile.code_base, len(overlay))

    if smooth:
        install_v3_smooth(image, profile, gapless=gapless)
    if format_display:
        if opt:
            fs_aligned = bytes(config) + bytes(-len(config) % 4)
            hs_aligned = bytes(config_hs) + bytes(-len(config_hs) % 4)
            extra_base = install_format_display(
                image, image_base, end, profile,
                extra_data=fs_aligned + hs_aligned, features=features,
            )
            config_base = extra_base
            config_hs_base = extra_base + len(fs_aligned)
        else:
            install_format_display(image, image_base, end, profile)
    if gapless:
        install_v3_gapless(image, image_base, profile)

    # Module 11 USB context: configuration length and FS/HS pointers.
    pack_into("<III", image, profile.foff(0x80804), len(config), config_hs_base, config_base)
    pack_into("<II", image, profile.foff(0x80810), extension_base | 1, (extension_base + 8) | 1)
    pack_into("<II", image, profile.foff(0x8081C), (extension_base + 12) | 1, (extension_base + 4) | 1)
    if stock_fs_data:
        off = profile.stock_fs_config_offset
        image[off:off + len(stock_fs_data)] = stock_fs_data
    rev_base = profile.revision_major
    revision = rev_base + 0x01
    if high_speed:
        enable_high_speed(image, profile, extension_base + 52 if revised else None)
        revision = rev_base + 0x05
        if revised:
            revision = rev_base + 0x06
        if recovery:
            revision = rev_base + 0x07
        if rate_192:
            revision = rev_base + 0x08
        if packed_192:
            revision = rev_base + 0x09
        if pcm_32:
            revision = rev_base + 0x10
        if volume_keys:
            revision = rev_base + 0x11
        if host_volume:
            revision = rev_base + 0x12
        if rate_441:
            revision = rev_base + 0x13
        if stable:
            revision = rev_base + 0x14
        if five_rates:
            revision = rev_base + 0x15
        if format_display:
            revision = rev_base + 0x16
        if opt:
            revision = rev_base + 0x17
        if features:
            revision = rev_base + 0x18
        if smooth:
            revision = rev_base + 0x20
        if gapless:
            revision = profile.v3.gapless_revision
    elif dma_test:
        revision = rev_base + 0x04
    elif clock_test:
        revision = rev_base + 0x03
    elif diagnostics:
        # The four-alternate configuration has a 16-bit length. The stock
        # descriptor reader uses just its low byte.
        address = profile.m10(0x0307F7EC)
        offset = profile.usb_code_offset + (address - profile.usb_code_base)
        old = assemble("ldrb r0, [r7, #0xc]", address)
        new = assemble("ldrh r0, [r7, #0xc]", address)
        if len(old) != 2 or len(new) != 2 or image[offset:offset + 2] != old:
            raise ValueError("Unexpected configuration-length instruction")
        image[offset:offset + 2] = new
        revision = rev_base + 0x02
    elif len(config) > 255:
        raise ValueError("The stock Rockchip descriptor reader uses an 8-bit length")
    pack_into("<H", image, profile.foff(0x8084C), revision)

    crc = rockchip_crc32(memoryview(image)[:-4])
    pack_into("<I", image, len(image) - 4, crc)
    return image, crc


def enable_high_speed_buttons(overlay, profile=PROFILE_V200):
    # The stock event sets STATE+4 on speed 2 (FS). The key handler needs
    # this flag before it will apply a change to the DAC's local volume.
    # USB enumeration supplies speed 3 at HS; both 2 and 3 shift to 1.
    address = profile.m11(0x0307FC82)
    event = "cmp r4, #0x10\nitte eq\n"
    leave = "\npopne.w {r4, r5, r6, r7, r8, pc}"
    original = assemble(event + "uxtbeq r0, r5\ncmpeq r0, #2" + leave, address)
    updated = assemble(event + "lsreq r0, r5, #1\ncmpeq r0, #1" + leave, address)
    start = address - profile.code_base
    end = start + len(original)
    if len(updated) != len(original) or overlay[start:end] != original:
        raise ValueError("Unexpected USB DAC button connection check")
    overlay[start:end] = updated


def install_host_volume(overlay, profile=PROFILE_V200, *, stable=False, opt=False):
    # The stock callbacks at these entries implement UAC1 class requests,
    # receive their SET payload, and scale the outgoing PCM respectively.
    # Keep their callers and dispatch addresses while replacing the bodies.
    sections = (
        (profile.host_volume_set, profile.host_volume_set_end, "set_complete"),
        (profile.host_volume_setup, profile.host_volume_setup_end, "class_setup"),
        (profile.pcm_volume, profile.pcm_volume_end, "scale_volume"),
    )
    source = Path(__file__).with_name("uac_host_volume.S").read_text(encoding="utf-8")
    assembly = apply_profile_symbols(source, profile)
    assembly = (
        assembly.replace("__SET_COMPLETE__", hex(profile.host_volume_set))
        .replace("__STABLE_AUDIO__", str(int(stable)))
        .replace("__OPT_AUDIO__", str(int(opt)))
    )
    start = sections[0][0]
    code = assemble_diagnostics(assembly, start)
    if len(code) != profile.pcm_volume_end - start:
        raise ValueError("Unexpected host volume section layout")
    for index, (address, end, label) in enumerate(sections):
        first = address - start
        last = end - start
        following = sections[index + 1][0] - start if index + 1 < len(sections) else len(code)
        # The .org directives leave zeroes between the three bodies.
        if any(code[last:following]):
            raise ValueError(f"Host volume {label} overlaps live module 11 code")
        overlay[address - profile.code_base:end - profile.code_base] = code[first:last]


def install_opt_helpers(overlay, profile=PROFILE_V200):
    # Place direct FIFO2->RING writers and word-aligned fast_memset_zero in
    # verified dead stock module 11 slots, and redirect stock memset calls.
    sections = (
        (profile.m11(OPT_RX32), profile.m11(OPT_RX32_END), "rx_direct_32"),
        (profile.m11(OPT_RX16), profile.m11(OPT_RX16_END), "rx_direct_16"),
        (profile.m11(OPT_RX24), profile.m11(OPT_SLOT3_END), "rx_direct_24+memset0"),
    )
    # Confirm watch_usb left the trailing 56 bytes of recovery_1 zeroed.
    rx16_start = profile.m11(OPT_RX16) - profile.code_base
    rx16_end = profile.m11(OPT_RX16_END) - profile.code_base
    if any(overlay[rx16_start:rx16_end]):
        raise ValueError("watch_usb overlaps rx_direct_16 slot")

    source = Path(__file__).with_name("uac_opt_helpers.S").read_text(encoding="utf-8")
    assembly = apply_profile_symbols(source, profile)
    start = sections[0][0]
    code = assemble_diagnostics(assembly, start)
    if len(code) != profile.m11(OPT_SLOT3_END) - start:
        raise ValueError("Unexpected opt helpers section layout")
    for index, (address, end, label) in enumerate(sections):
        first = address - start
        last = end - start
        following = sections[index + 1][0] - start if index + 1 < len(sections) else len(code)
        if any(code[last:following]):
            raise ValueError(f"Opt helper {label} overlaps live module 11 code")
        overlay[address - profile.code_base:end - profile.code_base] = code[first:last]

    # Redirect stock module 11 zero-clears (all 8-byte aligned multiples of 0x800).
    fast_zero = profile.m11(OPT_MEMSET_ZERO)
    for v2_addr in (0x0307FF72, 0x030800F0, 0x03080424):
        address = profile.m11(v2_addr)
        old = assemble(f"bl 0x{profile.fn_memset_zero:08x}", address)
        new = assemble(f"bl 0x{fast_zero:08x}", address)
        offset = address - profile.code_base
        if len(old) != 4 or len(new) != 4 or overlay[offset:offset + 4] != old:
            raise ValueError(f"Unexpected stock memset call at 0x{address:08X}")
        overlay[offset:offset + 4] = new


def install_stable_audio(overlay, hook, profile=PROFILE_V200, *, features=False):
    # 1. Verify build_image already widened the DMA silence clear shift to
    #    4 bytes/word on both initial startup and underrun resume.
    for v2_addr in (0x030800EE, 0x03080422):
        address = profile.m11(v2_addr)
        expected = assemble("lsls r1, r1, #2", address)
        offset = address - profile.code_base
        if len(expected) != 2 or overlay[offset:offset + 2] != expected:
            raise ValueError(f"Unexpected DMA silence clear shift at 0x{address:08X}")

    # 2. Match the stock local player's rate-switch order: mute both CS43198
    #    DACs, lock the new PLL/I2S clock first, clear any transient I2C error
    #    flags, then configure the DAC sample rate and allow a 10 ms settle.
    #    This body occupies the unreachable stock monitor_audio function.
    clock_slot = profile.m11(0x03080464)
    clock_slot_end = profile.m11(0x030804A4)
    settle = "bl   __UI_SYNC_WBF__" if features else "movs r0, #1\n        bl   __FN_DELAY_10MS__"
    clock_asm = apply_profile_symbols(
        f"""
        .syntax unified
        .cpu cortex-m3
        .thumb
        movs r0, #0
        bl   __FN_DAC_SET_VOLUME__
        ldr  r5, =__PCM_INFO__
        movs r0, #0x17
        strd r6, r0, [sp]
        str  r6, [sp, #8]
        movs r2, #1
        movs r1, #2
        mov  r0, r2
        ldr  r3, [r5, #8]
        bl   __FN_I2S_SET_RATE__
        ldr  r0, =0x03004119
        strb r6, [r0, #1]
        strb r6, [r0, #2]
        ldr  r0, [r5, #8]
        bl   __FN_DAC_SET_RATE__
        {settle}
        b.w  __FN_CLOCK_SWITCH_RET__
        .ltorg
        """,
        profile,
    )
    clock_code = assemble_diagnostics(clock_asm, clock_slot)
    if len(clock_code) > clock_slot_end - clock_slot:
        raise ValueError("Audio clock switch routine exceeds dead monitor_audio slot")
    start = clock_slot - profile.code_base
    overlay[start:start + len(clock_code)] = clock_code
    hook(profile.m11(0x03080088), 0x030800AC - 0x03080088, clock_slot)


def widen_dma_buffers(overlay, profile=PROFILE_V200):
    def replace(address, old, new):
        offset = address - profile.code_base
        if len(old) != len(new) or overlay[offset:offset + len(old)] != old:
            raise ValueError(f"Unexpected DMA instruction or literal at 0x{address:08X}")
        overlay[offset:offset + len(old)] = new

    # The module 11 BSS has room for two aligned 4 KiB halves after staging
    # and diagnostics. Startup, underrun recovery and the legacy DMA callback
    # must address the same halves as the extension.
    for v2_addr in (0x03080164, 0x030804C0):
        replace(profile.m11(v2_addr), pack("<I", profile.stock_dma_buffer), pack("<I", DMA_BUFFER_192))
    for v2_addr in (0x0307FEF4, 0x030800E0, 0x03080414):
        address = profile.m11(v2_addr)
        replace(address, assemble("add.w r0, r1, r0, lsl #11", address),
                assemble("add.w r0, r1, r0, lsl #12", address))
    for v2_addr in (0x0307FF48, 0x0307FF6C):
        address = profile.m11(v2_addr)
        replace(address, assemble("mov.w r1, #0x1000", address),
                assemble("mov.w r1, #0x2000", address))


def install_format_display(image, image_base, mod11_end_offset, profile=PROFILE_V200,
                           extra_data=b"", features=False):
    load_address, run_address, length = unpack_from("<III", image, MODULE9_RECORD)
    if (
        load_address != image_base + profile.ui_code_offset - 0x200
        or run_address != profile.ui_code_base
        or length != profile.ui_code_size
    ):
        raise ValueError("Unexpected module 9 layout")

    ui_overlay = bytearray(image[profile.ui_code_offset:profile.ui_code_offset + profile.ui_code_size])
    ui_source = Path(__file__).with_name("uac_format_display.S").read_text(encoding="utf-8")
    ui_source = apply_profile_symbols(ui_source, profile)
    ui_source = (
        ui_source.replace("__FEATURES__", str(int(features)))
        .replace("__IS_V300__", str(int(profile.is_v300)))
    )
    ui_extension_base = profile.ui_extension_base
    ui_extension = assemble_diagnostics(ui_source, ui_extension_base)

    hooks = profile.ui_hooks + ((profile.ui_key_hook,) if features else ())
    for address, expected_hex, slot_offset in hooks:
        offset = address - profile.ui_code_base
        expected = bytes.fromhex(expected_hex)
        if ui_overlay[offset:offset + 4] != expected:
            raise ValueError(f"Unexpected module 9 instruction at 0x{address:08X}")
        branch = assemble(f"bl 0x{ui_extension_base + slot_offset:08x}", address)
        if len(branch) != 4:
            raise ValueError(f"Invalid Thumb branch at 0x{address:08X}")
        ui_overlay[offset:offset + 4] = branch

    ui_overlay.extend(ui_extension)
    ui_overlay.extend(bytes(-len(ui_overlay) % 4))
    extra_base = profile.ui_code_base + len(ui_overlay)
    if extra_data:
        ui_overlay.extend(extra_data)
        ui_overlay.extend(bytes(-len(ui_overlay) % 4))
    if profile.ui_code_base + len(ui_overlay) > profile.ui_code_limit:
        raise ValueError("Module 9 format-display extension exceeds safe RAM limit")

    mod9_offset = (mod11_end_offset + 3) & ~3
    mod9_end = mod9_offset + len(ui_overlay)
    if mod9_end > profile.padding_end or any(image[mod9_offset:mod9_end]):
        raise ValueError("Module 9 relocation requires zero padding")

    image[mod9_offset:mod9_end] = ui_overlay
    pack_into(
        "<III",
        image,
        MODULE9_RECORD,
        image_base + mod9_offset - 0x200,
        profile.ui_code_base,
        len(ui_overlay),
    )
    return extra_base


def install_v3_smooth(image, profile=PROFILE_V300, *, gapless=False):
    if not profile.is_v300 or profile.v3 is None:
        raise ValueError("install_v3_smooth requires V3.0.0 / V3.1.0 profile")
    v3 = profile.v3
    mod0_off = 0x297CC
    mod0_base = 0x03050000
    data0_off = v3.data0_off
    data0_base = 0x03004000

    def patch_m0(va, expected, replacement):
        off = mod0_off + (va - mod0_base)
        if len(expected) != len(replacement) or bytes(image[off:off + len(expected)]) != expected:
            raise ValueError(f"Unexpected V3 module 0 bytes at 0x{va:08X}")
        image[off:off + len(replacement)] = replacement

    # A. Double KeyScan SysTick polling (20 ms -> 10 ms, effective 25 Hz -> 50 Hz),
    #    tune long-press to ~440 ms (0x16), double repeat rate (80 ms / 12.5 Hz),
    #    and double the power-off hold counter (0x33 -> 0x66) to preserve ~2 s hold.
    timer_off = data0_off + (0x030046E0 - data0_base)
    if unpack_from("<I", image, timer_off)[0] != 2:
        raise ValueError("Unexpected V3 KeyScan timer period")
    pack_into("<I", image, timer_off, 1)

    patch_m0(0x03061F50, bytes.fromhex("1428"), bytes.fromhex("1628"))
    patch_m0(0x03061FAA, bytes.fromhex("a0f11402"), bytes.fromhex("a0f11602"))
    patch_m0(0x03061FE4, bytes.fromhex("1428"), bytes.fromhex("1628"))
    patch_m0(0x03061FC0, bytes.fromhex("33383128"), bytes.fromhex("66386228"))

    # B. Keep unused FREQ module 12 (200 MHz ARM / 150 MHz AHB) untouched with
    #    its stock PLL/PCLK divider fields (w5=w6=300M); ui_input_boost_hook
    #    gates boost on battery-only (VBUS=0, USB/UAC inactive, screen ON).
    freq12_off = mod0_off + (v3.freq_table + 12 * 28 - mod0_base)
    expected_freq12 = (12, 200_000_000, 150_000_000, 150_000_000, 75_000_000, 300_000_000, 300_000_000)
    if unpack_from("<7I", image, freq12_off) != expected_freq12:
        raise ValueError("Unexpected V3 FREQ table entry 12")

    # Fix stock V3 FB_SetWindow y2 clamp copy-paste bug (0x1e0 -> 0xa3) so
    # win_y2 / dirty_max_y can never exceed physical panel height 162 (0xa2).
    patch_m0(0x0306547E, bytes.fromhex("b3f5f07f"), bytes.fromhex("b3f1a30f"))

    # Assemble single-window UI_FILL_RECT / FB_FillRect (D) and interactive CPU boost (B).
    sections = (
        (0x030644E8, 0x03064532, "ui_fill_rect_fast"),
        (0x03065A00, 0x03065A42, "fb_fill_fg_fast"),
        (0x03065A42, 0x03065A80, "fb_fill_18a5_fast"),
        (v3.boost_slot, v3.boost_slot_end, "ui_input_boost_hook"),
    )
    source = Path(__file__).with_name("ui_smooth_v3.S").read_text(encoding="utf-8")
    if gapless:
        # Compact ui_input_boost_hook (sharing 0x03022000 base & literal pool)
        # to include BOTH the AudioDmaRun live-DMA guard AND the global SetSysFreq
        # guard right inside the existing 124 B dead slot!
        boost_idx = source.index("ui_input_boost_hook:")
        boost_end = source.index(".org __BOOST_SLOT_END__")
        compact_boost = (
            "ui_input_boost_hook:\n"
            "    push {r4, r5, lr}\n"
            "    ldr  r4, [sb]\n"
            "    ldr  r5, L_ram_base\n"
            "    ldr  r2, [r5, #0xDF8]\n"
            "    lsls r0, r2, #27\n"
            "    lsrs r0, r0, #30\n"
            "    bne  boost_ret\n"
            "    ldr  r0, L_usb_reg\n"
            "    ldr  r0, [r0]\n"
            "    lsls r0, r0, #30\n"
            "    bmi  boost_off\n"
            "    ldr  r0, [r5, #0xA30]\n"
            "    cbnz r0, boost_ret\n"
            "    ldrb.w r0, [r5, #0x9EC]\n"
            "    cbnz r0, boost_off\n"
            "    ldrb.w r0, [r5, #0x2AC]\n"
            "    lsrs r0, r0, #1\n"
            "    bcs  boost_on\n"
            "    ldr  r1, [r6, #0x5c]\n"
            "    subs r0, r4, r1\n"
            "    cmp  r0, #100\n"
            "    bhs  boost_off\n"
            "boost_on:\n"
            "    lsls r0, r2, #19\n"
            "    bmi  boost_ret\n"
            "    ldr  r0, L_freq_tbl\n"
            "    ldr  r0, [r0]\n"
            "    cmp.w r0, #0x0ac00000\n"
            "    bhs  boost_ret\n"
            "    movs r0, #12\n"
            f"    bl   0x{v3.fn_freq_enter:08x}\n"
            "    b    boost_ret\n"
            "boost_off:\n"
            "    lsls r0, r2, #19\n"
            "    bpl  boost_ret\n"
            "    movs r0, #12\n"
            f"    bl   0x{v3.fn_freq_exit:08x}\n"
            "boost_ret:\n"
            "    mov  r0, r4\n"
            "    pop  {r4, r5, pc}\n"
            "setsysfreq_guard:\n"
            "    ldr  r2, L_ram_base\n"
            "    ldr  r2, [r2, #0xA30]\n"
            "    cbz  r2, run_setsysfreq\n"
            "    movs r0, #0\n"
            "    bx   lr\n"
            "run_setsysfreq:\n"
            "    push.w {r4, r5, r6, r7, r8, lr}\n"
            f"    b.w  0x{v3.fn_setsysfreq + 4:08x}\n"
            ".align 2\n"
            "L_ram_base: .word 0x03022000\n"
            "L_usb_reg:  .word 0x500100E8\n"
            "L_freq_tbl: .word 0x030055A4\n"
        )
        source = source[:boost_idx] + compact_boost + source[boost_end:]
    assembly = (
        source.replace("__UI_FILL_RECT_END__", hex(0x03064532))
        .replace("__FB_FILL_FG__", hex(0x03065A00))
        .replace("__FB_FILL_18A5__", hex(0x03065A42))
        .replace("__FB_FILL_END__", hex(0x03065A80))
        .replace("__BOOST_SLOT__", hex(v3.boost_slot))
        .replace("__BOOST_SLOT_END__", hex(v3.boost_slot_end))
        .replace("__LCD_VTABLE__", f"0x{v3.lcd_vtable:08x}")
        .replace("__FN_FREQ_ENTER__", f"0x{v3.fn_freq_enter:08x}")
        .replace("__FN_FREQ_EXIT__", f"0x{v3.fn_freq_exit:08x}")
    )
    start = sections[0][0]
    code = assemble_diagnostics(assembly, start)
    if len(code) != v3.boost_slot_end - start:
        raise ValueError("Unexpected V3 smooth section layout")
    for idx, (addr, end, label) in enumerate(sections):
        first = addr - start
        last = end - start
        following = sections[idx + 1][0] - start if idx + 1 < len(sections) else len(code)
        if any(code[last:following]):
            raise ValueError(f"V3 smooth {label} overlaps live module 0 code")
        off = mod0_off + (addr - mod0_base)
        image[off:off + (end - addr)] = code[first:last]

    # Hook V3 GetKeyVal (0x03062078: ldr.w r0, [sb]) -> bl ui_input_boost_hook.
    boost_bl = assemble(f"bl 0x{v3.boost_slot:08x}", 0x03062078)
    patch_m0(0x03062078, bytes.fromhex("d9f80000"), boost_bl)


def install_v3_gapless(image, image_base, profile=PROFILE_V300):
    if not profile.is_v300 or profile.v3 is None:
        raise ValueError("install_v3_gapless requires V3.0.0 / V3.1.0 profile")
    v3 = profile.v3

    def mod_span(mod_idx):
        cl, ce, clen = unpack_from("<III", image, 0x208 + mod_idx * 32)
        return cl - image_base + 0x200, ce, clen

    def patch_at(foff, expected_hex, replacement):
        expected = bytes.fromhex(expected_hex)
        if len(replacement) != len(expected):
            raise ValueError(f"Gapless patch size mismatch at 0x{foff:06X}")
        if image[foff:foff + len(expected)] != expected:
            raise ValueError(f"Unexpected stock bytes at 0x{foff:06X}")
        image[foff:foff + len(expected)] = replacement

    mod0_off, mod0_base, _ = mod_span(0)
    mod18_off, mod18_base, _ = mod_span(18)
    mod33_off, mod33_base, _ = mod_span(33)
    mod78_off, _, _ = mod_span(78)

    # 1. Fix TWO stock Rockchip FLAC B-core (Mod 78) last-frame drop bugs:
    #    (a) 0x01002892: Stock checks `decoded - total < 0` (blt), discarding the
    #        final frame when decoded_samples == total_samples. Replace with
    #        exact 64-bit `total - decoded >= 0` (bge), same 8 bytes in-place.
    #    (b) 0x01002A3A (ParseSTREAMINFO): Stock calls get_bits(32) at bit offset
    #        108 (108 % 8 == 4), corrupting total_samples to (real_total & ~0xF0)
    #        on 15/16 of all FLAC files. Read top 4 bits first (aligning 108 -> 112),
    #        then bottom 32 bits cleanly.
    flac_fix = assemble("subs r3, r3, r1; sbcs.w r0, r0, r2; bge 0x285a", 0x2892)
    patch_at(mod78_off + 0x2892, "c91a72eb0000dfdb", flac_fix)

    flac_si_fix = assemble_diagnostics(
        "movs r1, #4\n"
        "mov r0, sp\n"
        "bl 0x01001894\n"
        "str r0, [r4, #0x1c]\n"
        "movs r1, #0x20\n"
        "mov r0, sp\n"
        "bl 0x0100195e\n"
        "str r0, [r4, #0x18]\n"
        "nop\nnop\nnop\nnop\nnop\nnop\n",
        0x01002A3A,
    )
    patch_at(
        mod78_off + 0x2A3A,
        "20216846fef78eff00010021c4e9060104216846fef721ffa26940ea0201a161",
        flac_si_fix,
    )

    # 1b. NOP Mod 18 cover-art FREQ_Enter(0x1A) / FREQ_Exit(0x1A) + hook Mod 0
    #     SetSysFreq -> setsysfreq_guard (placed inside dead boost slot alongside
    #     compacted ui_input_boost_hook): blocks any mid-playback DmaSuspend(ch=5)
    #     + SysPLL re-lock during CUE UI refresh while keeping AudioDMA_ISR,
    #     AudioDecode normal path, Mod 54, AudioStart, and AudioStop 100% STOCK!
    nop4 = b"\x00\xbf\x00\xbf"
    m18_enter_va, m18_enter_hex = v3.mod18_freq_enter
    m18_exit_va, m18_exit_hex = v3.mod18_freq_exit
    patch_at(mod18_off + (m18_enter_va - mod18_base), m18_enter_hex, nop4)
    patch_at(mod18_off + (m18_exit_va - mod18_base), m18_exit_hex, nop4)

    setsysfreq_guard_va = v3.setsysfreq_guard_va
    if image[mod0_off + (setsysfreq_guard_va - 2 - mod0_base) : mod0_off + (setsysfreq_guard_va - mod0_base)] != b"\x30\xbd":
        raise ValueError("Unexpected setsysfreq_guard offset after ui_input_boost_hook")
    setsysfreq_hook = assemble_diagnostics(f"b.w 0x{setsysfreq_guard_va:08x}\n", v3.fn_setsysfreq)
    patch_at(mod0_off + (v3.fn_setsysfreq - mod0_base), "2de9f041", setsysfreq_hook)

    # 2. Hook ONLY the CUE boundary stop inside Mod 0 AudioDecode (28 B):
    #    Normal non-CUE playback NEVER executes this path (100% stock!).
    #    When CueMode == 1 && CurrentTime >= CueEndTime, call cue_decode_boundary_check
    #    (0x03092304): returns non-zero codec_ret -> branch to continue streaming
    #    seamlessly; returns 0 -> pop and exit (exact stock CUE stop!).
    cue_stop_va, cue_cont_va, cue_stop_hex = v3.audiodecode_cue_stop
    cue_dec_hook = assemble_diagnostics(
        "bl 0x03092304\n"
        "cmp r0, #0\n"
        f"bne 0x{cue_cont_va:08x}\n"
        "add sp, #0x104\n"
        "pop.w {r4, r5, r6, r7, r8, sb, pc}\n"
        "nop\nnop\nnop\nnop\nnop\nnop\nnop\n",
        cue_stop_va,
    )
    patch_at(mod0_off + (cue_stop_va - mod0_base), cue_stop_hex, cue_dec_hook)

    # 3. Assemble cue_gapless_v3.S into unused overlay Mod 35 @ 0x03092300.
    mod35_base = 0x03092300
    mod35_limit = 0x03092F00
    source = Path(__file__).with_name("cue_gapless_v3.S").read_text(encoding="utf-8")
    source = apply_profile_symbols(source, profile)
    source = (
        source.replace("__FN_FREQ_ENTER__", f"0x{v3.fn_freq_enter:08x}")
        .replace("__FN_FREQ_EXIT__", f"0x{v3.fn_freq_exit:08x}")
        .replace("__FN_SEND_MSG__", f"0x{v3.fn_send_msg:08x}")
        .replace("__FN_CLEAR_MSG__", f"0x{v3.fn_clear_msg:08x}")
        .replace("__FN_MOD_LOAD__", f"0x{v3.fn_mod_load:08x}")
        .replace("__FN_AUDIO_START__", f"0x{v3.fn_audio_start:08x}")
        .replace("__FN_AUDIO_STOP__", f"0x{v3.fn_audio_stop:08x}")
        .replace("__ADDR_FATFS_MODE__", f"0x{v3.fatfs_mode:08x}")
        .replace("__ADDR_FATFS_CLUSTER_BASE__", f"0x{v3.fatfs_cluster_base:08x}")
    )
    syms = {
        m.group(1): int(m.group(2), 0)
        for m in re.finditer(r"^\.equ\s+(\w+),\s*(0x[0-9a-fA-F]+|\d+)", source, re.M)
    }
    pre = re.sub(
        r"(?m)^[ \t]*(bl|b\.w)[ \t]+(\w+)(?:[ \t]*/\*.*?\*/)?[ \t]*$",
        lambda m: f"    {m.group(1)} 0x{syms[m.group(2)]:08x}" if m.group(2) in syms else m.group(0),
        source,
    )
    mod35_code = bytearray(assemble_diagnostics(pre, mod35_base))
    mod35_code.extend(bytes(-len(mod35_code) % 4))
    if mod35_base + len(mod35_code) > mod35_limit:
        raise ValueError(f"Mod 35 CUE gapless code ({len(mod35_code)} B) exceeds IRAM budget")

    mod9_off, _, mod9_len = mod_span(9)
    mod35_off = (mod9_off + mod9_len + 3) & ~3
    mod35_end = mod35_off + len(mod35_code)
    if mod35_end > profile.padding_end or any(image[mod35_off:mod35_end]):
        old_m9_off = profile.ui_code_offset
        old_m9_end = old_m9_off + profile.ui_code_size
        if len(mod35_code) > profile.ui_code_size:
            raise ValueError(
                f"Mod 35 code ({len(mod35_code)} B) exceeds vacated Mod 9 ROM slot ({profile.ui_code_size} B)"
            )
        mod35_off = old_m9_off
        mod35_end = mod35_off + len(mod35_code)
        image[old_m9_off:old_m9_end] = bytes(profile.ui_code_size)
    mod35_rec = 0x208 + 35 * 32
    _, _, old_m35_len, _, _, old_m35_dlen, _, old_m35_blen = unpack_from("<8I", image, mod35_rec)
    if old_m35_len or old_m35_dlen or old_m35_blen:
        raise ValueError("Expected Mod 35 slot to be empty in stock V3.x")
    image[mod35_off:mod35_end] = mod35_code
    pack_into(
        "<III",
        image,
        mod35_rec,
        image_base + mod35_off - 0x200,
        mod35_base,
        len(mod35_code),
    )

    # 4. Hook Mod 33 AudioStart (20 bytes):
    #    Load Mod 35 (0x23) then call cue_start_init (0x03092300).
    m33_start_va, m33_start_hex = v3.mod33_start_hook
    start_hook = assemble_diagnostics(
        "movs r1, #7\n"
        "movs r0, #0x23\n"
        f"bl 0x{v3.fn_mod_load:08x}\n"
        "bl 0x03092300\n"
        "nop\nnop\nnop\nnop\n",
        m33_start_va,
    )
    patch_at(mod33_off + (m33_start_va - mod33_base), m33_start_hex, start_hook)

    # 5. Fix stock Mod 33 AudioCueSeek +1500 ms offset bug:
    #    Stock added +0x5DC (1500 ms) to CueStartTime, causing Track 1 (00:00:00) to
    #    seek to 1.5 s and manual skips to land 1.5 s late. NOP both so Track 1 starts
    #    at exact 00:00.000 and manual track jumps land on exact CueStartTime.
    for seek_va in v3.mod33_cue_seek:
        patch_at(mod33_off + (seek_va - mod33_base), "00f2dc50", nop4)

    # 6. Hook Mod 33 MSG_AUDIO_FILE_END (0xF6) dispatch (6 bytes):
    #    Replace `movs r0, #0; bl AudioStop` with `nop; bl cue_on_eof`.
    #    Non-CUE tracks immediately run 100% stock AudioStop(0)!
    m33_eof_va, m33_eof_hex = v3.mod33_eof_hook
    eof_hook = assemble_diagnostics("nop\nbl 0x03092308\n", m33_eof_va)
    patch_at(mod33_off + (m33_eof_va - mod33_base), m33_eof_hex, eof_hook)

    # 7. Fix stock Mod 40 Media Library Album Track Ordering:
    #    Stock Mod 39 packs [rec+0x14..+0x2B] as DISCNUMBER(4) + TRACKNUMBER(4)
    #    + Filename(4) in UTF-16LE, but Mod 40 only read 8 bytes (DISCNUMBER alone!),
    #    ignoring TRACKNUMBER completely. Place our 132 B helper inside Mod 40's
    #    verified-dead 156 B function slot (zero callers across all 91 modules).
    mod40_off, mod40_base, _ = mod_span(40)
    mod40_helper_va = v3.mod40_helper_va
    mod40_helper_limit = v3.mod40_helper_limit
    mod40_helper_asm = (
        "cmp r6, #0x14\n"
        "beq read_track_key\n"
        f"b.w 0x{v3.fn_mod40_read:08x}\n"
        "read_track_key:\n"
        "push {r4, r5, r6, lr}\n"
        "sub sp, #0x18\n"
        "mov r4, r3\n"
        "movs r2, #0x18\n"
        "mov r3, sp\n"
        f"bl 0x{v3.fn_mod40_read:08x}\n"
        "mov r0, sp\n"
        "bl parse_4digits\n"
        "mov r5, r0\n"
        "add r0, sp, #8\n"
        "bl parse_4digits\n"
        "mov r6, r0\n"
        "cmp r6, #0\n"
        "beq no_track_tag\n"
        "add.w r5, r5, #0x100\n"
        "add.w r6, r6, #0x100\n"
        "strh r5, [r4, #0]\n"
        "strh r6, [r4, #2]\n"
        "ldrh r0, [sp, #0x10]\n"
        "strh r0, [r4, #4]\n"
        "ldrh r0, [sp, #0x12]\n"
        "strh r0, [r4, #6]\n"
        "b track_key_done\n"
        "no_track_tag:\n"
        "ldrh r0, [sp, #0x10]\n"
        "cmp r0, #0\n"
        "bne no_track_fn\n"
        "ldr r0, [sp, #4]\n"
        "ldr r1, [sp, #0]\n"
        "str r0, [r4, #0]\n"
        "str r1, [r4, #4]\n"
        "b track_key_done\n"
        "no_track_fn:\n"
        "movw r0, #0x4dfe\n"
        "strh r0, [r4, #0]\n"
        "ldrh r0, [sp, #0x10]\n"
        "strh r0, [r4, #2]\n"
        "ldrh r0, [sp, #0x12]\n"
        "strh r0, [r4, #4]\n"
        "ldrh r0, [sp, #0x14]\n"
        "strh r0, [r4, #6]\n"
        "track_key_done:\n"
        "add sp, #0x18\n"
        "pop {r4, r5, r6, pc}\n"
        "parse_4digits:\n"
        "movs r1, #0\n"
        "movs r2, #4\n"
        "p4_loop:\n"
        "ldrh r3, [r0], #2\n"
        "subs r3, #0x30\n"
        "cmp r3, #9\n"
        "bhi p4_skip\n"
        "add.w r1, r1, r1, lsl #2\n"
        "add.w r1, r3, r1, lsl #1\n"
        "p4_skip:\n"
        "subs r2, r2, #1\n"
        "bne p4_loop\n"
        "movw r3, #0x4c00\n"
        "cmp r1, r3\n"
        "it hi\n"
        "movhi r1, r3\n"
        "mov r0, r1\n"
        "bx lr\n"
    )
    mod40_helper = assemble_diagnostics(mod40_helper_asm, mod40_helper_va)
    if mod40_helper_va + len(mod40_helper) > mod40_helper_limit:
        raise ValueError(f"Mod 40 album-sort helper ({len(mod40_helper)} B) exceeds dead slot")
    mod40_dead_off = mod40_off + (mod40_helper_va - mod40_base)
    if image[mod40_dead_off:mod40_dead_off + 4] != bytes.fromhex("2de9f041"):
        raise ValueError(f"Unexpected Mod 40 dead-slot prologue at 0x{mod40_helper_va:08X}")
    image[mod40_dead_off:mod40_dead_off + len(mod40_helper)] = mod40_helper
    m40_bl_va, m40_bl_hex = v3.mod40_sort_bl
    mod40_bl = assemble_diagnostics(f"bl 0x{mod40_helper_va:08x}\n", m40_bl_va)
    patch_at(mod40_off + (m40_bl_va - mod40_base), m40_bl_hex, mod40_bl)

    # 8. Add "无缝播放 / Gapless" toggle inside "循环设置 / Loop setting" (node 0x00F5):
    #    Persisted at [SYS_CFG + 0x1A2] (0 = ON default, 1 = OFF), which Mod 1
    #    already loads/validates on boot and Mod 32 saves via SaveSysInformation.
    #    Repurpose dead Recording submenu nodes 0x012D / 0x012E / 0x012F across
    #    all 21 language tables and hook Mod 32 highlight + action jump table.
    menu_base = v3.menu_base
    menu_stride = 454 * 0x102
    gapless_labels = {
        0: "无缝播放",
        1: "無縫播放",
        3: "ギャップレス",
    }
    for lang in range(21):
        tb = menu_base + lang * menu_stride
        f5_off = tb + 0x00F5 * 0x102
        fb_off = tb + 0x00FB * 0x102
        fc_off = tb + 0x00FC * 0x102
        fd_off = tb + 0x00FD * 0x102
        d_off = tb + 0x012D * 0x102
        e_off = tb + 0x012E * 0x102
        f_off = tb + 0x012F * 0x102
        if unpack_from("<HHH", image, f5_off) != (0x00F5, 0x00EE, 0x0002):
            raise ValueError(f"Unexpected menu node 0x00F5 in language {lang}")
        # Node 0x00F5 (循环设置): child_count 2 -> 3, child[2] = 0x012D
        pack_into("<H", image, f5_off + 0x0E, 3)
        pack_into("<H", image, f5_off + 0x14, 0x012D)
        # Node 0x00FB (文件夹跳曲): next_sibling 0xFFFF -> 0x012D
        pack_into("<H", image, fb_off + 0x0A, 0x012D)
        # Node 0x012D (无缝播放 / Gapless): parent=0x00F5, idx=2, first=0x012E, prev=0x00FB, cnt=2
        lbl_bytes = (gapless_labels.get(lang, "Gapless") + "\x00").encode("utf-16le")
        node_12d = bytearray(b"\xff" * 0x3A + b"\x00" * (0x102 - 0x3A))
        pack_into("<10H", node_12d, 0, 0x012D, 0x00F5, 2, 0x012E, 0x00FB, 0xFFFF, 0xFFFF, 2, 0x012E, 0x012F)
        node_12d[0x3A:0x3A + len(lbl_bytes)] = lbl_bytes
        image[d_off:d_off + 0x102] = node_12d
        # Node 0x012E (关闭 / Off): copy native localized Off label from 0x00FC
        node_12e = bytearray(b"\xff" * 0x3A + image[fc_off + 0x3A:fc_off + 0x102])
        pack_into("<8H", node_12e, 0, 0x012E, 0x012D, 0, 0xFFFF, 0xFFFF, 0x012F, 0x003D, 0)
        image[e_off:e_off + 0x102] = node_12e
        # Node 0x012F (开启 / On): copy native localized On label from 0x00FD
        node_12f = bytearray(b"\xff" * 0x3A + image[fd_off + 0x3A:fd_off + 0x102])
        pack_into("<8H", node_12f, 0, 0x012F, 0x012D, 1, 0xFFFF, 0x012E, 0xFFFF, 0x003E, 0)
        image[f_off:f_off + 0x102] = node_12f

    mod32_off, mod32_base, _ = mod_span(32)
    # Place highlight hook + action handler in dead FM Radio setter (70 B, only
    # referenced by dead FM menu node 0x011B..0x011F).
    m32_init_va = v3.mod32_init_va
    m32_init_code = assemble_diagnostics(
        "movw r2, #0x12d\n"
        "cmp r5, r2\n"
        "bne not_gapless_item\n"
        "ldrb.w r2, [r7, #0x1a2]\n"
        "eor r2, r2, #1\n"
        "strh r2, [r4, #0x0c]\n"
        "strh r0, [r6, #4]\n"
        f"b.w 0x{v3.mod32_init_done:08x}\n"
        "not_gapless_item:\n"
        "cmp.w r5, #0x130\n"
        f"b.w 0x{v3.mod32_init_cont:08x}\n",
        m32_init_va,
    )
    m32_act_va = v3.mod32_act_va
    if m32_init_va + len(m32_init_code) > m32_act_va:
        raise ValueError(f"Mod 32 gapless init hook ({len(m32_init_code)} B) overlaps action handler")
    m32_act_code = assemble_diagnostics(
        "ldr r1, =0x0302234c\n"
        "eor r0, r4, #1\n"
        "strb.w r0, [r1, #0x1a2]\n"
        f"b.w 0x{v3.mod32_act_ret:08x}\n",
        m32_act_va,
    )
    if m32_act_va + len(m32_act_code) > v3.mod32_dead_limit:
        raise ValueError(f"Mod 32 gapless action handler ({len(m32_act_code)} B) exceeds dead FM slot")
    m32_dead_off = mod32_off + (m32_init_va - mod32_base)
    if image[m32_dead_off:m32_dead_off + 4] != bytes.fromhex("70b5c4b2"):
        raise ValueError(f"Unexpected Mod 32 dead FM prologue at 0x{m32_init_va:08X}")
    image[m32_dead_off:m32_dead_off + len(m32_init_code)] = m32_init_code
    image[mod32_off + (m32_act_va - mod32_base):mod32_off + (m32_act_va - mod32_base) + len(m32_act_code)] = m32_act_code

    # Hook Mod 32 (`cmp.w r5, #0x130`) -> `b.w m32_init_va`
    m32_init_br = assemble_diagnostics(f"b.w 0x{m32_init_va:08x}\n", v3.mod32_init_hook)
    patch_at(mod32_off + (v3.mod32_init_hook - mod32_base), "b5f5987f", m32_init_br)

    # Patch Mod 32 action jump table entries 0x012E (Off) and 0x012F (On)
    jt_delta = pack("<I", m32_act_va - v3.mod32_jt_base)
    for nid in (0x012E, 0x012F):
        jt_va = v3.mod32_jt_base + (nid - 0xF0) * 4
        patch_at(mod32_off + (jt_va - mod32_base), "ce060000", jt_delta)

    # 9. Unlock Album Cover Art & Synced Lyrics for CUE tracks in Mod 27 (MusicWin):
    #    Stock explicitly skipped cover loading and disabled LRC display across all
    #    3 themes whenever CueMode == 1. Removing these 4 checks lets merged
    #    FLAC+CUE+LRC albums display embedded Baseline JPEG cover art and
    #    continuous synced lyrics seamlessly!
    mod27_off, mod27_base, _ = mod_span(27)
    m27_cov_va, m27_cov_target = v3.mod27_cover_hook
    m27_cov_br = assemble_diagnostics(f"nop\nnop\nnop\nnop\nb.w 0x{m27_cov_target:08x}\n", m27_cov_va)
    patch_at(mod27_off + (m27_cov_va - mod27_base), "002818bfc8f8007000f00582", m27_cov_br)
    for lrc_va, lrc_hex in v3.mod27_lrc_hooks:
        patch_at(mod27_off + (lrc_va - mod27_base), lrc_hex, b"\x00\xbf")

    # 10. Show firmware patch build in Settings -> About (Mod 32):
    #     "Software:3.x.0\0\0" and "软件版本:3.x.0\0\0" -> "3.x.yy\0" (exact 14 B UTF-16LE).
    old_ver = v3.about_old_ver.encode("utf-16le")
    new_ver = v3.about_new_ver.encode("utf-16le")
    for foff in v3.about_ver_offsets:
        patch_at(foff, old_ver.hex(), new_ver)


def enable_high_speed(image, profile=PROFILE_V200, out_token_handler=None):
    def replace(address, original, updated):
        offset = profile.usb_code_offset + address - profile.usb_code_base
        old = assemble(original, address)
        new = assemble_diagnostics(updated.replace("; ", "\n"), address)
        if len(old) != len(new) or image[offset:offset + len(old)] != old:
            raise ValueError(f"Unexpected USB driver instruction at 0x{address:08X}")
        image[offset:offset + len(old)] = new

    # Pass the stock storage mode's high-speed negotiation argument to the
    # USB core for DAC mode as well. Hosts without HS can still select FS.
    replace(profile.m10(0x0307E994), "ands r0,r5,#4; it ne; movne r0,#1",
            "movs r0,#0; nop; nop; nop")

    # Read wTotalLength from whichever speed's descriptor was selected.
    replace(
        profile.m10(0x0307F7EC),
        "ldrb r0,[r7,#12]; ldrh r4,[r5,#6]; cmp r0,r4; it lo; movlo r4,r0; "
        "cmp.w r8,#3; ite eq; ldreq r1,[r7,#16]; ldrne r1,[r7,#20]",
        "cmp.w r8,#3; ite eq; ldreq r1,[r7,#16]; ldrne r1,[r7,#20]; "
        "ldrh r0,[r1,#2]; ldrh r4,[r5,#6]; cmp r0,r4; it lo; movlo r4,r0",
    )
    if out_token_handler is not None:
        # OUTTKNEPDIS is enabled only by the revised audio endpoint. Other
        # classes keep their original interrupt mask and acknowledgement.
        replace(
            profile.m10(0x0307F710),
            "tst.w r2,#2; it ne; strne.w r4,[r0,#0x308]; "
            "tst.w r2,#4; it ne; strne.w r5,[r0,#0x308]; "
            "tst.w r2,#8; it ne; strne.w r6,[r0,#0x308]",
            "ands lr,r2,#14; it ne; strne.w lr,[r0,#0x308]; "
            "tst.w r2,#16; beq no_out_token; "
            f"b.w 0x{out_token_handler:08x}; "
            "no_out_token:; nop; nop; nop; nop; nop",
        )


def main():
    parser = argparse.ArgumentParser(
        description="Build the ECHO V2.0.0 / V3.0.0 / V3.1.0 USB DAC multi-format firmware image."
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument(
        "--diagnostics",
        action="store_true",
        help="Include the 16-bit/96 kHz comparison and USB receive status",
    )
    variant.add_argument(
        "--clock-test",
        action="store_true",
        help="Use the verified 48 kHz clock source with a doubled I2S rate for 96 kHz",
    )
    variant.add_argument(
        "--dma-test",
        action="store_true",
        help="Test 96 kHz with each DMA block ready before the previous block completes",
    )
    variant.add_argument(
        "--high-speed-192",
        action="store_true",
        help="Add 16- and 24-bit stereo PCM at 192 kHz over high-speed USB",
    )
    variant.add_argument(
        "--high-speed-192-packed",
        action="store_true",
        help="Write packed 24-bit/192 kHz samples directly to the playback ring",
    )
    variant.add_argument(
        "--high-speed-pcm32",
        action="store_true",
        help="Add true 32-bit stereo PCM at 48, 96 and 192 kHz over high-speed USB",
    )
    variant.add_argument(
        "--high-speed-pcm32-volume-keys",
        action="store_true",
        help="Enable the ECHO volume keys after high-speed USB DAC enumeration",
    )
    variant.add_argument(
        "--high-speed-pcm32-host-volume",
        action="store_true",
        help="Add USB host volume and mute control at both USB speeds",
    )
    variant.add_argument(
        "--high-speed-pcm32-441",
        action="store_true",
        help="Add 44.1, 88.2 and 176.4 kHz stereo PCM alongside the 48 kHz family",
    )
    variant.add_argument(
        "--high-speed-stable",
        action="store_true",
        help="Fix startup click, format-switch left-channel mute, and high-rate drift/ISR noise",
    )
    variant.add_argument(
        "--high-speed-5rates",
        action="store_true",
        help="Stable 5-rate UAC2 build (44.1, 48, 88.2, 96, 192 kHz; removes 176.4 kHz)",
    )
    variant.add_argument(
        "--high-speed-format-display",
        action="store_true",
        help="Show active USB DAC PCM format (XXbit / XXXkHz) in top bar on 0215/V3.0.0",
    )
    variant.add_argument(
        "--high-speed-opt",
        action="store_true",
        help="Optimize USB RX, DMA/volume fusion, memset zero, and 32-bit rounded host volume (0217/0317)",
    )
    variant.add_argument(
        "--high-speed-features",
        action="store_true",
        help="Add HID media remote fix, live gain/6-filter+192kHz WBF controls, bottom HUD, and stereo VU meter (0218/0318)",
    )
    variant.add_argument(
        "--high-speed-smooth",
        action="store_true",
        help="V3.0.0 / V3.1.0: add power-aware UI/key responsiveness upgrades (50 Hz KeyScan, interactive 200 MHz boost, fast single-window rect fill) (0320)",
    )
    variant.add_argument(
        "--high-speed-gapless",
        action="store_true",
        help="V3.0.0 / V3.1.0: zero-interrupt single-file FLAC+CUE seamless playback with CUE cover art & lyrics unlocked (100% stock single-track/cross-SR audio path + Mod 0 SetSysFreq live-DMA guard + AudioCueSeek 0ms fix + Mod 40 CUE/Album sort + Loop Setting toggle) (0329/0330)",
    )
    variant.add_argument(
        "--high-speed-recovery",
        action="store_true",
        help="Recover a stopped high-speed isochronous OUT transfer in the audio task",
    )
    variant.add_argument(
        "--high-speed-revised",
        action="store_true",
        help="Reduce high-speed IRQ frequency and defer DMA stop waits",
    )
    variant.add_argument(
        "--high-speed",
        action="store_true",
        help="Use USB Audio Class 2 at high speed and USB Audio Class 1 at full speed",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root / ".toolchain" / "python"))
    asm = (root / "uac_multiformat.S").read_text(encoding="utf-8")

    image, crc = build_multiformat(
        args.source.read_bytes(), asm, diagnostics=args.diagnostics,
        clock_test=args.clock_test, dma_test=args.dma_test, high_speed=args.high_speed,
        revised=args.high_speed_revised,
        recovery=args.high_speed_recovery,
        rate_192=args.high_speed_192,
        packed_192=args.high_speed_192_packed,
        pcm_32=args.high_speed_pcm32,
        volume_keys=args.high_speed_pcm32_volume_keys,
        host_volume=args.high_speed_pcm32_host_volume,
        rate_441=args.high_speed_pcm32_441,
        stable=args.high_speed_stable,
        five_rates=args.high_speed_5rates,
        format_display=args.high_speed_format_display,
        opt=args.high_speed_opt,
        features=args.high_speed_features,
        smooth=args.high_speed_smooth,
        gapless=args.high_speed_gapless,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    target = args.output.open("xb")
    try:
        with target:
            target.write(image)
    except (OSError, KeyboardInterrupt):
        args.output.unlink(missing_ok=True)
        raise
    print(args.output.resolve())
    print(f"Rockchip CRC32 0x{crc:08X}")
    print(f"SHA-256 {hashlib.sha256(image).hexdigest()}")


if __name__ == "__main__":
    main()
