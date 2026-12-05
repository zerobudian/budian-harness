#!/bin/sh
# OpenCode Go 联调运行：只检查用户自己的 Key 是否在当前环境里。
# 本脚本不读取、不回显、不写入任何 Key。
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$script_dir/.."

if [ -z "${BUDIAN_OPENCODE_API_KEY:-}" ]; then
  echo "未设置 BUDIAN_OPENCODE_API_KEY。" >&2
  echo "请在本机终端导入你自己的 Key（不要写进仓库、脚本或日志）：" >&2
  echo "  export BUDIAN_OPENCODE_API_KEY='...'" >&2
  exit 1
fi

if [ ! -x .venv/bin/budian-harness ]; then
  echo "缺少 .venv 或 budian-harness 入口。请先运行：" >&2
  echo "  python3.12 -m venv .venv" >&2
  echo "  .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

export BUDIAN_PROVIDER=opencode-go
exec .venv/bin/budian-harness --data-dir "${BUDIAN_GO_DATA_DIR:-.runtime-go}" "$@"
