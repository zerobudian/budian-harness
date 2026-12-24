#!/bin/sh
# 浏览器 E2E 套件统一入口。
#
# 背景（严苛审计实锤）：四套 .mjs E2E 以前从未被默认执行——test.sh 只跑 pytest，
# 而 pytest 对 dist/ 的唯一守卫是「文件存在 + 关键选择器存在」，删掉 333 行核心样式
# 那种事故（真实发生过）四套 E2E 才能拦住。此脚本把 E2E 变成一等公民。
#
# 行为：
#   * 自动探测 Playwright Chromium（优先 BUDIAN_E2E_CHROME 覆盖，其次
#     PLAYWRIGHT_BROWSERS_PATH / ~/.cache/ms-playwright 下的完整 Chromium 或
#     Playwright headless shell）；
#   * node/Chromium/.venv 缺失时默认明确失败并以非 0 退出；只有显式设置
#     BUDIAN_E2E_ALLOW_SKIP=1 才允许 SKIP 放行（test.sh 层的 SKIP_E2E=1 是独立 opt-out）；
#   * 自动起一个隔离的 mock 后端（默认 8865 + 唯一 /tmp 一次性数据目录），
#     启动前确认端口空闲、就绪期间确认子进程存活，绝不附着到已有实例；
#   * e2e-run-interrupted 自带后端（8862）、e2e-queue-send-safe 自带 mock 服务，直接跑；
#   * 退出只清理自己启动的后端进程与自己的数据目录；任何一套断言失败都会非 0 退出。
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$script_dir/.."

PORT="${BUDIAN_E2E_PORT:-8865}"
URL="${BUDIAN_E2E_URL:-http://127.0.0.1:$PORT}"

skip_or_fail() {
  message=$1
  if [ "${BUDIAN_E2E_ALLOW_SKIP:-0}" = "1" ]; then
    echo "SKIP e2e: $message（BUDIAN_E2E_ALLOW_SKIP=1 显式跳过）" >&2
    exit 0
  fi
  echo "FAIL e2e: $message" >&2
  echo "  修复依赖后请重跑；确实要跳过可显式设置 BUDIAN_E2E_ALLOW_SKIP=1（或在 test.sh 层设置 SKIP_E2E=1）。" >&2
  exit 1
}

if ! command -v node >/dev/null 2>&1; then
  skip_or_fail "node 不可用"
fi

# Resolve the Playwright Node module using the same order as the E2E scripts:
# PLAYWRIGHT_HOME / PLAYWRIGHT_MODULES, local node_modules from the scripts
# directory, then the legacy /root/.dsh/profiles/web profile. Export
# PLAYWRIGHT_HOME for the children when a candidate is found.
playwright_ok() {
  PLAYWRIGHT_HOME="${1:-}" PLAYWRIGHT_MODULES="${2:-}" node -e '
    const path = require("path");
    const {createRequire} = require("module");
    const candidates = [];
    if (process.env.PLAYWRIGHT_HOME) candidates.push(path.join(process.env.PLAYWRIGHT_HOME, "noop.js"));
    if (process.env.PLAYWRIGHT_MODULES) candidates.push(path.join(process.env.PLAYWRIGHT_MODULES, "noop.js"));
    candidates.push(path.resolve("scripts/e2e-probe.mjs"));
    candidates.push(path.resolve("../scripts/e2e-probe.mjs"));
    candidates.push("/root/.dsh/profiles/web/noop.js");
    for (const base of candidates) {
      try { createRequire(base)("playwright"); process.exit(0); } catch (err) {}
    }
    process.exit(1);
  ' >/dev/null 2>&1
}

PW_HOME="${PLAYWRIGHT_HOME:-}"
PW_MODULES="${PLAYWRIGHT_MODULES:-}"
if [ -n "$PW_HOME" ]; then
  if ! playwright_ok "$PW_HOME" ""; then
    skip_or_fail "PLAYWRIGHT_HOME 无法解析 Playwright 模块：$PW_HOME（需包含 node_modules/playwright）"
  fi
elif [ -n "$PW_MODULES" ]; then
  if ! playwright_ok "" "$PW_MODULES"; then
    skip_or_fail "PLAYWRIGHT_MODULES 无法解析 Playwright 模块：$PW_MODULES（需包含 node_modules/playwright）"
  fi
  export PLAYWRIGHT_HOME="$PW_MODULES"
else
  if playwright_ok "" ""; then
    if [ -d /root/.dsh/profiles/web/node_modules/playwright ]; then
      export PLAYWRIGHT_HOME=/root/.dsh/profiles/web
    else
      # Local node_modules resolution works without an explicit home.
      export PLAYWRIGHT_HOME="$(pwd)"
    fi
  else
    skip_or_fail "未找到 Playwright Node 模块；请设置 PLAYWRIGHT_HOME（含 node_modules/playwright）或先在 backend 安装 playwright"
  fi
fi

if [ ! -x .venv/bin/python ] || [ ! -x .venv/bin/budian-harness ]; then
  skip_or_fail "缺少 .venv（先 python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'）"
fi

