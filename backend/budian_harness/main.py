from __future__ import annotations

import argparse
import os
import threading
import time
from pathlib import Path

import uvicorn

from .app import create_app
from .config import Settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="budian-harness", description="Budian Harness local backend")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--mock", action="store_true", help="use the offline mock provider (never upgrades to a real provider)")
    parser.add_argument("--acp", action="store_true", help="run as an Agent Client Protocol server over stdio")
    parser.add_argument("--no-ui", action="store_true", help="do not serve ../dist")
    parser.add_argument(
        "--https", action="store_true",
        help="serve HTTPS using a locally generated internal CA (clients must trust its CA certificate)",
    )
    parser.add_argument(
        "--open", action="store_true",
        help="open the web UI in the default browser once the server is up",
    )
    parser.add_argument(
        "--parent-pid", type=int, default=None,
        help="exit when this process disappears (used by the desktop sidecar)",
    )
    subparsers = parser.add_subparsers(dest="command")
    from .exec import add_exec_parser

    add_exec_parser(subparsers)
    args = parser.parse_args()

    settings = Settings()
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    if args.data_dir:
        settings.data_dir = args.data_dir.expanduser()
    if args.mock:
        settings.provider = "mock"
        settings.mock_only = True
    if args.no_ui:
        settings.serve_ui = False
    if getattr(args, "command", None) == "exec":
        from .exec import run_exec_cli

        raise SystemExit(run_exec_cli(args, settings))
    if args.acp:
        from .acp import run_acp_stdio

        run_acp_stdio(settings)
        return

    settings.ensure_dirs()
    if args.parent_pid:
        _watch_parent(args.parent_pid)
    app = create_app(settings)
    https = bool(args.https) or os.getenv("BUDIAN_HTTPS", "").strip().lower() in {"1", "true", "yes", "on"}
    ssl_certfile = None
    ssl_keyfile = None
    if https:
        from .lan_share import lan_ipv4_addresses
        from .lan_tls import TlsSetupError, ensure_lan_tls

        try:
            tls = ensure_lan_tls(settings.data_dir, lan_ipv4_addresses())
        except TlsSetupError as exc:
            parser.error(str(exc))
        ssl_certfile = str(tls.server_cert)
        ssl_keyfile = str(tls.server_key)
        print(f"HTTPS CA certificate (install/trust on clients): {tls.ca_cert}", flush=True)
    if args.open and settings.serve_ui:
        _open_browser_later(settings, scheme="https" if https else "http")
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
    )


def _parent_alive(pid: int) -> bool:
    """True while ``pid`` exists (EPERM means it exists but is not ours)."""

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _watch_parent(pid: int, *, interval: float = 2.0, on_dead=None) -> threading.Thread:
    """Exit when the parent process dies, so a desktop crash leaves no orphan backend.

    The Tauri shell spawns the sidecar and is not guaranteed to kill it (crash,
    force-quit, updater). A watchdog is portable and also covers SIGKILL of the
    parent, which no Rust-side cleanup could intercept.
    """

    def loop() -> None:
        while True:
            time.sleep(interval)
            if not _parent_alive(pid):
                (on_dead or (lambda: os._exit(0)))()
                return

    thread = threading.Thread(target=loop, name="parent-watch", daemon=True)
    thread.start()
    return thread


def _open_browser_later(settings: Settings, *, scheme: str = "http") -> None:
    """Open the UI shortly after uvicorn starts; a headless box just no-ops."""

    import threading
    import time
    import webbrowser

    host = settings.host
    if host in {"0.0.0.0", "::", "*", ""}:
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    url = f"{scheme}://{host}:{settings.port}"

    def _open() -> None:
        time.sleep(1.2)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=_open, name="open-ui", daemon=True).start()


if __name__ == "__main__":
    main()
