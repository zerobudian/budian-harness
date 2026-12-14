"""PyInstaller entry point for the desktop sidecar.

The desktop shell starts this binary as ``budian-harness-sidecar --port 8787``
when nothing is listening on the backend port. It is the same CLI as
``budian-harness``; only the frozen entry point differs.

One extra job: point the backend at the UI that ``build-sidecar.sh`` bundles
next to the executable. Without this a frozen build would look for
``<tmp>/dist`` and every request to ``/`` would 404 (white window).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _export_ui_dir() -> None:
    if os.getenv("BUDIAN_UI_DIR"):
        return
    roots = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        roots.append(Path(bundle))
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    for root in roots:
        for candidate in (root / "dist", root / "_internal" / "dist"):
            if (candidate / "index.html").is_file():
                os.environ["BUDIAN_UI_DIR"] = str(candidate)
                return


_export_ui_dir()

from budian_harness.main import main  # noqa: E402 - must run after the env is set


if __name__ == "__main__":
    main()
