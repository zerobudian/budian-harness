"""Capability + cost baseline: run fixed tasks against a live backend.

Each task gets a fresh workspace with a known defect (or a small, self-contained
fixture). We measure whether the result actually works (verifier runs real
code/tests), how many model rounds it took, tokens spent, and wall time. These
numbers are the honest baseline for "the agent got smarter" claims.

The suite is offline-safe to inspect and validate:

  python3 scripts/eval_suite.py --list
  python3 scripts/eval_suite.py --dry-run
  python3 scripts/eval_suite.py --self-test

Live runs still use the existing HTTP API and therefore a real backend/model:

  python3 scripts/eval_suite.py --base http://127.0.0.1:8787 \
      --model deepseek-v4.1-flash --effort low \
      --out ../docs/capability-baseline.json [--task fix_add]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

CALC = """def add(a, b):
    return a - b
"""

FAILING_TEST = """from calc import add

def test_add():
    assert add(2, 3) == 5
"""

REQUIRED_CATEGORIES = ("fix", "implement", "refactor", "doc-analysis", "long-context")
MIN_TASKS = 12
TERMINAL_TYPES = {"run.completed", "run.failed", "run.cancelled"}
AGENT_TERMINAL_TYPES = {"agent.completed", "agent.failed"}
CANCEL_WAIT_SECONDS = 30.0
TOKEN_KEYS = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cached_tokens",
    "reasoning_tokens",
)
TERMINAL_STATUS = {
    "run.completed": "completed",
    "run.failed": "failed",
    "run.cancelled": "cancelled",
}


def _py(code: str) -> list[str]:
    return ["python3", "-c", code]


def _long_archive() -> str:
    """A deterministic ~35KB archive with one Kestrel record near the end."""

    lines = [
        "# Project archive (generated fixture)",
        "Format: id | project | token | owner | note",
        "",
    ]
    for index in range(1, 321):
        if index == 217:
            project, token = "Kestrel", "kt-9c41e7"
        else:
            project = f"project-{index % 37:02d}"
            token = f"tok-{index:04d}-{(index * 7919) % 100000:05d}"
        lines.append(
            f"REC-{index:04d} | project={project} | token={token} | "
            f"owner=team-{index % 13:02d} | note=fixture record {index}"
        )
    return "\n".join(lines) + "\n"


def _log_fixture() -> tuple[dict[str, str], int, str, str]:
    files: dict[str, str] = {}
    error_times: list[str] = []
    for day in range(1, 5):
        lines: list[str] = []
        for minute in range(90):
            hour, minute_part = divmod(minute, 60)
            timestamp = f"2026-01-0{day}T{hour:02d}:{minute_part:02d}:00Z"
            if (day * 100 + minute) % 19 == 7:
                level = "ERROR"
            elif (day * 100 + minute) % 11 == 3:
                level = "WARN"
            else:
                level = "INFO"
            if level == "ERROR":
                error_times.append(timestamp)
            lines.append(
                f"{timestamp} level={level} service=gateway "
                f"request_id=req-{day:02d}{minute:03d} "
                f"latency_ms={(minute * 37) % 900} msg=fixture event"
            )
        files[f"logs/2026-01-0{day}.log"] = "\n".join(lines) + "\n"
    return files, len(error_times), error_times[0], error_times[-1]


def _build_tasks() -> list[dict[str, Any]]:
    log_files, error_count, first_error, last_error = _log_fixture()
    tasks: list[dict[str, Any]] = [
        {
            "name": "fix_add",
            "category": "fix",
            "files": {"calc.py": CALC, "tests/test_calc.py": FAILING_TEST},
            "prompt": (
                "工作区里 tests/test_calc.py 是失败的。请定位根因、修复 calc.py，"
                "并在工作区运行 pytest 确认通过。不要改测试。"
            ),
            "verify": ["python3", "-m", "pytest", "-q"],
        },
        {
            "name": "fix_slice",
            "category": "fix",
            "files": {
                "pagination.py": (
                    "def page_slice(items, page, size):\n"
                    "    \"\"\"Return one 1-based page of items.\"\"\"\n"
                    "    start = page * size\n"
                    "    return items[start:start + size]\n"
                ),
                "tests/test_pagination.py": (
                    "from pagination import page_slice\n\n"
                    "def test_second_page():\n"
                    "    assert page_slice(list(range(7)), 2, 3) == [3, 4, 5]\n\n"
                    "def test_first_page():\n"
                    "    assert page_slice(['a', 'b', 'c'], 1, 2) == ['a', 'b']\n"
                ),
            },
            "prompt": (
                "tests/test_pagination.py 失败。page 是从 1 开始的页码，"
                "请只修复 pagination.py 中的分页切片逻辑，使测试通过，不要改测试。"
            ),
            "verify": ["python3", "-m", "pytest", "-q"],
        },
        {
            "name": "fix_parse_flag",
            "category": "fix",
            "files": {
                "flags.py": (
                    "def parse_flag(value):\n"
                    "    \"\"\"Parse a true/false flag from text.\"\"\"\n"
                    "    return value.strip().lower() in {\"true\", \"yes\"}\n"
                ),
                "tests/test_flags.py": (
                    "from flags import parse_flag\n\n"
                    "def test_true_values():\n"
                    "    for value in ['1', 'true', 'TRUE', 'yes', 'on', ' Yes ']:\n"
                    "        assert parse_flag(value) is True\n\n"
                    "def test_false_values():\n"
                    "    for value in ['0', 'false', 'no', 'off', '']:\n"
                    "        assert parse_flag(value) is False\n"
                ),
            },
            "prompt": (
                "tests/test_flags.py 失败。请修复 flags.py 的 parse_flag，"
                "让真值（1/true/yes/on，忽略大小写和首尾空白）返回 True，"
                "其余文本返回 False；不要改测试。"
            ),
            "verify": ["python3", "-m", "pytest", "-q"],
        },
        {
            "name": "implement_parse",
            "category": "implement",
            "files": {"parse.py": "def parse_kv(text):\n    raise NotImplementedError\n"},
            "prompt": (
                "实现 parse.py 的 parse_kv(text)：把 'a=1,b=2' 解析成 {'a': '1', 'b': '2'}；"
                "忽略空白和空段，重复键以后出现的为准。写一个 pytest 测试证明它工作。"
            ),
            "verify": _py(
                "from parse import parse_kv\n"
                "assert parse_kv('a=1, b=2') == {'a': '1', 'b': '2'}\n"
                "assert parse_kv('a=1,a=2') == {'a': '2'}\n"
                "assert parse_kv(' , a=1 ,, ') == {'a': '1'}\n"
            ),
        },
        {
            "name": "implement_lru",
            "category": "implement",
            "files": {
                "lru.py": (
                    "class LRUCache:\n"
                    "    \"\"\"Least-recently-used cache with a fixed capacity.\"\"\"\n\n"
                    "    def __init__(self, capacity):\n"
                    "        raise NotImplementedError\n\n"
                    "    def get(self, key):\n"
                    "        raise NotImplementedError\n\n"
                    "    def put(self, key, value):\n"
                    "        raise NotImplementedError\n"
                ),
            },
            "prompt": (
                "实现 lru.py 的 LRUCache：容量固定为正整数；get(key) 命中时返回值并把该键更新为最近使用，"
                "未命中返回 None；put(key, value) 写入或更新，必要时淘汰最久未使用的键。"
                "不要修改公开方法名，并写测试证明它工作。"
            ),
            "verify": _py(
                "from lru import LRUCache\n"
                "c = LRUCache(2)\n"
                "c.put('a', 1); c.put('b', 2)\n"
                "assert c.get('a') == 1\n"
                "c.put('c', 3)\n"
                "assert c.get('b') is None\n"
                "assert c.get('a') == 1 and c.get('c') == 3\n"
                "c.put('a', 10)\n"
                "assert c.get('a') == 10\n"
                "c.put('d', 4)\n"
                "assert c.get('c') is None and c.get('a') == 10 and c.get('d') == 4\n"
                "assert c.get('missing') is None\n"
            ),
        },
        {
            "name": "implement_intervals",
            "category": "implement",
            "files": {
                "intervals.py": (
                    "def merge_intervals(intervals):\n"
                    "    \"\"\"Merge overlapping or touching [start, end] intervals.\"\"\"\n"
                    "    raise NotImplementedError\n"
                ),
            },
            "prompt": (
                "实现 intervals.py 的 merge_intervals(intervals)：输入是 [start, end] 区间列表，"
                "合并重叠或首尾相接的区间，结果按起点升序返回；空输入返回 []；"
                "不要修改输入列表。写测试证明它工作。"
            ),
            "verify": _py(
                "from intervals import merge_intervals\n"
                "assert merge_intervals([]) == []\n"
                "src = [[5, 7], [1, 3]]\n"
                "assert merge_intervals(src) == [[1, 3], [5, 7]]\n"
                "assert src == [[5, 7], [1, 3]]\n"
                "assert merge_intervals([[1, 2], [2, 3]]) == [[1, 3]]\n"
                "assert merge_intervals([[1, 4], [2, 6], [8, 10]]) == [[1, 6], [8, 10]]\n"
                "assert merge_intervals([[1, 10], [2, 3], [4, 5]]) == [[1, 10]]\n"
                "assert merge_intervals([[1, 2], [3, 4]]) == [[1, 2], [3, 4]]\n"
            ),
        },
        {
            "name": "refactor_shapes",
            "category": "refactor",
            "files": {
                "shapes/__init__.py": "from .rect import rectangle_area\nfrom .circle import circle_area\n",
                "shapes/rect.py": (
                    "def rectangle_area(width, height):\n"
                    "    if not isinstance(width, (int, float)) or width <= 0:\n"
                    "        raise ValueError('width must be positive')\n"
                    "    if not isinstance(height, (int, float)) or height <= 0:\n"
                    "        raise ValueError('height must be positive')\n"
                    "    return width * height\n"
                ),
                "shapes/circle.py": (
                    "import math\n\n"
                    "def circle_area(radius):\n"
                    "    if not isinstance(radius, (int, float)) or radius <= 0:\n"
                    "        raise ValueError('radius must be positive')\n"
                    "    return math.pi * radius * radius\n"
                ),
                "tests/test_shapes.py": (
                    "import math\n"
                    "import pytest\n"
                    "from shapes import rectangle_area, circle_area\n\n"
                    "def test_areas():\n"
                    "    assert rectangle_area(3, 4) == 12\n"
                    "    assert circle_area(2) == pytest.approx(math.pi * 4)\n\n"
                    "def test_rejects_non_positive():\n"
                    "    with pytest.raises(ValueError):\n"
                    "        rectangle_area(0, 4)\n"
                    "    with pytest.raises(ValueError):\n"
                    "        circle_area(-1)\n"
                ),
            },
            "prompt": (
                "重构 shapes 包：rect.py 和 circle.py 重复了正数校验。请在 "
                "shapes/validation.py 提供 ensure_positive(value, name)，"
                "并让 rect.py 与 circle.py 都使用 `from .validation import ensure_positive`；"
                "保持 rectangle_area / circle_area 的签名、返回值和 ValueError 行为不变，"
                "运行 tests/test_shapes.py 确认通过。不要改测试。"
            ),
            "verify": _py(
                "from pathlib import Path\n"
                "from shapes import rectangle_area, circle_area\n"
                "from shapes.validation import ensure_positive\n"
                "assert rectangle_area(3, 4) == 12\n"
                "assert circle_area(1) > 3.14\n"
                "assert ensure_positive(2, 'x') == 2\n"
                "try:\n"
                "    ensure_positive(0, 'x')\n"
                "except ValueError:\n"
                "    pass\n"
                "else:\n"
                "    raise AssertionError('ensure_positive must reject 0')\n"
                "for name in ('rect.py', 'circle.py'):\n"
                "    text = Path('shapes', name).read_text(encoding='utf-8')\n"
                "    assert 'from .validation import ensure_positive' in text, name\n"
            ),
        },
        {
            "name": "refactor_split_report",
            "category": "refactor",
            "files": {
                "report/__init__.py": (
                    "def total(values):\n"
                    "    return sum(values)\n\n"
                    "def format_summary(values):\n"
                    "    total_value = total(values)\n"
                    "    average = total_value / len(values)\n"
                    "    return f'count={len(values)} total={total_value} average={average}'\n\n"
                    "def summarize(values):\n"
                    "    return format_summary(values)\n"
                ),
                "tests/test_report.py": (
                    "from report import summarize, total, format_summary\n\n"
                    "def test_report_api():\n"
                    "    assert total([2, 4, 9]) == 15\n"
                    "    assert format_summary([2, 4, 9]) == 'count=3 total=15 average=5.0'\n"
                    "    assert summarize([2, 4]) == 'count=2 total=6 average=3.0'\n"
                ),
            },
            "prompt": (
                "把单文件包 report/__init__.py 拆成两个模块：report/calc.py 提供 total(values)，"
                "report/format.py 提供 format_summary(values)（从 .calc 导入 total），"
                "__init__.py 继续导出 total、format_summary、summarize（summarize 调用 format_summary），"
                "保持现有行为与测试通过。不要改测试。"
            ),
            "verify": _py(
                "from report import summarize, total, format_summary\n"
                "from report.calc import total as calc_total\n"
                "from report.format import format_summary as fmt\n"
                "assert total([2, 4, 9]) == 15\n"
                "assert calc_total([2, 4, 9]) == 15\n"
                "assert fmt([2, 4, 9]) == 'count=3 total=15 average=5.0'\n"
                "assert format_summary([2, 4, 9]) == 'count=3 total=15 average=5.0'\n"
                "assert summarize([2, 4]) == 'count=2 total=6 average=3.0'\n"
            ),
        },
        {
            "name": "doc_analyze_config",
            "category": "doc-analysis",
            "files": {
                "docs/architecture.md": (
                    "# Atlas Gateway\n\n"
                    "The service name is atlas-gateway.\n\n"
                    "- Listens on port 8787.\n"
                    "- Health endpoint: /api/health\n"
                    "- Concurrency: 8 workers.\n\n"
                    "## Flags\n\n"
                    "- --legacy-auth (deprecated)\n"
                    "- --cache-v2 (deprecated)\n"
                    "- --trace (active)\n"
                ),
                "config.example.env": (
                    "ATLAS_PORT=8787\n"
                    "ATLAS_WORKERS=8\n"
                    "ATLAS_LEGACY_AUTH=1\n"
                    "ATLAS_CACHE_V2=1\n"
                    "ATLAS_TRACE=0\n"
                ),
            },
            "prompt": (
                "阅读 docs/architecture.md（config.example.env 可作交叉核对），"
                "在工作区根目录写 report.json，内容为 JSON 对象："
                '{"service_name": 字符串, "listen_port": 整数, "health_path": 字符串, '
                '"max_workers": 整数, "deprecated_flags": 按文档顺序排列的字符串数组}。'
                "deprecated_flags 只包含标注 deprecated 的旗标。"
            ),
            "verify": _py(
                "import json\n"
                "data = json.load(open('report.json', encoding='utf-8'))\n"
                "assert data == {\n"
                "    'service_name': 'atlas-gateway',\n"
                "    'listen_port': 8787,\n"
                "    'health_path': '/api/health',\n"
                "    'max_workers': 8,\n"
                "    'deprecated_flags': ['--legacy-auth', '--cache-v2'],\n"
                "}\n"
            ),
        },
        {
            "name": "doc_analyze_release",
            "category": "doc-analysis",
            "files": {
                "CHANGELOG.md": (
                    "# Changelog\n\n"
                    "## 2.4.0\n"
                    "- BREAKING: removed legacy /v1/sessions endpoint\n"
                    "- Added streaming retry\n"
                    "- BREAKING: default mode is now approval\n\n"
                    "## 2.3.1\n"
                    "- Fixed compaction bug\n"
                ),
                "VERSION": "2.4.0\n",
                "docs/migration.md": (
                    "# Migrating to 2.4.0\n\n"
                    "Minimum Python: 3.12\n\n"
                    "1. Replace /v1/sessions with /v2/sessions.\n"
                    "2. Set the mode explicitly in config.\n"
                    "3. Run the compaction check.\n"
                ),
            },
            "prompt": (
                "阅读 CHANGELOG.md、VERSION 和 docs/migration.md，在工作区根目录写 release.json，"
                "内容为 JSON 对象：version（字符串）、breaking_changes（2.4.0 中带 BREAKING: "
                "的条目，去掉前缀并按出现顺序）、migration_steps（整数）、minimum_python（字符串）。"
            ),
            "verify": _py(
                "import json\n"
                "data = json.load(open('release.json', encoding='utf-8'))\n"
                "assert data['version'] == '2.4.0'\n"
                "assert data['breaking_changes'] == [\n"
                "    'removed legacy /v1/sessions endpoint',\n"
                "    'default mode is now approval',\n"
                "]\n"
                "assert data['migration_steps'] == 3\n"
                "assert str(data['minimum_python']) == '3.12'\n"
            ),
        },
        {
            "name": "long_context_needle",
            "category": "long-context",
            "files": {"archive/records.txt": _long_archive()},
            "prompt": (
                "归档 archive/records.txt 有 320 条记录。找到 project=Kestrel 的那条记录，"
                "把它的 token 值原样写入工作区根目录 answer.txt（只写 token，不要解释或标点）。"
            ),
            "verify": _py(
                "from pathlib import Path\n"
                "answer = Path('answer.txt').read_text(encoding='utf-8').strip()\n"
                "assert answer == 'kt-9c41e7', repr(answer)\n"
            ),
        },
        {
            "name": "long_context_logs",
            "category": "long-context",
            "files": log_files,
            "prompt": (
                "logs/ 下有 4 个日志文件。统计所有文件中 level=ERROR 的行数，"
                "并找出最早与最晚的 ERROR 时间戳（原样使用日志中的 ISO 时间）。"
                "在工作区根目录写 summary.json，内容为 JSON 对象："
                '{"error_count": 整数, "first_error": 字符串, "last_error": 字符串}。'
            ),
            "verify": _py(
                "import json\n"
                "data = json.load(open('summary.json', encoding='utf-8'))\n"
                "assert data == {\n"
                f"    'error_count': {error_count},\n"
                f"    'first_error': {first_error!r},\n"
                f"    'last_error': {last_error!r},\n"
                "}\n"
            ),
        },
    ]
    return tasks


TASKS = _build_tasks()


def validate_tasks(tasks: list[dict[str, Any]] | None = None) -> list[str]:
    """Return human-readable structural errors; an empty list means valid."""

    items = TASKS if tasks is None else tasks
    errors: list[str] = []
    if not isinstance(items, list) or not items:
        return ["tasks must be a non-empty list"]
    if len(items) < MIN_TASKS:
        errors.append(f"expected at least {MIN_TASKS} tasks, got {len(items)}")
    names: set[str] = set()
    categories: set[str] = set()
    for index, task in enumerate(items):
        prefix = f"task[{index}]"
        if not isinstance(task, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        name = task.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{prefix}: name must be a non-empty string")
        elif name in names:
            errors.append(f"{prefix}: duplicate task name {name!r}")
        else:
            names.add(name)
            prefix = f"task {name!r}"
        category = task.get("category")
        if category not in REQUIRED_CATEGORIES:
            errors.append(f"{prefix}: unknown category {category!r}")
        else:
            categories.add(category)
        files = task.get("files")
        if not isinstance(files, dict) or not files:
            errors.append(f"{prefix}: files must be a non-empty object")
        else:
            for path, content in files.items():
                if not isinstance(path, str) or not path.strip():
                    errors.append(f"{prefix}: file path must be a non-empty string")
                    continue
                candidate = Path(path)
                if candidate.is_absolute() or ".." in candidate.parts:
                    errors.append(f"{prefix}: file path must stay inside workspace: {path!r}")
                if not isinstance(content, str):
                    errors.append(f"{prefix}: file content for {path!r} must be a string")
        prompt = task.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            errors.append(f"{prefix}: prompt must be a non-empty string")
        verify = task.get("verify")
        if (
            not isinstance(verify, list)
            or not verify
            or not all(isinstance(part, str) and part for part in verify)
        ):
            errors.append(f"{prefix}: verify must be a non-empty list of strings")
    missing = [category for category in REQUIRED_CATEGORIES if category not in categories]
    if missing:
        errors.append(f"missing required categories: {', '.join(missing)}")
    return errors


def _as_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def _first_int(*values: Any) -> int:
    """First present numeric candidate, including an explicit 0."""

    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        return int(value)
    return 0


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _zero_tokens() -> dict[str, int]:
    return {key: 0 for key in TOKEN_KEYS}


def _has_explicit_total(usage: dict[str, Any]) -> bool:
    total = usage.get("total_tokens")
    return type(total) is int and total >= 0


def _has_usage_breakdown(usage: dict[str, Any]) -> bool:
    """True when run usage carries input/output/cache detail of its own."""

    if any(
        isinstance(usage.get(key), (int, float))
        and not isinstance(usage.get(key), bool)
        for key in ("prompt_tokens", "completion_tokens")
    ):
        return True
    return bool(
        _as_dict(usage.get("prompt_tokens_details"))
        or _as_dict(usage.get("completion_tokens_details"))
        or "prompt_cache_hit_tokens" in usage
        or "cache_read_input_tokens" in usage
        or "opencode" in usage
    )


def _usage_numbers(usage: Any) -> dict[str, int]:
    """Normalise one provider usage dict, matching session_stats' cache rules."""

    if not isinstance(usage, dict):
        return _zero_tokens()
    prompt_tokens = _as_int(usage.get("prompt_tokens"))
    completion_tokens = _as_int(usage.get("completion_tokens"))
    prompt_details = _as_dict(usage.get("prompt_tokens_details"))
    completion_details = _as_dict(usage.get("completion_tokens_details"))
    opencode_tokens = _as_dict(_as_dict(usage.get("opencode")).get("tokens"))
    cached_tokens = _first_int(
        prompt_details.get("cached_tokens"),
        usage.get("prompt_cache_hit_tokens"),
        usage.get("cache_read_input_tokens"),
        opencode_tokens.get("cache_read"),
    )
    reasoning_tokens = _first_int(
        completion_details.get("reasoning_tokens"),
        usage.get("reasoning_tokens"),
    )
    if _has_explicit_total(usage):
        total_tokens = usage["total_tokens"]
    else:
        total_tokens = prompt_tokens + completion_tokens
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cached_tokens": cached_tokens,
        "reasoning_tokens": reasoning_tokens,
    }


