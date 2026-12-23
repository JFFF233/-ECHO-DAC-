#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod audio;

use audio::{inspect_album_dir, merge_album, MergeRequest};
use serde::{Deserialize, Serialize};
use std::path::PathBuf;
use std::process::Command;
use std::thread;
use tao::dpi::LogicalSize;
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy};
use tao::window::WindowBuilder;
use wry::{http, DragDropEvent, WebViewBuilder};

const EMBEDDED_UI_HTML: &str = include_str!("../ui/dist/index.html");

#[derive(Debug)]
enum UserEvent {
    SendToUi(String),
}

#[derive(Debug, Deserialize)]
#[serde(tag = "cmd", rename_all = "snake_case")]
enum IpcCommand {
    Init,
    PickAlbums,
    PickOutputDir { request_id: String },
    InspectPaths { paths: Vec<String> },
    MergeAlbum { request_id: String, req: MergeRequest },
    RevealInExplorer { path: String },
}

#[derive(Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum UiEvent {
    Ready {
        version: String,
    },
    DragState {
        active: bool,
    },
    AlbumLoaded {
        album: audio::AlbumInspection,
    },
    AlbumError {
        path: String,
        message: String,
    },
    OutputDirPicked {
        request_id: String,
        path: Option<String>,
    },
    MergeProgress {
        request_id: String,
        progress: audio::MergeProgress,
    },
    MergeDone {
        request_id: String,
        result: audio::MergeResult,
    },
    MergeError {
        request_id: String,
        dir_path: String,
        message: String,
    },
}

fn push_ui_event(proxy: &EventLoopProxy<UserEvent>, ev: &UiEvent) {
    if let Ok(json) = serde_json::to_string(ev) {
        let _ = proxy.send_event(UserEvent::SendToUi(json));
    }
}

fn resolve_album_dirs(paths: Vec<PathBuf>) -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    for p in paths {
        let candidate = if p.is_dir() {
            p
        } else if let Some(parent) = p.parent() {
            parent.to_path_buf()
        } else {
            continue;
        };
        if !dirs.contains(&candidate) {
            dirs.push(candidate);
        }
    }
    dirs
}

fn spawn_inspect(proxy: EventLoopProxy<UserEvent>, paths: Vec<PathBuf>) {
    let dirs = resolve_album_dirs(paths);
    if dirs.is_empty() {
        return;
    }
    thread::spawn(move || {
        for dir in dirs {
            match inspect_album_dir(&dir) {
                Ok(album) => push_ui_event(&proxy, &UiEvent::AlbumLoaded { album }),
                Err(message) => push_ui_event(
                    &proxy,
                    &UiEvent::AlbumError {
                        path: dir.to_string_lossy().to_string(),
                        message,
                    },
                ),
            }
        }
    });
}

