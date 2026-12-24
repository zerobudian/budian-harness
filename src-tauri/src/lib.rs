//! budian harness desktop client.
//!
//! The window boots a local splash page (same loading look as the web UI) that
//! waits for the backend, then navigates in place to the local web UI
//! (``http://127.0.0.1:8787/``). The desktop window keeps rendering the web UI;
//! links that leave the local app origin are opened in the system default
//! browser via the ``open_external_url`` command (driven by
//! ``dist/external-links.js``). A packaged sidecar (``budian-harness-sidecar``
//! next to the executable, or the path in ``BUDIAN_BACKEND_BIN``) is always
//! started for this app instance, in full mode by default
//! (``BUDIAN_PROVIDER=router``, like ``./start.sh real``). It receives a
//! per-launch token in ``BUDIAN_DESKTOP_TOKEN``; the splash page only
//! navigates after the backend proves it knows that token via
//! ``/api/desktop/verify``. A plain ``cargo tauri dev`` ships no sidecar and
//! keeps the "backend first" health fallback.
//!
//! See docs/desktop.md for build and acceptance details.

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::time::{Duration, Instant};
use tauri::{AppHandle, LogicalSize, Manager, PhysicalPosition, WebviewUrl, WebviewWindowBuilder};

const BACKEND_ADDR: &str = "127.0.0.1:8787";
const SIDECAR_NAME: &str = "budian-harness-sidecar";
const PET_LABEL: &str = "xiaolan";
const PET_MARGIN: i32 = 24;
/// Per-launch shared secret handed only to our own sidecar and (through the
/// `desktop_auth_token` command) to the trusted local splash page. It is never
/// sent over HTTP: `/api/desktop/verify` proves the sidecar knows it instead.
const DESKTOP_TOKEN_ENV: &str = "BUDIAN_DESKTOP_TOKEN";

static DESKTOP_TOKEN: OnceLock<String> = OnceLock::new();

fn hex_encode(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(HEX[(byte >> 4) as usize] as char);
        out.push(HEX[(byte & 0x0f) as usize] as char);
    }
    out
}

#[cfg(unix)]
fn os_random_bytes(len: usize) -> Option<Vec<u8>> {
    use std::io::Read;
    let mut file = std::fs::File::open("/dev/urandom").ok()?;
    let mut buf = vec![0u8; len];
    file.read_exact(&mut buf).ok()?;
    Some(buf)
}

#[cfg(target_os = "windows")]
#[link(name = "bcrypt")]
extern "system" {
    fn BCryptGenRandom(
        h_algorithm: *mut core::ffi::c_void,
        pb_buffer: *mut u8,
        cb_buffer: u32,
        dw_flags: u32,
    ) -> i32;
}

#[cfg(target_os = "windows")]
fn os_random_bytes(len: usize) -> Option<Vec<u8>> {
    // BCRYPT_USE_SYSTEM_PREFERRED_RNG: the OS CSPRNG, no provider handle needed.
    let mut buf = vec![0u8; len];
    let status = unsafe {
        BCryptGenRandom(
            std::ptr::null_mut(),
            buf.as_mut_ptr(),
            len as u32,
            0x0000_0002,
        )
    };
    if status == 0 {
        Some(buf)
    } else {
        None
    }
}

#[cfg(not(any(unix, target_os = "windows")))]
fn os_random_bytes(_len: usize) -> Option<Vec<u8>> {
    None
}

/// Best-effort entropy only if the OS CSPRNG cannot be opened (never expected
/// on supported platforms); avoids panicking the desktop at startup.
fn fallback_random_bytes(len: usize) -> Vec<u8> {
    use std::sync::atomic::{AtomicU64, Ordering};
    static COUNTER: AtomicU64 = AtomicU64::new(0x9e37_79b9_7f4a_7c15);
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|value| value.as_nanos() as u64)
        .unwrap_or(0);
    let mut state = now
        ^ ((std::process::id() as u64) << 32)
        ^ (&now as *const u64 as usize as u64)
        ^ COUNTER.fetch_add(0x9e37_79b9_7f4a_7c15, Ordering::Relaxed);
    let mut out = Vec::with_capacity(len + 8);
    while out.len() < len {
        // SplitMix64 output block.
        state = state.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = state;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^= z >> 31;
        out.extend_from_slice(&z.to_le_bytes());
    }
    out.truncate(len);
    out
}

