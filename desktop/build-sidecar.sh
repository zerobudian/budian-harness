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
# 不能用 -e（可编辑安装）：PyInstaller 的 modulegraph 追不到可编辑安装的包，
# 会只收进 budian_harness 自己、把 fastapi/uvicorn/httpx 全丢掉，跑起来直接
# ModuleNotFoundError（实测过一次）。
"$work/venv/bin/pip" install "$repo/backend" pyinstaller

# PyInstaller 的 --add-data 在 Windows 用 ';'，其它平台用 ':'。
case "${OS:-}" in
  Windows_NT) add_data_sep=';' ;;
  *) add_data_sep=':' ;;
esac

echo "==> 构建单文件 sidecar（内嵌 dist/，否则冻结后 / 会 404 白屏）"
# 在 $work 里构建而不是 $repo/backend：当工作目录里存在同名目录 budian_harness/ 时，
# PyInstaller 会优先解析它，导致分析树不完整。
cd "$work"
"$work/venv/bin/pyinstaller" \
  --noconfirm --clean --onefile \
  --name budian-harness-sidecar \
  --collect-all budian_harness \
  --add-data "$repo/dist${add_data_sep}dist" \
  --distpath "$work/dist" \
  --workpath "$work/build" \
  --specpath "$work" \
  "$repo/desktop/sidecar_entry.py"

mkdir -p "$out_dir"
exe_suffix=""
if [[ "${OS:-}" == "Windows_NT" ]]; then exe_suffix=".exe"; fi
cp "$work/dist/budian-harness-sidecar"* "$out_dir/"
chmod +x "$out_dir"/budian-harness-sidecar* 2>/dev/null || true

# Tauri 的 externalBin 在打包时要求带目标三元组后缀的文件
# （budian-harness-sidecar-x86_64-unknown-linux-gnu）；尽量自动补一份。
if command -v rustc >/dev/null 2>&1; then
  triple="$(rustc -vV | awk '/^host:/ {print $2}')"
  if [[ -n "$triple" ]]; then
    cp "$out_dir/budian-harness-sidecar${exe_suffix}" "$out_dir/budian-harness-sidecar-${triple}${exe_suffix}"
    echo "==> 已生成 Tauri 侧车名：budian-harness-sidecar-${triple}${exe_suffix}"
  fi
else
  echo "!! 未找到 rustc，跳过目标三元组副本（Tauri externalBin 需要它，可手工重命名）" >&2
fi

target="$out_dir/budian-harness-sidecar${exe_suffix}"

echo "==> 产物：$target"
"$target" --help >/dev/null 2>&1 && echo "==> 自检通过（--help 可执行）" || {
  echo "!! 自检失败：sidecar 无法执行 --help" >&2
  exit 1
}