fn main() -> wry::Result<()> {
    // Support CLI unit self-test mode: `EchoCueStudio.exe --cli-merge <dir> [out_dir]`
    let cli_args: Vec<String> = std::env::args().skip(1).collect();
    if cli_args.first().map(|s| s.as_str()) == Some("--cli-merge") {
        if cli_args.len() < 2 {
            eprintln!("Usage: EchoCueStudio --cli-merge <album_dir> [output_dir] [flac|wav]");
            std::process::exit(2);
        }
        let dir = PathBuf::from(&cli_args[1]);
        let insp = match inspect_album_dir(&dir) {
            Ok(i) => i,
            Err(e) => {
                eprintln!("Inspect failed: {}", e);
                std::process::exit(1);
            }
        };
        let out_dir = cli_args.get(2).cloned();
        let fmt = cli_args.get(3).cloned().unwrap_or_else(|| "flac".to_string());
        let req = MergeRequest {
            dir_path: insp.dir_path,
            album_title: insp.album_title,
            album_artist: insp.album_artist,
            date: insp.date,
            genre: insp.genre,
            output_format: fmt,
            compression: 5,
            output_dir: out_dir,
            track_titles: None,
            track_artists: None,
        };
        match merge_album(&req, |p| {
            println!("[{:5.1}%] {}", p.percent, p.detail);
        }) {
            Ok(res) => {
                println!(
                    "OK: audio={} cue={} lrc={} samples={} blocksize={} max_fs={} lrc_tracks={} elapsed={}ms",
                    res.output_audio,
                    res.output_cue,
                    res.output_lrc.as_deref().unwrap_or("none"),
                    res.total_samples,
                    res.blocksize,
                    res.max_framesize,
                    res.lyrics_tracks,
                    res.elapsed_ms
                );
                std::process::exit(0);
            }
            Err(e) => {
                eprintln!("Merge failed: {}", e);
                std::process::exit(1);
            }
        }
    }

    let initial_paths: Vec<PathBuf> = cli_args
        .into_iter()
        .map(PathBuf::from)
        .filter(|p| p.exists())
        .collect();

    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build();
    let proxy = event_loop.create_proxy();

    let window = WindowBuilder::new()
        .with_title("ECHO CUE Studio · 无损整轨工具")
        .with_inner_size(LogicalSize::new(1120.0, 740.0))
        .with_min_inner_size(LogicalSize::new(900.0, 620.0))
        .build(&event_loop)
        .expect("Failed to create window");

    let ipc_proxy = proxy.clone();
    let init_paths_for_ipc = initial_paths.clone();
    let dnd_proxy = proxy.clone();

    let webview = WebViewBuilder::new()
        .with_custom_protocol("app".into(), |_webview_id, _request| {
            http::Response::builder()
                .status(200)
                .header(http::header::CONTENT_TYPE, "text/html; charset=utf-8")
                .body(EMBEDDED_UI_HTML.as_bytes().to_vec().into())
                .unwrap()
        })
        .with_url("http://app.localhost/")
        .with_ipc_handler(move |req| {
            let body = req.body();
            let Ok(cmd) = serde_json::from_str::<IpcCommand>(body) else {
                return;
            };
            match cmd {
                IpcCommand::Init => {
                    push_ui_event(
                        &ipc_proxy,
                        &UiEvent::Ready {
                            version: "ECHO MINI 0329 · Pure Rust v1.1".to_string(),
                        },
                    );
                    if !init_paths_for_ipc.is_empty() {
                        spawn_inspect(ipc_proxy.clone(), init_paths_for_ipc.clone());
                    }
                }
                IpcCommand::PickAlbums => {
                    let p = ipc_proxy.clone();
                    thread::spawn(move || {
                        if let Some(folders) = rfd::FileDialog::new()
                            .set_title("选择分轨专辑文件夹（支持多选）")
                            .pick_folders()
                        {
                            spawn_inspect(p, folders);
                        }
                    });
                }
                IpcCommand::PickOutputDir { request_id } => {
                    let p = ipc_proxy.clone();
                    thread::spawn(move || {
                        let picked = rfd::FileDialog::new()
                            .set_title("选择整轨输出目录")
                            .pick_folder()
                            .map(|f| f.to_string_lossy().to_string());
                        push_ui_event(
                            &p,
                            &UiEvent::OutputDirPicked {
                                request_id,
                                path: picked,
                            },
                        );
                    });
                }
                IpcCommand::InspectPaths { paths } => {
                    let pbufs: Vec<PathBuf> = paths.into_iter().map(PathBuf::from).collect();
                    spawn_inspect(ipc_proxy.clone(), pbufs);
                }
                IpcCommand::MergeAlbum { request_id, req } => {
                    let p = ipc_proxy.clone();
                    thread::spawn(move || {
                        let req_id_prog = request_id.clone();
                        let p_prog = p.clone();
                        match merge_album(&req, move |progress| {
                            push_ui_event(
                                &p_prog,
                                &UiEvent::MergeProgress {
                                    request_id: req_id_prog.clone(),
                                    progress,
                                },
                            );
                        }) {
                            Ok(result) => {
                                push_ui_event(&p, &UiEvent::MergeDone { request_id, result });
                            }
                            Err(message) => {
                                push_ui_event(
                                    &p,
                                    &UiEvent::MergeError {
                                        request_id,
                                        dir_path: req.dir_path,
                                        message,
                                    },
                                );
                            }
                        }
                    });
                }
                IpcCommand::RevealInExplorer { path } => {
                    let p = PathBuf::from(&path);
                    if p.is_file() {
                        let _ = Command::new("explorer")
                            .arg(format!("/select,{}", p.display()))
                            .spawn();
                    } else if p.is_dir() {
                        let _ = Command::new("explorer").arg(p).spawn();
                    }
                }
            }
        })
        .with_drag_drop_handler(move |ev| {
            match ev {
                DragDropEvent::Enter { .. } | DragDropEvent::Over { .. } => {
                    push_ui_event(&dnd_proxy, &UiEvent::DragState { active: true });
                }
                DragDropEvent::Leave => {
                    push_ui_event(&dnd_proxy, &UiEvent::DragState { active: false });
                }
                DragDropEvent::Drop { paths, .. } => {
                    push_ui_event(&dnd_proxy, &UiEvent::DragState { active: false });
                    spawn_inspect(dnd_proxy.clone(), paths);
                }
                _ => {}
            }
            true
        })
        .build(&window)?;

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => {
                *control_flow = ControlFlow::Exit;
            }
            Event::UserEvent(UserEvent::SendToUi(json)) => {
                // Deliver event safely via base64 or JSON literal into window.__onRustEvent
                if let Ok(escaped) = serde_json::to_string(&json) {
                    let js = format!("window.__onRustEvent && window.__onRustEvent(JSON.parse({}));", escaped);
                    let _ = webview.evaluate_script(&js);
                }
            }
            _ => {}
        }
    });
}
