#!/usr/bin/env bash
# Build the desktop sidecar: a single-file backend binary named
# budian-harness-sidecar, placed next to the Tauri app executable.
#
# Run this on each packaging platform (macOS on a Mac, Windows on Windows,
# Linux on Linux). It is intentionally not part of `cargo tauri build`: the
# sidecar is a separate artifact that the Tauri bundle ships.
#
# Tauri's externalBin requires a target-triple suffixed copy
# (budian-harness-sidecar-<triple>[.exe]) in src-tauri/binaries. This script
# derives the triple from rustc (or TAURI_TARGET_TRIPLE/TARGET_TRIPLE) and
# fails if any required artifact is missing.
#
# Usage:  ./desktop/build-sidecar.sh [output-dir]
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/.." && pwd)"
out_dir="${1:-$repo/src-tauri/binaries}"
work="${TMPDIR:-/tmp}/budian-sidecar-build"

# Windows shell detection (Git Bash on GitHub windows-latest sets OS=Windows_NT).
is_windows=0
case "${OS:-}" in
  Windows_NT) is_windows=1 ;;
esac
case "$(uname -s 2>/dev/null || true)" in
  MINGW*|MSYS*|CYGWIN*) is_windows=1 ;;
esac

# Python 3.12+ resolution: honour PYTHON, otherwise try python3 then python.
native_path() {
  if [[ "$is_windows" == 1 ]] && command -v cygpath >/dev/null 2>&1; then
    cygpath -w "$1"
  else
    printf '%s\n' "$1"
  fi
}

if [[ -n "${PYTHON:-}" ]]; then
  python_bin="$PYTHON"
else
  python_bin=""
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
      python_bin="$candidate"
      break
    fi
  done
fi
if [[ -z "$python_bin" ]]; then
  echo "!! 找不到 Python 3.12+：请设置 PYTHON 或安装 python3/python" >&2
  exit 1
fi
if ! "$python_bin" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "需要 Python 3.12+（当前：$("$python_bin" --version 2>&1)）" >&2
  exit 1
fi

echo "==> 准备构建环境：$work"
rm -rf "$work"
"$python_bin" -m venv "$work/venv"

# venv 布局跨平台：Windows 是 Scripts/{python.exe,pip.exe}，其他平台是 bin/python。
if [[ "$is_windows" == 1 ]]; then
  venv_python="$work/venv/Scripts/python.exe"
  exe_suffix=".exe"
  add_data_sep=';'
else
  venv_python="$work/venv/bin/python"
  exe_suffix=""
  add_data_sep=':'
fi

backend_native="$(native_path "$repo/backend")"
repo_dist="$(native_path "$repo/dist")"
entry_native="$(native_path "$repo/desktop/sidecar_entry.py")"
dist_native="$(native_path "$work/dist")"
build_native="$(native_path "$work/build")"
spec_native="$(native_path "$work")"

# 统一用 venv 里的 python -m pip / -m PyInstaller，避免直接执行 bin/pip
# 在 Windows 上不存在或 shebang 不可用。
"$venv_python" -m "pip" install --upgrade "pip" >/dev/null
# 不能用 -e（可编辑安装）：PyInstaller 的 modulegraph 追不到可编辑安装的包，
# 会只收进 budian_harness 自己、把 fastapi/uvicorn/httpx 全丢掉，跑起来直接
# ModuleNotFoundError（实测过一次）。
"$venv_python" -m "pip" install "$backend_native" pyinstaller

echo "==> 准备内置 agent-browser CLI"
browser_tools="$work/browser-tools"
browser_bin="$work/browser-bin"
mkdir -p "$browser_bin"
browser_cli="$(
  BUDIAN_BROWSER_TOOLS_DIR="$browser_tools" \
  BUDIAN_BROWSER_AUTO_INSTALL=1 \
  "$venv_python" -m budian_harness.browser_bootstrap --install --print-path \
    | tr -d '\r' | tail -n 1
)"
if [[ ! -s "$browser_cli" ]]; then
  echo "!! 无法安装内置 agent-browser CLI" >&2
  exit 1
fi
bundle_browser_name="agent-browser${exe_suffix}"
cp "$browser_cli" "$browser_bin/$bundle_browser_name"
chmod +x "$browser_bin/$bundle_browser_name" 2>/dev/null || true
if ! "$browser_bin/$bundle_browser_name" --version >/dev/null 2>&1; then
  echo "!! 内置 agent-browser CLI 无法执行（架构不匹配？）：$browser_cli" >&2
  exit 1
fi
echo "==> 内置 CLI：$browser_cli"

echo "==> 构建单文件 sidecar（内嵌 dist/，否则冻结后 / 会 404 白屏）"
# 在 $work 里构建而不是 $repo/backend：当工作目录里存在同名目录 budian_harness/ 时，
# PyInstaller 会优先解析它，导致分析树不完整。
cd "$work"
browser_bundle_native="$(native_path "$browser_bin")"
"$venv_python" -m PyInstaller \
  --noconfirm --clean --onefile \
  --name budian-harness-sidecar \
  --collect-all budian_harness \
  --add-data "$repo_dist${add_data_sep}dist" \
  --add-data "$browser_bundle_native${add_data_sep}agent-browser" \
  --distpath "$dist_native" \
  --workpath "$build_native" \
  --specpath "$spec_native" \
  "$entry_native"

mkdir -p "$out_dir"
built_name="budian-harness-sidecar${exe_suffix}"
built="$work/dist/$built_name"
if [[ ! -s "$built" ]]; then
  echo "!! PyInstaller 未产出 $built" >&2
  ls -la "$work/dist" >&2 || true
  exit 1
fi
cp "$built" "$out_dir/$built_name"
chmod +x "$out_dir/$built_name" 2>/dev/null || true

# Tauri 的 externalBin 在打包时要求带目标三元组后缀的文件
# （如 budian-harness-sidecar-x86_64-unknown-linux-gnu）。CI 若交叉编译可显式传
# TAURI_TARGET_TRIPLE；否则从本机 rustc host 推导。缺少三元组时直接失败，
# 不再生成无法被 Tauri 打包的产物。
triple="${TAURI_TARGET_TRIPLE:-${TARGET_TRIPLE:-}}"
if [[ -z "$triple" ]] && command -v rustc >/dev/null 2>&1; then
  triple="$(rustc -vV | awk '/^host:/ {print $2}')"
fi
if [[ -z "$triple" ]]; then
  echo "!! 找不到目标三元组：需要 rustc host 或 TAURI_TARGET_TRIPLE/TARGET_TRIPLE；Tauri externalBin 需要 ${built_name%.exe}-<triple>${exe_suffix}" >&2
  exit 1
fi

triple_name="budian-harness-sidecar-${triple}${exe_suffix}"
triple_target="$out_dir/$triple_name"
rm -f "$triple_target"
cp "$out_dir/$built_name" "$triple_target"
chmod +x "$triple_target" 2>/dev/null || true

for artifact in "$out_dir/$built_name" "$triple_target"; do
  if [[ ! -s "$artifact" ]]; then
    echo "!! 缺少 sidecar 产物：$artifact" >&2
    exit 1
  fi
done

echo "==> 产物：$out_dir/$built_name"
echo "==> Tauri 侧车产物：$triple_target"
if ! "$triple_target" --help >/dev/null 2>&1; then
  echo "!! 自检失败：$triple_target 无法执行 --help" >&2
  exit 1
fi
echo "==> 自检通过（--help 可执行）"
