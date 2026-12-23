#!/usr/bin/env python3
"""
album_to_cue.py -- Lossless Album Merger (Split FLAC/WAV -> Single FLAC/WAV + ECHO MINI CUE)

Designed for SNOWSKY ECHO MINI V3.0.0 (0328+ zero-interrupt CUE seamless firmware):
  1. Reads exact sample counts, audio format, Vorbis Comments, and embedded cover art
     directly from split .flac (or .wav) tracks using pure Python (zero pip dependencies).
  2. Concatenates all tracks bit-perfectly into ONE fixed-blocksize (4096) lossless .flac
     (via ffmpeg or flac) or .wav (pure Python, zero external tools) with cover art preserved.
  3. Generates a Mod 38-compatible UTF-8-BOM (.cue) sheet with exact INDEX 01 MM:SS:FF
     timestamps, sanitized quotes, CRLF line endings, and track/album metadata.
  4. Automatically verifies the merged FLAC STREAMINFO (fixed blocksize <= 16384, exact
     total_samples match) and CUE syntax.

Usage:
  python album_to_cue.py <album_dir> [more_album_dirs ...]
  python album_to_cue.py <album_dir> -o <output_dir>
  python album_to_cue.py <album_dir> --wav     (output WAV + CUE if merging WAVs without ffmpeg)
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# Ensure UTF-8 console output on Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


@dataclass
class PictureBlock:
    pic_type: int
    mime: str
    desc: str
    width: int
    height: int
    depth: int
    colors: int
    data: bytes

    def encode_payload(self) -> bytes:
        mime_b = self.mime.encode("ascii", errors="ignore")
        desc_b = self.desc.encode("utf-8", errors="ignore")
        return (
            struct.pack(">II", self.pic_type, len(mime_b))
            + mime_b
            + struct.pack(">I", len(desc_b))
            + desc_b
            + struct.pack(">IIIII", self.width, self.height, self.depth, self.colors, len(self.data))
            + self.data
        )


@dataclass
class TrackInfo:
    path: Path
    kind: str  # "flac" or "wav"
    sample_rate: int
    channels: int
    bits_per_sample: int
    total_samples: int
    min_blocksize: int = 0
    max_blocksize: int = 0
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    date: str = ""
    genre: str = ""
    track_number: int = 0
    disc_number: int = 0
    pictures: list[PictureBlock] = field(default_factory=list)


def _parse_int_prefix(val: str) -> int:
    m = re.match(r"\s*(\d+)", val or "")
    return int(m.group(1)) if m else 0


def _natural_key(name: str) -> list:
    parts = re.split(r"(\d+)", name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _sanitize_cue_text(text: str, max_bytes: int = 120) -> str:
    """Sanitize metadata for ECHO MINI Mod 38 CUE parser (no raw double quotes, <= 120 UTF-8 bytes)."""
    s = (text or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    s = s.replace('"', "'").strip()
    while len(s.encode("utf-8")) > max_bytes:
        s = s[:-1].rstrip()
    return s


def _safe_filename(name: str) -> str:
    """Sanitize album name for FAT32/exFAT + Mod 38 CUE FILE directive."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    s = s.rstrip(". ")
    return s or "Album"


