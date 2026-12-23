use base64::Engine as _;
use flacenc::bitsink::ByteSink;
use flacenc::component::BitRepr;
use flacenc::config::Encoder as FlacEncoderConfig;
use flacenc::error::{SourceError, Verify, VerifyError};
use flacenc::source::{Fill, Source};
use image::codecs::jpeg::JpegEncoder;
use image::imageops::FilterType;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

#[derive(Clone, Debug)]
pub struct PictureBlock {
    pub pic_type: u32,
    pub mime: String,
    pub desc: String,
    pub width: u32,
    pub height: u32,
    pub depth: u32,
    pub colors: u32,
    pub data: Vec<u8>,
}

impl PictureBlock {
    pub fn encode_payload(&self) -> Vec<u8> {
        let mime_b = self.mime.as_bytes();
        let desc_b = self.desc.as_bytes();
        let mut out = Vec::with_capacity(32 + mime_b.len() + desc_b.len() + self.data.len());
        out.extend_from_slice(&self.pic_type.to_be_bytes());
        out.extend_from_slice(&(mime_b.len() as u32).to_be_bytes());
        out.extend_from_slice(mime_b);
        out.extend_from_slice(&(desc_b.len() as u32).to_be_bytes());
        out.extend_from_slice(desc_b);
        out.extend_from_slice(&self.width.to_be_bytes());
        out.extend_from_slice(&self.height.to_be_bytes());
        out.extend_from_slice(&self.depth.to_be_bytes());
        out.extend_from_slice(&self.colors.to_be_bytes());
        out.extend_from_slice(&(self.data.len() as u32).to_be_bytes());
        out.extend_from_slice(&self.data);
        out
    }

    pub fn to_data_url(&self) -> String {
        let b64 = base64::engine::general_purpose::STANDARD.encode(&self.data);
        let mime = if self.mime.is_empty() {
            "image/jpeg"
        } else {
            &self.mime
        };
        format!("data:{};base64,{}", mime, b64)
    }

    /// Normalize any cover image (PNG / WebP / BMP / Progressive JPEG / >1000px) to
    /// ECHO MINI-native Baseline JPEG (image/jpeg, <= 500x500 px, Q88).
    /// ECHO MINI Mod 18 only supports Baseline JPEG/BMP, and Mod 27 rejects >1000x1000 px!
    pub fn normalize_for_echo(&self) -> PictureBlock {
        let Ok(img) = image::load_from_memory(&self.data) else {
            return self.clone();
        };
        let (orig_w, orig_h) = (img.width(), img.height());
        let max_dim = 500u32;
        let resized = if orig_w > max_dim || orig_h > max_dim {
            img.resize(max_dim, max_dim, FilterType::Lanczos3)
        } else {
            img
        };
        let rgb = resized.to_rgb8();
        let (w, h) = (rgb.width(), rgb.height());
        let mut jpeg_buf = Vec::with_capacity(64 * 1024);
        let mut enc = JpegEncoder::new_with_quality(&mut jpeg_buf, 88);
        if enc
            .encode(&rgb, w, h, image::ExtendedColorType::Rgb8)
            .is_ok()
            && !jpeg_buf.is_empty()
        {
            PictureBlock {
                pic_type: 3,
                mime: "image/jpeg".to_string(),
                desc: "Front Cover".to_string(),
                width: w,
                height: h,
                depth: 24,
                colors: 0,
                data: jpeg_buf,
            }
        } else {
            self.clone()
        }
    }
}

fn parse_picture_payload(payload: &[u8]) -> Option<PictureBlock> {
    if payload.len() < 32 {
        return None;
    }
    let mut pos = 0usize;
    let pic_type = u32::from_be_bytes([payload[0], payload[1], payload[2], payload[3]]);
    let mime_len = u32::from_be_bytes([payload[4], payload[5], payload[6], payload[7]]) as usize;
    pos += 8;
    if pos + mime_len + 4 > payload.len() {
        return None;
    }
    let mime = String::from_utf8_lossy(&payload[pos..pos + mime_len]).to_string();
    pos += mime_len;
    let desc_len = u32::from_be_bytes([
        payload[pos],
        payload[pos + 1],
        payload[pos + 2],
        payload[pos + 3],
    ]) as usize;
    pos += 4;
    if pos + desc_len + 20 > payload.len() {
        return None;
    }
    let desc = String::from_utf8_lossy(&payload[pos..pos + desc_len]).to_string();
    pos += desc_len;
    let width = u32::from_be_bytes([
        payload[pos],
        payload[pos + 1],
        payload[pos + 2],
        payload[pos + 3],
    ]);
    let height = u32::from_be_bytes([
        payload[pos + 4],
        payload[pos + 5],
        payload[pos + 6],
        payload[pos + 7],
    ]);
    let depth = u32::from_be_bytes([
        payload[pos + 8],
        payload[pos + 9],
        payload[pos + 10],
        payload[pos + 11],
    ]);
    let colors = u32::from_be_bytes([
        payload[pos + 12],
        payload[pos + 13],
        payload[pos + 14],
        payload[pos + 15],
    ]);
    let dlen = u32::from_be_bytes([
        payload[pos + 16],
        payload[pos + 17],
        payload[pos + 18],
        payload[pos + 19],
    ]) as usize;
    pos += 20;
    if pos + dlen > payload.len() || dlen == 0 {
        return None;
    }
    Some(PictureBlock {
        pic_type,
        mime,
        desc,
        width,
        height,
        depth,
        colors,
        data: payload[pos..pos + dlen].to_vec(),
    })
}

