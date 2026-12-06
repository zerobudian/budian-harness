//! budian harness desktop client.
//!
//! Minimal by design: a single main window that loads the local backend
//! at `http://127.0.0.1:8787`. The backend is expected to be running
//! already (see docs/desktop.md); there is no sidecar auto-launch yet.
//! If the backend is down, the window shows the webview's connection
//! error page — that is the honest failure mode for now.

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
