from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import SHELL_MODEL_VIEW_CHARS
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools import ToolRegistry, ToolResult, ToolSpec

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "shell_threshold_ablation.py"


def _load_ablation():
    spec = importlib.util.spec_from_file_location("shell_threshold_ablation", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ablation_selects_4k_truncation_as_knee():
    ab = _load_ablation()
    rows = {row["limit"]: row for row in ab.truncation_ablation(ab._make_corpus())["rows"]}
    assert SHELL_MODEL_VIEW_CHARS == 4_000
    assert rows[3_000]["all_essential"] is False
    assert rows[4_000]["all_essential"] is True
    assert rows[6_000]["all_essential"] is True
    # 6k keeps no more essential facts than 4k in the corpus, but costs more.
    assert rows[6_000]["sum_view_tokens"] > rows[4_000]["sum_view_tokens"] * 1.4


def test_ablation_selects_64k_externalize_threshold():
    ab = _load_ablation()
    rows = {
        row["threshold"]: row
        for row in ab.externalize_ablation(ab._make_corpus())["rows"]
    }
    assert Settings(provider="mock").tool_output_externalize_threshold == 65_536
    assert 32_768 in rows and 65_536 in rows and 131_072 in rows
    # Raising 32k -> 64k reduces model tokens and externalized cases; going
    # beyond 64k has much smaller token benefit for the extra event storage.
    assert rows[65_536]["sum_model_tokens"] < rows[32_768]["sum_model_tokens"]
    assert rows[65_536]["externalized_cases"] < rows[32_768]["externalized_cases"]
    assert (
        rows[65_536]["sum_model_tokens"] - rows[131_072]["sum_model_tokens"]
        < rows[32_768]["sum_model_tokens"] - rows[65_536]["sum_model_tokens"]
    )


class _FixedOutputTool:
    def __init__(self, content: str):
        self.content = content
        self.spec = ToolSpec(
            name="fake_output",
            description="fixed output",
            parameters={"type": "object", "properties": {}},
        )

    async def run(self, args, ctx):  # noqa: ANN001
        return ToolResult(self.content)


async def _run_fixed(tmp_path: Path, content: str):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    session = store.create_session(title="threshold", workspace=str(workspace), mode="full")
    runtime = Runtime(
        store, MockProvider(), settings, default_model="m",
        model_contexts={"m": 200_000},
    )
    runtime.tools = ToolRegistry([_FixedOutputTool(content)])
    try:
        model_content = await runtime._execute_tool_call(
            {
                "id": "call_fixed",
                "function": {"name": "fake_output", "arguments": json.dumps({})},
            },
            session_id=session["id"],
            run_id="run_fixed",
            workspace=workspace,
            mode="full",
            step=1,
        )
    finally:
        await runtime.shutdown()
    event = next(e for e in store.all_events(session["id"]) if e["type"] == "tool.result")
    return event["data"], model_content


@pytest.mark.asyncio
async def test_default_64k_keeps_40k_in_event_and_externalizes_70k(tmp_path: Path):
    data_40k, _ = await _run_fixed(tmp_path / "a", "A" * 40_000)
    assert "externalized" not in data_40k
    assert data_40k["content"] == "A" * 40_000

    data_70k, model_70k = await _run_fixed(tmp_path / "b", "B" * 70_000)
    assert "externalized" in data_70k
    assert len(data_70k["content"]) <= 6_000
    assert len(model_70k) <= 6_000
