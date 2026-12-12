"""Capability + cost baseline: run fixed tasks against a live backend.

Each task gets a fresh workspace with a known defect. We measure whether the
result actually works (verifier runs real code/tests), how many model rounds it
took, tokens spent, and wall time. These numbers are the honest baseline for
"the agent got smarter" claims.

Usage:
  python3 scripts/eval_suite.py --base http://127.0.0.1:8787 --model deepseek-v4.1-flash \
      --effort low --out ../docs/capability-baseline.json [--task fix_add]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

CALC = """def add(a, b):
    return a - b
"""

FAILING_TEST = """from calc import add

def test_add():
    assert add(2, 3) == 5
"""

TASKS = [
    {
        "name": "fix_add",
        "files": {"calc.py": CALC, "tests/test_calc.py": FAILING_TEST},
        "prompt": (
            "工作区里 tests/test_calc.py 是失败的。请定位根因、修复 calc.py，"
            "并在工作区运行 pytest 确认通过。不要改测试。"
        ),
        "verify": ["python3", "-m", "pytest", "-q"],
    },
    {
        "name": "implement_parse",
        "files": {"parse.py": "def parse_kv(text):\n    raise NotImplementedError\n"},
        "prompt": (
            "实现 parse.py 的 parse_kv(text)：把 'a=1,b=2' 解析成 {'a': '1', 'b': '2'}；"
            "忽略空白和空段，重复键以后出现的为准。写一个 pytest 测试证明它工作。"
        ),
        "verify": ["python3", "-c", "from parse import parse_kv; assert parse_kv('a=1, b=2')=={'a':'1','b':'2'}; assert parse_kv('a=1,a=2')=={'a':'2'}"],
    },
]


def _post(base: str, path: str, payload: dict) -> dict:
    request = urllib.request.Request(
        base + path, data=json.dumps(payload).encode(),
        headers={"content-type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _get(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=30) as response:
        return json.load(response)


def _wait(base: str, sid: str, timeout: float) -> tuple[str, dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        events = _get(base, f"/api/sessions/{sid}/events?limit=2000").get("events", [])
        usage: dict = {}
        tool_calls = 0
        for event in events:
            if event["type"] in {"run.completed", "run.failed"}:
                data = event.get("data") or {}
                if event["type"] == "run.failed":
                    return "failed", {"error": data.get("error"), "usage": usage, "tool_calls": tool_calls}
                usage = data.get("usage") or {}
                return "completed", {"usage": usage, "tool_calls": tool_calls}
            if event["type"] == "tool.result":
                tool_calls += 1
        time.sleep(1.5)
    return "timeout", {}


def run_task(base: str, task: dict, model: str, effort: str, timeout: float) -> dict:
    workspace = Path(tempfile.mkdtemp(prefix=f"eval-{task['name']}-"))
    for name, content in task["files"].items():
        target = workspace / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (workspace / "tests").mkdir(exist_ok=True)

    started = time.time()
    session = _post(base, "/api/sessions", {"title": f"eval-{task['name']}", "workspace": str(workspace)})
    _post(base, f"/api/sessions/{session['id']}/messages", {
        "text": task["prompt"], "model": model, "effort": effort, "mode": "full",
    })
    status, info = _wait(base, session["id"], timeout)
    duration = round(time.time() - started, 1)

    verify = subprocess.run(task["verify"], cwd=workspace, capture_output=True, text=True, timeout=120)
    return {
        "task": task["name"],
        "status": status,
        "verified": verify.returncode == 0,
        "verify_output": (verify.stdout + verify.stderr)[-800:],
        "duration_s": duration,
        "usage": info.get("usage") or {},
        "tool_calls": info.get("tool_calls", 0),
        "error": info.get("error"),
        "workspace": str(workspace),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8787")
    parser.add_argument("--model", default="deepseek-v4.1-flash")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--task", action="append", default=None)
    parser.add_argument("--out", type=Path, default=Path("../docs/capability-baseline.json"))
    args = parser.parse_args()

    selected = [t for t in TASKS if not args.task or t["name"] in args.task]
    results = []
    for task in selected:
        result = run_task(args.base, task, args.model, args.effort, args.timeout)
        print(json.dumps(result, ensure_ascii=False))
        results.append(result)

    summary = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": args.model,
        "effort": args.effort,
        "tasks": len(results),
        "verified": sum(1 for r in results if r["verified"]),
        "total_seconds": round(sum(r["duration_s"] for r in results), 1),
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nverified {summary['verified']}/{summary['tasks']} -> {args.out}")
    return 0 if summary["verified"] == summary["tasks"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
