export interface TrackPreview {
  index: number
  filename: string
  path: string
  title: string
  artist: string
  start_cue: string
  duration_sec: number
  total_samples: number
  disc_number: number
  track_number: number
  has_lyrics: boolean
}

export interface AlbumInspection {
  dir_path: string
  dir_name: string
  album_title: string
  album_artist: string
  date: string
  genre: string
  sample_rate: number
  channels: number
  bits_per_sample: number
  total_samples: number
  total_duration_sec: number
  source_kind: string
  recommended_blocksize: number
  cover_data_url: string | null
  cover_info: string | null
  lyrics_count: number
  default_output_dir: string
  tracks: TrackPreview[]
}

export interface MergeRequest {
  dir_path: string
  album_title: string
  album_artist: string
  date: string
  genre: string
  output_format: 'flac' | 'wav'
  compression: number
  output_dir: string | null
  track_titles?: string[]
  track_artists?: string[]
}

export interface MergeProgress {
  dir_path: string
  stage: string
  percent: number
  detail: string
}

export interface MergeResult {
  dir_path: string
  output_audio: string
  output_cue: string
  output_lrc: string | null
  output_dir: string
  total_samples: number
  blocksize: number
  max_framesize: number
  track_count: number
  lyrics_tracks: number
  audio_size_bytes: number
  elapsed_ms: number
}

export type RustUiEvent =
  | { type: 'ready'; version: string }
  | { type: 'drag_state'; active: boolean }
  | { type: 'album_loaded'; album: AlbumInspection }
  | { type: 'album_error'; path: string; message: string }
  | { type: 'output_dir_picked'; request_id: string; path: string | null }
  | { type: 'merge_progress'; request_id: string; progress: MergeProgress }
  | { type: 'merge_done'; request_id: string; result: MergeResult }
  | { type: 'merge_error'; request_id: string; dir_path: string; message: string }

declare global {
  interface Window {
    ipc?: { postMessage: (msg: string) => void }
    __onRustEvent?: (ev: RustUiEvent) => void
  }
}

let reqSeq = 0
export function nextRequestId(): string {
  reqSeq += 1
  return `req_${Date.now()}_${reqSeq}`
}

export function postIpc(payload: Record<string, unknown>): void {
  if (window.ipc) {
    window.ipc.postMessage(JSON.stringify(payload))
  }
}

export function formatDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec))
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
