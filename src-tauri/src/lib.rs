//! budian harness desktop client.
//!
//! The window boots a local splash page (same loading look as the web UI) that
//! waits for the backend, then navigates in place to the local web UI
//! (``http://127.0.0.1:8787/``). The desktop window keeps rendering the web UI;
//! links that leave the local app origin are opened in the system default
//! browser via the ``open_external_url`` command (driven by
//! ``dist/external-links.js``). A packaged sidecar (``budian-harness-sidecar``
//! next to the executable, or the path in ``BUDIAN_BACKEND_BIN``) is started
//! automatically when nothing is listening on the backend port yet, in full
//! mode by default (``BUDIAN_PROVIDER=router``, like ``./start.sh real``). The
//! sidecar is only started when the app bundle actually ships one, so a plain
//! `cargo tauri dev` keeps the "backend first" contract.
//!
//! See docs/desktop.md for build and acceptance details.

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};
use tauri::{AppHandle, LogicalSize, Manager, PhysicalPosition, WebviewUrl, WebviewWindowBuilder};

const BACKEND_ADDR: &str = "127.0.0.1:8787";
const SIDECAR_NAME: &str = "budian-harness-sidecar";
const PET_LABEL: &str = "xiaolan";
const PET_MARGIN: i32 = 24;

fn port_is_open(addr: &str) -> bool {
    match addr.parse::<SocketAddr>() {
        Ok(socket) => TcpStream::connect_timeout(&socket, Duration::from_millis(300)).is_ok(),
        Err(_) => false,
    }
}

fn sidecar_path(app: &AppHandle) -> Option<PathBuf> {
    if let Ok(explicit) = std::env::var("BUDIAN_BACKEND_BIN") {
        let path = PathBuf::from(explicit);
        if path.is_file() {
            return Some(path);
        }
    }
    let file_name = if cfg!(windows) {
        format!("{SIDECAR_NAME}.exe")
    } else {
        SIDECAR_NAME.to_string()
    };
    // Packaged layout: onedir sidecar shipped via `bundle.resources`
    // (`binaries/budian-harness-sidecar/` → `$RESOURCES/sidecar/`). The stable
    // resource path lets macOS validate the binaries once instead of on every
    // launch (a onefile sidecar re-extracts to a fresh temp dir every time).
    if let Ok(resources) = app.path().resource_dir() {
        let bundled = resources.join("sidecar").join(&file_name);
        if bundled.is_file() {
            return Some(bundled);
        }
    }
    // Fallback: legacy externalBin layout next to the executable (or a manual
    // placement for `tauri dev`). Accept target-triple suffixed names too.
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    let exact = dir.join(&file_name);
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

/// Bind host for the packaged backend sidecar.
///
/// Loopback is the safe default: every desktop window talks to
/// `127.0.0.1:8787`. Exposing the port on other interfaces requires an
/// explicit `BUDIAN_HOST` opt-in (for example `BUDIAN_HOST=0.0.0.0` when
/// launching from a terminal), and remote clients are still gated by the
/// in-app LAN sharing switch + pairing code.
fn sidecar_bind_host() -> String {
    std::env::var("BUDIAN_HOST")
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| "127.0.0.1".to_string())
}

/// Start the packaged backend once, without blocking app startup.
fn ensure_backend(app: &AppHandle) {
    if port_is_open(BACKEND_ADDR) {
        return;
    }
    let Some(binary) = sidecar_path(app) else {
        // No sidecar in this build: the splash page explains how to start one.
        return;
    };
    // 把父进程 pid 交给 sidecar：桌面端崩溃/强退时由它的看门狗自杀，
    // 避免留下一个占着 8787 的孤儿后端（审计 2026-12-14）。
    // 默认只监听 127.0.0.1；需要局域网访问时由用户显式设置 BUDIAN_HOST，
    // 且仍需应用内共享开关 + 配对门禁放行。
    let bind_host = sidecar_bind_host();
    let mut command = Command::new(binary);
    command
        .arg("--host")
        .arg(&bind_host)
        .arg("--port")
        .arg("8787")
        .arg("--parent-pid")
        .arg(std::process::id().to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // 桌面端默认以「完整模式」启动（真实供应商路由，等同 ./start.sh real）。
    // 显式设置了 BUDIAN_PROVIDER 时尊重外部环境，便于调试 mock。
    if std::env::var_os("BUDIAN_PROVIDER").is_none() {
        command.env("BUDIAN_PROVIDER", "router");
    }
    let _ = command.spawn();
}

/// Open an external http(s) URL in the system default browser.
///
/// The desktop window keeps rendering the local web UI in place; only links
/// that leave the local app origin (markdown links, provider key pages,
/// GitHub Releases, the about page) are handed to the system browser by
/// ``dist/external-links.js``.
#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    let parsed = url
        .trim()
        .parse::<tauri::Url>()
        .map_err(|error| format!("invalid external url: {error}"))?;
    match parsed.scheme() {
        "http" | "https" => {}
        scheme => return Err(format!("unsupported external url scheme: {scheme}")),
    }
    launch_external_url(parsed.as_str())
}

