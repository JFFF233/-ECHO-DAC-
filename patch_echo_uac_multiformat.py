import argparse
import hashlib
from pathlib import Path
import re
from struct import pack, pack_into, unpack_from
import sys

from extract_echo import rockchip_crc32
from patch_echo_uac24 import build_image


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
PCM_VOLUME = 0x0307FD7C
PCM_VOLUME_END = 0x0307FDFA
HOST_VOLUME_SET = 0x0307F9A8
HOST_VOLUME_SET_END = 0x0307FA48
HOST_VOLUME_SETUP = 0x0307FB04
HOST_VOLUME_SETUP_END = 0x0307FBBE
STOCK_FS_CONFIG_OFFSET = 0x80744
STOCK_FS_CONFIG_ADDRESS = 0x03024B68
STOCK_FS_AUDIO_ENDPOINT = 0x5E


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


def make_descriptors(previous, formats=FORMATS, record_size=32):
    original = previous[0x80744:0x80744 + 144]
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
                                host_volume=False):
    config = bytearray(previous[0x80744:0x80744 + 9])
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
    interval = 3 if revised else 1
    alternates = [(16, 96_000, interval, 1), (24, 96_000, interval, 1)]
    if rate_192:
        # Keep the existing alternates for the lower rates. Packed 24-bit
        # needs a shorter interval at 192 kHz to fit the fixed RX FIFO.
        # One extra frame above the old 294-byte limit gives the host an
        # unambiguous smaller alternate to select for 48 and 96 kHz.
        alternates.extend(((16, 192_000, 3, 1), (24, 192_000, 2, 2)))
    if pcm_32:
        alternates.append((32, 192_000, 2, 1))
    for alternate, (bits, ceiling, interval, padding_frames) in enumerate(alternates, start=1):
        subslot_size = bits // 8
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
    hid = bytearray(previous[0x80744 + 0x6E:0x80744 + 0x88])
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
                      format_display=False):
    image, _ = build_image(source, packed_usb=True)
    image_base, module_count = unpack_from("<II", image, 0x200)
    load_address, run_address, length = unpack_from("<III", image, MODULE_RECORD)
    if (
        module_count != 91
        or load_address != image_base + CODE_OFFSET - 0x200
        or run_address != CODE_BASE
        or length != CODE_SIZE
    ):
        raise ValueError("Unexpected module 11 layout")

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
    config, table = make_descriptors(image, formats, fs_record_size)
    config_base = CONFIG_BASE
    if rate_441:
        config_base = EXTENSION_BASE + 0xBA0
    elif recovery:
        config_base = EXTENSION_BASE + 0xBE0
    elif revised:
        config_base = EXTENSION_BASE + 0xBC0
    elif high_speed:
        config_base = EXTENSION_BASE + 0xA00
    config_alignment = 4 if recovery else 64
    format_table = config_base + ((len(config) + config_alignment - 1) & -config_alignment)
    config_hs_base = config_base
    format_hs_table = format_table
    hs_packet_limits = []
    if high_speed:
        config_hs, table_hs, hs_packet_limits = make_high_speed_descriptors(
            image, revised, rate_192, pcm_32, host_volume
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
        format_table = STOCK_FS_CONFIG_ADDRESS
        clock_rates_address = format_table + len(table)
        hs_packet_limits_address = clock_rates_address + len(clock_rates) * 4
        stock_fs_data = (
            bytes(table)
            + pack(f"<{len(clock_rates)}I", *clock_rates)
            + pack(f"<{len(hs_packet_limits)}H", *hs_packet_limits)
        )
        if len(stock_fs_data) > STOCK_FS_AUDIO_ENDPOINT:
            raise ValueError("44.1 kHz tables overlap the stock audio endpoint")
        format_hs_table = STOCK_FS_CONFIG_ADDRESS
    elif pcm_32:
        # Both configuration pointers are redirected. The legacy setup
        # routine can still reference the original audio and HID endpoints.
        if len(table_hs) > STOCK_FS_AUDIO_ENDPOINT:
            raise ValueError("PCM table overlaps the stock audio endpoint")
        format_hs_table = STOCK_FS_CONFIG_ADDRESS
        stock_fs_data = bytes(table_hs)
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
        .replace("__CLOCK_RATES__", f"0x{clock_rates_address:08x}")
        .replace("__HS_PACKET_LIMITS_ADDR__", f"0x{hs_packet_limits_address:08x}")
        .replace("__CLOCK_RATE_COUNT__", str(len(clock_rates)))
        .replace("__PACKED_192_WRITER__", f"0x{PACKED_192_WRITER:08x}")
        .replace("__HS_PACKET_LIMITS__", ", ".join(map(str, hs_packet_limits)))
        .replace("__DMA_BUFFER__", hex(DMA_BUFFER_192 if rate_192 else 0x0302DD88))
        .replace("__DMA_HALF_SHIFT__", "12" if rate_192 else "11")
        .replace("__MODE_SHIFT__", "3" if rate_441 else "4" if revised else "5")
    )
    if rate_441:
        pool_names = "STREAM|STATE|USB_CLASS|USB|PCM_INFO|CLOCK_RATES"
        if stable:
            pool_names += "|DMA_BUFFER|RING|STAGING|FIFO2|MODES|PACKET_SIZE|DIAG_STRING|DETAIL_STRING"
        assembly = re.sub(
            rf"\b(ldr(?:eq|ne|hs|lo)?)\s+(r\d+|ip),\s*=({pool_names})\b",
            lambda m: f"{m.group(1)} {m.group(2)}, pool_{m.group(3).lower()}"
            if stable and m.group(1) == "ldr" and m.group(2) != "ip"
            else f"{m.group(1)}.w {m.group(2)}, pool_{m.group(3).lower()}",
            assembly,
        )
    extension = (
        assemble_diagnostics(assembly) if telemetry else assemble(assembly, EXTENSION_BASE)
    )
    if len(extension) > config_base - EXTENSION_BASE:
        raise ValueError("UAC extension overlaps its USB descriptor")
    overlay = bytearray(image[CODE_OFFSET:CODE_OFFSET + CODE_SIZE])

    def hook(address, size, target, call=False):
        operation = "bl" if call else "b.w"
        branch = assemble(f"{operation} 0x{target:08x}", address)
        if len(branch) != 4 or size < 4 or size % 2:
            raise ValueError(f"Bad hook span at 0x{address:08X}")
        p = address - CODE_BASE
        overlay[p:p + size] = branch + b"\x00\xbf" * ((size - 4) // 2)

    # Entry slots emitted by uac_multiformat.S, each exactly four bytes.
    hook(0x030801FC, 4, EXTENSION_BASE + 16)
    hook(0x03080460, 4, EXTENSION_BASE + 20)
    hook(0x0307FF76, 0x18, EXTENSION_BASE + 24, call=True)
    hook(0x03080358, 0x14, EXTENSION_BASE + 28)
    hook(0x03080116, 4, EXTENSION_BASE + 32)
    hook(0x0307FE6E, 4, EXTENSION_BASE + 36)
    if clock_test:
        hook(0x030800A6, 6, EXTENSION_BASE + 40)
    if dma_pipeline:
        hook(0x0307FEDE, 4, EXTENSION_BASE + 40)
        hook(0x03080408, 4, EXTENSION_BASE + 44, call=True)
    if revised:
        hook(0x0307FE2E, 4, EXTENSION_BASE + 48)
    if rate_192:
        bss, bss_size = unpack_from("<2I", image, MODULE_RECORD + 24)
        if not bss <= DMA_BUFFER_192 < DMA_BUFFER_192 + 0x2000 <= bss + bss_size:
            raise ValueError("192 kHz DMA buffers exceed module 11 BSS")
        widen_dma_buffers(overlay)
    if volume_keys:
        enable_high_speed_buttons(overlay)
    if packed_192:
        writer_source = Path(__file__).with_name("uac_packed192.S").read_text(encoding="utf-8")
        writer = assemble(writer_source, PACKED_192_WRITER)
        if len(writer) > PACKED_192_WRITER_END - PACKED_192_WRITER:
            raise ValueError("Packed PCM writer overlaps live module 11 code")
        # The revised OUT callback and recovery code replace every caller
        # of the stock ring writer in this overlay.
        start = PACKED_192_WRITER - CODE_BASE
        overlay[start:start + len(writer)] = writer
    if host_volume:
        install_host_volume(overlay, stable=stable)
    elif pcm_32:
        volume_source = Path(__file__).with_name("uac_volume32.S").read_text(encoding="utf-8")
        volume = assemble(volume_source, PCM_VOLUME)
        if len(volume) > PCM_VOLUME_END - PCM_VOLUME:
            raise ValueError("PCM volume routine overlaps live module 11 code")
        start = PCM_VOLUME - CODE_BASE
        overlay[start:start + len(volume)] = volume
    if stable:
        install_stable_audio(overlay, hook)
    if recovery:
        recovery_source = Path(__file__).with_name("uac_recovery.S").read_text(encoding="utf-8")
        recovery_code = assemble_diagnostics(recovery_source, 0x0307FBD4)
        second_offset = 0x0307FE72 - 0x0307FBD4
        if len(recovery_code) > second_offset + 0x6C:
            raise ValueError("Recovery code overlaps the original DMA callback")
        # Both overwritten blocks are unreachable stock receive/fill bodies.
        # Their live dispatch entries are redirected to the extension above.
        first_start = 0x0307FBD4 - CODE_BASE
        second_start = 0x0307FE72 - CODE_BASE
        second_body = recovery_code[second_offset:]
        overlay[first_start:first_start + 0xA4] = recovery_code[:0xA4]
        overlay[second_start:second_start + len(second_body)] = second_body

    overlay.extend(extension)
    overlay.extend(bytes(config_base - CODE_BASE - len(overlay)))
    overlay.extend(config)
    if rate_441:
        overlay.extend(bytes(config_hs_base - CODE_BASE - len(overlay)))
        overlay.extend(config_hs)
    else:
        overlay.extend(bytes(format_table - CODE_BASE - len(overlay)))
        overlay.extend(table)
        if high_speed:
            overlay.extend(config_hs)
        if high_speed and not pcm_32:
            overlay.extend(bytes(format_hs_table - CODE_BASE - len(overlay)))
            overlay.extend(table_hs)
    if host_volume:
        # Keep the load size word-aligned after adding the 18-byte descriptor.
        overlay.extend(bytes(-len(overlay) % 4))

    # The firmware's two USB modes load module 11 or 12 in isolation.
    # Keep all original entry addresses and bound the extended UAC code
    # to the end of the USB storage overlay. The storage record is unchanged.
    if CODE_BASE + len(overlay) > USB_STORAGE_CODE_END:
        raise ValueError("UAC extension exceeds the USB overlay range")
    end = RELOCATED_OFFSET + len(overlay)
    if end > PADDING_END or any(image[RELOCATED_OFFSET:end]):
        raise ValueError("Module 11 relocation requires zero padding")

    image[RELOCATED_OFFSET:end] = overlay
    pack_into("<III", image, MODULE_RECORD,
              image_base + RELOCATED_OFFSET - 0x200, CODE_BASE, len(overlay))

    if format_display:
        install_format_display(image, image_base, end)

    # Module 11 USB context: configuration length and FS/HS pointers.
    pack_into("<III", image, 0x80804, len(config), config_hs_base, config_base)
    pack_into("<II", image, 0x80810, EXTENSION_BASE | 1, (EXTENSION_BASE + 8) | 1)
    pack_into("<II", image, 0x8081C, (EXTENSION_BASE + 12) | 1, (EXTENSION_BASE + 4) | 1)
    if stock_fs_data:
        image[STOCK_FS_CONFIG_OFFSET:STOCK_FS_CONFIG_OFFSET + len(stock_fs_data)] = stock_fs_data
    revision = 0x0201
    if high_speed:
        enable_high_speed(image, EXTENSION_BASE + 52 if revised else None)
        revision = 0x0205
        if revised:
            revision = 0x0206
        if recovery:
            revision = 0x0207
        if rate_192:
            revision = 0x0208
        if packed_192:
            revision = 0x0209
        if pcm_32:
            revision = 0x0210
        if volume_keys:
            revision = 0x0211
        if host_volume:
            revision = 0x0212
        if rate_441:
            revision = 0x0213
        if stable:
            revision = 0x0214
        if five_rates:
            revision = 0x0215
        if format_display:
            revision = 0x0216
    elif dma_test:
        revision = 0x0204
    elif clock_test:
        revision = 0x0203
    elif diagnostics:
        # The four-alternate configuration has a 16-bit length. The stock
        # descriptor reader uses just its low byte.
        address = 0x0307F7EC
        offset = USB_CODE_OFFSET + (address - USB_CODE_BASE)
        old = assemble("ldrb r0, [r7, #0xc]", address)
        new = assemble("ldrh r0, [r7, #0xc]", address)
        if len(old) != 2 or len(new) != 2 or image[offset:offset + 2] != old:
            raise ValueError("Unexpected configuration-length instruction")
        image[offset:offset + 2] = new
        revision = 0x0202
    elif len(config) > 255:
        raise ValueError("The stock Rockchip descriptor reader uses an 8-bit length")
    pack_into("<H", image, 0x8084C, revision)

    crc = rockchip_crc32(memoryview(image)[:-4])
    pack_into("<I", image, len(image) - 4, crc)
    return image, crc


def enable_high_speed_buttons(overlay):
    # The stock event sets STATE+4 on speed 2 (FS). The key handler needs
    # this flag before it will apply a change to the DAC's local volume.
    # USB enumeration supplies speed 3 at HS; both 2 and 3 shift to 1.
    address = 0x0307FC82
    event = "cmp r4, #0x10\nitte eq\n"
    leave = "\npopne.w {r4, r5, r6, r7, r8, pc}"
    original = assemble(event + "uxtbeq r0, r5\ncmpeq r0, #2" + leave, address)
    updated = assemble(event + "lsreq r0, r5, #1\ncmpeq r0, #1" + leave, address)
    start = address - CODE_BASE
    end = start + len(original)
    if len(updated) != len(original) or overlay[start:end] != original:
        raise ValueError("Unexpected USB DAC button connection check")
    overlay[start:end] = updated


def install_host_volume(overlay, *, stable=False):
    # The stock callbacks at these entries implement UAC1 class requests,
    # receive their SET payload, and scale the outgoing PCM respectively.
    # Keep their callers and dispatch addresses while replacing the bodies.
    sections = (
        (HOST_VOLUME_SET, HOST_VOLUME_SET_END, "set_complete"),
        (HOST_VOLUME_SETUP, HOST_VOLUME_SETUP_END, "class_setup"),
        (PCM_VOLUME, PCM_VOLUME_END, "scale_volume"),
    )
    source = Path(__file__).with_name("uac_host_volume.S").read_text(encoding="utf-8")
    assembly = (
        source.replace("__SET_COMPLETE__", hex(HOST_VOLUME_SET))
        .replace("__STABLE_AUDIO__", str(int(stable)))
    )
    start = sections[0][0]
    code = assemble_diagnostics(assembly, start)
    if len(code) != PCM_VOLUME_END - start:
        raise ValueError("Unexpected host volume section layout")
    for index, (address, end, label) in enumerate(sections):
        first = address - start
        last = end - start
        following = sections[index + 1][0] - start if index + 1 < len(sections) else len(code)
        # The .org directives leave zeroes between the three bodies.
        if any(code[last:following]):
            raise ValueError(f"Host volume {label} overlaps live module 11 code")
        overlay[address - CODE_BASE:end - CODE_BASE] = code[first:last]


def install_stable_audio(overlay, hook):
    # 1. Verify build_image already widened the DMA silence clear shift to
    #    4 bytes/word on both initial startup and underrun resume.
    for address in (0x030800EE, 0x03080422):
        expected = assemble("lsls r1, r1, #2", address)
        offset = address - CODE_BASE
        if len(expected) != 2 or overlay[offset:offset + 2] != expected:
            raise ValueError(f"Unexpected DMA silence clear shift at 0x{address:08X}")

    # 2. Match the stock local player's rate-switch order: mute both CS43198
    #    DACs, lock the new PLL/I2S clock first, clear any transient I2C error
    #    flags, then configure the DAC sample rate and allow a 10 ms settle.
    #    This body occupies the unreachable stock monitor_audio function.
    clock_slot = 0x03080464
    clock_slot_end = 0x030804A4
    clock_asm = """
        .syntax unified
        .cpu cortex-m3
        .thumb
        movs r0, #0
        bl   0x0306138a
        ldr  r5, =0x0302dce8
        movs r0, #0x17
        strd r6, r0, [sp]
        str  r6, [sp, #8]
        movs r2, #1
        movs r1, #2
        mov  r0, r2
        ldr  r3, [r5, #8]
        bl   0x030560a8
        ldr  r0, =0x03004119
        strb r6, [r0, #1]
        strb r6, [r0, #2]
        ldr  r0, [r5, #8]
        bl   0x030610d2
        movs r0, #1
        bl   0x03065a54
        b.w  0x030800ac
        .ltorg
    """
    clock_code = assemble_diagnostics(clock_asm, clock_slot)
    if len(clock_code) > clock_slot_end - clock_slot:
        raise ValueError("Audio clock switch routine exceeds dead monitor_audio slot")
    start = clock_slot - CODE_BASE
    overlay[start:start + len(clock_code)] = clock_code
    hook(0x03080088, 0x030800AC - 0x03080088, clock_slot)


def widen_dma_buffers(overlay):
    def replace(address, old, new):
        offset = address - CODE_BASE
        if len(old) != len(new) or overlay[offset:offset + len(old)] != old:
            raise ValueError(f"Unexpected DMA instruction or literal at 0x{address:08X}")
        overlay[offset:offset + len(old)] = new

    # The module 11 BSS has room for two aligned 4 KiB halves after staging
    # and diagnostics. Startup, underrun recovery and the legacy DMA callback
    # must address the same halves as the extension.
    for address in (0x03080164, 0x030804C0):
        replace(address, pack("<I", 0x0302DD88), pack("<I", DMA_BUFFER_192))
    for address in (0x0307FEF4, 0x030800E0, 0x03080414):
        replace(address, assemble("add.w r0, r1, r0, lsl #11", address),
                assemble("add.w r0, r1, r0, lsl #12", address))
    for address in (0x0307FF48, 0x0307FF6C):
        replace(address, assemble("mov.w r1, #0x1000", address),
                assemble("mov.w r1, #0x2000", address))


def install_format_display(image, image_base, mod11_end_offset):
    load_address, run_address, length = unpack_from("<III", image, MODULE9_RECORD)
    if (
        load_address != image_base + UI_CODE_OFFSET - 0x200
        or run_address != UI_CODE_BASE
        or length != UI_CODE_SIZE
    ):
        raise ValueError("Unexpected module 9 layout")

    ui_overlay = bytearray(image[UI_CODE_OFFSET:UI_CODE_OFFSET + UI_CODE_SIZE])
    ui_source = Path(__file__).with_name("uac_format_display.S").read_text(encoding="utf-8")
    ui_extension = assemble_diagnostics(ui_source, UI_EXTENSION_BASE)

    hooks = (
        (0x03081C1A, "e6f7affe", UI_EXTENSION_BASE + 0),
        (0x03081F3A, "e1f747ff", UI_EXTENSION_BASE + 4),
        (0x03081FB6, "fef77ff9", UI_EXTENSION_BASE + 8),
    )
    for address, expected_hex, target in hooks:
        offset = address - UI_CODE_BASE
        expected = bytes.fromhex(expected_hex)
        if ui_overlay[offset:offset + 4] != expected:
            raise ValueError(f"Unexpected module 9 instruction at 0x{address:08X}")
        branch = assemble(f"bl 0x{target:08x}", address)
        if len(branch) != 4:
            raise ValueError(f"Invalid Thumb branch at 0x{address:08X}")
        ui_overlay[offset:offset + 4] = branch

    ui_overlay.extend(ui_extension)
    ui_overlay.extend(bytes(-len(ui_overlay) % 4))
    if UI_CODE_BASE + len(ui_overlay) > UI_CODE_LIMIT:
        raise ValueError("Module 9 format-display extension exceeds safe RAM limit")

    mod9_offset = (mod11_end_offset + 3) & ~3
    mod9_end = mod9_offset + len(ui_overlay)
    if mod9_end > PADDING_END or any(image[mod9_offset:mod9_end]):
        raise ValueError("Module 9 relocation requires zero padding")

    image[mod9_offset:mod9_end] = ui_overlay
    pack_into(
        "<III",
        image,
        MODULE9_RECORD,
        image_base + mod9_offset - 0x200,
        UI_CODE_BASE,
        len(ui_overlay),
    )


def enable_high_speed(image, out_token_handler=None):
    def replace(address, original, updated):
        offset = USB_CODE_OFFSET + address - USB_CODE_BASE
        old = assemble(original, address)
        new = assemble_diagnostics(updated.replace("; ", "\n"), address)
        if len(old) != len(new) or image[offset:offset + len(old)] != old:
            raise ValueError(f"Unexpected USB driver instruction at 0x{address:08X}")
        image[offset:offset + len(old)] = new

    # Pass the stock storage mode's high-speed negotiation argument to the
    # USB core for DAC mode as well. Hosts without HS can still select FS.
    replace(0x0307E994, "ands r0,r5,#4; it ne; movne r0,#1",
            "movs r0,#0; nop; nop; nop")

    # Read wTotalLength from whichever speed's descriptor was selected.
    replace(
        0x0307F7EC,
        "ldrb r0,[r7,#12]; ldrh r4,[r5,#6]; cmp r0,r4; it lo; movlo r4,r0; "
        "cmp.w r8,#3; ite eq; ldreq r1,[r7,#16]; ldrne r1,[r7,#20]",
        "cmp.w r8,#3; ite eq; ldreq r1,[r7,#16]; ldrne r1,[r7,#20]; "
        "ldrh r0,[r1,#2]; ldrh r4,[r5,#6]; cmp r0,r4; it lo; movlo r4,r0",
    )
    if out_token_handler is not None:
        # OUTTKNEPDIS is enabled only by the revised audio endpoint. Other
        # classes keep their original interrupt mask and acknowledgement.
        replace(
            0x0307F710,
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
        description="Build the ECHO V2.0.0 USB DAC multi-format test image."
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
        help="Show active USB DAC PCM format (XXbit / XXXkHz) in top bar on 0215",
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

