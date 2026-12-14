"""后台化标记：tool.result 事件必须带 background，重开会话才能恢复「已转入后台」。"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.tools.base import ToolResult, ToolSpec


class _FakeShellTool:
    spec = ToolSpec(name="shell", description="fake", parameters={"type": "object", "properties": {}})

    async def run(self, args, ctx):
        return ToolResult(
            "用户已将该命令转入后台，任务 ID=sh_test",
            data={"shell": {"status": "backgrounded", "shell_id": "sh_test"}},
        )


@pytest.mark.asyncio
async def test_backgrounded_result_event_carries_marker(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings, provider=MockProvider())
    with TestClient(app):
        runtime = app.state.runtime
        store = app.state.store
        sid = store.create_session(title="bg")["id"]
        runtime.tools._tools["shell"] = _FakeShellTool()
        await runtime._execute_tool_call(
            {"id": "call_bg", "function": {"name": "shell", "arguments": json.dumps({"command": "true"})}},
            session_id=sid,
            run_id="run_bg",
            workspace=tmp_path,
            mode="full",
            step=1,
        )
        events = store.list_events(sid, after_seq=0, limit=50)
        results = [e for e in events if e["type"] == "tool.result"]
        assert results, "没有写入 tool.result"
        data = results[-1]["data"]
        assert data["background"] == {"shell_id": "sh_test", "status": "backgrounded"}
        # 不得把整段输出重复塞进标记里
        assert set(data["background"]) == {"shell_id", "status"}


def test_frontend_restores_background_card_on_replay():
    """重开会话后，后台卡片要能恢复状态并取回全文（2026-12-14 实测的缺陷）。

    实测数据：修前展开只有 136 字符的回执，修后 28,956 字符（FULL-1..FULL-3000）。
    这里守住三处关键逻辑，避免被后续改动悄悄回退：
    * bridge 记住 tool.call 的 seq（eventSeq），重放时用它定位 tool.result；
    * bridge 从事件里的 background 标记恢复 step.background；
    * app.js 不能用「step.output 非空」当作已取全文（回执本来就不空）。
    """
    from pathlib import Path

    dist = Path(__file__).resolve().parents[2] / "dist"
    bridge = (dist / "api-bridge.js").read_text(encoding="utf-8")
    app = (dist / "app.js").read_text(encoding="utf-8")

    assert "step.eventSeq = seq" in bridge
    assert "upsertCallStep(meta, message, data, event.seq)" in bridge
    assert 'bg.status === "backgrounded"' in bridge

    assert "step.eventSeq>0" in app
    assert "background.outputFetched" in app
    assert "if(typeof entry.step.output==='string'&&entry.step.output)return;" not in app