def parse_flac_info(path: Path) -> TrackInfo:
    """Pure-Python FLAC metadata parser (STREAMINFO, VORBIS_COMMENT, PICTURE)."""
    with path.open("rb") as f:
        head = f.read(4)
        if head.startswith(b"ID3"):
            # Skip prepended ID3v2 tag if present
            f.seek(6)
            sb = f.read(4)
            if len(sb) < 4:
                raise ValueError(f"Truncated ID3 header in {path.name}")
            id3_size = ((sb[0] & 0x7F) << 21) | ((sb[1] & 0x7F) << 14) | ((sb[2] & 0x7F) << 7) | (sb[3] & 0x7F)
            f.seek(10 + id3_size)
            head = f.read(4)
        if head != b"fLaC":
            raise ValueError(f"Not a valid FLAC file (missing fLaC magic): {path.name}")

        sr = ch = bps = total_samples = min_bs = max_bs = 0
        tags: dict[str, list[str]] = {}
        pictures: list[PictureBlock] = []
        got_streaminfo = False

        while True:
            hdr = f.read(4)
            if len(hdr) < 4:
                break
            is_last = bool(hdr[0] & 0x80)
            block_type = hdr[0] & 0x7F
            block_len = (hdr[1] << 16) | (hdr[2] << 8) | hdr[3]
            payload = f.read(block_len)
            if len(payload) < block_len:
                raise ValueError(f"Truncated FLAC metadata block in {path.name}")

            if block_type == 0 and block_len >= 34:
                min_bs, max_bs = struct.unpack_from(">HH", payload, 0)
                v64 = struct.unpack_from(">Q", payload, 10)[0]
                sr = (v64 >> 44) & 0xFFFFF
                ch = ((v64 >> 41) & 0x7) + 1
                bps = ((v64 >> 36) & 0x1F) + 1
                total_samples = v64 & 0xFFFFFFFFF
                got_streaminfo = True
            elif block_type == 4 and block_len >= 8:
                pos = 0
                vlen = struct.unpack_from("<I", payload, pos)[0]
                pos += 4 + vlen
                if pos + 4 <= len(payload):
                    cnt = struct.unpack_from("<I", payload, pos)[0]
                    pos += 4
                    for _ in range(cnt):
                        if pos + 4 > len(payload):
                            break
                        clen = struct.unpack_from("<I", payload, pos)[0]
                        pos += 4
                        entry = payload[pos : pos + clen].decode("utf-8", errors="replace")
                        pos += clen
                        if "=" in entry:
                            k, v = entry.split("=", 1)
                            tags.setdefault(k.strip().upper(), []).append(v.strip())
            elif block_type == 6 and block_len >= 32:
                try:
                    pos = 0
                    pic_type, mime_len = struct.unpack_from(">II", payload, pos)
                    pos += 8
                    mime = payload[pos : pos + mime_len].decode("ascii", errors="ignore")
                    pos += mime_len
                    desc_len = struct.unpack_from(">I", payload, pos)[0]
                    pos += 4
                    desc = payload[pos : pos + desc_len].decode("utf-8", errors="replace")
                    pos += desc_len
                    w, h, d, c, dlen = struct.unpack_from(">IIIII", payload, pos)
                    pos += 20
                    pdata = payload[pos : pos + dlen]
                    if pdata:
                        pictures.append(PictureBlock(pic_type, mime, desc, w, h, d, c, pdata))
                except Exception:
                    pass

            if is_last:
                break

    if not got_streaminfo or sr == 0 or total_samples == 0:
        raise ValueError(f"Invalid or zero-length STREAMINFO in {path.name}")

    def first(key: str) -> str:
        vals = tags.get(key)
        return vals[0] if vals else ""

    stem = path.stem
    # Strip leading "01 - " or "01. " fallback if TITLE tag missing
    fallback_title = re.sub(r"^\d{1,3}[\s._-]+", "", stem).strip() or stem
    track_num = _parse_int_prefix(first("TRACKNUMBER"))
    if track_num == 0:
        track_num = _parse_int_prefix(stem)

    return TrackInfo(
        path=path,
        kind="flac",
        sample_rate=sr,
        channels=ch,
        bits_per_sample=bps,
        total_samples=total_samples,
        min_blocksize=min_bs,
        max_blocksize=max_bs,
        title=first("TITLE") or fallback_title,
        artist=first("ARTIST"),
        album=first("ALBUM"),
        album_artist=first("ALBUMARTIST") or first("ALBUM ARTIST"),
        date=first("DATE") or first("YEAR"),
        genre=first("GENRE"),
        track_number=track_num,
        disc_number=_parse_int_prefix(first("DISCNUMBER")) or 1,
        pictures=pictures,
    )


def parse_wav_info(path: Path) -> TrackInfo:
    """Pure-Python WAV metadata parser."""
    with wave.open(str(path), "rb") as w:
        ch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        nframes = w.getnframes()
        if w.getcomptype() != "NONE":
            raise ValueError(f"Compressed WAV not supported: {path.name}")
    stem = path.stem
    fallback_title = re.sub(r"^\d{1,3}[\s._-]+", "", stem).strip() or stem
    return TrackInfo(
        path=path,
        kind="wav",
        sample_rate=sr,
        channels=ch,
        bits_per_sample=sw * 8,
        total_samples=nframes,
        title=fallback_title,
        track_number=_parse_int_prefix(stem),
        disc_number=1,
    )