CHROME="${BUDIAN_E2E_CHROME:-}"
if [ -n "$CHROME" ]; then
  if [ ! -x "$CHROME" ]; then
    skip_or_fail "BUDIAN_E2E_CHROME 不可执行：$CHROME"
  fi
else
  for cache in "${PLAYWRIGHT_BROWSERS_PATH:-}" "${HOME:-/root}/.cache/ms-playwright" /root/.cache/ms-playwright; do
    [ -n "$cache" ] || continue
    [ -d "$cache" ] || continue
    CHROME=$(find "$cache" -maxdepth 3 -type f -path '*/chromium-*/chrome-linux*/chrome' -perm -111 2>/dev/null | sort -V | tail -n 1 || true)
    if [ -n "$CHROME" ]; then
      break
    fi
    CHROME=$(find "$cache" -maxdepth 3 -type f -path '*/chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell' -perm -111 2>/dev/null | sort -V | tail -n 1 || true)
    if [ -n "$CHROME" ]; then
      break
    fi
  done
  if [ -z "$CHROME" ]; then
    skip_or_fail "未找到 Playwright Chromium；可用 BUDIAN_E2E_CHROME 指定，或设置 PLAYWRIGHT_BROWSERS_PATH 指向浏览器缓存目录"
  fi
fi

SELF_STARTED=""
DATA_DIR=""
LOG_FILE=""
cleanup() {
  status=$?
  trap - EXIT INT TERM
  if [ -n "${SELF_STARTED:-}" ]; then
    if kill -0 "$SELF_STARTED" 2>/dev/null; then
      kill -TERM "$SELF_STARTED" 2>/dev/null || true
      wait_i=0
      while kill -0 "$SELF_STARTED" 2>/dev/null && [ "$wait_i" -lt 50 ]; do
        sleep 0.1
        wait_i=$((wait_i + 1))
      done
      if kill -0 "$SELF_STARTED" 2>/dev/null; then
        kill -9 "$SELF_STARTED" 2>/dev/null || true
      fi
    fi
    wait "$SELF_STARTED" 2>/dev/null || true
  fi
  if [ -n "${DATA_DIR:-}" ]; then
    case "$DATA_DIR" in
      /tmp/budian-e2e.*) rm -rf -- "$DATA_DIR" ;;
    esac
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

port_in_use() {
  .venv/bin/python - "$PORT" <<'PY'
import socket
import sys

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(0.5)
try:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
finally:
    sock.close()
PY
}

# 只在用默认 URL 时才自己起后端；显式传入 BUDIAN_E2E_URL 则完全尊重调用方。
if [ "${BUDIAN_E2E_URL:-}" = "" ]; then
  if port_in_use; then
    echo "FAIL e2e: 端口 $PORT 已被占用，拒绝附着到已有实例（改 BUDIAN_E2E_PORT，或显式设置 BUDIAN_E2E_URL）" >&2
    exit 1
  fi
  DATA_DIR=$(mktemp -d /tmp/budian-e2e.XXXXXX)
  LOG_FILE="$DATA_DIR/server.log"
  echo "e2e: 启动隔离 mock 后端 :$PORT（数据 $DATA_DIR）"
  .venv/bin/budian-harness --mock --data-dir "$DATA_DIR" --port "$PORT" >"$LOG_FILE" 2>&1 &
  SELF_STARTED=$!
  ready=0
  i=0
  while [ "$i" -lt 40 ]; do
    if ! kill -0 "$SELF_STARTED" 2>/dev/null; then
      echo "e2e: 后端进程提前退出，日志尾部：" >&2
      tail -20 "$LOG_FILE" >&2 || true
      exit 1
    fi
    if .venv/bin/python - "$URL/api/health" <<'PY'
import sys
import urllib.request

try:
    with urllib.request.urlopen(sys.argv[1], timeout=2) as response:
        raise SystemExit(0 if response.status == 200 else 1)
except Exception:
    raise SystemExit(1)
PY
    then
      if kill -0 "$SELF_STARTED" 2>/dev/null; then
        ready=1
        break
      fi
    fi
    i=$((i + 1))
    sleep 0.5
  done
  if [ "$ready" -ne 1 ]; then
    echo "e2e: 后端 20s 内未就绪，日志尾部：" >&2
    tail -20 "$LOG_FILE" >&2 || true
    exit 1
  fi
fi

export BUDIAN_E2E_URL="$URL"
export BUDIAN_E2E_CHROME="$CHROME"

SUITES="e2e-ui.mjs e2e-interactions.mjs e2e-extra.mjs e2e-features.mjs e2e-queue-send-safe.mjs e2e-run-interrupted.mjs e2e-attachment-content.mjs e2e-attachment-real.mjs e2e-session-draft-race.mjs"
FAILED=""
echo
for suite in $SUITES; do
  echo "==> $suite"
  if ! node "scripts/$suite"; then
    FAILED="$FAILED $suite"
    echo "!! $suite 失败" >&2
  fi
done

echo
if [ -n "$FAILED" ]; then
  echo "E2E 结果：失败套件 -$FAILED" >&2
  exit 1
fi
echo "E2E 结果：全部套件通过（ui 78+4 / interactions 19 / extra 8 / features 25 / queue-send-safe 2 / run-interrupted 12 / attachment-content / attachment-real / session-draft-race）"