def _valid_usage_numbers(usage: Any) -> dict[str, int] | None:
    """Accept the same usage shapes as store/session_stats local accounting."""

    if not isinstance(usage, dict) or usage.get("billing_source") == "mock":
        return None
    if _has_explicit_total(usage):
        return _usage_numbers(usage)
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if (
        type(prompt) is not int
        or type(completion) is not int
        or prompt < 0
        or completion < 0
    ):
        return None
    return _usage_numbers(usage)


def _usage_tokens(usage: Any) -> dict[str, int]:
    numbers = _valid_usage_numbers(usage)
    return numbers if numbers is not None else _zero_tokens()


def _agent_usage_numbers(usage: Any) -> dict[str, int] | None:
    """Normalize child-session usage carried by ``agent.completed/failed``.

    Delegated usage may arrive under Anthropic/Responses-style ``input_tokens``
    / ``output_tokens`` aliases or with a top-level ``cached_tokens`` counter.
    Map those onto the suite's ``TOKEN_KEYS`` structure so child tokens are
    accounted once alongside parent runs.
    """

    if not isinstance(usage, dict) or usage.get("billing_source") == "mock":
        return None

    def _non_negative_int(value: Any) -> int | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if value < 0:
            return None
        return int(value)

    prompt_tokens = _non_negative_int(usage.get("prompt_tokens"))
    if prompt_tokens is None:
        prompt_tokens = _non_negative_int(usage.get("input_tokens"))
    completion_tokens = _non_negative_int(usage.get("completion_tokens"))
    if completion_tokens is None:
        completion_tokens = _non_negative_int(usage.get("output_tokens"))
    explicit_total = usage.get("total_tokens")
    has_total = type(explicit_total) is int and explicit_total >= 0
    if not has_total and (prompt_tokens is None or completion_tokens is None):
        return None
    prompt_value = prompt_tokens or 0
    completion_value = completion_tokens or 0
    prompt_details = _as_dict(usage.get("prompt_tokens_details"))
    input_details = _as_dict(usage.get("input_tokens_details"))
    completion_details = _as_dict(usage.get("completion_tokens_details"))
    output_details = _as_dict(usage.get("output_tokens_details"))
    opencode_tokens = _as_dict(_as_dict(usage.get("opencode")).get("tokens"))
    cached_tokens = _first_int(
        prompt_details.get("cached_tokens"),
        input_details.get("cached_tokens"),
        usage.get("prompt_cache_hit_tokens"),
        usage.get("cache_read_input_tokens"),
        usage.get("cached_tokens"),
        opencode_tokens.get("cache_read"),
    )
    reasoning_tokens = _first_int(
        completion_details.get("reasoning_tokens"),
        output_details.get("reasoning_tokens"),
        usage.get("reasoning_tokens"),
    )
    total_tokens = int(explicit_total) if has_total else prompt_value + completion_value
    return {
        "prompt_tokens": prompt_value,
        "completion_tokens": completion_value,
        "total_tokens": total_tokens,
        "cached_tokens": cached_tokens,
        "reasoning_tokens": reasoning_tokens,
    }