/// Hand an already validated URL to the OS default browser without a shell.
fn launch_external_url(target: &str) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        windows_shell_execute(target)
    }
    #[cfg(not(target_os = "windows"))]
    {
        let mut command = if cfg!(target_os = "macos") {
            Command::new("open")
        } else {
            Command::new("xdg-open")
        };
        command
            .arg(target)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map_err(|error| error.to_string())
            .and_then(|status| {
                if status.success() {
                    Ok(())
                } else {
                    Err(format!("browser launcher exited with {status}"))
                }
            })
    }
}

#[cfg(target_os = "windows")]
#[link(name = "shell32")]
extern "system" {
    fn ShellExecuteW(
        hwnd: *mut core::ffi::c_void,
        lp_operation: *const u16,
        lp_file: *const u16,
        lp_parameters: *const u16,
        lp_directory: *const u16,
        show_cmd: i32,
    ) -> *mut core::ffi::c_void;
}

/// Windows: call `ShellExecuteW` directly instead of going through
/// `cmd /C start`. `cmd` parses `&`, `|`, `^`, `%VAR%` and quotes in the URL
/// as shell syntax, which both truncates URLs with query strings and allows
/// command injection. Passing the validated URL as a single UTF-16 `lpFile`
/// string never involves a shell and keeps the whole URL intact.
#[cfg(target_os = "windows")]
fn windows_shell_execute(target: &str) -> Result<(), String> {
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    use std::ptr;

    const SW_SHOWNORMAL: i32 = 1;
    fn wide(value: &str) -> Vec<u16> {
        OsStr::new(value)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    }

    let operation = wide("open");
    let file = wide(target);
    let result = unsafe {
        ShellExecuteW(
            ptr::null_mut(),
            operation.as_ptr(),
            file.as_ptr(),
            ptr::null(),
            ptr::null(),
            SW_SHOWNORMAL,
        )
    };
    // ShellExecuteW returns a value greater than 32 on success; <= 32 is an
    // error code (out of memory, no association, missing handler, ...).
    let code = result as isize;
    if code > 32 {
        Ok(())
    } else {
        Err(format!("ShellExecuteW failed with code {code}"))
    }
}

/// Open the native system folder picker for the web UI.
///
/// The web UI is served from the remote `http://127.0.0.1:8787` origin, where
/// the browser's own folder picker cannot hand back an absolute directory
/// path. This command delegates to the OS-native dialog and returns the
/// selected absolute directory, or `None` when the user cancels.
#[tauri::command]
fn pick_folder() -> Result<Option<String>, String> {
    #[cfg(target_os = "macos")]
    {
        pick_folder_macos()
    }
    #[cfg(target_os = "windows")]
    {
        pick_folder_windows()
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        pick_folder_linux()
    }
}

/// Trim picker output; drop trailing path separators except for the root `/`.
fn normalize_folder_path(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    #[cfg(unix)]
    let trimmed = {
        let without_slash = trimmed.trim_end_matches('/');
        if without_slash.is_empty() {
            return Some("/".to_string());
        }
        without_slash
    };
    Some(trimmed.to_string())
}

