#!/bin/sh
# 后端测试总入口：使用项目 .venv。
#
#   test.sh              → pytest 全量 + 浏览器 E2E 全套件（默认，交付前跑这个）
#   test.sh <pytest 参数> → 只跑 pytest（旧行为，调试用）
#   SKIP_E2E=1 test.sh    → 只跑 pytest
#   BUDIAN_E2E_ALLOW_SKIP=1 test.sh → E2E 依赖缺失时显式 SKIP 放行
#
# E2E 由 scripts/test-e2e.sh 驱动：自动起隔离 mock 后端，绝不动用户在 8787 的实例；
# node/Chromium 缺失时默认失败（非 0），需要显式 opt-out 才会 SKIP，避免 CI 假绿。
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$script_dir/.."

if [ ! -x .venv/bin/python ]; then
  echo "缺少 .venv。请先运行：" >&2
  echo "  python3.12 -m venv .venv" >&2
  echo "  .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

if [ "$#" -gt 0 ]; then
  # 旧行为：显式传参时原样转给 pytest，不加 E2E。
  exec .venv/bin/python -m pytest -q "$@"
fi

.venv/bin/python -m pytest -q

# Offline behavior-eval contract (pytest-style and standalone).
.venv/bin/python scripts/test_behavior_eval.py

if command -v node >/dev/null 2>&1; then
  # Same glob as the CI frontend-contracts job: run every Node contract.
  node_failed=""
  for test_file in scripts/test-*.mjs; do
    if [ ! -f "$test_file" ]; then
      echo "FAIL: no scripts/test-*.mjs contracts found" >&2
      exit 1
    fi
    echo "==> node $test_file"
    if ! node "$test_file"; then
      echo "!! FAILED: $test_file" >&2
      node_failed="$node_failed $test_file"
    fi
  done
  if [ -n "$node_failed" ]; then
    echo "FAIL: node contracts failed -$node_failed" >&2
    exit 1
  fi
else
  echo "SKIP: frontend contracts require node"
fi

if [ "${SKIP_E2E:-0}" = "1" ]; then
  echo "SKIP_E2E=1，已按要求跳过浏览器套件"
  exit 0
fi

scripts/test-e2e.sh
