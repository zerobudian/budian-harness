//! budian harness desktop client.
//!
//! The window boots a local splash page that waits for the backend, then
//! navigates to it. A packaged sidecar (``budian-harness-sidecar`` next to the
//! executable, or the path in ``BUDIAN_BACKEND_BIN``) is started automatically
//! when nothing is listening on the backend port yet. The sidecar is only
//! started when the app bundle actually ships one, so a plain `cargo tauri dev`
//! keeps the "backend first" contract.
//!
//! NOTE: this file has not been compiled in the development container (no Rust
//! toolchain there). CI's desktop-build workflow is the compile gate; see
//! docs/desktop.md.

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const BACKEND_ADDR: &str = "127.0.0.1:8787";
const SIDECAR_NAME: &str = "budian-harness-sidecar";

fn port_is_open(addr: &str) -> bool {
    match addr.parse::<SocketAddr>() {
        Ok(socket) => TcpStream::connect_timeout(&socket, Duration::from_millis(300)).is_ok(),
        Err(_) => false,
    }
}

fn sidecar_path() -> Option<PathBuf> {
    if let Ok(explicit) = std::env::var("BUDIAN_BACKEND_BIN") {
        let path = PathBuf::from(explicit);
        if path.is_file() {
            return Some(path);
        }
    }
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    // Tauri may suffix bundled sidecars with the target triple
    // (budian-harness-sidecar-aarch64-apple-darwin); accept both spellings.
    let exact = dir.join(if cfg!(windows) {
        format!("{SIDECAR_NAME}.exe")
    } else {
        SIDECAR_NAME.to_string()
    });
    if exact.is_file() {
        return Some(exact);
    }
    let entries = std::fs::read_dir(dir).ok()?;
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with(SIDECAR_NAME) && entry.path().is_file() {
            return Some(entry.path());
        }
    }
    None
}

/// Start the packaged backend once, without blocking app startup.
fn ensure_backend() {
    if port_is_open(BACKEND_ADDR) {
        return;
    }
    let Some(binary) = sidecar_path() else {
        // No sidecar in this build: the splash page explains how to start one.
        return;
    };
    // 把父进程 pid 交给 sidecar：桌面端崩溃/强退时由它的看门狗自杀，
    // 避免留下一个占着 8787 的孤儿后端（审计 2026-12-14）。
    let _ = Command::new(binary)
        .arg("--host")
        .arg("127.0.0.1")
        .arg("--port")
        .arg("8787")
        .arg("--parent-pid")
        .arg(std::process::id().to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn();
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    std::thread::spawn(|| {
        // Give a manually started backend a moment, then launch the packaged one.
        let deadline = Instant::now() + Duration::from_millis(1200);
        while Instant::now() < deadline {
            if port_is_open(BACKEND_ADDR) {
                return;
            }
            std::thread::sleep(Duration::from_millis(150));
        }
        ensure_backend();
    });

    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
