import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  Album02Icon,
  CdIcon,
  Delete02Icon,
  FolderAddIcon,
  FolderOpenIcon,
  Moon01Icon,
  MusicNote03Icon,
  SparklesIcon,
  Sun01Icon,
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import { Field, FieldLabel } from '@ui-sdk/react/field'

import { GlassActionButton } from '@/components/liquid-glass/glass-action-button'
import { GlassBadge } from '@/components/liquid-glass/glass-badge'
import { GlassButton } from '@/components/liquid-glass/glass-button'
import {
  GlassButtonGroup,
  GlassButtonGroupItem,
  GlassButtonGroupSeparator,
} from '@/components/liquid-glass/glass-button-group'
import { GlassCard } from '@/components/liquid-glass/glass-card'
import { GlassInput } from '@/components/liquid-glass/glass-input'
import { GlassTabs } from '@/components/liquid-glass/glass-tabs'
import { GlassToaster, toast } from '@/components/liquid-glass/glass-toast'
import { RangeSlider } from '@/components/liquid-glass/controls/RangeSlider'
import {
  formatBytes,
  formatDuration,
  nextRequestId,
  postIpc,
  type AlbumInspection,
  type MergeProgress,
  type MergeResult,
  type RustUiEvent,
} from './bridge'

interface AlbumItem {
  inspection: AlbumInspection
  albumTitle: string
  albumArtist: string
  date: string
  genre: string
  customOutputDir: string | null
  status: 'idle' | 'merging' | 'done' | 'error'
  progress: MergeProgress | null
  result: MergeResult | null
  errorMessage: string | null
}

type PendingResolver<T> = {
  resolve: (value: T) => void
  reject: (err: Error) => void
}

