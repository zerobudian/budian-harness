from __future__ import annotations

import asyncio
import re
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


def _audit_model_runtime(tmp_path: Path, providers, *, current: str) -> Runtime:
    """构造一个只用来选审批模型的 Runtime（router.store 提供供应商分组）。"""
    from types import SimpleNamespace

    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      default_model=current)
    sid = store.create_session(title="s")["id"]
    runtime._session_models[sid] = current
    catalog = [
        SimpleNamespace(
            id=item["id"],
            enabled=True,
            models=[SimpleNamespace(id=m["id"], name=m.get("name", "")) for m in item["models"]],
        )
        for item in providers
    ]
    runtime.provider_router = SimpleNamespace(store=SimpleNamespace(list_providers=lambda: catalog))
    return runtime, sid


def test_uncensored_model_is_replaced_by_same_group_flash(tmp_path: Path):
    runtime, sid = _audit_model_runtime(
        tmp_path,
        [
            {"id": "go", "models": [
                {"id": "u1", "name": "DeepSeek V4.1 Flash 未经审查"},
                {"id": "plain", "name": "Other"},
                {"id": "f1", "name": "Fast Flash"},
            ]},
            {"id": "ds", "models": [{"id": "ds-flash", "name": "DeepSeek Flash"}]},
        ],
        current="u1",
    )
    # 同供应商组内的 Flash 优先于其它供应商。
    assert runtime._approval_audit_model(sid) == "f1"


def test_uncensored_prefers_same_group_even_without_flash(tmp_path: Path):
    runtime, sid = _audit_model_runtime(
        tmp_path,
        [
            {"id": "go", "models": [
                {"id": "u1", "name": "X 未经审查"},
                {"id": "plain", "name": "Other"},
            ]},
            {"id": "ds", "models": [{"id": "ds-flash", "name": "DeepSeek Flash"}]},
        ],
        current="u1",
    )
    assert runtime._approval_audit_model(sid) == "plain"


def test_uncensored_falls_back_to_other_provider_then_to_current(tmp_path: Path):
    runtime, sid = _audit_model_runtime(
        tmp_path,
        [
            {"id": "go", "models": [{"id": "u1", "name": "X 未经审查"}]},
            {"id": "ds", "models": [{"id": "ds-flash", "name": "DeepSeek Flash"}]},
        ],
        current="u1",
    )
    assert runtime._approval_audit_model(sid) == "ds-flash"

    runtime, sid = _audit_model_runtime(
        tmp_path / "only",
        [{"id": "go", "models": [{"id": "u1", "name": "X 未经审查"}]}],
        current="u1",
    )
    assert runtime._approval_audit_model(sid) == "u1"


def test_regular_model_is_used_for_audit_unchanged(tmp_path: Path):
    runtime, sid = _audit_model_runtime(
        tmp_path,
        [
            {"id": "go", "models": [
                {"id": "v41", "name": "DeepSeek V4.1 Flash"},
                {"id": "f1", "name": "Fast Flash"},
            ]},
        ],
        current="v41",
    )
    assert runtime._approval_audit_model(sid) == "v41"


def test_auditor_prompt_only_blocks_obvious_malice(tmp_path: Path):
    """策略（2026-12-14）：自动审批默认放行，只拦明显恶意，不再按「工作区外」拒绝。"""
    import ast

    source = Path(__file__).resolve().parent.parent / "budian_harness" / "runtime.py"
    text = source.read_text(encoding="utf-8")
    prompt = None
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "system" for target in node.targets)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
            and "automatic tool approver" in node.value.value
        ):
            prompt = node.value.value
            break
    assert prompt is not None, "approval auditor system prompt assignment not found"
    assert "only clearly malicious calls are blocked" in prompt
    assert "allow by default" in prompt
    assert (
        "for anything the user explicitly requested this turn "
        "(including paths outside the workspace or deleting a file the user named)"
        in prompt
    )
    assert (
        "Do not deny a user's explicit request for merely formal reasons such as "
        "'outside the workspace' or 'the command deletes something'."
        in prompt
    )
    assert "When unsure, allow." in prompt
    # 旧的「写入工作区外 → 拒绝」硬规则必须消失，否则与用户要求冲突。
    assert "Deny calls outside the workspace" not in prompt
    assert re.search(r"Deny[^.]*outside the workspace", prompt) is None
    assert "Output exactly one JSON object" in prompt