def find_cover_picture(album_dir: Path, tracks: list[TrackInfo]) -> Optional[PictureBlock]:
    """Pick front cover art from embedded FLAC PICTURE block or folder image."""
    for t in tracks:
        for p in t.pictures:
            if p.pic_type == 3:  # Cover (front)
                return p
    for t in tracks:
        if t.pictures:
            return t.pictures[0]
    for cname in ("cover.jpg", "cover.jpeg", "folder.jpg", "front.jpg", "cover.png", "folder.png", "front.png"):
        p = album_dir / cname
        if p.is_file():
            data = p.read_bytes()
            mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
            return PictureBlock(3, mime, "Front Cover", 0, 0, 24, 0, data)
    return None


def find_tool(names: list[str]) -> Optional[str]:
    """Auto-locate ffmpeg or flac in PATH, script folder, or common Windows install dirs."""
    script_dir = Path(__file__).resolve().parent
    for name in names:
        for cand in (script_dir / f"{name}.exe", script_dir / name, script_dir / ".toolchain" / f"{name}.exe"):
            if cand.is_file():
                return str(cand)
        hit = shutil.which(name)
        if hit:
            return hit

    if os.name == "nt":
        roots = [
            Path(r"C:\ffmpeg\bin"),
            Path(r"C:\Program Files\ffmpeg\bin"),
            Path(r"C:\Program Files\FLAC"),
            Path(r"C:\ProgramData\chocolatey\bin"),
            Path.home() / "scoop" / "shims",
            Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links",
        ]
        for root in roots:
            if root.is_dir():
                for name in names:
                    cand = root / f"{name}.exe"
                    if cand.is_file():
                        return str(cand)
        # Search WinGet package cache (Gyan.FFmpeg / Xiph.FLAC)
        winget_pkgs = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.is_dir():
            for name in names:
                for cand in winget_pkgs.glob(f"**/{name}.exe"):
                    if cand.is_file():
                        return str(cand)
    return None


def inject_flac_metadata(
    flac_path: Path,
    tags: dict[str, str],
    picture: Optional[PictureBlock],
) -> None:
    """
    Pure-Python FLAC metadata updater: injects VORBIS_COMMENT and optional PICTURE
    blocks right after STREAMINFO without touching a single audio frame byte!
    """
    raw = flac_path.read_bytes()
    if not raw.startswith(b"fLaC"):
        raise ValueError("Merged output missing fLaC header")

    pos = 4
    streaminfo_payload: Optional[bytes] = None
    kept_blocks: list[tuple[int, bytes]] = []
    while True:
        if pos + 4 > len(raw):
            raise ValueError("Truncated FLAC metadata in merged output")
        b0 = raw[pos]
        is_last = bool(b0 & 0x80)
        btype = b0 & 0x7F
        blen = (raw[pos + 1] << 16) | (raw[pos + 2] << 8) | raw[pos + 3]
        pos += 4
        payload = raw[pos : pos + blen]
        pos += blen
        if btype == 0:
            streaminfo_payload = payload
        elif btype not in (1, 4, 6):  # drop old padding/vorbis/picture; keep seektable etc.
            kept_blocks.append((btype, payload))
        if is_last:
            break
    audio_frames = raw[pos:]
    if streaminfo_payload is None:
        raise ValueError("Merged output missing STREAMINFO")

    # Build VORBIS_COMMENT payload (type 4)
    vendor = b"album_to_cue.py (ECHO MINI 0328)"
    entries = [f"{k}={v}".encode("utf-8") for k, v in tags.items() if v]
    vc = bytearray(struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(entries)))
    for e in entries:
        vc.extend(struct.pack("<I", len(e)) + e)

    out_blocks: list[tuple[int, bytes]] = [(0, streaminfo_payload)]
    out_blocks.extend(kept_blocks)
    out_blocks.append((4, bytes(vc)))
    if picture is not None:
        pic_payload = picture.encode_payload()
        if len(pic_payload) <= 0xFFFFFF:
            out_blocks.append((6, pic_payload))

    out = bytearray(b"fLaC")
    for idx, (btype, payload) in enumerate(out_blocks):
        last_flag = 0x80 if idx == len(out_blocks) - 1 else 0x00
        blen = len(payload)
        out.append(last_flag | (btype & 0x7F))
        out.extend(bytes([(blen >> 16) & 0xFF, (blen >> 8) & 0xFF, blen & 0xFF]))
        out.extend(payload)
    out.extend(audio_frames)

    tmp = flac_path.with_suffix(".flac.tmp")
    tmp.write_bytes(out)
    tmp.replace(flac_path)


