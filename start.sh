#!/usr/bin/env sh
# One-command launcher. First run creates the venv and installs the package.
#   ./start.sh          router mode (default); configure providers in the web onboarding
#   ./start.sh mock     offline mock provider (no API key needed)
#   ./start.sh real     explicit router mode (same as default)
#   BUDIAN_HTTPS=1 ./start.sh   serve LAN sharing over HTTPS with an internal CA
set -eu
cd "$(dirname "$0")"

MODE="${1:-real}"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif command -v python3.12 >/dev/null 2>&1; then PY=python3.12
else PY=python3; fi
VENV="backend/.venv"
DATA="${BUDIAN_DATA_DIR:-backend/.runtime}"
HOST="${BUDIAN_HOST:-0.0.0.0}"
HTTPS_ARGS=""
case "${BUDIAN_HTTPS:-0}" in
  1|true|TRUE|yes|YES|on|ON) HTTPS_ARGS="--https" ;;
esac

if [ ! -x "$VENV/bin/budian-harness" ]; then
  echo "==> creating venv and installing (first run only)"
  "$PY" -m venv "$VENV"
  "$VENV/bin/pip" install -q --upgrade pip
  "$VENV/bin/pip" install -q -e backend
fi

# Prepare the native browser CLI without requiring a global npm install.
echo "==> preparing agent-browser CLI"
if ! "$VENV/bin/python" -m budian_harness.browser_bootstrap --install; then
  echo "!! agent-browser CLI not ready; the browser tool will retry on first use" >&2
fi

case "$MODE" in
  # 同一 8787 服务监听所有网卡；非本机请求由应用内局域网门禁拦截，只有配对
  # （或被记住）的设备才能访问。共享开关默认关闭。
  mock) exec "$VENV/bin/budian-harness" --host "$HOST" $HTTPS_ARGS --mock --open --data-dir "$DATA" ;;
  real) exec env BUDIAN_PROVIDER=router "$VENV/bin/budian-harness" --host "$HOST" $HTTPS_ARGS --open --data-dir "$DATA" ;;
  *) echo "usage: ./start.sh [mock|real]" >&2; exit 2 ;;
esac