#[cfg(target_os = "macos")]
fn pick_folder_macos() -> Result<Option<String>, String> {
    let output = Command::new("osascript")
        .arg("-e")
        .arg(r#"POSIX path of (choose folder with prompt "选择工作区文件夹")"#)
        .stdin(Stdio::null())
        .output()
        .map_err(|error| format!("failed to launch folder picker: {error}"))?;
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    if !output.status.success() {
        let combined = format!("{stdout}\n{stderr}");
        // AppleScript reports a user cancel as error -128 ("User canceled").
        if combined.contains("-128")
            || combined.contains("User canceled")
            || combined.contains("用户已取消")
        {
            return Ok(None);
        }
        return Err(format!("folder picker failed: {}", combined.trim()));
    }
    Ok(normalize_folder_path(&stdout))
}

#[cfg(target_os = "windows")]
fn pick_folder_windows() -> Result<Option<String>, String> {
    let script = r#"
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = '选择工作区文件夹'
$dialog.ShowNewFolderButton = $true
if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
    [Console]::Out.Write($dialog.SelectedPath)
}
"#;
    let output = Command::new("powershell")
        .args(["-NoProfile", "-STA", "-Command", script])
        .stdin(Stdio::null())
        .output()
        .map_err(|error| format!("failed to launch folder picker: {error}"))?;
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!("folder picker failed: {}", stderr.trim()));
    }
    Ok(normalize_folder_path(&String::from_utf8_lossy(
        &output.stdout,
    )))
}

