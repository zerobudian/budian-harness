#!/usr/bin/env bash
# Build the desktop sidecar: a single-file backend binary named
# budian-harness-sidecar, placed next to the Tauri app executable.
#
# Run this on each packaging platform (macOS on a Mac, Windows on Windows,
# Linux on Linux). It is intentionally not part of `cargo tauri build`: the
# sidecar is a separate artifact that the Tauri bundle ships.
#
# Usage:  ./desktop/build-sidecar.sh [output-dir]
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/.." && pwd)"
out_dir="${1:-$repo/src-tauri/binaries}"
work="${TMPDIR:-/tmp}/budian-sidecar-build"

python_bin="${PYTHON:-python3}"
if ! "$python_bin" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "需要 Python 3.12+（当前：$("$python_bin" --version 2>&1)）" >&2
  exit 1
fi

echo "==> 准备构建环境：$work"
rm -rf "$work"
"$python_bin" -m venv "$work/venv"
"$work/venv/bin/pip" install --upgrade pip >/dev/null
"$work/venv/bin/pip" install -e "$repo/backend" pyinstaller

echo "==> 构建单文件 sidecar"
cd "$repo/backend"
"$work/venv/bin/pyinstaller" \
  --noconfirm --clean --onefile \
  --name budian-harness-sidecar \
  --collect-all budian_harness \
  --distpath "$work/dist" \
  --workpath "$work/build" \
  --specpath "$work" \
  "$repo/desktop/sidecar_entry.py"

mkdir -p "$out_dir"
target="$out_dir/budian-harness-sidecar"
if [[ "${OS:-}" == "Windows_NT" ]]; then target="$target.exe"; fi
cp "$work/dist/budian-harness-sidecar"* "$out_dir/"
chmod +x "$out_dir"/budian-harness-sidecar* 2>/dev/null || true

echo "==> 产物：$target"
"$target" --help >/dev/null 2>&1 && echo "==> 自检通过（--help 可执行）" || {
  echo "!! 自检失败：sidecar 无法执行 --help" >&2
  exit 1
}
