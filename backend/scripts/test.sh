#!/bin/sh
# 后端测试入口：使用项目 .venv，附加参数原样传给 pytest。
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$script_dir/.."

if [ ! -x .venv/bin/python ]; then
  echo "缺少 .venv。请先运行：" >&2
  echo "  python3.12 -m venv .venv" >&2
  echo "  .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

exec .venv/bin/python -m pytest -q "$@"
