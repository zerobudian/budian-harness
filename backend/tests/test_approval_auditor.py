from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.permissions import PermissionManager
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.settings_store import save_basic_settings
from budian_harness.store import EventStore


def _manager(tmp: Path, *, timeout: float = 0.2):
    store = EventStore(tmp / "h.sqlite3")
    events: list[tuple[str, dict]] = []
    manager = PermissionManager(store=store, emit=lambda sid, etype, data: events.append((etype, data)) or {},
                                timeout=timeout)
    sid = store.create_session(title="s")["id"]
    return manager, sid, events


@pytest.mark.asyncio
async def test_auditor_can_allow_and_deny_without_asking_the_user(tmp_path: Path):
    manager, sid, events = _manager(tmp_path)
    manager.auditor = lambda **kw: asyncio.sleep(0, result=(True, "只读且在工区内"))
    allowed, detail = await manager.authorize(session_id=sid, run_id="r", tool="read_file",
                                              arguments={}, mode="approval")
    assert allowed is True and detail == "auditor"
    assert events[-1][0] == "approval.audited" and events[-1][1]["allowed"] is True
    assert all(etype != "approval.requested" for etype, _ in events)

    manager.auditor = lambda **kw: asyncio.sleep(0, result=(False, "写入工区外"))
    allowed, detail = await manager.authorize(session_id=sid, run_id="r", tool="write_file",
                                              arguments={}, mode="approval")
    assert allowed is False and detail == "auditor"


@pytest.mark.asyncio
async def test_auditor_failure_falls_back_to_user_approval(tmp_path: Path):
    manager, sid, events = _manager(tmp_path, timeout=0.05)

    async def boom(**kwargs):
        raise RuntimeError("model down")

    manager.auditor = boom
    allowed, detail = await manager.authorize(session_id=sid, run_id="r", tool="write_file",
                                              arguments={}, mode="approval")
    assert allowed is False and detail == "approval timed out"
    assert any(etype == "approval.requested" for etype, _ in events)


@pytest.mark.asyncio
async def test_auditor_none_falls_back_and_full_mode_never_audits(tmp_path: Path):
    manager, sid, events = _manager(tmp_path, timeout=0.05)
    manager.auditor = lambda **kw: asyncio.sleep(0, result=None)
    await manager.authorize(session_id=sid, run_id="r", tool="write_file", arguments={}, mode="approval")
    assert any(etype == "approval.requested" for etype, _ in events)

    manager.auditor = lambda **kw: (_ for _ in ()).throw(AssertionError("must not be called"))
    allowed, detail = await manager.authorize(session_id=sid, run_id="r", tool="write_file",
                                              arguments={}, mode="full")
    assert allowed is True and detail == "full"


def test_parse_audit_verdict(tmp_path: Path):
    runtime = Runtime(EventStore(tmp_path / "h.sqlite3"), MockProvider(),
                      Settings(data_dir=tmp_path, provider="mock", serve_ui=False))
    assert runtime._parse_audit_verdict('{"allow": true, "reason": "ok"}') == (True, "ok")
    assert runtime._parse_audit_verdict('noise {"allow": false, "reason": "no"} tail')[0] is False
    assert runtime._parse_audit_verdict("not json") is None
    assert runtime._parse_audit_verdict('{"allow": "yes"}') is None


@pytest.mark.asyncio
async def test_runtime_auditor_respects_the_setting(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp_path, provider="mock", serve_ui=False))
    sid = store.create_session(title="s")["id"]
    # 默认关闭：不应发起模型调用
    assert await runtime._audit_approval(tool="write_file", arguments={}, session_id=sid) is None

    save_basic_settings(tmp_path, {"approval_auditor": True})
    # 开启但 mock 无 router：仍返回 None（回退人工），且不抛异常
    assert await runtime._audit_approval(tool="write_file", arguments={}, session_id=sid) is None


@pytest.mark.asyncio
async def test_auditor_uses_router_adapter_not_the_mock_provider(tmp_path: Path):
    """router 模式下 runtime.provider 是 mock 兜底；审计必须走真实路由，否则永远解析失败。"""
    from types import SimpleNamespace

    from budian_harness.providers.base import Chunk
    from budian_harness.settings_store import save_basic_settings

    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      default_model="m")
    sid = store.create_session(title="s", mode="full")["id"]
    runtime._session_models[sid] = "m"
    save_basic_settings(tmp_path, {"approval_auditor": True})

    seen: list[str] = []

    class Adapter:
        async def stream(self, request):
            seen.append(request.messages[-1].content)
            yield Chunk(type="text", text='{"allow": true, "reason": "ok"}')
            yield Chunk(type="done")

    runtime.provider_router = SimpleNamespace(resolve=lambda model: SimpleNamespace(adapter=Adapter()))
    verdict = await runtime._audit_approval(tool="write_file", arguments={"path": "a"}, session_id=sid)
    assert verdict == (True, "ok")
    assert seen and "write_file" in seen[0]
