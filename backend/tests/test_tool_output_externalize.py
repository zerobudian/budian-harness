"""大工具结果「落盘 + 回执」的行为测试。

覆盖：小结果完全不变、大结果外置为 0600 文件并以回执同时进入事件与模型、
阈值 0 关闭外置、UNTRUSTED 信封在回执里仍成对、read_file 能读回全文。
"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools import ToolContext, ToolRegistry, ToolResult, ToolSpec
from budian_harness.tools.base import UNTRUSTED_PREFIX, UNTRUSTED_SUFFIX, wrap_untrusted
from budian_harness.tools.files import ReadFileTool


class _FixedOutputTool:
    """确定性输出，避免把存储逻辑的断言绑在某个真实工具的实现细节上。"""

    def __init__(self, content: str, data: dict | None = None):
        self.content = content
        self.data = data or {}
        self.spec = ToolSpec(
            name="fake_output",
            description="返回固定内容（测试用）",
            parameters={"type": "object", "properties": {}},
        )

    async def run(self, args, ctx):  # noqa: ANN001 - 测试替身
        return ToolResult(self.content, data=dict(self.data))


def _build_runtime(tmp_path: Path, content: str, *, threshold: int | None = None, data=None):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    if threshold is not None:
        settings.tool_output_externalize_threshold = threshold
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    session = store.create_session(title="externalize", workspace=str(workspace), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 100_000},
    )
    runtime.tools = ToolRegistry([_FixedOutputTool(content, data)])
    return settings, store, session, runtime, workspace


async def _execute(runtime: Runtime, session: dict, workspace: Path, arguments: dict | None = None):
    return await runtime._execute_tool_call(
        {
            "id": "call_fixed",
            "function": {
                "name": "fake_output",
                "arguments": json.dumps(arguments or {}),
            },
        },
        session_id=session["id"],
        run_id="run_fixed",
        workspace=workspace,
        mode="full",
        step=1,
    )


def _tool_result_event(store: EventStore, session_id: str) -> dict:
    return next(e for e in store.all_events(session_id) if e["type"] == "tool.result")


def test_threshold_config_and_env_override(monkeypatch):
    assert Settings(provider="mock").tool_output_externalize_threshold == 32_768
    monkeypatch.setenv("BUDIAN_TOOL_OUTPUT_EXTERNALIZE", "1024")
    assert Settings(provider="mock").tool_output_externalize_threshold == 1024
    monkeypatch.setenv("BUDIAN_TOOL_OUTPUT_EXTERNALIZE", "0")
    assert Settings(provider="mock").tool_output_externalize_threshold == 0


@pytest.mark.asyncio
async def test_small_output_keeps_old_behavior(tmp_path: Path):
    content = "small output line\n" * 60  # ~1KB
    settings, store, session, runtime, workspace = _build_runtime(tmp_path, content)
    try:
        model_content = await _execute(runtime, session, workspace)
    finally:
        await runtime.shutdown()

    event = _tool_result_event(store, session["id"])
    assert event["data"]["content"] == content
    assert model_content == content
    assert "externalized" not in event["data"]
    assert event["data"]["content_chars"] == len(content)
    assert list(settings.tool_outputs_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_large_output_is_externalized_and_readable(tmp_path: Path):
    content = "0123456789" * 10_000  # 100_000 chars
    settings, store, session, runtime, workspace = _build_runtime(tmp_path, content)
    try:
        model_content = await _execute(runtime, session, workspace)
    finally:
        await runtime.shutdown()

    event = _tool_result_event(store, session["id"])
    data = event["data"]
    externalized = data["externalized"]
    path = Path(externalized["path"])

    # 文件：位置、0600、内容完整
    assert path.parent == settings.tool_outputs_dir
    assert path.name == data["trace_id"] + ".txt"
    assert path.read_text(encoding="utf-8") == content
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert externalized == {"path": str(path), "bytes": 100_000, "chars": 100_000}

    # 事件只存回执，不重复存全文
    assert data["content"] == model_content
    assert len(data["content"]) <= 6_000
    assert "total 100000 chars" in data["content"]
    assert str(path) in data["content"]
    assert data["content_chars"] == 100_000
    assert data["storage_truncated"] is False

    # 模型看到头 + 回执 + 尾
    assert model_content.startswith(content[:100])
    assert model_content.endswith(content[-100:])
    assert len(model_content) <= 6_000

    # read_file 能读回工作区外的外置文件
    ctx = ToolContext(
        session_id=session["id"], run_id="run_fixed", workspace=workspace, store=store
    )
    read = await ReadFileTool().run({"path": str(path)}, ctx)
    assert read.is_error is False
    assert content in read.content


@pytest.mark.asyncio
async def test_threshold_zero_disables_externalization(tmp_path: Path):
    content = "Z" * 100_000
    settings, store, session, runtime, workspace = _build_runtime(
        tmp_path, content, threshold=0
    )
    try:
        model_content = await _execute(runtime, session, workspace)
    finally:
        await runtime.shutdown()

    event = _tool_result_event(store, session["id"])
    assert event["data"]["content"] == content
    assert "externalized" not in event["data"]
    assert event["data"]["content_chars"] == 100_000
    assert list(settings.tool_outputs_dir.iterdir()) == []
    # 旧行为：模型侧仍受 tool_output_limit（默认 50k）约束。
    assert len(model_content) < 60_000
    assert model_content.startswith("Z" * 100)


@pytest.mark.asyncio
async def test_receipt_keeps_untrusted_envelope_paired(tmp_path: Path):
    content = wrap_untrusted("C" * 100_000)
    settings, store, session, runtime, workspace = _build_runtime(tmp_path, content)
    try:
        model_content = await _execute(runtime, session, workspace)
    finally:
        await runtime.shutdown()

    event = _tool_result_event(store, session["id"])
    path = Path(event["data"]["externalized"]["path"])
    assert path.read_text(encoding="utf-8") == content

    assert model_content.startswith(UNTRUSTED_PREFIX)
    assert model_content.endswith(UNTRUSTED_SUFFIX)
    assert model_content.count(UNTRUSTED_PREFIX) == 1
    assert model_content.count(UNTRUSTED_SUFFIX) == 1
    assert f"total {len(content)} chars" in model_content
    assert str(path) in model_content
    assert len(model_content) <= 6_000


@pytest.mark.asyncio
async def test_shell_output_flows_through_externalization(tmp_path: Path):
    """真实的 shell 工具输出也走同一套外置；2M 上限只是最后防线。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    session = store.create_session(title="shell-big", workspace=str(workspace), mode="full")
    runtime = Runtime(store, MockProvider(), settings, default_model="m", model_contexts={"m": 100_000})
    try:
        model_content = await runtime._execute_tool_call(
            {
                "id": "call_shell",
                "function": {
                    "name": "shell",
                    "arguments": json.dumps({
                        "command": "python3 -c \"print('S' * 100000)\"",
                    }),
                },
            },
            session_id=session["id"],
            run_id="run_shell",
            workspace=workspace,
            mode="full",
            step=1,
        )
    finally:
        await runtime.shutdown()

    event = _tool_result_event(store, session["id"])
    externalized = event["data"]["externalized"]
    path = Path(externalized["path"])
    assert path.parent == settings.tool_outputs_dir
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "S" * 100_000 in path.read_text(encoding="utf-8")
    assert len(model_content) <= 6_000
    assert "total " in model_content and "chars" in model_content