#[cfg(all(unix, not(target_os = "macos")))]
fn pick_folder_linux() -> Result<Option<String>, String> {
    let zenity = Command::new("zenity")
        .args(["--file-selection", "--directory", "--title=选择工作区文件夹"])
        .stdin(Stdio::null())
        .output();
    match zenity {
        Ok(output) => return parse_linux_folder_picker("zenity", output),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(error) => return Err(format!("failed to launch zenity: {error}")),
    }
    let kdialog = Command::new("kdialog")
        .args(["--getexistingdirectory", "--title", "选择工作区文件夹"])
        .stdin(Stdio::null())
        .output();
    match kdialog {
        Ok(output) => parse_linux_folder_picker("kdialog", output),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Err(
            "no folder picker available: install zenity or kdialog".to_string(),
        ),
        Err(error) => Err(format!("failed to launch kdialog: {error}")),
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
fn parse_linux_folder_picker(
    name: &str,
    output: std::process::Output,
) -> Result<Option<String>, String> {
    if output.status.success() {
        return Ok(normalize_folder_path(&String::from_utf8_lossy(
            &output.stdout,
        )));
    }
    // zenity and kdialog exit with status 1 when the user cancels.
    if output.status.code() == Some(1) {
        return Ok(None);
    }
    let stderr = String::from_utf8_lossy(&output.stderr);
    Err(format!("{name} folder picker failed: {}", stderr.trim()))
}

fn primary_bounds(app: &AppHandle) -> (i32, i32, i32, i32) {
    match app.primary_monitor() {
        Ok(Some(monitor)) => {
            let position = monitor.position();
            let size = monitor.size();
            (position.x, position.y, size.width as i32, size.height as i32)
        }
        _ => (0, 0, 1920, 1080),
    }
}

fn clamp_point(app: &AppHandle, x: i32, y: i32, width: i32, height: i32) -> (i32, i32) {
    let (mx, my, mw, mh) = primary_bounds(app);
    let min_x = mx + PET_MARGIN;
    let max_x = (mx + mw - width - PET_MARGIN).max(min_x);
    let min_y = my + PET_MARGIN;
    let max_y = (my + mh - height - PET_MARGIN).max(min_y);
    (x.clamp(min_x, max_x), y.clamp(min_y, max_y))
}

fn bottom_right_point(app: &AppHandle, width: i32, height: i32) -> (i32, i32) {
    let (mx, my, mw, mh) = primary_bounds(app);
    let x = mx + mw - width - PET_MARGIN;
    let y = my + mh - height - PET_MARGIN;
    clamp_point(app, x, y, width, height)
}

fn outer_size_of(window: &tauri::WebviewWindow) -> (i32, i32) {
    match window.outer_size() {
        Ok(size) if size.width > 0 && size.height > 0 => (size.width as i32, size.height as i32),
        _ => (300, 260),
    }
}

fn clamp_current_position(app: &AppHandle, window: &tauri::WebviewWindow) {
    let (width, height) = outer_size_of(window);
    let current = window
        .outer_position()
        .unwrap_or(PhysicalPosition::new(0, 0));
    let point = clamp_point(app, current.x, current.y, width, height);
    let _ = window.set_position(PhysicalPosition::new(point.0, point.1));
}

fn desk_url(size: f64) -> Result<tauri::Url, String> {
    format!(
        "http://127.0.0.1:8787/xiaolan/index.html?shell=1&size={}",
        size.round() as i32
    )
    .parse::<tauri::Url>()
    .map_err(|error| error.to_string())
}

/// Create (or show) the single transparent, borderless desktop pet window.
/// The page's own settings live in shared localStorage; the main window calls
/// this command only while the user-facing switch is on.
#[tauri::command]
fn xiaolan_open(
    app: AppHandle,
    size: f64,
    x: Option<f64>,
    y: Option<f64>,
) -> Result<(), String> {
    let size = size.clamp(64.0, 144.0);
    let width = (size * 2.5).round();
    let height = (size * 2.3).round();

    if let Some(window) = app.get_webview_window(PET_LABEL) {
        window
            .set_size(LogicalSize::new(width, height))
            .map_err(|error| error.to_string())?;
        let (outer_width, outer_height) = outer_size_of(&window);
        let point = match (x, y) {
            (Some(x), Some(y)) => {
                clamp_point(&app, x.round() as i32, y.round() as i32, outer_width, outer_height)
            }
            _ => bottom_right_point(&app, outer_width, outer_height),
        };
        window
            .set_position(PhysicalPosition::new(point.0, point.1))
            .map_err(|error| error.to_string())?;
        window.show().map_err(|error| error.to_string())?;
        return Ok(());
    }

    let builder = WebviewWindowBuilder::new(
        &app,
        PET_LABEL,
        WebviewUrl::External(desk_url(size)?),
    )
    .title("小蓝桌宠")
    .inner_size(width, height)
    .decorations(false)
    .transparent(true)
    .always_on_top(true)
    .skip_taskbar(true)
    .resizable(false)
    .shadow(false)
    .focused(false)
    .visible(false);
    let window = builder.build().map_err(|error| error.to_string())?;
    let (outer_width, outer_height) = outer_size_of(&window);
    let point = match (x, y) {
        (Some(x), Some(y)) => {
            clamp_point(&app, x.round() as i32, y.round() as i32, outer_width, outer_height)
        }
        _ => bottom_right_point(&app, outer_width, outer_height),
    };
    window
        .set_position(PhysicalPosition::new(point.0, point.1))
        .map_err(|error| error.to_string())?;
    window.show().map_err(|error| error.to_string())?;
    Ok(())
}

#[tauri::command]
fn xiaolan_close(app: AppHandle) -> Result<(), String> {
    if let Some(window) = app.get_webview_window(PET_LABEL) {
        window.close().map_err(|error| error.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn xiaolan_set_size(app: AppHandle, size: f64) -> Result<(), String> {
    let window = app
        .get_webview_window(PET_LABEL)
        .ok_or_else(|| "pet window is not open".to_string())?;
    let size = size.clamp(64.0, 144.0);
    window
        .set_size(LogicalSize::new((size * 2.5).round(), (size * 2.3).round()))
        .map_err(|error| error.to_string())?;
    clamp_current_position(&app, &window);
    Ok(())
}

#[tauri::command]
fn xiaolan_reset_position(app: AppHandle) -> Result<[i32; 2], String> {
    let window = app
        .get_webview_window(PET_LABEL)
        .ok_or_else(|| "pet window is not open".to_string())?;
    let (width, height) = outer_size_of(&window);
    let point = bottom_right_point(&app, width, height);
    window
        .set_position(PhysicalPosition::new(point.0, point.1))
        .map_err(|error| error.to_string())?;
    Ok([point.0, point.1])
}

#[tauri::command]
fn xiaolan_position(app: AppHandle) -> Result<[i32; 2], String> {
    let window = app
        .get_webview_window(PET_LABEL)
        .ok_or_else(|| "pet window is not open".to_string())?;
    let position = window.outer_position().map_err(|error| error.to_string())?;
    Ok([position.x, position.y])
}

#[tauri::command]
fn xiaolan_drag_start(window: tauri::WebviewWindow) -> Result<(), String> {
    window.start_dragging().map_err(|error| error.to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                // Give a manually started backend a moment, then launch the packaged one.
                let deadline = Instant::now() + Duration::from_millis(1200);
                while Instant::now() < deadline {
                    if port_is_open(BACKEND_ADDR) {
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(150));
                }
                ensure_backend(&handle);
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            open_external_url,
            pick_folder,
            xiaolan_open,
            xiaolan_close,
            xiaolan_set_size,
            xiaolan_reset_position,
            xiaolan_position,
            xiaolan_drag_start
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
