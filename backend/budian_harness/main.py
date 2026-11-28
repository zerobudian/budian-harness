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
    parser.add_argument("--mock", action="store_true", help="use the offline mock provider")
    parser.add_argument("--no-ui", action="store_true", help="do not serve ../dist")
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
    if args.no_ui:
        settings.serve_ui = False

    settings.ensure_dirs()
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
