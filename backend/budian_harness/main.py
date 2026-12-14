from __future__ import annotations

import argparse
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
    parser.add_argument("--no-ui", action="store_true", help="do not serve ../dist")
    parser.add_argument(
        "--open", action="store_true",
        help="open the web UI in the default browser once the server is up",
    )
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

    settings.ensure_dirs()
    app = create_app(settings)
    if args.open and settings.serve_ui:
        _open_browser_later(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


def _open_browser_later(settings: Settings) -> None:
    """Open the UI shortly after uvicorn starts; a headless box just no-ops."""

    import threading
    import time
    import webbrowser

    host = settings.host
    if host in {"0.0.0.0", "::", "*", ""}:
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    url = f"http://{host}:{settings.port}"

    def _open() -> None:
        time.sleep(1.2)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=_open, name="open-ui", daemon=True).start()


if __name__ == "__main__":
    main()