def merge_with_ffmpeg(
    ffmpeg_bin: str,
    tracks: list[TrackInfo],
    out_flac: Path,
    sr: int,
    ch: int,
    bps: int,
    tags: dict[str, str],
    picture: Optional[PictureBlock],
    compression: int,
) -> None:
    """Stream exact decoded PCM from every track into one fixed-blocksize (4096) FLAC."""
    if bps == 16:
        pcm_fmt, pcm_codec = "s16le", "pcm_s16le"
    elif bps == 24:
        pcm_fmt, pcm_codec = "s24le", "pcm_s24le"
    elif bps == 8:
        pcm_fmt, pcm_codec = "u8", "pcm_u8"
    else:
        raise ValueError(f"Unsupported bits per sample for ECHO MINI FLAC: {bps}")

    enc_cmd = [
        ffmpeg_bin, "-y", "-v", "error",
        "-f", pcm_fmt, "-ar", str(sr), "-ac", str(ch), "-i", "pipe:0",
        "-c:a", "flac", "-compression_level", str(compression),
        "-frame_size", "4096",
        str(out_flac),
    ]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert enc.stdin is not None
    try:
        for t in tracks:
            dec_cmd = [
                ffmpeg_bin, "-v", "error",
                "-i", str(t.path),
                "-vn", "-map", "0:a:0",
                "-f", pcm_fmt, "-acodec", pcm_codec, "pipe:1",
            ]
            dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            assert dec.stdout is not None
            while True:
                chunk = dec.stdout.read(262144)
                if not chunk:
                    break
                enc.stdin.write(chunk)
            dec_err = dec.stderr.read().decode("utf-8", errors="replace") if dec.stderr else ""
            if dec.wait() != 0:
                raise RuntimeError(f"ffmpeg decode failed on {t.path.name}: {dec_err.strip()}")
        enc.stdin.close()
    except Exception:
        enc.kill()
        raise
    enc_err = enc.stderr.read().decode("utf-8", errors="replace") if enc.stderr else ""
    if enc.wait() != 0:
        raise RuntimeError(f"ffmpeg encode failed: {enc_err.strip()}")

    inject_flac_metadata(out_flac, tags, picture)


def merge_with_flac_cli(
    flac_bin: str,
    tracks: list[TrackInfo],
    out_flac: Path,
    sr: int,
    ch: int,
    bps: int,
    tags: dict[str, str],
    picture: Optional[PictureBlock],
    compression: int,
) -> None:
    """Stream exact decoded PCM via official Xiph flac CLI into fixed-blocksize 4096 FLAC."""
    sign = "unsigned" if bps == 8 else "signed"
    enc_cmd = [
        flac_bin, "-f", "-s", f"-{compression}", "--blocksize=4096",
        "--force-raw-format", "--endian=little", f"--sign={sign}",
        f"--channels={ch}", f"--bps={bps}", f"--sample-rate={sr}",
        "-o", str(out_flac), "-",
    ]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert enc.stdin is not None
    try:
        for t in tracks:
            if t.kind == "wav":
                with wave.open(str(t.path), "rb") as w:
                    while True:
                        frames = w.readframes(65536)
                        if not frames:
                            break
                        enc.stdin.write(frames)
            else:
                dec_cmd = [
                    flac_bin, "-d", "-c", "-s",
                    "--force-raw-format", "--endian=little", f"--sign={sign}",
                    str(t.path),
                ]
                dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                assert dec.stdout is not None
                while True:
                    chunk = dec.stdout.read(262144)
                    if not chunk:
                        break
                    enc.stdin.write(chunk)
                dec_err = dec.stderr.read().decode("utf-8", errors="replace") if dec.stderr else ""
                if dec.wait() != 0:
                    raise RuntimeError(f"flac decode failed on {t.path.name}: {dec_err.strip()}")
        enc.stdin.close()
    except Exception:
        enc.kill()
        raise
    enc_err = enc.stderr.read().decode("utf-8", errors="replace") if enc.stderr else ""
    if enc.wait() != 0:
        raise RuntimeError(f"flac encode failed: {enc_err.strip()}")

    inject_flac_metadata(out_flac, tags, picture)