/// 32 random bytes as 64 lowercase hex characters, generated once per launch.
fn desktop_token() -> &'static str {
    DESKTOP_TOKEN.get_or_init(|| {
        let bytes = os_random_bytes(32).unwrap_or_else(|| fallback_random_bytes(32));
        hex_encode(&bytes)
    })
}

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

/// Per-launch token used to authenticate the bundled sidecar via the
/// challenge-response endpoint `/api/desktop/verify?nonce=...`.
///
/// Returns `None` only in dev / backend-first mode (no bundled sidecar), so
/// the splash page keeps its plain health fallback there. When a sidecar is
/// shipped the token is mandatory and verification failures never fall back
/// to navigating to an unverified listener on 127.0.0.1:8787.
#[tauri::command]
fn desktop_auth_token(app: AppHandle) -> Option<String> {
    if sidecar_path(&app).is_some() {
        Some(desktop_token().to_string())
    } else {
        None
    }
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
///
/// When this bundle ships a sidecar it is always started for this app
/// instance, even if something already listens on 8787: a pre-existing
/// listener is not trusted by port probe alone. The sidecar receives the
/// per-launch token in `BUDIAN_DESKTOP_TOKEN`, and the splash page only
/// navigates after `/api/desktop/verify` proves that the listener knows it.
fn ensure_backend(app: &AppHandle) {
    let Some(binary) = sidecar_path(app) else {
        // No sidecar in this build: the splash page explains how to start one.
        return;
    };
    // 把父进程 pid 交给 sidecar：桌面端崩溃/强退时由它的看门狗自杀，
    // 避免留下一个占着 8787 的孤儿后端（审计 2026-12-14）。
    // 默认只监听 127.0.0.1；需要局域网访问时由用户显式设置 BUDIAN_HOST，
    // 且仍需应用内共享开关 + 配对门禁放行。
    let bind_host = sidecar_bind_host();
    let token = desktop_token();
    let mut command = Command::new(binary);
    command
        .arg("--host")
        .arg(&bind_host)
        .arg("--port")
        .arg("8787")
        .arg("--parent-pid")
        .arg(std::process::id().to_string())
        .env(DESKTOP_TOKEN_ENV, token)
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
fn run_linux_folder_picker(name: &str, args: &[&str]) -> Result<Option<String>, String> {
    let output = Command::new(name)
        .args(args)
        .stdin(Stdio::null())
        .output();
    match output {
        Ok(output) => parse_linux_folder_picker(name, &output),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            Err(format!("{name} is not installed"))
        }
        Err(error) => Err(format!("failed to launch {name}: {error}")),
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
fn pick_folder_linux() -> Result<Option<String>, String> {
    let zenity = run_linux_folder_picker(
        "zenity",
        &["--file-selection", "--directory", "--title=选择工作区文件夹"],
    );
    let zenity_error = match zenity {
        // Ok(Some(path)): selected. Ok(None): the user really cancelled.
        Ok(selection) => return Ok(selection),
        Err(error) => error,
    };
    // A real zenity failure (not a user cancel) falls back to kdialog, which
    // may still be able to show a dialog on this desktop.
    let kdialog = run_linux_folder_picker(
        "kdialog",
        &["--getexistingdirectory", "--title", "选择工作区文件夹"],
    );
    match kdialog {
        Ok(selection) => Ok(selection),
        Err(kdialog_error) => Err(format!(
            "no usable folder picker (zenity: {zenity_error}; kdialog: {kdialog_error})"
        )),
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
fn parse_linux_folder_picker(
    name: &str,
    output: &std::process::Output,
) -> Result<Option<String>, String> {
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    if output.status.success() {
        return Ok(normalize_folder_path(&stdout));
    }
    // zenity and kdialog exit 1 when the user cancels, and print nothing in
    // that case. Exit 1 with diagnostics (no display, missing backend, bad
    // arguments, D-Bus failure) is a real error: surface it instead of
    // pretending the user cancelled, and let the caller try the other tool.
    let stderr_trimmed = stderr.trim();
    let explicit_cancel = {
        let lower = stderr_trimmed.to_ascii_lowercase();
        matches!(lower.as_str(), "cancel" | "canceled" | "cancelled")
            || stderr_trimmed == "用户取消"
            || stderr_trimmed == "已取消"
    };
    if output.status.code() == Some(1)
        && stdout.trim().is_empty()
        && (stderr_trimmed.is_empty() || explicit_cancel)
    {
        return Ok(None);
    }
    let detail = if stderr_trimmed.is_empty() {
        format!("exited with {}", output.status)
    } else {
        format!("exited with {}: {}", output.status, stderr_trimmed)
    };
    Err(format!("{name} folder picker failed: {detail}"))
}

type MonitorBounds = (i32, i32, i32, i32);

fn monitor_bounds(monitor: &tauri::Monitor) -> MonitorBounds {
    let position = monitor.position();
    let size = monitor.size();
    (position.x, position.y, size.width as i32, size.height as i32)
}

fn primary_bounds(app: &AppHandle) -> MonitorBounds {
    match app.primary_monitor() {
        Ok(Some(monitor)) => monitor_bounds(&monitor),
        _ => (0, 0, 1920, 1080),
    }
}

/// Bounds of the available monitor containing (x, y); primary as fallback.
///
/// The pet's saved position may live on a secondary display. Clamping it to
/// the primary monitor would yank it back to the main screen on reopen or
/// resize, so pick the monitor the point is actually on.
fn bounds_for_point(app: &AppHandle, x: i32, y: i32) -> MonitorBounds {
    fn contains(bounds: MonitorBounds, x: i32, y: i32) -> bool {
        x >= bounds.0
            && x < bounds.0.saturating_add(bounds.2)
            && y >= bounds.1
            && y < bounds.1.saturating_add(bounds.3)
    }
    if let Ok(Some(monitor)) = app.primary_monitor() {
        let bounds = monitor_bounds(&monitor);
        if contains(bounds, x, y) {
            return bounds;
        }
    }
    if let Ok(monitors) = app.available_monitors() {
        for monitor in monitors {
            let bounds = monitor_bounds(&monitor);
            if contains(bounds, x, y) {
                return bounds;
            }
        }
    }
    primary_bounds(app)
}

fn clamp_to_bounds(
    x: i32,
    y: i32,
    width: i32,
    height: i32,
    bounds: MonitorBounds,
) -> (i32, i32) {
    let (mx, my, mw, mh) = bounds;
    let min_x = mx + PET_MARGIN;
    let max_x = (mx + mw - width - PET_MARGIN).max(min_x);
    let min_y = my + PET_MARGIN;
    let max_y = (my + mh - height - PET_MARGIN).max(min_y);
    (x.clamp(min_x, max_x), y.clamp(min_y, max_y))
}

fn clamp_point(app: &AppHandle, x: i32, y: i32, width: i32, height: i32) -> (i32, i32) {
    let bounds = bounds_for_point(app, x, y);
    clamp_to_bounds(x, y, width, height, bounds)
}

fn bottom_right_point(app: &AppHandle, width: i32, height: i32) -> (i32, i32) {
    let (mx, my, mw, mh) = primary_bounds(app);
    let x = mx + mw - width - PET_MARGIN;
    let y = my + mh - height - PET_MARGIN;
    clamp_to_bounds(x, y, width, height, primary_bounds(app))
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
    let size = size.clamp(48.0, 72.0);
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
    let size = size.clamp(48.0, 72.0);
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
            // Materialize the per-launch token at startup (it is only handed
            // to our own sidecar and to the local splash page).
            let _ = desktop_token();
            std::thread::spawn(move || {
                // Packaged build: always launch our own sidecar, even when
                // something already listens on 8787. Trust is established by
                // the token challenge-response in the splash page, never by
                // a bare TCP port probe.
                if sidecar_path(&handle).is_some() {
                    ensure_backend(&handle);
                    return;
                }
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
            xiaolan_drag_start,
            desktop_auth_token
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
