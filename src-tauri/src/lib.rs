//! Own one sidecar process; never discover, attach to, or kill a service by port.
use std::{io::{BufRead, BufReader}, process::{Child, Command, Stdio}, sync::{Arc, Mutex, atomic::{AtomicBool, AtomicU16, Ordering}, mpsc}, time::Duration};
use tauri::{Manager, WebviewUrl, WebviewWindowBuilder, webview::NewWindowResponse};

struct OwnedChild {
    child: Arc<Mutex<Option<Child>>>,
    exiting: Arc<AtomicBool>,
}

fn sidecar_path() -> std::io::Result<std::path::PathBuf> {
    let mut path = std::env::current_exe()?;
    path.set_file_name(if cfg!(windows) { "budian-backend.exe" } else { "budian-backend" });
    Ok(path)
}

// External links belong in the system browser, never inside the trusted app
// window. Command arguments are passed directly, without invoking a shell.
fn open_external(url: &str) {
    #[cfg(target_os = "windows")]
    let mut command = { let mut c = Command::new("rundll32.exe"); c.args(["url.dll,FileProtocolHandler", url]); c };
    #[cfg(target_os = "macos")]
    let mut command = { let mut c = Command::new("open"); c.arg(url); c };
    #[cfg(all(not(target_os = "windows"), not(target_os = "macos")))]
    let mut command = { let mut c = Command::new("xdg-open"); c.arg(url); c };
    let _ = command.spawn();
}

fn stop(child: &Arc<Mutex<Option<Child>>>) {
    if let Ok(mut slot) = child.lock() {
        if let Some(mut process) = slot.take() {
            // Closing stdin makes the sidecar's own EOF watchdog exit, including
            // the extracted worker of a PyInstaller one-file executable.
            drop(process.stdin.take());
            let _ = process.kill();
            let _ = process.wait();
        }
    }
}

pub fn run() {
    let owned = Arc::new(Mutex::new(None));
    let allowed_port = Arc::new(AtomicU16::new(0));
    let state = owned.clone();
    let exiting = Arc::new(AtomicBool::new(false));
    let exit_state = exiting.clone();
    let port_state = allowed_port.clone();
    let app = tauri::Builder::default()
        .manage(OwnedChild { child: owned, exiting })
        .setup(move |app| {
            let gate = port_state.clone();
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("BUDIAN HARNESS").inner_size(1280.0, 800.0).min_inner_size(960.0, 600.0)
                .disable_drag_drop_handler()
                .on_navigation(move |url| {
                    let local_asset = url.scheme() == "tauri" || (url.scheme() == "http" && url.host_str() == Some("tauri.localhost"));
                    let local_backend = url.scheme() == "http" && url.host_str() == Some("127.0.0.1") && url.port() == Some(gate.load(Ordering::SeqCst)) && gate.load(Ordering::SeqCst) != 0;
                    if !local_asset && !local_backend && matches!(url.scheme(), "https" | "mailto") {
                        open_external(url.as_str());
                    }
                    local_asset || local_backend
                })
                .on_new_window(|url, _| {
                    if matches!(url.scheme(), "https" | "mailto") { open_external(url.as_str()); }
                    NewWindowResponse::Deny
                })
                .build()?;
            let error_url = window.url()?.join("error.html")?;
            let child_slot = state.clone();
            let exiting = exit_state.clone();
            let port_state = port_state.clone();
            std::thread::spawn(move || {
                let fail = || { let _ = window.navigate(error_url.clone()); };
                let result = (|| -> Result<(), Box<dyn std::error::Error>> {
                    let stdout = {
                        let mut slot = child_slot.lock().map_err(|_| "child lock poisoned")?;
                        if exiting.load(Ordering::SeqCst) { return Err("application exiting".into()); }
                        let mut command = Command::new(sidecar_path()?);
                        #[cfg(windows)]
                        {
                            use std::os::windows::process::CommandExt;
                            command.creation_flags(0x08000000); // CREATE_NO_WINDOW
                        }
                        let mut child = command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn()?;
                        let stdout = child.stdout.take().ok_or("missing sidecar stdout")?;
                        *slot = Some(child);
                        stdout
                    };
                    let (tx, rx) = mpsc::channel();
                    std::thread::spawn(move || {
                        let mut lines = BufReader::new(stdout).lines();
                        let first = lines.next();
                        let _ = tx.send(first);
                        for _ in lines {} // drain without retaining logs or credentials
                    });
                    let line = rx.recv_timeout(Duration::from_secs(60))?.ok_or("sidecar exited")??;
                    if line.len() > 1024 { return Err("invalid readiness message".into()); }
                    let ready: serde_json::Value = serde_json::from_str(&line)?;
                    let port = ready["port"].as_u64().filter(|p| *p > 0 && *p <= 65535 && *p != 8787).ok_or("invalid port")? as u16;
                    let secret = ready["bootstrap"].as_str().filter(|s| s.len() >= 40 && s.len() <= 128 && s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')).ok_or("invalid bootstrap")?;
                    {
                        let mut slot = child_slot.lock().map_err(|_| "child lock poisoned")?;
                        if slot.as_mut().ok_or("sidecar missing")?.try_wait()?.is_some() { return Err("sidecar exited".into()); }
                    }
                    port_state.store(port, Ordering::SeqCst);
                    window.navigate(format!("http://127.0.0.1:{port}/desktop-bootstrap/{secret}").parse()?)?;
                    loop {
                        std::thread::sleep(Duration::from_millis(500));
                        let mut slot = child_slot.lock().map_err(|_| "child lock poisoned")?;
                        match slot.as_mut() {
                            Some(child) => { if child.try_wait()?.is_some() { break; } },
                            None => break,
                        }
                    }
                    Err("sidecar stopped".into())
                })();
                if result.is_err() {
                    port_state.store(0, Ordering::SeqCst);
                    stop(&child_slot);
                    fail();
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error building tauri application");
    app.run(|handle, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            let state = handle.state::<OwnedChild>();
            state.exiting.store(true, Ordering::SeqCst);
            stop(&state.child);
        }
    });
}