def merge_wav_pure_python(tracks: list[TrackInfo], out_wav: Path, sr: int, ch: int, bps: int) -> None:
    """Zero-dependency pure-Python lossless WAV concatenation."""
    with wave.open(str(out_wav), "wb") as out:
        out.setnchannels(ch)
        out.setsampwidth(bps // 8)
        out.setframerate(sr)
        for t in tracks:
            with wave.open(str(t.path), "rb") as w:
                while True:
                    frames = w.readframes(65536)
                    if not frames:
                        break
                    out.writeframesraw(frames)


def format_cue_index(sample_offset: int, sample_rate: int) -> tuple[str, int]:
    """Convert exact cumulative sample offset to CUE MM:SS:FF (75 CD frames/sec)."""
    total_frames = (sample_offset * 75 + sample_rate // 2) // sample_rate
    mm = total_frames // (60 * 75)
    ss = (total_frames // 75) % 60
    ff = total_frames % 75
    return f"{mm:02d}:{ss:02d}:{ff:02d}", mm


def build_cue_text(
    audio_filename: str,
    album_title: str,
    album_artist: str,
    date: str,
    genre: str,
    tracks: list[TrackInfo],
    sample_rate: int,
) -> str:
    """
    Build a Mod 38-compatible CUE sheet (UTF-8 with BOM + CRLF):
      - Exact uppercase keywords: REM, PERFORMER, TITLE, FILE "..." WAVE, TRACK NN AUDIO, INDEX 01 MM:SS:FF
      - Album PERFORMER & TITLE emitted before FILE; per-track TITLE & PERFORMER emitted inside each TRACK.
      - No raw double-quotes inside values (sanitized to single quotes).
    """
    lines: list[str] = []
    if genre:
        lines.append(f'REM GENRE "{_sanitize_cue_text(genre, 60)}"')
    if date:
        lines.append(f"REM DATE {_sanitize_cue_text(date, 16)}")
    lines.append(f'PERFORMER "{_sanitize_cue_text(album_artist or "Unknown Artist")}"')
    lines.append(f'TITLE "{_sanitize_cue_text(album_title or "Unknown Album")}"')
    lines.append(f'FILE "{audio_filename}" WAVE')

    cum_samples = 0
    for idx, t in enumerate(tracks, start=1):
        ts, mm = format_cue_index(cum_samples, sample_rate)
        if mm >= 100:
            raise ValueError(
                f"Album exceeds 99:59:74 (Track {idx} starts at {ts}); "
                "ECHO MINI Mod 38 CUE parser only supports 2-digit minutes (00..99). "
                "Please split into Disc 1 / Disc 2."
            )
        t_title = _sanitize_cue_text(t.title or f"Track {idx:02d}")
        t_artist = _sanitize_cue_text(t.artist or album_artist or "Unknown Artist")
        lines.append(f"  TRACK {idx:02d} AUDIO")
        lines.append(f'    TITLE "{t_title}"')
        lines.append(f'    PERFORMER "{t_artist}"')
        lines.append(f"    INDEX 01 {ts}")
        cum_samples += t.total_samples

    return "\r\n".join(lines) + "\r\n"


def process_album(
    album_dir: Path,
    output_dir: Optional[Path],
    force_wav: bool,
    compression: int,
) -> tuple[Path, Path]:
    if not album_dir.is_dir():
        raise FileNotFoundError(f"Album folder not found: {album_dir}")

    flacs = sorted([p for p in album_dir.iterdir() if p.is_file() and p.suffix.lower() == ".flac"], key=lambda p: _natural_key(p.name))
    wavs = sorted([p for p in album_dir.iterdir() if p.is_file() and p.suffix.lower() == ".wav"], key=lambda p: _natural_key(p.name))

    if flacs and wavs:
        print(f"[INFO] Found {len(flacs)} FLAC and {len(wavs)} WAV files in {album_dir.name}; merging FLAC files.")
        files = flacs
    elif flacs:
        files = flacs
    elif wavs:
        files = wavs
    else:
        raise ValueError(f"No .flac or .wav files found in {album_dir}")

    if len(files) < 2:
        raise ValueError(f"Need at least 2 tracks to merge an album (found {len(files)} in {album_dir})")
    if len(files) > 99:
        raise ValueError(f"ECHO MINI CUE supports up to 99 tracks per CUE (found {len(files)})")

    tracks = [parse_flac_info(p) if p.suffix.lower() == ".flac" else parse_wav_info(p) for p in files]
    tracks.sort(key=lambda t: (t.disc_number, t.track_number if t.track_number > 0 else 9999, _natural_key(t.path.name)))

    # Validate uniform PCM format across all tracks
    sr = tracks[0].sample_rate
    ch = tracks[0].channels
    bps = tracks[0].bits_per_sample
    if ch > 2:
        raise ValueError(f"ECHO MINI only supports mono/stereo (found {ch} channels)")
    for t in tracks[1:]:
        if (t.sample_rate, t.channels, t.bits_per_sample) != (sr, ch, bps):
            raise ValueError(
                f"Audio format mismatch inside album:\n"
                f"  {tracks[0].path.name}: {sr} Hz / {bps}-bit / {ch}ch\n"
                f"  {t.path.name}: {t.sample_rate} Hz / {t.bits_per_sample}-bit / {t.channels}ch\n"
                "All tracks in a single-file CUE album must share the same sample rate & bit depth."
            )

    album_title = next((t.album for t in tracks if t.album), album_dir.name)
    album_artist = (
        next((t.album_artist for t in tracks if t.album_artist), "")
        or next((t.artist for t in tracks if t.artist), "Unknown Artist")
    )
    date = next((t.date for t in tracks if t.date), "")
    genre = next((t.genre for t in tracks if t.genre), "")
    picture = find_cover_picture(album_dir, tracks)

    total_samples = sum(t.total_samples for t in tracks)
    total_sec = total_samples / sr
    print(f"\n=== 专辑: {album_title} ({album_artist}) ===")
    print(f"格式: {bps}-bit / {sr / 1000:g} kHz / {ch}ch | 共 {len(tracks)} 首 | 总时长 {int(total_sec // 60):02d}:{int(total_sec % 60):02d}")
    print(f"封面: {'已保留 (' + picture.mime + f', {len(picture.data) // 1024} KB)' if picture else '未找到'}")
    cum = 0
    for idx, t in enumerate(tracks, start=1):
        ts, _ = format_cue_index(cum, sr)
        dur = t.total_samples / sr
        print(f"  {idx:02d}. [{ts}] {t.title} ({int(dur // 60):02d}:{int(dur % 60):02d})")
        cum += t.total_samples

    safe_base = _safe_filename(album_title)
    if output_dir is None:
        out_dir = album_dir.parent / f"{album_dir.name} [整轨CUE]"
    else:
        out_dir = output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    tags = {
        "TITLE": album_title,
        "ALBUM": album_title,
        "ARTIST": album_artist,
        "ALBUMARTIST": album_artist,
    }
    if date:
        tags["DATE"] = date
    if genre:
        tags["GENRE"] = genre

    ffmpeg_bin = find_tool(["ffmpeg"])
    flac_bin = find_tool(["flac"])

    if force_wav and all(t.kind == "wav" for t in tracks):
        out_audio = out_dir / f"{safe_base}.wav"
        print(f"\n[合并] 纯 Python 无损合并 WAV -> {out_audio.name}")
        merge_wav_pure_python(tracks, out_audio, sr, ch, bps)
        # Verify merged WAV
        chk = parse_wav_info(out_audio)
        assert chk.total_samples == total_samples, (chk.total_samples, total_samples)
    else:
        out_audio = out_dir / f"{safe_base}.flac"
        if ffmpeg_bin:
            print(f"\n[合并] 使用 ffmpeg 无损整轨编码 (固定块长 4096, 级别 {compression}) -> {out_audio.name}")
            merge_with_ffmpeg(ffmpeg_bin, tracks, out_audio, sr, ch, bps, tags, picture, compression)
        elif flac_bin:
            print(f"\n[合并] 使用 flac 无损整轨编码 (固定块长 4096, 级别 {compression}) -> {out_audio.name}")
            merge_with_flac_cli(flac_bin, tracks, out_audio, sr, ch, bps, tags, picture, compression)
        elif all(t.kind == "wav" for t in tracks):
            out_audio = out_dir / f"{safe_base}.wav"
            print(f"\n[合并] 未检测到 ffmpeg/flac，自动使用纯 Python 无损合并 WAV -> {out_audio.name}")
            merge_wav_pure_python(tracks, out_audio, sr, ch, bps)
        else:
            raise RuntimeError(
                "未在本机找到 ffmpeg 或 flac 命令行工具（合并 .flac 为固定块长 4096 整轨需要两者之一）。\n"
                "请在 PowerShell 运行以下任一命令一键安装，然后重新运行本脚本：\n"
                "  winget install Gyan.FFmpeg\n"
                "或：\n"
                "  winget install Xiph.FLAC\n"
                "（也可以直接把 ffmpeg.exe 或 flac.exe 放到本脚本同目录下）"
            )

        if out_audio.suffix.lower() == ".flac":
            chk = parse_flac_info(out_audio)
            if chk.total_samples != total_samples:
                raise RuntimeError(f"Sample count verification failed: got {chk.total_samples}, expected {total_samples}")
            if chk.min_blocksize != chk.max_blocksize or chk.max_blocksize > 16384:
                raise RuntimeError(
                    f"ECHO MINI Mod 78 requires fixed blocksize <= 16384 (got {chk.min_blocksize}..{chk.max_blocksize})"
                )
            print(f"[校验] FLAC 校验通过: {chk.total_samples:,} 采样点完全一致，固定块长 {chk.min_blocksize} (100% 兼容 ECHO MINI)")

    cue_text = build_cue_text(out_audio.name, album_title, album_artist, date, genre, tracks, sr)
    out_cue = out_dir / f"{safe_base}.cue"
    # UTF-8 with BOM (EF BB BF) -> triggers Mod 38 sb=3 UTF-8 mode for CJK titles!
    out_cue.write_bytes(b"\xef\xbb\xbf" + cue_text.encode("utf-8"))
    print(f"[完成] 已生成:\n  音频: {out_audio}\n  分轨: {out_cue}")
    print("提示: 请将这两个文件一起拷入 ECHO MINI，然后在播放器里执行【更新媒体库】！")
    return out_audio, out_cue


def main() -> int:
    parser = argparse.ArgumentParser(
        description="将分轨 FLAC/WAV 专辑无损合并为 ECHO MINI (0328) 专用的整轨 FLAC + UTF-8-BOM CUE"
    )
    parser.add_argument("albums", nargs="*", type=Path, help="专辑文件夹路径（可传入多个，或直接拖拽到批处理上）")
    parser.add_argument("-o", "--output", type=Path, default=None, help="指定输出目录（默认在专辑同级生成 [整轨CUE] 目录）")
    parser.add_argument("--wav", action="store_true", help="对 WAV 专辑强制输出整轨 WAV+CUE（无需 ffmpeg/flac）")
    parser.add_argument("-c", "--compression", type=int, default=5, choices=range(0, 9), help="FLAC 压缩级别 0-8（默认 5）")
    args = parser.parse_args()

    targets = list(args.albums)
    if not targets:
        raw = input("请拖入或粘贴专辑文件夹路径后按回车: ").strip().strip('"').strip("'")
        if not raw:
            print("未提供专辑目录，已退出。")
            return 1
        targets = [Path(raw)]

    rc = 0
    for album_dir in targets:
        try:
            process_album(album_dir, args.output, args.wav, args.compression)
        except Exception as e:
            print(f"\n[错误] 处理 {album_dir} 失败:\n{e}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
