"""PyInstaller entry point for the desktop sidecar.

The desktop shell starts this binary as ``budian-harness-sidecar --port 8787``
when nothing is listening on the backend port. It is the same CLI as
``budian-harness``; only the frozen entry point differs.
"""

from __future__ import annotations

from budian_harness.main import main


if __name__ == "__main__":
    main()