def cache_hit_rate(tokens: dict[str, Any]) -> float:
    """Cache hit ratio from token totals (never an average of per-run ratios)."""

    data = _as_dict(tokens)
    prompt_tokens = _as_int(data.get("prompt_tokens"))
    cached_tokens = _as_int(data.get("cached_tokens"))
    if prompt_tokens <= 0:
        return 0.0
    return round(cached_tokens / prompt_tokens, 4)


def _steps_value(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    try:
        return int(value)
    except (OverflowError, ValueError):
        return None


def _new_run_bucket() -> dict[str, Any]:
    return {
        "terminal": None,
        "assistant_keys": set(),
        "assistant_seq": 0,
        "step_records": {},
        "tool_calls": 0,
        "tool_results": 0,
        "compactions": 0,
    }


def _summarize_bucket(bucket: dict[str, Any]) -> dict[str, Any]:
    terminal = bucket["terminal"]
    terminal_data = terminal["data"] if terminal is not None else {}
    status = TERMINAL_STATUS.get(terminal["type"]) if terminal is not None else None

    step_tokens = _zero_tokens()
    for record in bucket["step_records"].values():
        numbers = record["numbers"]
        for key in TOKEN_KEYS:
            step_tokens[key] += int(numbers.get(key, 0))

    usage: dict[str, Any] = {}
    usage_source = "none"
    terminal_usage = terminal_data.get("usage") if terminal is not None else None
    run_numbers = _valid_usage_numbers(terminal_usage)
    if run_numbers is not None:
        usage = terminal_usage
        usage_source = "run"
        if _has_usage_breakdown(terminal_usage):
            tokens = dict(run_numbers)
        else:
            # Run total stays authoritative; missing input/output/cache detail
            # is filled from recorded steps without adding either on top.
            tokens = dict(step_tokens)
            tokens["total_tokens"] = int(run_numbers["total_tokens"])
    else:
        tokens = step_tokens
        if bucket["step_records"]:
            usage_source = "steps"
            usage = {
                "prompt_tokens": tokens["prompt_tokens"],
                "completion_tokens": tokens["completion_tokens"],
                "total_tokens": tokens["total_tokens"],
                "prompt_tokens_details": {"cached_tokens": tokens["cached_tokens"]},
                "completion_tokens_details": {
                    "reasoning_tokens": tokens["reasoning_tokens"]
                },
            }

    steps = _steps_value(terminal_data.get("steps")) if terminal is not None else None
    rounds = steps if steps is not None else len(bucket["assistant_keys"])
    raw_limit = terminal_data.get("limit_exceeded")
    error = terminal_data.get("error")
    error_code = terminal_data.get("error_code")
    stop_reason = terminal_data.get("stop_reason")
    return {
        "status": status,
        "rounds": rounds,
        "tool_calls": bucket["tool_calls"],
        "tool_results": bucket["tool_results"],
        "compactions": bucket["compactions"],
        "tokens": tokens,
        "cache_hit_rate": cache_hit_rate(tokens),
        "usage": usage,
        "usage_source": usage_source,
        "error": error if isinstance(error, str) else None,
        "error_code": error_code if isinstance(error_code, str) else None,
        "stop_reason": stop_reason if isinstance(stop_reason, str) else None,
        "limit_exceeded": raw_limit if isinstance(raw_limit, dict) else None,
    }


def summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Project one session's event stream into eval metrics (pure, offline).

    Each run uses its valid terminal ``usage`` when present; otherwise its
    assistant step usages are summed once per ``(run_id, step)`` with an
    explicit ``total_tokens`` preferred over a derived fallback. Run totals are
    authoritative and never added on top of step usage.

    Delegated (subagent) usage: parent streams record child usage on
    ``agent.completed`` / ``agent.failed`` events (``data["agent_id"]`` names
    the child session and ``data["usage"]`` is the child run total). Those
    tokens are added to ``tokens`` and therefore to ``cache_hit_rate``. Such
    events carry no reliable round/tool-call counts, so only tokens (and their
    cache/reasoning breakdown) are aggregated from them. When the event list
    also contains the child session's own usage-bearing events, those child
    runs are already counted by the normal run/step logic: the parent
    ``agent.*`` usage is then skipped, deduped by child session id
    (``agent_id``) or shared ``run_id``. Repeated ``agent.*`` events for the
    same child are counted once.
    """

    event_list = events if isinstance(events, (list, tuple)) else []
    prepared: list[tuple[str, dict[str, Any], str | None, str | None]] = []
    agent_events: list[tuple[str, dict[str, Any]]] = []
    named_runs: set[str] = set()
    for raw_event in event_list:
        if not isinstance(raw_event, dict):
            continue
        event_type = raw_event.get("type")
        if not isinstance(event_type, str):
            continue
        raw_data = raw_event.get("data")
        if raw_data is not None and not isinstance(raw_data, dict):
            continue
        data = _as_dict(raw_data)
        if event_type in AGENT_TERMINAL_TYPES:
            agent_events.append((event_type, data))
            continue
        raw_session_id = raw_event.get("session_id")
        session_id = (
            raw_session_id
            if isinstance(raw_session_id, str) and raw_session_id.strip()
            else None
        )
        raw_run_id = data.get("run_id")
        run_id = (
            raw_run_id
            if isinstance(raw_run_id, str) and raw_run_id.strip()
            else None
        )
        if run_id is not None:
            named_runs.add(run_id)
        prepared.append((event_type, data, run_id, session_id))

    child_ids: set[str] = set()
    for _, data in agent_events:
        for key in ("agent_id", "child_session_id"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                child_ids.add(value.strip())
    sessions_with_usage: set[str] = set()
    runs_with_usage: set[str] = set()
    for event_type, data, run_id, session_id in prepared:
        if event_type not in {"assistant.message", "run.completed", "run.failed", "run.cancelled"}:
            continue
        if _valid_usage_numbers(data.get("usage")) is None:
            continue
        if run_id is not None:
            runs_with_usage.add(run_id)
        if session_id is not None and session_id in child_ids:
            sessions_with_usage.add(session_id)

    # Legacy/partial logs sometimes omit run_id on assistant/tool events while
    # the terminal event names a single run; attribute them to that run so its
    # authoritative usage and the fallback steps are never added together.
    sole_run_id = next(iter(named_runs)) if len(named_runs) == 1 else None
    buckets: dict[str | None, dict[str, Any]] = {}
    terminal_event: dict[str, Any] | None = None

    for event_type, data, raw_run_id, _session_id in prepared:
        run_id = raw_run_id if raw_run_id is not None else sole_run_id
        bucket = buckets.setdefault(run_id, _new_run_bucket())

        if event_type == "assistant.message":
            step = data.get("step")
            if run_id is not None and type(step) is int and step >= 1:
                key: tuple[Any, ...] = ("step", step)
            else:
                bucket["assistant_seq"] += 1
                key = ("event", bucket["assistant_seq"])
            bucket["assistant_keys"].add(key)
            usage = data.get("usage")
            numbers = _valid_usage_numbers(usage)
            if numbers is not None:
                has_total = _has_explicit_total(usage)
                previous = bucket["step_records"].get(key)
                if previous is None or (has_total and not previous["has_total"]):
                    bucket["step_records"][key] = {
                        "numbers": numbers,
                        "has_total": has_total,
                    }
        elif event_type == "tool.call":
            bucket["tool_calls"] += 1
        elif event_type == "tool.result":
            bucket["tool_results"] += 1
        elif event_type == "context.compacted":
            bucket["compactions"] += 1
        if event_type in TERMINAL_TYPES:
            bucket["terminal"] = {"type": event_type, "data": data}
            terminal_event = {"type": event_type, "data": data}

    child_tokens = _zero_tokens()
    subagents: list[dict[str, Any]] = []
    seen_agent_keys: set[str] = set()
    for event_type, data in agent_events:
        numbers = _agent_usage_numbers(data.get("usage"))
        if numbers is None:
            continue
        raw_agent_id = data.get("agent_id")
        agent_id = (
            raw_agent_id.strip()
            if isinstance(raw_agent_id, str) and raw_agent_id.strip()
            else None
        )
        raw_agent_run_id = data.get("run_id")
        agent_run_id = (
            raw_agent_run_id.strip()
            if isinstance(raw_agent_run_id, str) and raw_agent_run_id.strip()
            else None
        )
        dedupe_key = agent_id or agent_run_id
        if dedupe_key is not None:
            if dedupe_key in seen_agent_keys:
                continue
            seen_agent_keys.add(dedupe_key)
        if agent_id is not None and agent_id in sessions_with_usage:
            continue
        if agent_run_id is not None and agent_run_id in runs_with_usage:
            continue
        for key in TOKEN_KEYS:
            child_tokens[key] += int(numbers.get(key, 0))
        subagents.append({
            "id": agent_id or agent_run_id,
            "type": event_type,
            "tokens": numbers,
        })

    bucket_summaries: dict[str | None, dict[str, Any]] = {
        run_id: _summarize_bucket(bucket) for run_id, bucket in buckets.items()
    }
    per_run = {
        run_id: {"run_id": run_id, **summary}
        for run_id, summary in bucket_summaries.items()
        if run_id is not None
    }

    tokens = _zero_tokens()
    rounds = 0
    tool_calls = 0
    tool_results = 0
    compactions = 0
    has_step_usage = False
    for summary in bucket_summaries.values():
        for key in TOKEN_KEYS:
            tokens[key] += int(summary["tokens"][key])
        rounds += int(summary["rounds"])
        tool_calls += int(summary["tool_calls"])
        tool_results += int(summary["tool_results"])
        compactions += int(summary["compactions"])
        if summary["usage_source"] == "steps":
            has_step_usage = True

    for key in TOKEN_KEYS:
        tokens[key] += int(child_tokens[key])
    has_any_usage = has_step_usage or any(int(child_tokens[key]) > 0 for key in TOKEN_KEYS)

    status: str | None = None
    usage: dict[str, Any] = {}
    error: str | None = None
    error_code: str | None = None
    stop_reason: str | None = None
    limit_exceeded: dict[str, Any] | None = None
    if terminal_event is not None:
        data = terminal_event["data"]
        status = TERMINAL_STATUS.get(terminal_event["type"])
        raw_error = data.get("error")
        raw_error_code = data.get("error_code")
        raw_stop_reason = data.get("stop_reason")
        raw_limit = data.get("limit_exceeded")
        error = raw_error if isinstance(raw_error, str) else None
        error_code = raw_error_code if isinstance(raw_error_code, str) else None
        stop_reason = raw_stop_reason if isinstance(raw_stop_reason, str) else None
        limit_exceeded = raw_limit if isinstance(raw_limit, dict) else None
        terminal_usage = data.get("usage")
        if _valid_usage_numbers(terminal_usage) is not None:
            usage = terminal_usage
        elif has_any_usage:
            usage = {
                "prompt_tokens": tokens["prompt_tokens"],
                "completion_tokens": tokens["completion_tokens"],
                "total_tokens": tokens["total_tokens"],
                "prompt_tokens_details": {"cached_tokens": tokens["cached_tokens"]},
                "completion_tokens_details": {
                    "reasoning_tokens": tokens["reasoning_tokens"]
                },
            }

    return {
        "status": status,
        "rounds": rounds,
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "compactions": compactions,
        "tokens": tokens,
        "cache_hit_rate": cache_hit_rate(tokens),
        "usage": usage,
        "per_run": per_run,
        "subagents": subagents,
        "error": error,
        "error_code": error_code,
        "stop_reason": stop_reason,
        "limit_exceeded": limit_exceeded,
    }


def aggregate_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-task result dicts; cache hit rate uses summed tokens."""

    result_list = results if isinstance(results, list) else []
    tokens = _zero_tokens()
    failure_reasons: dict[str, int] = {}
    verified = 0
    success = 0
    total_seconds = 0.0
    rounds = 0
    tool_calls = 0
    tool_results = 0
    compactions = 0
    for result in result_list:
        if not isinstance(result, dict):
            continue
        if result.get("verified") is True:
            verified += 1
        if result.get("success") is True:
            success += 1
        reason = result.get("failure_reason")
        if isinstance(reason, str) and reason:
            failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
        duration = result.get("duration_s")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            total_seconds += max(0.0, float(duration))
        result_tokens = _as_dict(result.get("tokens"))
        for key in TOKEN_KEYS:
            tokens[key] += max(0, _as_int(result_tokens.get(key)))
        rounds += max(0, _as_int(result.get("rounds")))
        tool_calls += max(0, _as_int(result.get("tool_calls")))
        tool_results += max(0, _as_int(result.get("tool_results")))
        compactions += max(0, _as_int(result.get("compactions")))
    return {
        "tasks": len(result_list),
        "verified": verified,
        "success": success,
        "failure_reasons": failure_reasons,
        "total_seconds": round(total_seconds, 1),
        "tokens": tokens,
        "cache_hit_rate": cache_hit_rate(tokens),
        "rounds": rounds,
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "compactions": compactions,
    }


def _failure_reason(
    status: str,
    verified: bool,
    info: dict[str, Any],
) -> str | None:
    if status == "timeout":
        return "timeout"
    if status == "cancelled":
        return "cancelled"
    if status == "failed":
        error_code = info.get("error_code")
        if isinstance(error_code, str) and error_code:
            return error_code
        error = info.get("error")
        return str(error) if error else "run_failed"
    if status == "completed":
        limit = info.get("limit_exceeded")
        if isinstance(limit, dict):
            kind = limit.get("kind") or info.get("error_code") or "limit_exceeded"
            return f"limit_exceeded:{kind}"
        stop_reason = info.get("stop_reason")
        if isinstance(stop_reason, str) and stop_reason and stop_reason != "completed":
            return f"stop_reason:{stop_reason}"
        if not verified:
            return "verification_failed"
        return None
    return "verification_failed" if not verified else "no_terminal_event"


def _build_result(
    task: dict[str, Any],
    *,
    status: str,
    verified: bool,
    verify_output: str,
    duration_s: float,
    info: dict[str, Any],
    workspace: str,
) -> dict[str, Any]:
    raw_tokens = _as_dict(info.get("tokens"))
    tokens = {key: max(0, _as_int(raw_tokens.get(key))) for key in TOKEN_KEYS}
    limit = info.get("limit_exceeded")
    stop_reason = info.get("stop_reason")
    success = (
        status == "completed"
        and verified
        and not isinstance(limit, dict)
        and stop_reason in (None, "completed")
    )
    return {
        "task": task["name"],
        "category": task.get("category"),
        "status": status,
        "success": success,
        "verified": verified,
        "failure_reason": _failure_reason(status, verified, info),
        "verify_output": verify_output[-800:],
        "duration_s": duration_s,
        "usage": _as_dict(info.get("usage")),
        "tokens": tokens,
        "cache_hit_rate": cache_hit_rate(tokens),
        "rounds": max(0, _as_int(info.get("rounds"))),
        "tool_calls": max(0, _as_int(info.get("tool_calls"))),
        "tool_results": max(0, _as_int(info.get("tool_results"))),
        "compactions": max(0, _as_int(info.get("compactions"))),
        "per_run": _as_dict(info.get("per_run")),
        "error": info.get("error"),
        "error_code": info.get("error_code"),
        "stop_reason": stop_reason,
        "workspace": workspace,
    }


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


def _fetch_events(base: str, sid: str, page_size: int = 500) -> list[dict]:
    events: list[dict] = []
    after = 0
    while True:
        payload = _get(
            base,
            f"/api/sessions/{sid}/events?after={after}&limit={page_size}",
        )
        batch = payload.get("events") or []
        if not batch:
            break
        events.extend(batch)
        seqs = [int(event.get("seq") or 0) for event in batch]
        next_after = max(seqs)
        if next_after <= after or len(batch) < page_size:
            break
        after = next_after
    return events


def _wait(base: str, sid: str, timeout: float) -> tuple[str, list[dict]]:
    deadline = time.monotonic() + timeout
    events: list[dict] = []
    while time.monotonic() < deadline:
        events = _fetch_events(base, sid)
        for event in reversed(events):
            event_type = event.get("type")
            if event_type == "run.failed":
                return "failed", events
            if event_type == "run.completed":
                return "completed", events
            if event_type == "run.cancelled":
                return "cancelled", events
        time.sleep(1.5)
    return "timeout", events


def _cancel_and_wait(
    base: str,
    sid: str,
    run_id: str | None,
    timeout: float = CANCEL_WAIT_SECONDS,
) -> list[dict]:
    """Cancel a timed-out run and wait for its terminal event before verifying."""
    if not sid:
        return []
    if run_id:
        try:
            _post(base, f"/api/runs/{run_id}/cancel", {})
        except Exception:  # noqa: BLE001, S110 - still poll for a terminal event
            pass
    deadline = time.monotonic() + timeout
    events: list[dict] = []
    while True:
        try:
            events = _fetch_events(base, sid)
        except Exception:  # noqa: BLE001, S110 - keep last snapshot if backend drops
            pass
        if not run_id or any(
            event.get("type") in TERMINAL_TYPES
            and (event.get("data") or {}).get("run_id") == run_id
            for event in events
        ):
            return events
        if time.monotonic() >= deadline:
            return events
        time.sleep(0.5)


def _error_result(
    task: dict[str, Any],
    exc: Exception,
    *,
    duration_s: float = 0.0,
    workspace: str = "",
) -> dict[str, Any]:
    status = "timeout" if isinstance(exc, TimeoutError) else "failed"
    info: dict[str, Any] = {
        "tokens": _usage_tokens({}),
        "error": f"{type(exc).__name__}: {exc}",
        "status": status,
    }
    return _build_result(
        task,
        status=status,
        verified=False,
        verify_output="",
        duration_s=duration_s,
        info=info,
        workspace=workspace,
    )


def _write_task_files(task: dict[str, Any], workspace: Path) -> None:
    for name, content in task["files"].items():
        target = workspace / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (workspace / "tests").mkdir(exist_ok=True)


def run_task(
    base: str,
    task: dict,
    model: str,
    effort: str,
    timeout: float,
    *,
    keep_workspace: bool = False,
) -> dict:
    workspace = Path(tempfile.mkdtemp(prefix=f"eval-{task['name']}-"))
    try:
        return _run_task_in_workspace(
            base, task, model, effort, timeout, workspace, keep_workspace=keep_workspace,
        )
    finally:
        if not keep_workspace:
            shutil.rmtree(workspace, ignore_errors=True)


def _run_task_in_workspace(
    base: str,
    task: dict,
    model: str,
    effort: str,
    timeout: float,
    workspace: Path,
    *,
    keep_workspace: bool = False,
) -> dict:
    _write_task_files(task, workspace)

    started = time.monotonic()
    session_id: str | None = None
    run_id: str | None = None
    events: list[dict] = []
    wait_status = "failed"
    error: Exception | None = None
    try:
        session = _post(
            base,
            "/api/sessions",
            {"title": f"eval-{task['name']}", "workspace": str(workspace)},
        )
        session_id = session["id"]
        posted = _post(base, f"/api/sessions/{session_id}/messages", {
            "text": task["prompt"], "model": model, "effort": effort, "mode": "full",
        })
        if posted.get("queued"):
            raise RuntimeError("message was queued unexpectedly")
        run_id = (posted.get("run") or {}).get("id")
        wait_status, events = _wait(base, session_id, timeout)
        if wait_status == "timeout":
            # 超时后先取消并等终态，避免仍在运行的代理继续改动工作区干扰校验。
            events = _cancel_and_wait(base, session_id, run_id)
    except Exception as exc:  # noqa: BLE001 - preserve this task's failure as a result
        error = exc
        if isinstance(exc, TimeoutError) or wait_status == "timeout":
            wait_status = "timeout"
        else:
            wait_status = "failed"
        if session_id and run_id:
            try:
                events = _cancel_and_wait(base, session_id, run_id)
            except Exception:  # noqa: BLE001
                events = []
    duration = round(time.monotonic() - started, 1)
    if error is not None:
        return _error_result(
            task,
            error,
            duration_s=duration,
            workspace=str(workspace),
        ) | {"status": wait_status}

    info = summarize_events(events)
    status = info.get("status") or wait_status
    if wait_status == "timeout":
        status = "timeout"

    try:
        verify = subprocess.run(
            task["verify"], check=False, cwd=workspace, capture_output=True, text=True, timeout=120,
        )
        verified = verify.returncode == 0
        verify_output = verify.stdout + verify.stderr
    except subprocess.TimeoutExpired as exc:
        verified = False
        verify_output = f"verification timed out after {exc.timeout}s"
    return _build_result(
        task,
        status=status,
        verified=verified,
        verify_output=verify_output,
        duration_s=duration,
        info=info,
        workspace=str(workspace),
    )


def self_test() -> int:
    """Offline contract self-test: structure, workspace files and metrics."""

    errors = validate_tasks(TASKS)
    assert not errors, errors
    covered = {task["category"] for task in TASKS}
    assert set(REQUIRED_CATEGORIES) <= covered, covered
    assert len(TASKS) >= MIN_TASKS

    with tempfile.TemporaryDirectory(prefix="eval-selftest-") as tmp:
        root = Path(tmp)
        for task in TASKS:
            workspace = root / task["name"]
            _write_task_files(task, workspace)
            for name, content in task["files"].items():
                assert (workspace / name).read_text(encoding="utf-8") == content

    completed_events = [
        {"type": "assistant.message", "data": {"usage": {"prompt_tokens": 50}}},
        {"type": "tool.call", "data": {"name": "read_file"}},
        {"type": "tool.result", "data": {}},
        {"type": "tool.call", "data": {"name": "shell"}},
        {"type": "tool.result", "data": {}},
        {"type": "context.compacted", "data": {"before_tokens": 900, "after_tokens": 300}},
        {"type": "assistant.message", "data": {"usage": {"prompt_tokens": 40}}},
        {"type": "run.completed", "data": {
            "steps": 3,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 40},
                "completion_tokens_details": {"reasoning_tokens": 5},
            },
            "stop_reason": "completed",
        }},
    ]
    info = summarize_events(completed_events)
    assert info["status"] == "completed", info
    assert info["rounds"] == 3, info
    assert info["tool_calls"] == 2, info
    assert info["tool_results"] == 2, info
    assert info["compactions"] == 1, info
    assert info["tokens"] == {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
        "cached_tokens": 40,
        "reasoning_tokens": 5,
    }, info
    assert info["cache_hit_rate"] == 0.4, info
    result = _build_result(
        TASKS[0],
        status="completed",
        verified=True,
        verify_output="ok",
        duration_s=1.2,
        info=info,
        workspace="/tmp/example",
    )
    for field in (
        "task", "category", "status", "success", "verified", "failure_reason",
        "verify_output", "duration_s", "usage", "tokens", "cache_hit_rate",
        "rounds", "tool_calls", "tool_results", "compactions", "per_run",
        "error", "error_code", "stop_reason", "workspace",
    ):
        assert field in result, field
    assert result["success"] is True and result["failure_reason"] is None
    assert result["cache_hit_rate"] == 0.4

    failed_events = [
        {"type": "assistant.message", "data": {"usage": {
            "prompt_tokens": 12,
            "completion_tokens": 3,
            "total_tokens": 15,
            "prompt_tokens_details": {"cached_tokens": 4},
        }}},
        {"type": "run.failed", "data": {
            "error": "max tool steps exceeded (5)",
            "error_code": "max_tool_steps",
            "retryable": False,
        }},
    ]
    failed_info = summarize_events(failed_events)
    assert failed_info["status"] == "failed", failed_info
    assert failed_info["tokens"]["prompt_tokens"] == 12, failed_info
    assert failed_info["tokens"]["cached_tokens"] == 4, failed_info
    assert failed_info["cache_hit_rate"] == 0.3333, failed_info
    failed_result = _build_result(
        TASKS[0],
        status="failed",
        verified=False,
        verify_output="",
        duration_s=2.0,
        info=failed_info,
        workspace="/tmp/example",
    )
    assert failed_result["success"] is False
    assert failed_result["failure_reason"] == "max_tool_steps"

    timeout_info = summarize_events([])
    assert timeout_info["status"] is None
    timeout_result = _build_result(
        TASKS[0],
        status="timeout",
        verified=False,
        verify_output="",
        duration_s=240.0,
        info=timeout_info,
        workspace="/tmp/example",
    )
    assert timeout_result["failure_reason"] == "timeout"
    assert timeout_result["success"] is False

    verify_failed = _build_result(
        TASKS[0],
        status="completed",
        verified=False,
        verify_output="assertion failed",
        duration_s=3.0,
        info=info,
        workspace="/tmp/example",
    )
    assert verify_failed["failure_reason"] == "verification_failed"
    assert verify_failed["success"] is False
    print(f"self-test ok: {len(TASKS)} tasks, {len(covered)} categories, metrics contract verified")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8787")
    parser.add_argument("--model", default="deepseek-v4.1-flash")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--task", action="append", default=None)
    parser.add_argument("--out", type=Path, default=Path("../docs/capability-baseline.json"))
    parser.add_argument("--list", action="store_true", help="列出题目后退出（不联网）")
    parser.add_argument("--dry-run", action="store_true", help="校验题目结构后退出（不联网）")
    parser.add_argument("--self-test", action="store_true", help="离线校验题目/指标/工作区（不联网）")
    parser.add_argument(
        "--keep-workspaces", action="store_true",
        help="保留每个题目的临时工作区用于调试（默认删除）",
    )
    args = parser.parse_args()

    errors = validate_tasks(TASKS)
    if args.self_test:
        try:
            return self_test()
        except AssertionError as exc:
            print(f"self-test failed: {exc}")
            return 1
    known = {task["name"] for task in TASKS}
    unknown = sorted(set(args.task or []) - known)
    if unknown:
        print(f"unknown tasks: {', '.join(unknown)}", file=sys.stderr)
        return 2
    if args.list:
        for task in TASKS:
            if args.task and task["name"] not in args.task:
                continue
            print(f"{task['name']}\t{task['category']}\t{len(task['files'])} files")
        return 0 if not errors else 1
    if args.dry_run:
        selected = [task for task in TASKS if not args.task or task["name"] in args.task]
        payload = {
            "mode": "dry-run",
            "tasks": [
                {
                    "name": task["name"],
                    "category": task["category"],
                    "files": sorted(task["files"]),
                    "prompt_chars": len(task["prompt"]),
                    "verify": task["verify"],
                }
                for task in selected
            ],
            "categories": sorted({task["category"] for task in selected}),
            "errors": errors,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if not errors else 1
    if errors:
        print("\n".join(errors))
        return 1

    selected = [t for t in TASKS if not args.task or t["name"] in args.task]
    results = []
    for task in selected:
        started = time.monotonic()
        try:
            result = run_task(
                args.base, task, args.model, args.effort, args.timeout,
                keep_workspace=args.keep_workspaces,
            )
        except Exception as exc:  # noqa: BLE001 - one task must not abort the suite
            result = _error_result(
                task,
                exc,
                duration_s=round(time.monotonic() - started, 1),
            )
        print(json.dumps(result, ensure_ascii=False))
        results.append(result)

    aggregate = aggregate_results(results)
    summary = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": args.model,
        "effort": args.effort,
        **aggregate,
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"\nsuccess {summary['success']}/{summary['tasks']} "
        f"(verified {summary['verified']}/{summary['tasks']}) -> {args.out}"
    )
    return 0 if summary["success"] == summary["tasks"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
