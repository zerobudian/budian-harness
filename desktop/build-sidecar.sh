#!/usr/bin/env bash
# Build the desktop sidecar: a PyInstaller onedir bundle
# (`budian-harness-sidecar/` with the executable + `_internal/`) that Tauri
# ships as a bundled resource (`bundle.resources` → resources/sidecar/).
#
# Why onedir instead of onefile: macOS validates freshly extracted binaries on
# first load. A onefile build extracts ~240 files to a new `_MEI` temp dir on
# every launch, so every start pays that cost (~35-45s on the dev machine).
# An onedir inside the stable app bundle is validated once, then starts in
# ~1-3s. See docs/desktop.md.
#
# Run this on each packaging platform (macOS on a Mac, Windows on Windows,
# Linux on Linux). It is intentionally not part of `cargo tauri build`: the
# sidecar is a separate artifact that the Tauri bundle ships.
#
# Usage:  ./desktop/build-sidecar.sh [output-dir]
# Output: <output-dir>/budian-harness-sidecar/ (default: src-tauri/binaries)
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/.." && pwd)"
# 先相对调用方当前目录把输出目录解析成绝对路径：后面会 `cd "$work"` 构建，
# 相对路径若不提前解析，会写进临时构建目录而不是调用方指定的位置。
out_arg="${1:-$repo/src-tauri/binaries}"
mkdir -p -- "$out_arg"
out_dir="$(cd "$out_arg" && pwd)"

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

# 每次构建使用独立 mktemp 目录：并行构建不会互删对方目录，也避免固定可预测
# 路径被预置的符号链接/同名目录污染。退出（成功或失败）只清理临时目录，不动输出。
work="$(mktemp -d "${TMPDIR:-/tmp}/budian-sidecar-build.XXXXXX")"
cleanup() {
  status=$?
  trap - EXIT INT TERM
  if [[ -n "${work:-}" && -d "$work" ]]; then
    rm -rf -- "$work" || true
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "==> 准备构建环境：$work"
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
# 固定构建工具版本（供应链可复现）：不随包索引上的最新版本漂移。
# 升级时同步修改这里并重新验证各平台产物。
PIP_VERSION="26.3.1"
PYINSTALLER_VERSION="6.22.3"
"$venv_python" -m "pip" install --upgrade "pip==${PIP_VERSION}" >/dev/null
# 不能用 -e（可编辑安装）：PyInstaller 的 modulegraph 追不到可编辑安装的包，
# 会只收进 budian_harness 自己、把 fastapi/uvicorn/httpx 全丢掉，跑起来直接
# ModuleNotFoundError（实测过一次）。
"$venv_python" -m "pip" install "$backend_native" "pyinstaller==${PYINSTALLER_VERSION}"
echo "==> 构建工具：$("$venv_python" -m pip --version) / PyInstaller ${PYINSTALLER_VERSION}"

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

echo "==> 构建 onedir sidecar（内嵌 dist/，否则冻结后 / 会 404 白屏）"
# 在 $work 里构建而不是 $repo/backend：当工作目录里存在同名目录 budian_harness/ 时，
# PyInstaller 会优先解析它，导致分析树不完整。
cd "$work"
browser_bundle_native="$(native_path "$browser_bin")"
"$venv_python" -m PyInstaller \
  --noconfirm --clean --onedir \
  --name budian-harness-sidecar \
  --collect-all budian_harness \
  --add-data "$repo_dist${add_data_sep}dist" \
  --add-data "$browser_bundle_native${add_data_sep}agent-browser" \
  --distpath "$dist_native" \
  --workpath "$build_native" \
  --specpath "$spec_native" \
  "$entry_native"

mkdir -p "$out_dir"
bundle_dir="$out_dir/budian-harness-sidecar"
built_dir="$work/dist/budian-harness-sidecar"
built="$bundle_dir/budian-harness-sidecar${exe_suffix}"
if [[ ! -d "$built_dir" ]]; then
  echo "!! PyInstaller 未产出 $built_dir" >&2
  ls -la "$work/dist" >&2 || true
  exit 1
fi
# 稳定路径重装：先清掉旧目录（或旧版单文件产物），再整体复制。
# macOS 上用 cp -RL 主动展开符号链接：Tauri 复制 bundle.resources 时同样会
# 解引用符号链接，而 PyInstaller 6 的 macOS onedir 用 _internal/Python 符号
# 链接指向 Python.framework 内层二进制；解引用后它的 @rpath(../../..) 会失效，
# 启动时报 `Library not loaded: @rpath/libintl.8.dylib`。先生成「无符号链接」
# 布局并给 _internal/Python 补 @loader_path rpath + ad-hoc 重签，自检也直接
# 验证这份最终会被 Tauri 原样复制的产物。
rm -rf "$bundle_dir"
if [[ "$(uname -s 2>/dev/null || true)" == "Darwin" ]]; then
  if ! command -v install_name_tool >/dev/null 2>&1 || ! command -v codesign >/dev/null 2>&1; then
    echo "!! macOS 需要 Xcode Command Line Tools（install_name_tool / codesign）" >&2
    exit 1
  fi
  cp -RL "$built_dir" "$bundle_dir"
  python_dylib="$bundle_dir/_internal/Python"
  if [[ ! -f "$python_dylib" || -L "$python_dylib" ]]; then
    echo "!! 找不到展开后的 _internal/Python，无法修正 rpath" >&2
    exit 1
  fi
  install_name_tool -add_rpath "@loader_path" "$python_dylib"
  codesign --force --sign - "$python_dylib" >/dev/null 2>&1
else
  cp -R "$built_dir" "$bundle_dir"
fi
chmod +x "$built" 2>/dev/null || true
if [[ ! -s "$built" || ! -d "$bundle_dir/_internal" ]]; then
  echo "!! 缺少 sidecar 产物：$bundle_dir（需要可执行文件与 _internal/）" >&2
  ls -la "$bundle_dir" >&2 || true
  exit 1
fi

echo "==> 产物：$bundle_dir"
if ! "$built" --help >/dev/null 2>&1; then
  echo "!! 自检失败：$built 无法执行 --help（检查符号链接/rpath 是否正常）" >&2
  exit 1
fi
echo "==> 自检通过（--help 可执行）"
