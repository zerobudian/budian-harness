#!/bin/sh
# 离线开发运行：mock 供应商，不需要任何模型 API Key。
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$script_dir/.."

if [ ! -x .venv/bin/budian-harness ]; then
  echo "缺少 .venv 或 budian-harness 入口。请先运行：" >&2
  echo "  python3.12 -m venv .venv" >&2
  echo "  .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

exec .venv/bin/budian-harness --mock --data-dir "${BUDIAN_DEV_DATA_DIR:-.runtime-dev}" "$@"