export default function App() {
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  })
  const [outputFormat, setOutputFormat] = useState<'flac' | 'wav'>('flac')
  const [compression, setCompression] = useState<number>(5)
  const [dragActive, setDragActive] = useState<boolean>(false)
  const [albums, setAlbums] = useState<AlbumItem[]>([])
  const [activeDir, setActiveDir] = useState<string | null>(null)
  const [appVersion, setAppVersion] = useState<string>('ECHO MINI 0329')

  const mergeResolvers = useRef<Map<string, PendingResolver<MergeResult>>>(new Map())
  const dirResolvers = useRef<Map<string, (path: string | null) => void>>(new Map())

  // Sync <html data-theme> for bilalgursen/liquid-glass dark: variant
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
  }, [theme])

  // Subscribe to Rust wry IPC events
  useEffect(() => {
    window.__onRustEvent = (ev: RustUiEvent) => {
      switch (ev.type) {
        case 'ready':
          setAppVersion(ev.version)
          break
        case 'drag_state':
          setDragActive(ev.active)
          break
        case 'album_loaded': {
          const insp = ev.album
          setAlbums((prev) => {
            const exists = prev.findIndex((a) => a.inspection.dir_path === insp.dir_path)
            const fresh: AlbumItem = {
              inspection: insp,
              albumTitle: insp.album_title,
              albumArtist: insp.album_artist,
              date: insp.date,
              genre: insp.genre,
              customOutputDir: null,
              status: 'idle',
              progress: null,
              result: null,
              errorMessage: null,
            }
            if (exists >= 0) {
              const copy = [...prev]
              copy[exists] = fresh
              return copy
            }
            return [...prev, fresh]
          })
          setActiveDir((cur) => cur ?? insp.dir_path)
          toast.success(`已载入《${insp.album_title}》`, {
            description: `${insp.tracks.length} 首 · ${insp.bits_per_sample}-bit / ${insp.sample_rate / 1000} kHz`,
          })
          break
        }
        case 'album_error':
          toast.error('无法载入专辑目录', {
            description: ev.message,
          })
          break
        case 'output_dir_picked': {
          const cb = dirResolvers.current.get(ev.request_id)
          if (cb) {
            dirResolvers.current.delete(ev.request_id)
            cb(ev.path)
          }
          break
        }
        case 'merge_progress':
          setAlbums((prev) =>
            prev.map((a) =>
              a.inspection.dir_path === ev.progress.dir_path
                ? { ...a, status: 'merging', progress: ev.progress }
                : a,
            ),
          )
          break
        case 'merge_done': {
          const res = ev.result
          setAlbums((prev) =>
            prev.map((a) =>
              a.inspection.dir_path === res.dir_path
                ? {
                    ...a,
                    status: 'done',
                    progress: {
                      dir_path: res.dir_path,
                      stage: 'done',
                      percent: 100,
                      detail: `校验通过 · ${res.total_samples.toLocaleString()} 采样点`,
                    },
                    result: res,
                    errorMessage: null,
                  }
                : a,
            ),
          )
          const resolver = mergeResolvers.current.get(ev.request_id)
          if (resolver) {
            mergeResolvers.current.delete(ev.request_id)
            resolver.resolve(res)
          }
          toast.success(
            res.output_lrc ? '无损整轨 + CUE + 同步歌词已生成' : '无损整轨 + CUE 生成完成',
            {
              description: `${res.track_count} 首 · 块长 ${res.blocksize || 'WAV'} · ${formatBytes(res.audio_size_bytes)}${res.lyrics_tracks ? ` · 含 ${res.lyrics_tracks} 首合并歌词` : ''} · ${(res.elapsed_ms / 1000).toFixed(1)}s`,
              action: {
                label: '打开位置',
                onAction: () => postIpc({ cmd: 'reveal_in_explorer', path: res.output_cue }),
              },
            },
          )
          break
        }
        case 'merge_error': {
          setAlbums((prev) =>
            prev.map((a) =>
              a.inspection.dir_path === ev.dir_path
                ? { ...a, status: 'error', errorMessage: ev.message }
                : a,
            ),
          )
          const resolver = mergeResolvers.current.get(ev.request_id)
          if (resolver) {
            mergeResolvers.current.delete(ev.request_id)
            resolver.reject(new Error(ev.message))
          }
          toast.error('合并失败', { description: ev.message })
          break
        }
      }
    }
    postIpc({ cmd: 'init' })
    return () => {
      delete window.__onRustEvent
    }
  }, [])

  const activeAlbum = useMemo(() => {
    if (!albums.length) return null
    return albums.find((a) => a.inspection.dir_path === activeDir) ?? albums[0]
  }, [albums, activeDir])

  const updateActive = useCallback(
    (patch: Partial<AlbumItem>) => {
      if (!activeAlbum) return
      const target = activeAlbum.inspection.dir_path
      setAlbums((prev) =>
        prev.map((a) => (a.inspection.dir_path === target ? { ...a, ...patch } : a)),
      )
    },
    [activeAlbum],
  )

  const handlePickAlbums = useCallback(() => {
    postIpc({ cmd: 'pick_albums' })
  }, [])

  const handlePickOutputDir = useCallback(() => {
    if (!activeAlbum) {
      toast.info('请先添加至少一个专辑文件夹')
      return
    }
    const reqId = nextRequestId()
    dirResolvers.current.set(reqId, (picked) => {
      if (picked) {
        updateActive({ customOutputDir: picked })
        toast.info('已更新输出目录', { description: picked })
      }
    })
    postIpc({ cmd: 'pick_output_dir', request_id: reqId })
  }, [activeAlbum, updateActive])

  const handleClearAll = useCallback(() => {
    if (!albums.length) return
    setAlbums([])
    setActiveDir(null)
  }, [albums.length])

  const handleMergeActive = useCallback(async () => {
    if (!activeAlbum) throw new Error('请先拖入或选择专辑文件夹')
    const reqId = nextRequestId()
    updateActive({
      status: 'merging',
      errorMessage: null,
      progress: {
        dir_path: activeAlbum.inspection.dir_path,
        stage: 'starting',
        percent: 1,
        detail: '正在初始化纯 Rust 无损编码引擎…',
      },
    })
    return new Promise<MergeResult>((resolve, reject) => {
      mergeResolvers.current.set(reqId, { resolve, reject })
      postIpc({
        cmd: 'merge_album',
        request_id: reqId,
        req: {
          dir_path: activeAlbum.inspection.dir_path,
          album_title: activeAlbum.albumTitle,
          album_artist: activeAlbum.albumArtist,
          date: activeAlbum.date,
          genre: activeAlbum.genre,
          output_format: outputFormat,
          compression,
          output_dir: activeAlbum.customOutputDir,
        },
      })
    })
  }, [activeAlbum, compression, outputFormat, updateActive])

  const activeKey = activeAlbum
    ? `${activeAlbum.inspection.dir_path}:${outputFormat}:${compression}`
    : 'empty'

  return (
    <div className="relative flex h-screen w-screen flex-col overflow-hidden bg-[var(--background)] text-[var(--foreground)]">
      {/* Living optical backdrop: gives every WebGL2 Liquid Glass lens rich colour & curves to bend */}
      <div
        aria-hidden
        className="pointer-events-none fixed inset-0 overflow-hidden"
        style={{
          background:
            theme === 'dark'
              ? 'radial-gradient(120% 90% at 12% 8%, #1a2d5a 0%, #0d1220 44%, #090a0e 100%)'
              : 'radial-gradient(120% 90% at 12% 8%, #dbeafe 0%, #eef2ff 42%, #f5f5f7 100%)',
        }}
      >
        {/* Dynamic ambient cover-art tint if an album with cover is loaded */}
        {activeAlbum?.inspection.cover_data_url && (
          <img
            src={activeAlbum.inspection.cover_data_url}
            alt=""
            className="absolute inset-0 h-full w-full scale-125 object-cover opacity-35 dark:opacity-28"
            style={{ filter: 'blur(72px) saturate(1.8)' }}
          />
        )}
        <div
          className="liquid-orb-a absolute -top-24 -left-20 h-[420px] w-[420px] rounded-full opacity-65 dark:opacity-40"
          style={{
            background:
              theme === 'dark'
                ? 'radial-gradient(circle, rgba(56,189,248,0.45) 0%, rgba(99,102,241,0.22) 55%, transparent 75%)'
                : 'radial-gradient(circle, rgba(56,189,248,0.5) 0%, rgba(129,140,248,0.3) 55%, transparent 75%)',
          }}
        />
        <div
          className="liquid-orb-b absolute -right-24 -bottom-28 h-[460px] w-[460px] rounded-full opacity-60 dark:opacity-35"
          style={{
            background:
              theme === 'dark'
                ? 'radial-gradient(circle, rgba(244,114,182,0.38) 0%, rgba(168,85,247,0.22) 52%, transparent 74%)'
                : 'radial-gradient(circle, rgba(251,146,60,0.38) 0%, rgba(244,114,182,0.28) 52%, transparent 74%)',
          }}
        />
        {/* Crisp subtle optical grid lines so clear glass rim refraction is unmistakably tangible */}
        <div
          className="absolute inset-0 opacity-[0.045] dark:opacity-[0.06]"
          style={{
            backgroundImage:
              'linear-gradient(to right, currentColor 1px, transparent 1px), linear-gradient(to bottom, currentColor 1px, transparent 1px)',
            backgroundSize: '48px 48px',
          }}
        />
      </div>

      {/* Drag-over highlight frame */}
      {dragActive && (
        <div className="pointer-events-none fixed inset-3 z-50 rounded-[28px] border-2 border-dashed border-[#007AFF] bg-[#007AFF]/10 transition-opacity" />
      )}

      {/* Top Bar: one consistent 40px (md) row of real Liquid Glass controls */}
      <header className="relative z-20 flex shrink-0 items-center justify-between gap-4 border-b border-[var(--border)] px-5 py-3">
        <div className="flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-2xl bg-[#007AFF] text-white shadow-sm">
            <HugeiconsIcon icon={CdIcon} className="size-5" />
          </div>
          <div className="flex flex-col">
            <div className="flex items-center gap-2">
              <span className="text-[15px] font-semibold tracking-tight">ECHO CUE Studio</span>
              <GlassBadge className="text-[11px]">0329</GlassBadge>
            </div>
            <span className="text-[11px] text-[var(--muted-foreground)]">{appVersion}</span>
          </div>
        </div>

        {/* Center main control: Output format travelling Liquid Glass lens */}
        <GlassTabs
          aria-label="输出格式"
          size="md"
          value={outputFormat}
          onValueChange={setOutputFormat}
          options={[
            { value: 'flac', label: 'FLAC 整轨' },
            { value: 'wav', label: 'WAV 整轨' },
          ]}
        />

        {/* Right controls: GlassButtonGroup + Theme switcher (all 40px md, >= 8px apart) */}
        <div className="flex items-center gap-2">
          <GlassButtonGroup size="md" material="clear" aria-label="专辑操作">
            <GlassButtonGroupItem
              reveal="添加专辑"
              aria-label="添加专辑文件夹"
              onClick={handlePickAlbums}
            >
              <HugeiconsIcon icon={FolderAddIcon} />
            </GlassButtonGroupItem>
            <GlassButtonGroupSeparator />
            <GlassButtonGroupItem
              reveal="输出目录"
              aria-label="选择输出目录"
              disabled={!activeAlbum}
              onClick={handlePickOutputDir}
            >
              <HugeiconsIcon icon={FolderOpenIcon} />
            </GlassButtonGroupItem>
            <GlassButtonGroupSeparator />
            <GlassButtonGroupItem
              reveal="清空"
              aria-label="清空列表"
              disabled={!albums.length}
              onClick={handleClearAll}
            >
              <HugeiconsIcon icon={Delete02Icon} />
            </GlassButtonGroupItem>
          </GlassButtonGroup>

          <GlassTabs
            aria-label="外观主题"
            size="md"
            value={theme}
            onValueChange={setTheme}
            options={[
              {
                value: 'light',
                label: <HugeiconsIcon icon={Sun01Icon} className="size-4" />,
                'aria-label': '浅色模式',
              },
              {
                value: 'dark',
                label: <HugeiconsIcon icon={Moon01Icon} className="size-4" />,
                'aria-label': '深色模式',
              },
            ]}
          />
        </div>
      </header>

      {/* Main Content Area */}
      <main className="relative z-10 flex min-h-0 flex-1 overflow-hidden p-4">
        {!activeAlbum ? (
          /* Empty State: Hero GlassCard floating over the living optical canvas */
          <div className="flex flex-1 items-center justify-center">
            <GlassCard
              live
              className="relative flex w-full max-w-[540px] flex-col items-center gap-6 p-9 text-center"
            >
              <div className="flex size-16 items-center justify-center rounded-[22px] bg-[#007AFF]/14 text-[#007AFF] dark:bg-[#0A84FF]/20 dark:text-[#60A5FA]">
                <HugeiconsIcon icon={Album02Icon} className="size-8" />
              </div>

              <div className="space-y-2">
                <h1 className="text-[22px] font-semibold tracking-tight">
                  将分轨专辑拖入此处
                </h1>
                <p className="text-[13px] leading-relaxed text-[var(--muted-foreground)]">
                  纯 Rust 引擎无损合并为 ECHO MINI 0329 专用整轨 FLAC + CUE + 同步 LRC，
                  <br />
                  24-bit 自动采用 2048 防溢出块长，封面自动转 Baseline JPEG，零依赖开箱即用。
                </p>
              </div>

              <div className="flex items-center gap-3">
                <GlassButton
                  material="tinted"
                  size="lg"
                  className="bg-[#007AFF] text-white"
                  icon={<HugeiconsIcon icon={FolderAddIcon} />}
                  iconPosition="start"
                  onClick={handlePickAlbums}
                >
                  选择专辑文件夹
                </GlassButton>
              </div>

              <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 pt-2 text-[12px] text-[var(--muted-foreground)]">
                <span className="inline-flex items-center gap-1.5">
                  <HugeiconsIcon icon={Tick02Icon} className="size-3.5 text-[#007AFF]" />
                  支持 FLAC / WAV
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <HugeiconsIcon icon={Tick02Icon} className="size-3.5 text-[#007AFF]" />
                  保留内嵌封面与标签
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <HugeiconsIcon icon={Tick02Icon} className="size-3.5 text-[#007AFF]" />
                  Mod 38 精确时间戳
                </span>
              </div>
            </GlassCard>
          </div>
        ) : (
          /* Workspace Layout: plain structured panels + Liquid Glass hero card & controls */
          <div className="grid min-h-0 flex-1 grid-cols-[368px_minmax(0,1fr)] gap-3">
            {/* Left Inspector Column */}
            <aside className="flex min-h-0 flex-col gap-3 overflow-y-auto thin-scroll rounded-[24px] border border-[var(--border)] bg-[var(--surface)] p-4">
              {/* Album Queue Selector (shown when multiple albums are queued) */}
              {albums.length > 1 && (
                <div className="flex flex-wrap gap-1.5 pb-1">
                  {albums.map((item) => {
                    const selected = item.inspection.dir_path === activeAlbum.inspection.dir_path
                    return (
                      <button
                        key={item.inspection.dir_path}
                        type="button"
                        onClick={() => setActiveDir(item.inspection.dir_path)}
                        className={`inline-flex max-w-full cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 text-[12px] font-medium transition-colors ${
                          selected
                            ? 'bg-[#007AFF] text-white'
                            : 'bg-black/[0.06] text-[var(--foreground)] hover:bg-black/[0.1] dark:bg-white/[0.08] dark:hover:bg-white/[0.14]'
                        }`}
                      >
                        <span className="truncate max-w-[140px]">{item.albumTitle}</span>
                        {item.status === 'done' && (
                          <HugeiconsIcon icon={Tick02Icon} className="size-3 shrink-0" />
                        )}
                      </button>
                    )
                  })}
                </div>
              )}

              {/* Hero Album GlassCard (live WebGL2 rim over the colourful backdrop) */}
              <GlassCard live className="relative flex items-center gap-3.5 rounded-[22px] p-3.5">
                <div className="flex size-[76px] shrink-0 items-center justify-center overflow-hidden rounded-[16px] bg-black/10 dark:bg-white/10">
                  {activeAlbum.inspection.cover_data_url ? (
                    <img
                      src={activeAlbum.inspection.cover_data_url}
                      alt={activeAlbum.albumTitle}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <HugeiconsIcon
                      icon={MusicNote03Icon}
                      className="size-8 text-[var(--muted-foreground)]"
                    />
                  )}
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="truncate text-[15px] font-semibold leading-tight">
                    {activeAlbum.albumTitle || activeAlbum.inspection.dir_name}
                  </div>
                  <div className="truncate text-[12px] text-[var(--muted-foreground)]">
                    {activeAlbum.albumArtist || 'Unknown Artist'}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[11px] font-medium">
                    <span className="rounded-full bg-black/[0.07] px-2 py-0.5 font-mono dark:bg-white/[0.11]">
                      {activeAlbum.inspection.bits_per_sample}bit /{' '}
                      {activeAlbum.inspection.sample_rate / 1000}kHz
                    </span>
                    <span className="rounded-full bg-black/[0.07] px-2 py-0.5 dark:bg-white/[0.11]">
                      {activeAlbum.inspection.tracks.length} 首 ·{' '}
                      {formatDuration(activeAlbum.inspection.total_duration_sec)}
                    </span>
                  </div>
                </div>
              </GlassCard>

              {/* Editable CUE & FLAC Metadata */}
              <div className="space-y-3 pt-1">
                <Field>
                  <FieldLabel className="mb-1 block text-[12px] font-medium text-[var(--muted-foreground)]">
                    专辑名称 (TITLE)
                  </FieldLabel>
                  <GlassInput
                    size="md"
                    className="w-full"
                    clearLabel="清空专辑名"
                    value={activeAlbum.albumTitle}
                    onValueChange={(v) => updateActive({ albumTitle: v })}
                    placeholder="输入专辑名称"
                  />
                </Field>

                <Field>
                  <FieldLabel className="mb-1 block text-[12px] font-medium text-[var(--muted-foreground)]">
                    艺人 (PERFORMER)
                  </FieldLabel>
                  <GlassInput
                    size="md"
                    className="w-full"
                    clearLabel="清空艺人"
                    value={activeAlbum.albumArtist}
                    onValueChange={(v) => updateActive({ albumArtist: v })}
                    placeholder="输入专辑艺人"
                  />
                </Field>

                <div className="grid grid-cols-2 gap-2.5">
                  <Field>
                    <FieldLabel className="mb-1 block text-[12px] font-medium text-[var(--muted-foreground)]">
                      年份 (DATE)
                    </FieldLabel>
                    <GlassInput
                      size="md"
                      className="w-full"
                      clearLabel="清空年份"
                      value={activeAlbum.date}
                      onValueChange={(v) => updateActive({ date: v })}
                      placeholder="例如 2016"
                    />
                  </Field>
                  <Field>
                    <FieldLabel className="mb-1 block text-[12px] font-medium text-[var(--muted-foreground)]">
                      流派 (GENRE)
                    </FieldLabel>
                    <GlassInput
                      size="md"
                      className="w-full"
                      clearLabel="清空流派"
                      value={activeAlbum.genre}
                      onValueChange={(v) => updateActive({ genre: v })}
                      placeholder="例如 Rock"
                    />
                  </Field>
                </div>
              </div>

              {/* Liquid Glass RangeSlider for FLAC Compression */}
              {outputFormat === 'flac' && (
                <div className="rounded-[18px] border border-[var(--border)] bg-black/[0.025] px-3.5 py-2.5 dark:bg-white/[0.03]">
                  <RangeSlider
                    label="FLAC 压缩级别 (0 极速 · 8 高压)"
                    min={0}
                    max={8}
                    step={1}
                    size="sm"
                    value={compression}
                    onChange={setCompression}
                    theme={theme}
                  />
                </div>
              )}

              {/* Output Location & Cover Status */}
              <div className="mt-auto space-y-2 rounded-[16px] border border-[var(--border)] bg-black/[0.025] p-3 text-[12px] dark:bg-white/[0.03]">
                <div className="flex items-center justify-between text-[var(--muted-foreground)]">
                  <span>封面转换</span>
                  <span className="font-medium text-[var(--foreground)]">
                    {activeAlbum.inspection.cover_info ?? '无封面'}
                  </span>
                </div>
                <div className="flex items-center justify-between text-[var(--muted-foreground)]">
                  <span>同步歌词</span>
                  <span className="font-medium text-[var(--foreground)]">
                    {activeAlbum.inspection.lyrics_count > 0
                      ? `已匹配 ${activeAlbum.inspection.lyrics_count}/${activeAlbum.inspection.tracks.length} 首 → 整轨 .lrc`
                      : '未检测到 .lrc / 内嵌歌词'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2 text-[var(--muted-foreground)]">
                  <span className="shrink-0">输出位置</span>
                  <span
                    className="truncate font-mono text-[11px] text-[var(--foreground)]"
                    title={activeAlbum.customOutputDir ?? activeAlbum.inspection.default_output_dir}
                  >
                    {activeAlbum.customOutputDir ?? activeAlbum.inspection.default_output_dir}
                  </span>
                </div>
              </div>
            </aside>

            {/* Right Tracklist & Primary Action Column */}
            <section className="flex min-h-0 flex-col overflow-hidden rounded-[24px] border border-[var(--border)] bg-[var(--surface)]">
              {/* Tracklist Header */}
              <div className="flex shrink-0 items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-semibold">CUE 分轨时间轴预览</span>
                  <span className="rounded-full bg-[#007AFF]/12 px-2.5 py-0.5 text-[11px] font-medium text-[#007AFF] dark:bg-[#0A84FF]/20 dark:text-[#60A5FA]">
                    UTF-8 BOM · 块长 {activeAlbum.inspection.recommended_blocksize} (16KB 安全)
                  </span>
                </div>
                <span className="font-mono text-[12px] text-[var(--muted-foreground)]">
                  {activeAlbum.inspection.total_samples.toLocaleString()} samples
                </span>
              </div>

              {/* Scrollable Track Rows */}
              <div className="min-h-0 flex-1 overflow-y-auto thin-scroll px-3 py-2">
                {activeAlbum.inspection.tracks.map((tr) => (
                  <div
                    key={tr.path}
                    className="flex items-center gap-3 rounded-[14px] px-3 py-2.5 transition-colors hover:bg-black/[0.035] dark:hover:bg-white/[0.045]"
                  >
                    <span className="w-6 shrink-0 text-right font-mono text-[12px] font-semibold text-[var(--muted-foreground)]">
                      {String(tr.index).padStart(2, '0')}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate text-[13.5px] font-medium">{tr.title}</span>
                        {tr.has_lyrics && (
                          <span className="shrink-0 rounded bg-[#007AFF]/12 px-1.5 py-0.5 text-[10px] font-semibold text-[#007AFF] dark:bg-[#0A84FF]/20 dark:text-[#60A5FA]">
                            LRC
                          </span>
                        )}
                      </div>
                      <div className="truncate text-[11.5px] text-[var(--muted-foreground)]">
                        {tr.artist} · {tr.filename}
                      </div>
                    </div>
                    <span className="shrink-0 rounded-lg bg-black/[0.05] px-2 py-1 font-mono text-[12px] font-medium text-[var(--foreground)] dark:bg-white/[0.08]">
                      {tr.start_cue}
                    </span>
                    <span className="w-12 shrink-0 text-right font-mono text-[12px] text-[var(--muted-foreground)]">
                      {formatDuration(tr.duration_sec)}
                    </span>
                  </div>
                ))}
              </div>

              {/* Progress Banner (visible while merging or after completion) */}
              {activeAlbum.progress && (
                <div className="shrink-0 border-t border-[var(--border)] bg-black/[0.02] px-5 py-2.5 dark:bg-white/[0.025]">
                  <div className="mb-1.5 flex items-center justify-between text-[12px]">
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      <HugeiconsIcon
                        icon={activeAlbum.status === 'done' ? Tick02Icon : SparklesIcon}
                        className="size-3.5 text-[#007AFF]"
                      />
                      {activeAlbum.progress.detail}
                    </span>
                    <span className="font-mono text-[var(--muted-foreground)]">
                      {Math.round(activeAlbum.progress.percent)}%
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-black/[0.08] dark:bg-white/[0.1]">
                    <div
                      className="h-full rounded-full bg-[#007AFF] transition-all duration-200"
                      style={{ width: `${Math.min(100, Math.max(2, activeAlbum.progress.percent))}%` }}
                    />
                  </div>
                </div>
              )}

              {/* Bottom Action Footer: consistent 48px (lg) Liquid Glass row */}
              <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-[var(--border)] px-5 py-3.5">
                <div className="text-[12px] text-[var(--muted-foreground)]">
                  {activeAlbum.result ? (
                    <span>
                      已输出 <span className="font-mono text-[var(--foreground)]">{formatBytes(activeAlbum.result.audio_size_bytes)}</span> · 拷入 ECHO MINI 后请执行「更新媒体库」
                    </span>
                  ) : (
                    <span>可继续拖入更多专辑文件夹；纯 Rust 零依赖无损编码</span>
                  )}
                </div>

                <div className="flex items-center gap-2.5">
                  {activeAlbum.result && (
                    <GlassButton
                      size="lg"
                      icon={<HugeiconsIcon icon={FolderOpenIcon} />}
                      iconPosition="start"
                      onClick={() =>
                        postIpc({
                          cmd: 'reveal_in_explorer',
                          path: activeAlbum.result!.output_cue,
                        })
                      }
                    >
                      打开文件夹
                    </GlassButton>
                  )}

                  {/* Signature bilalgursen/liquid-glass gooey droplet GlassActionButton (one per screen) */}
                  <GlassActionButton
                    size="lg"
                    material="tinted"
                    className="bg-[#007AFF] text-white"
                    pendingLabel="无损编码中"
                    successLabel="整轨已生成"
                    errorLabel="重试合并"
                    resetAfter={2800}
                    resetKey={activeKey}
                    onAction={handleMergeActive}
                  >
                    开始无损合并
                  </GlassActionButton>
                </div>
              </footer>
            </section>
          </div>
        )}
      </main>

      {/* Root Liquid Glass Toaster */}
      <GlassToaster
        side="bottom"
        align="end"
        title="ECHO CUE Studio"
        labels={{ less: '收起', clear: '清空' }}
      />
    </div>
  )
}
