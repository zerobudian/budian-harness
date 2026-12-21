"""Desktop shell security regressions (no Tauri/Rust build required).

Covers the desktop audit findings:
* Windows external URLs were opened with ``cmd /C start "" <url>``, so URL
  query strings with ``&`` were truncated and cmd metacharacters could run.
* The packaged sidecar was spawned with ``--host 0.0.0.0`` by default, which
  exposed the local backend on every interface even with LAN sharing off.
* ``tauri.conf.json`` disabled CSP (``csp: null``) and exposed
  ``window.__TAURI__`` (``withGlobalTauri: true``).
* The capability remote allowlist must stay loopback-only (and must not pick
  up wildcard or shell/fs plugin permissions).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB_RS = ROOT / "src-tauri" / "src" / "lib.rs"
TAURI_CONF = ROOT / "src-tauri" / "tauri.conf.json"
CAPABILITY = ROOT / "src-tauri" / "capabilities" / "default.json"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _parse_csp(value: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for part in value.split(";"):
        tokens = part.strip().split()
        if tokens:
            directives[tokens[0]] = tokens[1:]
    return directives


def _csp_hash(text: str) -> str:
    # Browsers normalize CRLF/CR to LF while parsing HTML before hashing.
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    digest = hashlib.sha256(normalized.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def test_windows_external_url_uses_shell_execute_without_cmd_shell():
    source = _read("src-tauri/src/lib.rs")
    assert "fn open_external_url(url: String)" in source
    assert '"http" | "https" => {}' in source
    assert "unsupported external url scheme" in source
    assert "launch_external_url(parsed.as_str())" in source

    # The shell path must be gone: no cmd.exe, no `start ""` argument list.
    assert 'Command::new("cmd")' not in source
    assert 'Command::new("cmd.exe")' not in source
    assert '"/C"' not in source and '"/c"' not in source
    assert 'args(["/C"' not in source
    assert '"start"' not in source

    # Windows uses ShellExecuteW with one UTF-16 URL string (argument-safe).
    assert re.search(r'#\[cfg\(target_os = "windows"\)\]\s*fn windows_shell_execute', source)
    assert "windows_shell_execute(target)" in source
    assert '#[link(name = "shell32")]' in source
    assert "fn ShellExecuteW(" in source
    assert "OsStr::new(value)" in source and "encode_wide()" in source
    assert "operation.as_ptr()" in source
    assert "file.as_ptr()" in source
    assert "SW_SHOWNORMAL" in source
    assert "if code > 32" in source and "ShellExecuteW failed" in source
    # The URL is validated+normalized once and passed as the single wide lpFile.
    assert "let file = wide(target);" in source

    # macOS/Linux keep their argument-safe launchers.
    assert 'Command::new("open")' in source
    assert 'Command::new("xdg-open")' in source
    assert "open_in_browser" not in source


def test_sidecar_bind_defaults_to_loopback_and_requires_explicit_opt_in():
    source = _read("src-tauri/src/lib.rs")
    assert "fn sidecar_bind_host() -> String" in source
    assert 'std::env::var("BUDIAN_HOST")' in source
    assert '.unwrap_or_else(|| "127.0.0.1".to_string())' in source
    assert '.arg("--host")' in source

    ensure = source[source.index("fn ensure_backend"):source.index("fn open_external_url")]
    assert "let bind_host = sidecar_bind_host();" in ensure
    assert ".arg(&bind_host)" in ensure
    # No hard-coded all-interface bind in the desktop shell.
    assert '.arg("0.0.0.0")' not in source
    assert '"0.0.0.0"' not in ensure


def test_tauri_csp_enabled_and_compatible_with_splash_and_app():
    config = json.loads(_read("src-tauri/tauri.conf.json"))
    security = config["app"]["security"]
    csp = security.get("csp")
    assert isinstance(csp, str) and csp.strip(), "Tauri CSP must not be null/empty"
    assert security.get("dangerousDisableAssetCspModification", False) is False, (
        "Tauri must be allowed to inject the inline-style nonce/script hashes"
    )

    directives = _parse_csp(csp)
    assert directives["default-src"] == ["'self'"]
    assert "'self'" in directives["script-src"]
    assert "'unsafe-inline'" not in directives["script-src"]
    assert "'unsafe-eval'" not in directives["script-src"]
    assert "'self'" in directives["style-src"]
    assert "'unsafe-inline'" not in directives["style-src"]

    for token in ("'self'", "data:", "blob:"):
        assert token in directives["img-src"], token
    for token in ("'self'", "data:"):
        assert token in directives["font-src"], token

    connect = set(directives["connect-src"])
    for source in (
        "'self'",
        "ipc:",
        "http://ipc.localhost",
        "http://127.0.0.1:8787",
        "http://localhost:8787",
        "ws://127.0.0.1:*",
        "wss://127.0.0.1:*",
        "ws://localhost:*",
        "wss://localhost:*",
        "https://ipwho.is",
    ):
        assert source in connect, source
    assert "*" not in connect
    assert not {"http:", "https:", "ws:", "wss:"} & connect

    assert directives["object-src"] == ["'none'"]
    assert directives["base-uri"] == ["'self'"]
    assert directives["form-action"] == ["'self'"]
    assert directives["frame-ancestors"] == ["'none'"]

    # Splash-page inline script/style are covered by exact hashes, so no
    # unsafe-inline is needed even before Tauri's automatic hash/nonce pass.
    splash = _read("dist/desktop-splash.html")
    splash = splash.replace("\r\n", "\n").replace("\r", "\n")
    scripts = re.findall(r"<script>([\s\S]*?)</script>", splash)
    styles = re.findall(r"<style>([\s\S]*?)</style>", splash)
    assert len(scripts) == 1, "expected one inline splash script"
    assert len(styles) == 1, "expected one inline splash style"
    assert _csp_hash(scripts[0]) in directives["script-src"]
    assert _csp_hash(styles[0]) in directives["style-src"]
    assert not re.search(r"<[^>]+\son[a-z]+\s*=", splash, re.I), "inline handlers break strict CSP"

    # Main UI resources are all same-origin static files; nothing depends on
    # Tauri's asset: protocol (convertFileSrc is unused).
    index = _read("dist/index.html")
    assert not re.search(r'<(?:script|link)[^>]+(?:src|href)="https?://', index, re.I)
    assert 'src="external-links.js' in index
    for path in (ROOT / "dist").rglob("*.js"):
        assert "convertFileSrc" not in path.read_text(encoding="utf-8", errors="ignore"), path


def test_with_global_tauri_disabled_and_frontend_uses_internals_bridge():
    config = json.loads(_read("src-tauri/tauri.conf.json"))
    assert config["app"]["withGlobalTauri"] is False

    # Tauri 2 always injects __TAURI_INTERNALS__; the legacy __TAURI__ fallback
    # is only consulted after it and is not required.
    for rel in (
        "dist/external-links.js",
        "dist/app.js",
        "dist/xiaolan.js",
        "dist/xiaolan/shell.js",
    ):
        source = _read(rel)
        assert "__TAURI_INTERNALS__" in source, rel
        if "__TAURI__" in source:
            assert source.index("__TAURI_INTERNALS__") < source.index("__TAURI__"), rel


def test_capability_remote_allowlist_is_loopback_only():
    caps = json.loads(_read("src-tauri/capabilities/default.json"))
    assert caps["windows"] == ["main", "xiaolan"]
    assert caps.get("local", True) is True
    urls = caps["remote"]["urls"]
    assert urls == ["http://127.0.0.1:8787/*", "http://localhost:8787/*"]
    for url in urls:
        assert re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):8787/\*", url), url

    permissions = caps["permissions"]
    assert permissions[0] == "core:default"
    assert all(
        permission == "core:default" or re.fullmatch(r"allow-[a-z0-9-]+", permission)
        for permission in permissions
    ), permissions
    # No Tauri plugin namespaces (shell/fs/http/process/...) are granted.
    assert not any(":" in permission for permission in permissions[1:]), permissions


def test_external_links_about_blank_proxy_stays_csp_compatible():
    source = _read("dist/external-links.js")
    assert 'invoke("open_external_url", { url })' in source
    assert 'window.open = function' in source
    assert '"about:blank"' in source
    # The proxy is plain JS objects (no eval/Function/inline markup/writes), so
    # the app's script-src 'self' CSP keeps working unchanged.
    assert "eval(" not in source
    assert "new Function" not in source
    assert not re.search(r"\.innerHTML\s*=", source)
    assert "insertAdjacentHTML" not in source
    assert "document.write" not in source
    # Only http/https leaves the local origin; same-origin links stay put.
    assert 'url.protocol !== "http:" && url.protocol !== "https:"' in source