#[derive(Clone, Debug)]
pub struct TrackMeta {
    pub path: PathBuf,
    pub kind: String, // "flac" | "wav"
    pub sample_rate: u32,
    pub channels: u16,
    pub bits_per_sample: u16,
    pub total_samples: u64,
    pub min_blocksize: u16,
    pub max_blocksize: u16,
    pub max_framesize: u32,
    pub title: String,
    pub artist: String,
    pub album: String,
    pub album_artist: String,
    pub date: String,
    pub genre: String,
    pub track_number: u32,
    pub disc_number: u32,
    pub embedded_lyrics: Option<String>,
    pub pictures: Vec<PictureBlock>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct TrackPreview {
    pub index: usize,
    pub filename: String,
    pub path: String,
    pub title: String,
    pub artist: String,
    pub start_cue: String,
    pub duration_sec: f64,
    pub total_samples: u64,
    pub disc_number: u32,
    pub track_number: u32,
    pub has_lyrics: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AlbumInspection {
    pub dir_path: String,
    pub dir_name: String,
    pub album_title: String,
    pub album_artist: String,
    pub date: String,
    pub genre: String,
    pub sample_rate: u32,
    pub channels: u16,
    pub bits_per_sample: u16,
    pub total_samples: u64,
    pub total_duration_sec: f64,
    pub source_kind: String, // "flac" | "wav"
    pub recommended_blocksize: u16,
    pub cover_data_url: Option<String>,
    pub cover_info: Option<String>,
    pub lyrics_count: usize,
    pub default_output_dir: String,
    pub tracks: Vec<TrackPreview>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct MergeRequest {
    pub dir_path: String,
    pub album_title: String,
    pub album_artist: String,
    pub date: String,
    pub genre: String,
    pub output_format: String, // "flac" | "wav"
    pub compression: u8,       // 0..=8
    pub output_dir: Option<String>,
    pub track_titles: Option<Vec<String>>,
    pub track_artists: Option<Vec<String>>,
}

#[derive(Clone, Debug, Serialize)]
pub struct MergeProgress {
    pub dir_path: String,
    pub stage: String,
    pub percent: f32,
    pub detail: String,
}

#[derive(Clone, Debug, Serialize)]
pub struct MergeResult {
    pub dir_path: String,
    pub output_audio: String,
    pub output_cue: String,
    pub output_lrc: Option<String>,
    pub output_dir: String,
    pub total_samples: u64,
    pub blocksize: u16,
    pub max_framesize: u32,
    pub track_count: usize,
    pub lyrics_tracks: usize,
    pub audio_size_bytes: u64,
    pub elapsed_ms: u64,
}

fn parse_int_prefix(s: &str) -> u32 {
    let trimmed = s.trim_start();
    let digits: String = trimmed.chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse::<u32>().unwrap_or(0)
}

fn strip_leading_track_num(stem: &str) -> String {
    let bytes = stem.as_bytes();
    let mut i = 0;
    while i < bytes.len() && bytes[i].is_ascii_digit() && i < 3 {
        i += 1;
    }
    if i > 0 && i < bytes.len() {
        let mut j = i;
        while j < bytes.len() && matches!(bytes[j], b' ' | b'.' | b'_' | b'-') {
            j += 1;
        }
        if j > i {
            let rest = stem[j..].trim();
            if !rest.is_empty() {
                return rest.to_string();
            }
        }
    }
    stem.to_string()
}

#[derive(Eq, PartialEq, Ord, PartialOrd)]
enum NatPart {
    Num(u64),
    Text(String),
}

fn natural_key(name: &str) -> Vec<NatPart> {
    let mut parts = Vec::new();
    let mut chars = name.chars().peekable();
    while let Some(&c) = chars.peek() {
        if c.is_ascii_digit() {
            let mut s = String::new();
            while let Some(&d) = chars.peek() {
                if d.is_ascii_digit() {
                    s.push(d);
                    chars.next();
                } else {
                    break;
                }
            }
            parts.push(NatPart::Num(s.parse::<u64>().unwrap_or(0)));
        } else {
            let mut s = String::new();
            while let Some(&ch) = chars.peek() {
                if !ch.is_ascii_digit() {
                    for lc in ch.to_lowercase() {
                        s.push(lc);
                    }
                    chars.next();
                } else {
                    break;
                }
            }
            parts.push(NatPart::Text(s));
        }
    }
    parts
}

pub fn sanitize_cue_text(text: &str, max_bytes: usize) -> String {
    let cleaned: String = text
        .chars()
        .map(|c| match c {
            '\r' | '\n' | '\t' => ' ',
            '"' => '\'',
            _ => c,
        })
        .collect();
    let mut s = cleaned.trim().to_string();
    while s.len() > max_bytes {
        s.pop();
        s = s.trim_end().to_string();
    }
    s
}

pub fn safe_filename(name: &str) -> String {
    let mut out = String::with_capacity(name.len());
    for c in name.trim().chars() {
        if matches!(
            c,
            '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*' | '\x00'..='\x1f'
        ) {
            out.push('_');
        } else {
            out.push(c);
        }
    }
    let trimmed = out.trim_end_matches(|c| c == '.' || c == ' ').to_string();
    if trimmed.is_empty() {
        "Album".to_string()
    } else {
        trimmed
    }
}

pub fn format_cue_index(sample_offset: u64, sample_rate: u32) -> (String, u64) {
    let sr = sample_rate as u64;
    let total_frames = (sample_offset * 75 + sr / 2) / sr;
    let mm = total_frames / (60 * 75);
    let ss = (total_frames / 75) % 60;
    let ff = total_frames % 75;
    (format!("{:02}:{:02}:{:02}", mm, ss, ff), mm)
}

/// Choose ECHO MINI Mod 78-safe fixed blocksize:
/// Mod 78 has a hardcoded 16,384-byte (0x4000) seek & decode frame buffer.
/// - 16-bit <= 48 kHz: 4096 samples (typical 8-12 KB < 16 KB)
/// - 24-bit or > 48 kHz: 2048 samples (max uncompressed 2048*2*3 = 12,288 B < 16,384 B ALWAYS!)
pub fn recommended_blocksize(bits_per_sample: u16, sample_rate: u32) -> u16 {
    if bits_per_sample >= 24 || sample_rate > 48_000 {
        2048
    } else {
        4096
    }
}

/// Decode text file supporting UTF-8 BOM, UTF-16LE, UTF-16BE, UTF-8, and GBK/GB18030!
fn decode_lrc_bytes(raw: &[u8]) -> String {
    if raw.starts_with(&[0xEF, 0xBB, 0xBF]) {
        return String::from_utf8_lossy(&raw[3..]).into_owned();
    }
    if raw.starts_with(&[0xFF, 0xFE]) {
        let (s, _, _) = encoding_rs::UTF_16LE.decode(&raw[2..]);
        return s.into_owned();
    }
    if raw.starts_with(&[0xFE, 0xFF]) {
        let (s, _, _) = encoding_rs::UTF_16BE.decode(&raw[2..]);
        return s.into_owned();
    }
    if let Ok(s) = std::str::from_utf8(raw) {
        return s.to_string();
    }
    let (s, _, _) = encoding_rs::GB18030.decode(raw);
    s.into_owned()
}

/// Find sidecar .lrc file or embedded FLAC LYRICS for a track
fn find_track_lyrics(_album_dir: &Path, track: &TrackMeta, lrc_files: &[PathBuf]) -> Option<String> {
    let audio_stem = track
        .path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_lowercase();
    let norm_title = track.title.trim().to_lowercase();

    // 1. Exact stem match (e.g., "01 缸.flac" -> "01 缸.lrc")
    for lp in lrc_files {
        let lstem = lp
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_lowercase();
        if lstem == audio_stem {
            if let Ok(raw) = fs::read(lp) {
                return Some(decode_lrc_bytes(&raw));
            }
        }
    }
    // 2. Stripped title match (e.g., "缸.lrc" or "01. 缸.lrc")
    if !norm_title.is_empty() {
        for lp in lrc_files {
            let lstem = lp
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("")
                .to_lowercase();
            let lstripped = strip_leading_track_num(&lstem).to_lowercase();
            if lstem == norm_title || lstripped == norm_title {
                if let Ok(raw) = fs::read(lp) {
                    return Some(decode_lrc_bytes(&raw));
                }
            }
        }
    }
    // 3. Fallback to embedded FLAC LYRICS / UNSYNCEDLYRICS tag
    if let Some(emb) = &track.embedded_lyrics {
        if !emb.trim().is_empty() {
            return Some(emb.clone());
        }
    }
    None
}

/// Parse one LRC timestamp inside `[...]` -> milliseconds (supports MM:SS, MM:SS.xx, MM:SS.xxx, HH:MM:SS.xx)
fn parse_lrc_timestamp_ms(inner: &str) -> Option<u64> {
    let inner = inner.trim();
    let parts: Vec<&str> = inner.split(':').collect();
    if parts.len() < 2 || parts.len() > 3 {
        return None;
    }
    let (hh, mm_str, ss_part) = if parts.len() == 3 {
        (parts[0].parse::<u64>().ok()?, parts[1], parts[2])
    } else {
        (0u64, parts[0], parts[1])
    };
    let mm = mm_str.parse::<u64>().ok()?;
    let (ss_str, frac_str) = match ss_part.split_once('.') {
        Some((a, b)) => (a, b),
        None => (ss_part, ""),
    };
    let ss = ss_str.parse::<u64>().ok()?;
    let ms = if frac_str.is_empty() {
        0u64
    } else if frac_str.len() == 1 {
        frac_str.parse::<u64>().ok()? * 100
    } else if frac_str.len() == 2 {
        frac_str.parse::<u64>().ok()? * 10
    } else {
        frac_str[..3].parse::<u64>().ok()?
    };
    Some(((hh * 60 + mm) * 60 + ss) * 1000 + ms)
}

fn format_lrc_timestamp(total_ms: u64) -> String {
    let total_cs = (total_ms + 5) / 10;
    let cs = total_cs % 100;
    let total_sec = total_cs / 100;
    let ss = total_sec % 60;
    let mm = total_sec / 60;
    if mm >= 100 {
        // ECHO MINI Mod 27 (0x0307F20C) also natively parses [HH:MM:SS.xx] when char[6] == ':'!
        let hh = mm / 60;
        let rem_mm = mm % 60;
        format!("[{:02}:{:02}:{:02}.{:02}]", hh, rem_mm, ss, cs)
    } else {
        format!("[{:02}:{:02}.{:02}]", mm, ss, cs)
    }
}

/// Shift all LRC lines for a track by +offset_ms and return chronological (timestamp_ms, text) entries
fn parse_and_shift_lrc(lrc_text: &str, offset_ms: u64) -> Vec<(u64, String)> {
    let mut entries: Vec<(u64, String)> = Vec::new();
    for raw_line in lrc_text.lines() {
        let line = raw_line.trim();
        if line.is_empty() {
            continue;
        }
        let mut rest = line;
        let mut timestamps = Vec::new();
        while rest.starts_with('[') {
            if let Some(end) = rest.find(']') {
                let tag = &rest[1..end];
                if let Some(ts_ms) = parse_lrc_timestamp_ms(tag) {
                    timestamps.push(ts_ms);
                    rest = &rest[end + 1..];
                    continue;
                }
            }
            break;
        }
        if !timestamps.is_empty() {
            let lyric_body = rest.trim().to_string();
            for ts in timestamps {
                entries.push((offset_ms + ts, lyric_body.clone()));
            }
        }
    }
    entries
}

/// Build merged album-wide LRC text (UTF-8 BOM + CRLF) synchronized to the merged FLAC timeline
fn build_merged_lrc(
    album_dir: &Path,
    album_title: &str,
    album_artist: &str,
    tracks: &[TrackMeta],
    sample_rate: u32,
) -> (Option<String>, usize) {
    let lrc_files: Vec<PathBuf> = fs::read_dir(album_dir)
        .ok()
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| {
            p.is_file()
                && p.extension()
                    .and_then(|e| e.to_str())
                    .map(|e| e.eq_ignore_ascii_case("lrc"))
                    .unwrap_or(false)
        })
        .collect();

    let mut all_entries: Vec<(u64, usize, String)> = Vec::new();
    let mut matched_tracks = 0usize;
    let mut cum_samples = 0u64;
    let mut seq = 0usize;

    for t in tracks {
        let offset_ms = (cum_samples * 1000 + (sample_rate as u64) / 2) / (sample_rate as u64);
        if let Some(raw_lrc) = find_track_lyrics(album_dir, t, &lrc_files) {
            let shifted = parse_and_shift_lrc(&raw_lrc, offset_ms);
            if !shifted.is_empty() {
                matched_tracks += 1;
                for (ts, body) in shifted {
                    all_entries.push((ts, seq, body));
                    seq += 1;
                }
            }
        }
        cum_samples += t.total_samples;
    }

    if all_entries.is_empty() {
        return (None, 0);
    }

    all_entries.sort_by_key(|(ts, order, _)| (*ts, *order));
    let mut out = Vec::with_capacity(all_entries.len() + 3);
    out.push(format!("[al:{}]", sanitize_cue_text(album_title, 120)));
    out.push(format!("[ar:{}]", sanitize_cue_text(album_artist, 120)));
    for (ts, _, body) in all_entries {
        out.push(format!("{}{}", format_lrc_timestamp(ts), body));
    }
    (Some(format!("{}\r\n", out.join("\r\n"))), matched_tracks)
}

pub fn parse_flac_info(path: &Path) -> Result<TrackMeta, String> {
    let mut f = File::open(path).map_err(|e| format!("无法打开 {}: {}", path.display(), e))?;
    let mut head = [0u8; 4];
    f.read_exact(&mut head)
        .map_err(|_| format!("文件过短: {}", path.display()))?;

    if &head[..3] == b"ID3" {
        f.seek(SeekFrom::Start(6)).map_err(|e| e.to_string())?;
        let mut sb = [0u8; 4];
        f.read_exact(&mut sb)
            .map_err(|_| format!("ID3 头截断: {}", path.display()))?;
        let id3_size = (((sb[0] & 0x7F) as u64) << 21)
            | (((sb[1] & 0x7F) as u64) << 14)
            | (((sb[2] & 0x7F) as u64) << 7)
            | ((sb[3] & 0x7F) as u64);
        f.seek(SeekFrom::Start(10 + id3_size))
            .map_err(|e| e.to_string())?;
        f.read_exact(&mut head)
            .map_err(|_| format!("FLAC 头截断: {}", path.display()))?;
    }

    if &head != b"fLaC" {
        return Err(format!("不是有效的 FLAC 文件: {}", path.display()));
    }

    let mut sr = 0u32;
    let mut ch = 0u16;
    let mut bps = 0u16;
    let mut total_samples = 0u64;
    let mut min_bs = 0u16;
    let mut max_bs = 0u16;
    let mut max_fs = 0u32;
    let mut got_streaminfo = false;
    let mut tags: HashMap<String, Vec<String>> = HashMap::new();
    let mut pictures: Vec<PictureBlock> = Vec::new();

    loop {
        let mut hdr = [0u8; 4];
        if f.read_exact(&mut hdr).is_err() {
            break;
        }
        let is_last = (hdr[0] & 0x80) != 0;
        let block_type = hdr[0] & 0x7F;
        let block_len = ((hdr[1] as usize) << 16) | ((hdr[2] as usize) << 8) | (hdr[3] as usize);
        let mut payload = vec![0u8; block_len];
        f.read_exact(&mut payload)
            .map_err(|_| format!("FLAC 元数据块截断: {}", path.display()))?;

        if block_type == 0 && block_len >= 34 {
            min_bs = u16::from_be_bytes([payload[0], payload[1]]);
            max_bs = u16::from_be_bytes([payload[2], payload[3]]);
            max_fs = ((payload[7] as u32) << 16) | ((payload[8] as u32) << 8) | (payload[9] as u32);
            let v64 = u64::from_be_bytes([
                payload[10],
                payload[11],
                payload[12],
                payload[13],
                payload[14],
                payload[15],
                payload[16],
                payload[17],
            ]);
            sr = ((v64 >> 44) & 0xFFFFF) as u32;
            ch = (((v64 >> 41) & 0x7) + 1) as u16;
            bps = (((v64 >> 36) & 0x1F) + 1) as u16;
            total_samples = v64 & 0xF_FFFF_FFFF;
            got_streaminfo = true;
        } else if block_type == 4 && block_len >= 8 {
            let mut pos = 0usize;
            let vlen = u32::from_le_bytes([
                payload[pos],
                payload[pos + 1],
                payload[pos + 2],
                payload[pos + 3],
            ]) as usize;
            pos = pos.saturating_add(4).saturating_add(vlen);
            if pos + 4 <= payload.len() {
                let cnt = u32::from_le_bytes([
                    payload[pos],
                    payload[pos + 1],
                    payload[pos + 2],
                    payload[pos + 3],
                ]) as usize;
                pos += 4;
                for _ in 0..cnt {
                    if pos + 4 > payload.len() {
                        break;
                    }
                    let clen = u32::from_le_bytes([
                        payload[pos],
                        payload[pos + 1],
                        payload[pos + 2],
                        payload[pos + 3],
                    ]) as usize;
                    pos += 4;
                    if pos + clen > payload.len() {
                        break;
                    }
                    let entry = String::from_utf8_lossy(&payload[pos..pos + clen]);
                    pos += clen;
                    if let Some((k, v)) = entry.split_once('=') {
                        let key = k.trim().to_uppercase();
                        if key == "METADATA_BLOCK_PICTURE" {
                            if let Ok(decoded) =
                                base64::engine::general_purpose::STANDARD.decode(v.trim())
                            {
                                if let Some(pic) = parse_picture_payload(&decoded) {
                                    pictures.push(pic);
                                }
                            }
                        } else {
                            tags.entry(key).or_default().push(v.trim().to_string());
                        }
                    }
                }
            }
        } else if block_type == 6 {
            if let Some(pic) = parse_picture_payload(&payload) {
                pictures.push(pic);
            }
        }

        if is_last {
            break;
        }
    }

    if !got_streaminfo || sr == 0 || total_samples == 0 {
        return Err(format!("无效或空 STREAMINFO: {}", path.display()));
    }

    let first = |k: &str| -> String {
        tags.get(k)
            .and_then(|v| v.first())
            .cloned()
            .unwrap_or_default()
    };

    let stem = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("Track");
    let fallback_title = strip_leading_track_num(stem);
    let mut track_num = parse_int_prefix(&first("TRACKNUMBER"));
    if track_num == 0 {
        track_num = parse_int_prefix(stem);
    }
    let disc_num = parse_int_prefix(&first("DISCNUMBER")).max(1);
    let title = {
        let t = first("TITLE");
        if t.is_empty() { fallback_title } else { t }
    };
    let album_artist = {
        let a = first("ALBUMARTIST");
        if a.is_empty() { first("ALBUM ARTIST") } else { a }
    };
    let date = {
        let d = first("DATE");
        if d.is_empty() { first("YEAR") } else { d }
    };
    let embedded_lyrics = {
        let l1 = first("LYRICS");
        let l2 = first("UNSYNCEDLYRICS");
        if !l1.is_empty() {
            Some(l1)
        } else if !l2.is_empty() {
            Some(l2)
        } else {
            None
        }
    };

    Ok(TrackMeta {
        path: path.to_path_buf(),
        kind: "flac".to_string(),
        sample_rate: sr,
        channels: ch,
        bits_per_sample: bps,
        total_samples,
        min_blocksize: min_bs,
        max_blocksize: max_bs,
        max_framesize: max_fs,
        title,
        artist: first("ARTIST"),
        album: first("ALBUM"),
        album_artist,
        date,
        genre: first("GENRE"),
        track_number: track_num,
        disc_number: disc_num,
        embedded_lyrics,
        pictures,
    })
}

pub fn parse_wav_info(path: &Path) -> Result<TrackMeta, String> {
    let reader = hound::WavReader::open(path)
        .map_err(|e| format!("无法读取 WAV {}: {}", path.display(), e))?;
    let spec = reader.spec();
    if spec.sample_format != hound::SampleFormat::Int {
        return Err(format!("不支持浮点 WAV（请用 16/24-bit PCM）: {}", path.display()));
    }
    let ch = spec.channels;
    let total_samples = reader.duration() as u64;
    let stem = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("Track");
    Ok(TrackMeta {
        path: path.to_path_buf(),
        kind: "wav".to_string(),
        sample_rate: spec.sample_rate,
        channels: ch,
        bits_per_sample: spec.bits_per_sample,
        total_samples,
        min_blocksize: 0,
        max_blocksize: 0,
        max_framesize: 0,
        title: strip_leading_track_num(stem),
        artist: String::new(),
        album: String::new(),
        album_artist: String::new(),
        date: String::new(),
        genre: String::new(),
        track_number: parse_int_prefix(stem),
        disc_number: 1,
        embedded_lyrics: None,
        pictures: Vec::new(),
    })
}

fn find_cover_picture(album_dir: &Path, tracks: &[TrackMeta]) -> Option<PictureBlock> {
    for t in tracks {
        if let Some(p) = t.pictures.iter().find(|p| p.pic_type == 3) {
            return Some(p.clone());
        }
    }
    for t in tracks {
        if let Some(p) = t.pictures.first() {
            return Some(p.clone());
        }
    }
    for cname in [
        "cover.jpg",
        "cover.jpeg",
        "folder.jpg",
        "front.jpg",
        "cover.png",
        "folder.png",
        "front.png",
        "cover.webp",
        "cover.bmp",
    ] {
        let p = album_dir.join(cname);
        if p.is_file() {
            if let Ok(data) = fs::read(&p) {
                let mime = if cname.ends_with(".png") {
                    "image/png"
                } else if cname.ends_with(".webp") {
                    "image/webp"
                } else if cname.ends_with(".bmp") {
                    "image/bmp"
                } else {
                    "image/jpeg"
                };
                return Some(PictureBlock {
                    pic_type: 3,
                    mime: mime.to_string(),
                    desc: "Front Cover".to_string(),
                    width: 0,
                    height: 0,
                    depth: 24,
                    colors: 0,
                    data,
                });
            }
        }
    }
    // Fallback: any image file in the album folder (e.g. "瓦合.jpg")
    if let Ok(rd) = fs::read_dir(album_dir) {
        for entry in rd.flatten() {
            let p = entry.path();
            if !p.is_file() {
                continue;
            }
            let ext = p
                .extension()
                .and_then(|e| e.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if matches!(ext.as_str(), "jpg" | "jpeg" | "png" | "bmp" | "webp") {
                if let Ok(data) = fs::read(&p) {
                    let mime = match ext.as_str() {
                        "png" => "image/png",
                        "bmp" => "image/bmp",
                        "webp" => "image/webp",
                        _ => "image/jpeg",
                    };
                    return Some(PictureBlock {
                        pic_type: 3,
                        mime: mime.to_string(),
                        desc: "Front Cover".to_string(),
                        width: 0,
                        height: 0,
                        depth: 24,
                        colors: 0,
                        data,
                    });
                }
            }
        }
    }
    None
}

fn load_sorted_tracks(album_dir: &Path) -> Result<(Vec<TrackMeta>, String), String> {
    if !album_dir.is_dir() {
        return Err(format!("目录不存在: {}", album_dir.display()));
    }
    let mut flacs = Vec::new();
    let mut wavs = Vec::new();
    for entry in fs::read_dir(album_dir).map_err(|e| format!("读取目录失败: {}", e))? {
        let entry = entry.map_err(|e| e.to_string())?;
        let p = entry.path();
        if !p.is_file() {
            continue;
        }
        let ext = p
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        if ext == "flac" {
            flacs.push(p);
        } else if ext == "wav" {
            wavs.push(p);
        }
    }

    let (files, kind) = if !flacs.is_empty() {
        (flacs, "flac".to_string())
    } else if !wavs.is_empty() {
        (wavs, "wav".to_string())
    } else {
        return Err(format!(
            "目录 {} 中未找到 .flac 或 .wav 音频文件",
            album_dir.display()
        ));
    };

    if files.len() < 2 {
        return Err(format!(
            "至少需要 2 首曲目才能合并整轨（当前仅发现 {} 首）",
            files.len()
        ));
    }
    if files.len() > 99 {
        return Err(format!(
            "ECHO MINI CUE 最多支持 99 首曲目（当前有 {} 首）",
            files.len()
        ));
    }

    let mut tracks = Vec::with_capacity(files.len());
    for p in files {
        let meta = if kind == "flac" {
            parse_flac_info(&p)?
        } else {
            parse_wav_info(&p)?
        };
        tracks.push(meta);
    }

    tracks.sort_by(|a, b| {
        let ka = (
            a.disc_number,
            if a.track_number > 0 { a.track_number } else { 9999 },
            natural_key(
                a.path
                    .file_name()
                    .and_then(|s| s.to_str())
                    .unwrap_or_default(),
            ),
        );
        let kb = (
            b.disc_number,
            if b.track_number > 0 { b.track_number } else { 9999 },
            natural_key(
                b.path
                    .file_name()
                    .and_then(|s| s.to_str())
                    .unwrap_or_default(),
            ),
        );
        ka.cmp(&kb)
    });

    let sr = tracks[0].sample_rate;
    let ch = tracks[0].channels;
    let bps = tracks[0].bits_per_sample;
    if ch == 0 || ch > 2 {
        return Err(format!("ECHO MINI 仅支持单声道/双声道（检测到 {} 声道）", ch));
    }
    if !matches!(bps, 16 | 24) {
        return Err(format!("ECHO MINI 整轨合并仅支持 16-bit 或 24-bit（检测到 {}-bit）", bps));
    }
    for t in &tracks[1..] {
        if (t.sample_rate, t.channels, t.bits_per_sample) != (sr, ch, bps) {
            return Err(format!(
                "专辑内存在不同采样率或位深：\n  {} ({} Hz / {}-bit / {}ch)\n  {} ({} Hz / {}-bit / {}ch)\n整轨 CUE 要求所有曲目格式一致。",
                tracks[0].path.file_name().unwrap_or_default().to_string_lossy(),
                sr, bps, ch,
                t.path.file_name().unwrap_or_default().to_string_lossy(),
                t.sample_rate, t.bits_per_sample, t.channels
            ));
        }
    }

    Ok((tracks, kind))
}

pub fn inspect_album_dir(album_dir: &Path) -> Result<AlbumInspection, String> {
    let (tracks, source_kind) = load_sorted_tracks(album_dir)?;
    let sr = tracks[0].sample_rate;
    let ch = tracks[0].channels;
    let bps = tracks[0].bits_per_sample;
    let rec_bs = recommended_blocksize(bps, sr);

    let dir_name = album_dir
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("Album")
        .to_string();
    let album_title = tracks
        .iter()
        .find(|t| !t.album.is_empty())
        .map(|t| t.album.clone())
        .unwrap_or_else(|| dir_name.clone());
    let album_artist = tracks
        .iter()
        .find(|t| !t.album_artist.is_empty())
        .map(|t| t.album_artist.clone())
        .or_else(|| {
            tracks
                .iter()
                .find(|t| !t.artist.is_empty())
                .map(|t| t.artist.clone())
        })
        .unwrap_or_else(|| "Unknown Artist".to_string());
    let date = tracks
        .iter()
        .find(|t| !t.date.is_empty())
        .map(|t| t.date.clone())
        .unwrap_or_default();
    let genre = tracks
        .iter()
        .find(|t| !t.genre.is_empty())
        .map(|t| t.genre.clone())
        .unwrap_or_default();

    let pic = find_cover_picture(album_dir, &tracks).map(|p| p.normalize_for_echo());
    let cover_data_url = pic.as_ref().map(|p| p.to_data_url());
    let cover_info = pic.as_ref().map(|p| {
        if p.width > 0 && p.height > 0 {
            format!(
                "Baseline JPEG {}×{} · {} KB",
                p.width,
                p.height,
                (p.data.len() + 1023) / 1024
            )
        } else {
            format!("JPEG · {} KB", (p.data.len() + 1023) / 1024)
        }
    });

    let lrc_files: Vec<PathBuf> = fs::read_dir(album_dir)
        .ok()
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| {
            p.is_file()
                && p.extension()
                    .and_then(|e| e.to_str())
                    .map(|e| e.eq_ignore_ascii_case("lrc"))
                    .unwrap_or(false)
        })
        .collect();

    let mut cum = 0u64;
    let mut lyrics_count = 0usize;
    let mut previews = Vec::with_capacity(tracks.len());
    for (idx, t) in tracks.iter().enumerate() {
        let (ts, mm) = format_cue_index(cum, sr);
        if mm >= 100 {
            return Err(format!(
                "专辑总时长超过 99:59:74（第 {} 首起点 {}），ECHO MINI Mod 38 仅支持两位分钟数，请分碟合并。",
                idx + 1,
                ts
            ));
        }
        let has_lrc = find_track_lyrics(album_dir, t, &lrc_files)
            .map(|s| !parse_and_shift_lrc(&s, 0).is_empty())
            .unwrap_or(false);
        if has_lrc {
            lyrics_count += 1;
        }
        previews.push(TrackPreview {
            index: idx + 1,
            filename: t
                .path
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or_default()
                .to_string(),
            path: t.path.to_string_lossy().to_string(),
            title: t.title.clone(),
            artist: if t.artist.is_empty() {
                album_artist.clone()
            } else {
                t.artist.clone()
            },
            start_cue: ts,
            duration_sec: t.total_samples as f64 / sr as f64,
            total_samples: t.total_samples,
            disc_number: t.disc_number,
            track_number: t.track_number,
            has_lyrics: has_lrc,
        });
        cum += t.total_samples;
    }

    let default_output_dir = album_dir
        .parent()
        .unwrap_or(album_dir)
        .join(format!("{} [整轨CUE]", dir_name))
        .to_string_lossy()
        .to_string();

    Ok(AlbumInspection {
        dir_path: album_dir.to_string_lossy().to_string(),
        dir_name,
        album_title,
        album_artist,
        date,
        genre,
        sample_rate: sr,
        channels: ch,
        bits_per_sample: bps,
        total_samples: cum,
        total_duration_sec: cum as f64 / sr as f64,
        source_kind,
        recommended_blocksize: rec_bs,
        cover_data_url,
        cover_info,
        lyrics_count,
        default_output_dir,
        tracks: previews,
    })
}

/// Streaming multi-track sample source for flacenc (constant < 2 MB RAM even for 24-bit/192kHz Hi-Res!)
enum ActiveTrackReader {
    Flac(claxon::FlacReader<BufReader<File>>),
    Wav(hound::WavReader<BufReader<File>>),
}

struct MultiTrackSource<F>
where
    F: FnMut(usize, &str, u64),
{
    tracks: Vec<TrackMeta>,
    current_idx: usize,
    active: Option<ActiveTrackReader>,
    pending: Vec<i32>,
    pending_pos: usize,
    channels: usize,
    bits_per_sample: usize,
    sample_rate: usize,
    samples_emitted: u64,
    total_samples: u64,
    on_progress: F,
}

impl<F> MultiTrackSource<F>
where
    F: FnMut(usize, &str, u64),
{
    fn new(tracks: Vec<TrackMeta>, total_samples: u64, on_progress: F) -> Self {
        let channels = tracks[0].channels as usize;
        let bits_per_sample = tracks[0].bits_per_sample as usize;
        let sample_rate = tracks[0].sample_rate as usize;
        Self {
            tracks,
            current_idx: 0,
            active: None,
            pending: Vec::with_capacity(65536),
            pending_pos: 0,
            channels,
            bits_per_sample,
            sample_rate,
            samples_emitted: 0,
            total_samples,
            on_progress,
        }
    }

    fn refill_pending(&mut self) -> Result<bool, SourceError> {
        self.pending.clear();
        self.pending_pos = 0;

        loop {
            if self.active.is_none() {
                if self.current_idx >= self.tracks.len() {
                    return Ok(false);
                }
                let t = &self.tracks[self.current_idx];
                (self.on_progress)(self.current_idx + 1, &t.title, self.samples_emitted);
                let file = File::open(&t.path).map_err(|_| {
                    SourceError::by_reason(flacenc::error::SourceErrorReason::Open)
                })?;
                let reader = BufReader::with_capacity(262_144, file);
                self.active = Some(if t.kind == "flac" {
                    let fr = claxon::FlacReader::new(reader).map_err(|_| {
                        SourceError::by_reason(flacenc::error::SourceErrorReason::Open)
                    })?;
                    ActiveTrackReader::Flac(fr)
                } else {
                    let wr = hound::WavReader::new(reader).map_err(|_| {
                        SourceError::by_reason(flacenc::error::SourceErrorReason::Open)
                    })?;
                    ActiveTrackReader::Wav(wr)
                });
            }

            let got_any = match self.active.as_mut().unwrap() {
                ActiveTrackReader::Flac(fr) => {
                    let mut blocks = fr.blocks();
                    let buf = Vec::new();
                    match blocks.read_next_or_eof(buf) {
                        Ok(Some(block)) => {
                            let nframes = block.duration() as usize;
                            let nch = block.channels() as usize;
                            self.pending.reserve(nframes * nch);
                            for frame in 0..nframes {
                                for c in 0..nch {
                                    self.pending.push(block.sample(c as u32, frame as u32));
                                }
                            }
                            let _ = block.into_buffer();
                            true
                        }
                        Ok(None) => false,
                        Err(e) => return Err(SourceError::from_io_error(e)),
                    }
                }
                ActiveTrackReader::Wav(wr) => {
                    let mut count = 0usize;
                    let target = 4096 * self.channels;
                    for s in wr.samples::<i32>().take(target) {
                        let v = s.map_err(SourceError::from_io_error)?;
                        self.pending.push(v);
                        count += 1;
                    }
                    count > 0
                }
            };

            if got_any {
                return Ok(true);
            } else {
                self.active = None;
                self.current_idx += 1;
            }
        }
    }
}

impl<F> Source for MultiTrackSource<F>
where
    F: FnMut(usize, &str, u64),
{
    fn channels(&self) -> usize {
        self.channels
    }

    fn bits_per_sample(&self) -> usize {
        self.bits_per_sample
    }

    fn sample_rate(&self) -> usize {
        self.sample_rate
    }

    fn read_samples<FB: Fill>(
        &mut self,
        block_size: usize,
        dest: &mut FB,
    ) -> Result<usize, SourceError> {
        let want_interleaved = block_size * self.channels;
        let mut chunk = Vec::with_capacity(want_interleaved);

        while chunk.len() < want_interleaved {
            if self.pending_pos >= self.pending.len() {
                if !self.refill_pending()? {
                    break;
                }
            }
            let avail = self.pending.len() - self.pending_pos;
            let take = avail.min(want_interleaved - chunk.len());
            chunk.extend_from_slice(&self.pending[self.pending_pos..self.pending_pos + take]);
            self.pending_pos += take;
        }

        let frames = chunk.len() / self.channels;
        if frames > 0 {
            dest.fill_interleaved(&chunk)?;
            self.samples_emitted += frames as u64;
            if self.samples_emitted % (4096 * 32) < frames as u64 {
                let idx = self.current_idx.min(self.tracks.len().saturating_sub(1));
                let title = self.tracks[idx].title.clone();
                (self.on_progress)(idx + 1, &title, self.samples_emitted);
            }
        }
        Ok(frames)
    }

    fn len_hint(&self) -> Option<usize> {
        usize::try_from(self.total_samples).ok()
    }
}

fn inject_flac_metadata(
    flac_path: &Path,
    tags: &[(&str, String)],
    picture: Option<&PictureBlock>,
) -> Result<(), String> {
    let raw = fs::read(flac_path).map_err(|e| format!("读取合并 FLAC 失败: {}", e))?;
    if !raw.starts_with(b"fLaC") {
        return Err("合并输出的 FLAC 缺少 fLaC 魔数".to_string());
    }
    let mut pos = 4usize;
    let mut streaminfo_payload: Option<&[u8]> = None;
    let mut kept_blocks: Vec<(u8, &[u8])> = Vec::new();
    loop {
        if pos + 4 > raw.len() {
            return Err("合并输出的 FLAC 元数据块截断".to_string());
        }
        let b0 = raw[pos];
        let is_last = (b0 & 0x80) != 0;
        let btype = b0 & 0x7F;
        let blen = ((raw[pos + 1] as usize) << 16)
            | ((raw[pos + 2] as usize) << 8)
            | (raw[pos + 3] as usize);
        pos += 4;
        if pos + blen > raw.len() {
            return Err("合并输出的 FLAC 元数据长度越界".to_string());
        }
        let payload = &raw[pos..pos + blen];
        pos += blen;
        if btype == 0 {
            streaminfo_payload = Some(payload);
        } else if !matches!(btype, 1 | 4 | 6) {
            kept_blocks.push((btype, payload));
        }
        if is_last {
            break;
        }
    }
    let audio_frames = &raw[pos..];
    let si = streaminfo_payload.ok_or_else(|| "合并输出缺少 STREAMINFO".to_string())?;

    // Build VORBIS_COMMENT block (type 4)
    let vendor = b"EchoCueStudio (ECHO MINI 0329)";
    let entries: Vec<Vec<u8>> = tags
        .iter()
        .filter(|(_, v)| !v.is_empty())
        .map(|(k, v)| format!("{}={}", k, v).into_bytes())
        .collect();
    let mut vc = Vec::new();
    vc.extend_from_slice(&(vendor.len() as u32).to_le_bytes());
    vc.extend_from_slice(vendor);
    vc.extend_from_slice(&(entries.len() as u32).to_le_bytes());
    for e in entries {
        vc.extend_from_slice(&(e.len() as u32).to_le_bytes());
        vc.extend_from_slice(&e);
    }

    let mut si_vec = si.to_vec();
    // Per RFC 9639 §8.2, STREAMINFO min_blocksize excludes the last partial block in fixed-blocksize streams.
    // Ensure min_blocksize == max_blocksize (2048 or 4096) so ECHO MINI Mod 78 treats it identically to libFLAC/ffmpeg.
    if si_vec.len() >= 4
        && audio_frames.len() >= 2
        && audio_frames[0] == 0xFF
        && audio_frames[1] == 0xF8
    {
        si_vec[0] = si_vec[2];
        si_vec[1] = si_vec[3];
    }

    let mut out_blocks: Vec<(u8, Vec<u8>)> = Vec::new();
    out_blocks.push((0, si_vec));
    for (bt, pl) in kept_blocks {
        out_blocks.push((bt, pl.to_vec()));
    }
    out_blocks.push((4, vc));
    if let Some(pic) = picture {
        let pic_payload = pic.encode_payload();
        if pic_payload.len() <= 0xFF_FFFF {
            out_blocks.push((6, pic_payload));
        }
    }

    let tmp_path = flac_path.with_extension("flac.tmp");
    {
        let f = File::create(&tmp_path).map_err(|e| format!("写入临时 FLAC 失败: {}", e))?;
        let mut w = BufWriter::with_capacity(512 * 1024, f);
        w.write_all(b"fLaC").map_err(|e| e.to_string())?;
        let last_idx = out_blocks.len() - 1;
        for (idx, (btype, payload)) in out_blocks.iter().enumerate() {
            let flag = if idx == last_idx { 0x80u8 } else { 0x00u8 };
            let blen = payload.len();
            let hdr = [
                flag | (btype & 0x7F),
                ((blen >> 16) & 0xFF) as u8,
                ((blen >> 8) & 0xFF) as u8,
                (blen & 0xFF) as u8,
            ];
            w.write_all(&hdr).map_err(|e| e.to_string())?;
            w.write_all(payload).map_err(|e| e.to_string())?;
        }
        w.write_all(audio_frames).map_err(|e| e.to_string())?;
        w.flush().map_err(|e| e.to_string())?;
    }
    fs::rename(&tmp_path, flac_path).map_err(|e| format!("替换输出 FLAC 失败: {}", e))?;
    Ok(())
}

pub fn build_cue_text(
    audio_filename: &str,
    album_title: &str,
    album_artist: &str,
    date: &str,
    genre: &str,
    tracks: &[TrackMeta],
    sample_rate: u32,
) -> Result<String, String> {
    let mut lines: Vec<String> = Vec::new();
    if !genre.trim().is_empty() {
        lines.push(format!(r#"REM GENRE "{}""#, sanitize_cue_text(genre, 60)));
    }
    if !date.trim().is_empty() {
        lines.push(format!("REM DATE {}", sanitize_cue_text(date, 16)));
    }
    let alb_artist = if album_artist.trim().is_empty() {
        "Unknown Artist"
    } else {
        album_artist
    };
    let alb_title = if album_title.trim().is_empty() {
        "Unknown Album"
    } else {
        album_title
    };
    lines.push(format!(r#"PERFORMER "{}""#, sanitize_cue_text(alb_artist, 120)));
    lines.push(format!(r#"TITLE "{}""#, sanitize_cue_text(alb_title, 120)));
    lines.push(format!(r#"FILE "{}" WAVE"#, audio_filename));

    let mut cum_samples = 0u64;
    for (idx, t) in tracks.iter().enumerate() {
        let num = idx + 1;
        let (ts, mm) = format_cue_index(cum_samples, sample_rate);
        if mm >= 100 {
            return Err(format!(
                "第 {} 首起点 {} 超过 99:59:74（ECHO MINI Mod 38 仅支持两位分钟数）",
                num, ts
            ));
        }
        let t_title = if t.title.trim().is_empty() {
            format!("Track {:02}", num)
        } else {
            t.title.clone()
        };
        let t_artist = if t.artist.trim().is_empty() {
            alb_artist.to_string()
        } else {
            t.artist.clone()
        };
        lines.push(format!("  TRACK {:02} AUDIO", num));
        lines.push(format!(r#"    TITLE "{}""#, sanitize_cue_text(&t_title, 120)));
        lines.push(format!(r#"    PERFORMER "{}""#, sanitize_cue_text(&t_artist, 120)));
        lines.push(format!("    INDEX 01 {}", ts));
        cum_samples += t.total_samples;
    }

    Ok(format!("{}\r\n", lines.join("\r\n")))
}

fn encode_flac_with_bs<F>(
    tracks: &[TrackMeta],
    total_samples: u64,
    compression: u8,
    block_size: usize,
    out_audio: &Path,
    dir_path: &str,
    emit: &mut F,
) -> Result<(), String>
where
    F: FnMut(MergeProgress),
{
    let mut cfg = FlacEncoderConfig::default();
    cfg.block_size = block_size;
    let lvl = compression.min(8) as usize;
    const LPC_ORDERS: [usize; 9] = [4, 4, 6, 8, 8, 10, 11, 12, 12];
    const RICE_PARAMS: [usize; 9] = [6, 8, 10, 12, 13, 14, 14, 14, 14];
    cfg.subframe_coding.use_lpc = lvl >= 1;
    // CRITICAL: use exact BitCount (not default ApproxEnt!) to work around flacenc 0.5.1's
    // ApproxEnt 24-bit Rice blowup bug where FixedLpc could emit >100 KB frames instead of Verbatim!
    cfg.subframe_coding.fixed.order_sel = flacenc::config::OrderSel::BitCount;
    cfg.subframe_coding.qlpc.lpc_order = LPC_ORDERS[lvl];
    cfg.subframe_coding.prc.max_parameter = RICE_PARAMS[lvl];
    cfg.stereo_coding.use_midside = lvl >= 1;
    cfg.stereo_coding.use_leftside = lvl >= 2;
    cfg.stereo_coding.use_rightside = lvl >= 2;

    let verified_cfg = cfg
        .into_verified()
        .map_err(|(_, e): (_, VerifyError)| format!("FLAC 编码配置无效: {:?}", e))?;

    let track_count = tracks.len();
    let dir_clone = dir_path.to_string();
    let source = MultiTrackSource::new(tracks.to_vec(), total_samples, move |idx, title, emitted| {
        let pct = 4.0 + 82.0 * (emitted as f32 / total_samples.max(1) as f32);
        emit(MergeProgress {
            dir_path: dir_clone.clone(),
            stage: "encoding".to_string(),
            percent: pct.min(88.0),
            detail: format!("无损编码 [{}/{}] {} (块长 {})", idx, track_count, title, block_size),
        });
    });

    let stream = flacenc::encode_with_fixed_block_size(&verified_cfg, source, block_size)
        .map_err(|e| format!("FLAC 编码失败: {:?}", e))?;

    let mut sink = ByteSink::new();
    stream
        .write(&mut sink)
        .map_err(|e| format!("写出 FLAC 比特流失败: {:?}", e))?;
    fs::write(out_audio, sink.as_slice()).map_err(|e| format!("保存输出 FLAC 失败: {}", e))?;
    Ok(())
}

pub fn merge_album<F>(req: &MergeRequest, mut emit: F) -> Result<MergeResult, String>
where
    F: FnMut(MergeProgress),
{
    let t0 = std::time::Instant::now();
    let album_dir = PathBuf::from(&req.dir_path);
    let (mut tracks, _) = load_sorted_tracks(&album_dir)?;

    if let Some(titles) = &req.track_titles {
        for (t, new_title) in tracks.iter_mut().zip(titles.iter()) {
            if !new_title.trim().is_empty() {
                t.title = new_title.trim().to_string();
            }
        }
    }
    if let Some(artists) = &req.track_artists {
        for (t, new_art) in tracks.iter_mut().zip(artists.iter()) {
            if !new_art.trim().is_empty() {
                t.artist = new_art.trim().to_string();
            }
        }
    }

    let sr = tracks[0].sample_rate;
    let ch = tracks[0].channels;
    let bps = tracks[0].bits_per_sample;
    let total_samples: u64 = tracks.iter().map(|t| t.total_samples).sum();
    let track_count = tracks.len();
    let picture = find_cover_picture(&album_dir, &tracks).map(|p| p.normalize_for_echo());

    let dir_name = album_dir
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("Album");
    let album_title = if req.album_title.trim().is_empty() {
        dir_name.to_string()
    } else {
        req.album_title.trim().to_string()
    };
    let album_artist = if req.album_artist.trim().is_empty() {
        "Unknown Artist".to_string()
    } else {
        req.album_artist.trim().to_string()
    };

    let out_dir = match &req.output_dir {
        Some(p) if !p.trim().is_empty() => PathBuf::from(p.trim()),
        _ => album_dir
            .parent()
            .unwrap_or(&album_dir)
            .join(format!("{} [整轨CUE]", dir_name)),
    };
    fs::create_dir_all(&out_dir).map_err(|e| format!("创建输出目录失败: {}", e))?;

    let safe_base = safe_filename(&album_title);
    let is_wav = req.output_format.eq_ignore_ascii_case("wav");
    let out_audio = out_dir.join(format!("{}.{}", safe_base, if is_wav { "wav" } else { "flac" }));
    let out_cue = out_dir.join(format!("{}.cue", safe_base));
    let out_lrc_path = out_dir.join(format!("{}.lrc", safe_base));

    emit(MergeProgress {
        dir_path: req.dir_path.clone(),
        stage: "encoding".to_string(),
        percent: 2.0,
        detail: format!("准备合并 {} 首曲目…", track_count),
    });

    let verified_blocksize: u16;
    let verified_max_fs: u32;
    if is_wav {
        let spec = hound::WavSpec {
            channels: ch,
            sample_rate: sr,
            bits_per_sample: bps,
            sample_format: hound::SampleFormat::Int,
        };
        let mut writer = hound::WavWriter::create(&out_audio, spec)
            .map_err(|e| format!("创建输出 WAV 失败: {}", e))?;
        let mut done_samples = 0u64;
        for (idx, t) in tracks.iter().enumerate() {
            let pct = 5.0 + 88.0 * (done_samples as f32 / total_samples.max(1) as f32);
            emit(MergeProgress {
                dir_path: req.dir_path.clone(),
                stage: "encoding".to_string(),
                percent: pct,
                detail: format!("正在写入 [{}/{}] {}", idx + 1, track_count, t.title),
            });
            let file = File::open(&t.path).map_err(|e| e.to_string())?;
            let br = BufReader::with_capacity(262_144, file);
            if t.kind == "flac" {
                let mut fr = claxon::FlacReader::new(br).map_err(|e| format!("解码 FLAC 失败: {}", e))?;
                for s in fr.samples() {
                    let v = s.map_err(|e| format!("解码 FLAC 采样失败: {}", e))?;
                    writer.write_sample(v).map_err(|e| e.to_string())?;
                }
            } else {
                let mut wr = hound::WavReader::new(br).map_err(|e| format!("读取 WAV 失败: {}", e))?;
                for s in wr.samples::<i32>() {
                    let v = s.map_err(|e| format!("读取 WAV 采样失败: {}", e))?;
                    writer.write_sample(v).map_err(|e| e.to_string())?;
                }
            }
            done_samples += t.total_samples;
        }
        writer.finalize().map_err(|e| e.to_string())?;
        let chk = parse_wav_info(&out_audio)?;
        if chk.total_samples != total_samples {
            return Err(format!(
                "WAV 采样数校验失败: 实际 {}, 预期 {}",
                chk.total_samples, total_samples
            ));
        }
        verified_blocksize = 0;
        verified_max_fs = 0;
    } else {
        // Auto-select ECHO MINI Mod 78-safe fixed blocksize:
        // 2048 for 24-bit / >48kHz (guaranteed < 12.3 KB <= 16 KB Mod 78 seek/decode buffer!),
        // 4096 for 16-bit <= 48kHz (with automatic 2048 fallback if any frame exceeds 15,000 B!).
        let mut target_bs = recommended_blocksize(bps, sr) as usize;
        encode_flac_with_bs(
            &tracks,
            total_samples,
            req.compression,
            target_bs,
            &out_audio,
            &req.dir_path,
            &mut emit,
        )?;
        let pre_chk = parse_flac_info(&out_audio)?;
        if pre_chk.max_framesize > 15_000 && target_bs > 2048 {
            target_bs = 2048;
            emit(MergeProgress {
                dir_path: req.dir_path.clone(),
                stage: "encoding".to_string(),
                percent: 50.0,
                detail: "检测到超 15 KB 峰值帧，自动切换 2048 安全块长复编以防快进溢出…".to_string(),
            });
            encode_flac_with_bs(
                &tracks,
                total_samples,
                req.compression,
                target_bs,
                &out_audio,
                &req.dir_path,
                &mut emit,
            )?;
        }

        // Inject VORBIS_COMMENT & normalized Baseline JPEG PICTURE block
        let tags = [
            ("TITLE", album_title.clone()),
            ("ALBUM", album_title.clone()),
            ("ARTIST", album_artist.clone()),
            ("ALBUMARTIST", album_artist.clone()),
            ("DATE", req.date.trim().to_string()),
            ("GENRE", req.genre.trim().to_string()),
        ];
        inject_flac_metadata(&out_audio, &tags, picture.as_ref())?;

        let chk = parse_flac_info(&out_audio)?;
        if chk.total_samples != total_samples {
            return Err(format!(
                "FLAC 采样数校验失败: 实际 {}, 预期 {}",
                chk.total_samples, total_samples
            ));
        }
        if chk.min_blocksize != chk.max_blocksize || chk.max_blocksize > 16384 {
            return Err(format!(
                "ECHO MINI Mod 78 要求固定块长 <= 16384，实际为 {}..{}",
                chk.min_blocksize, chk.max_blocksize
            ));
        }
        if chk.max_framesize > 16_000 {
            return Err(format!(
                "合并后单帧大小 {} B 超出 ECHO MINI 16 KB 解码缓冲上限",
                chk.max_framesize
            ));
        }
        verified_blocksize = chk.min_blocksize;
        verified_max_fs = chk.max_framesize;
    }

    // Write Mod 38-compatible UTF-8 BOM + CRLF CUE sheet
    let audio_filename = out_audio
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("Album.flac");
    let cue_text = build_cue_text(
        audio_filename,
        &album_title,
        &album_artist,
        &req.date,
        &req.genre,
        &tracks,
        sr,
    )?;
    let mut cue_bytes = Vec::with_capacity(3 + cue_text.len());
    cue_bytes.extend_from_slice(&[0xEF, 0xBB, 0xBF]);
    cue_bytes.extend_from_slice(cue_text.as_bytes());
    fs::write(&out_cue, cue_bytes).map_err(|e| format!("写入 CUE 文件失败: {}", e))?;

    // Merge & shift per-track .lrc / embedded LYRICS -> <Album>.lrc (UTF-8 BOM + CRLF)
    let (merged_lrc, lyrics_tracks) =
        build_merged_lrc(&album_dir, &album_title, &album_artist, &tracks, sr);
    let output_lrc = if let Some(lrc_text) = merged_lrc {
        let mut lrc_bytes = Vec::with_capacity(3 + lrc_text.len());
        lrc_bytes.extend_from_slice(&[0xEF, 0xBB, 0xBF]);
        lrc_bytes.extend_from_slice(lrc_text.as_bytes());
        fs::write(&out_lrc_path, lrc_bytes).map_err(|e| format!("写入 LRC 歌词失败: {}", e))?;
        Some(out_lrc_path.to_string_lossy().to_string())
    } else {
        None
    };

    let audio_size_bytes = fs::metadata(&out_audio).map(|m| m.len()).unwrap_or(0);
    Ok(MergeResult {
        dir_path: req.dir_path.clone(),
        output_audio: out_audio.to_string_lossy().to_string(),
        output_cue: out_cue.to_string_lossy().to_string(),
        output_lrc,
        output_dir: out_dir.to_string_lossy().to_string(),
        total_samples,
        blocksize: verified_blocksize,
        max_framesize: verified_max_fs,
        track_count,
        lyrics_tracks,
        audio_size_bytes,
        elapsed_ms: t0.elapsed().as_millis() as u64,
    })
}
