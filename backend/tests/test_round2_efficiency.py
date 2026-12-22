from __future__ import annotations

import asyncio
import difflib
import random
import time
from pathlib import Path

import pytest

from budian_harness import checkpoints
from budian_harness.config import Settings
from budian_harness.path_policy import (
    is_credential_path,
    is_credential_path_resolved,
    is_in_data_read_dir,
    is_in_data_read_dir_resolved,
    is_pseudo_fs,
    is_pseudo_fs_resolved,
    read_access_reason,
    read_access_reason_resolved,
)
from budian_harness.permission_rules import build_scope
from budian_harness.permissions import dynamic_sensitive_reason
from budian_harness.providers.base import Chunk
from budian_harness.runtime import (
    Runtime,
    _read_agents_md_snapshot,
    build_system_prompt,
)
from budian_harness.settings_store import save_basic_settings
from budian_harness.skills import SkillManager
from budian_harness.store import EventStore
from budian_harness.tools.files import (
    GlobTool,
    GrepTool,
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
    _page_lines,
    build_diff,
)


def _reference_diff(old: str, new: str, path: str) -> tuple[int, int, str]:
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    plus = minus = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            minus += i2 - i1
        if tag in {"replace", "insert"}:
            plus += j2 - j1
    diff_lines = list(difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="",
        n=3,
    ))
    return plus, minus, "\n".join(diff_lines)[:120_000]


def test_build_diff_matches_difflib_reference_random_and_boundaries():
    rng = random.Random(20261221)
    alphabet = ["", "a", "b", "c", "  ", "x=1", "-dash", "+plus", "@@"]
    cases: list[tuple[str, str]] = [
        ("", ""),
        ("a", "a\n"),
        ("a\n", "b\n"),
        ("", "one\ntwo"),
        ("one\ntwo", ""),
        ("a\r\nb\r\n", "a\r\nc\r\n"),
        ("a\x0bb\x0cc\n", "a\x0bb\x0cd\n"),
        ("same\n" * 20, "same\n" * 20 + "tail\n"),
        ("head\n" + "same\n" * 20, "head2\n" + "same\n" * 20),
        ("x" * 5000, "y" * 5000),
    ]
    for _ in range(60):
        old = "\n".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 35)))
        new = "\n".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 35)))
        cases.append((old, new))
    # 超过 120000 字符的 diff 必须逐字节等于参考实现的截断结果。
    big_old = "\n".join(f"old line {i} " + "z" * 40 for i in range(1800))
    big_new = "\n".join(f"new line {i} " + "y" * 40 for i in range(1800))
    cases.append((big_old, big_new))

    for old, new in cases:
        expected = _reference_diff(old, new, "file.txt")
        actual = build_diff(old, new, "file.txt")
        assert actual == expected, (old[:80], new[:80])
        if len(actual[2]) == 120_000:
            assert actual[2].endswith(expected[2][-1:])


def test_page_lines_matches_decode_splitlines_for_lf_and_unicode_breaks():
    samples = [
        b"",
        b"a",
        b"a\n",
        b"\n",
        b"a\nb\nc",
        b"a\n\n\n",
        b"a\r\nb\r\n",
        b"a\rb\r",
        b"a\x0bb\x0cc\x1cd\x1de\x1ef",
        "a\u0085b\u2028c\u2029d\n".encode("utf-8"),
        b"a\xffb\nc\x80\n",
        b"a\nb\xff",
    ]
    for raw in samples:
        expected_lines = raw.decode("utf-8", errors="replace").splitlines()
        total = len(expected_lines)
        for offset in (1, 2, 3, total, total + 2):
            for limit in (1, 2, 400):
                selected, got_total = _page_lines(raw, offset, limit)
                expected = expected_lines[offset - 1:offset - 1 + limit]
                assert (selected, got_total) == (expected, total), (raw, offset, limit)

    # 超过 1000 行会走 bytes.split 分支，同样必须与整文件 splitlines 完全一致。
    large = ("line %d\n" % i for i in range(1503))
    large_raw = "".join(large).encode("utf-8")
    expected_lines = large_raw.decode("utf-8").splitlines()
    for offset in (1, 999, 1001, 1002, 1200, 1503, 1600):
        for limit in (1, 2, 400):
            selected, got_total = _page_lines(large_raw, offset, limit)
            assert (selected, got_total) == (
                expected_lines[offset - 1:offset - 1 + limit], len(expected_lines),
            ), (offset, limit)


def test_path_policy_resolved_variants_match_public_helpers(tmp_path: Path):
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    data_dir = (tmp_path / "data").resolve()
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "tool-outputs").mkdir(parents=True)
    home = (tmp_path / "home").resolve()
    (home / ".ssh").mkdir(parents=True)
    outside = (tmp_path / "outside").resolve()
    outside.write_text("x", encoding="utf-8")
    (ws / "a.txt").write_text("x", encoding="utf-8")
    (ws / "link.txt").symlink_to(outside)
    (data_dir / "uploads" / "u.txt").write_text("x", encoding="utf-8")
    (home / ".ssh" / "config").write_text("x", encoding="utf-8")

    candidates = [
        ws / "a.txt",
        ws / "link.txt",
        ws / ".env",
        ws / "id_rsa",
        ws / ".." / "outside",
        outside,
        data_dir / "uploads" / "u.txt",
        data_dir / "secrets.json",
        home / ".ssh" / "config",
        Path("/proc/self/environ"),
        Path("/sys/kernel"),
        Path("/dev/null"),
    ]
    for raw in candidates:
        resolved = raw.resolve(strict=False)
        assert is_pseudo_fs(raw) == is_pseudo_fs_resolved(resolved)
        assert is_in_data_read_dir(raw, data_dir) == is_in_data_read_dir_resolved(
            resolved, data_dir,
        )
        assert is_credential_path(raw, home=home) == is_credential_path_resolved(
            resolved, home=home,
        )
        assert read_access_reason(raw, workspace=ws, home=home) == (
            read_access_reason_resolved(resolved, workspace=ws, home=home)
        )

    assert is_credential_path_resolved(resolved := (home / ".ssh" / "config").resolve(), home=home)
    assert is_pseudo_fs_resolved(Path("/proc/self/environ").resolve())
    assert is_in_data_read_dir_resolved(
        (data_dir / "uploads" / "u.txt").resolve(), data_dir,
    )


def test_permission_scope_and_dynamic_reason_match_resolved_fast_path(tmp_path: Path):
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    (ws / "a.txt").write_text("x", encoding="utf-8")
    (ws / "dir").mkdir()
    outside = (tmp_path / "out.txt").resolve()
    outside.write_text("x", encoding="utf-8")
    (ws / "link.txt").symlink_to(outside)

    specs = {
        "read_file": ReadFileTool().spec,
        "write_file": WriteFileTool().spec,
        "list_dir": ListDirTool().spec,
        "glob": GlobTool().spec,
        "grep": GrepTool().spec,
    }
    path_cases = (["a.txt", "dir", "missing.txt", "./a.txt", "sub/../a.txt", "link.txt", "../out.txt",
                   str(ws / "a.txt"), str(outside), ".env"])
    for tool, spec in specs.items():
        for raw_path in path_cases:
            args: dict[str, object] = {"path": raw_path}
            if tool in {"glob", "grep"}:
                args.update({"pattern": "x"})
                if tool == "grep":
                    args["pattern"] = "x"
            plain = build_scope(tool, args, workspace=ws, spec=spec)
            fast = build_scope(tool, args, workspace=ws, spec=spec, workspace_resolved=True)
            assert fast == plain, (tool, raw_path, fast, plain)

    for tool in ("read_file", "list_dir", "read_image", "grep", "glob"):
        for raw_path in ("a.txt", "link.txt", "../out.txt", ".env", "/proc/self/environ",
                         str(outside)):
            args = {"path": raw_path}
            if tool in {"grep", "glob"}:
                args["pattern"] = "x"
            assert dynamic_sensitive_reason(tool, args, workspace=ws) == (
                dynamic_sensitive_reason(tool, args, workspace=ws, workspace_resolved=True)
            ), (tool, raw_path)


def test_agents_md_snapshot_cache_tracks_create_edit_delete_and_rejects_unsafe(tmp_path: Path):
    data_dir = tmp_path / "data"
    runtime = Runtime(
        EventStore(tmp_path / "h.sqlite3"),
        provider=None,  # type: ignore[arg-type]
        settings=Settings(data_dir=data_dir, provider="mock", serve_ui=False),
    )
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    assert runtime._agents_md_cached(ws) == ""
    time.sleep(0.02)
    (ws / "AGENTS.md").write_text("RULES-V1", encoding="utf-8")
    assert runtime._agents_md_cached(ws) == "RULES-V1"
    assert runtime._agents_md_cached(ws) == "RULES-V1"
    time.sleep(0.02)
    (ws / "AGENTS.md").write_text("RULES-V2", encoding="utf-8")
    assert runtime._agents_md_cached(ws) == "RULES-V2"
    # 直接调用 build_system_prompt 不受 runtime 缓存影响。
    assert "RULES-V2" in build_system_prompt(ws, skills=[], model="m")
    time.sleep(0.02)
    (ws / "AGENTS.md").unlink()
    assert runtime._agents_md_cached(ws) == ""
    time.sleep(0.02)
    outside = tmp_path / "outside.md"
    outside.write_text("SECRET", encoding="utf-8")
    (ws / "AGENTS.md").symlink_to(outside)
    assert runtime._agents_md_cached(ws) == ""
    (ws / "AGENTS.md").unlink()

    # symlink 与凭据目录必须恒为空，不进入可命中缓存。
    real = (tmp_path / "real").resolve()
    real.mkdir()
    (real / "AGENTS.md").write_text("REAL", encoding="utf-8")
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    assert _read_agents_md_snapshot(alias)[0] == ""
    cred = (tmp_path / ".ssh").resolve()
    cred.mkdir()
    (cred / "AGENTS.md").write_text("CRED", encoding="utf-8")
    assert _read_agents_md_snapshot(cred)[0] == ""
    assert runtime._agents_md_cached(cred) == ""


class _Capture:
    name = "capture"

    def __init__(self) -> None:
        self.requests = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_system_prompt_cache_reuses_and_refreshes_agents_and_custom_instructions(
    tmp_path: Path, monkeypatch,
):
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    (ws / "AGENTS.md").write_text("AGENTS-MARKER-V1", encoding="utf-8")
    data_dir = tmp_path / "data"
    save_basic_settings(data_dir, {"custom_instructions": "CUSTOM-MARKER-V1"})
    store = EventStore(tmp_path / "h.sqlite3")
    provider = _Capture()
    runtime = Runtime(
        store, provider,
        Settings(data_dir=data_dir, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    sid = store.create_session(title="t", workspace=str(ws), mode="full")["id"]
    original_build = build_system_prompt
    calls = []

    def counting_build(*args, **kwargs):
        calls.append(1)
        return original_build(*args, **kwargs)

    monkeypatch.setattr("budian_harness.runtime.build_system_prompt", counting_build)

    async def drive(text: str) -> str:
        run = await runtime.start_run(sid, text=text, model="m", effort="high", mode="full")
        await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=15)
        return provider.requests[-1].messages[0].content

    try:
        first = await drive("one")
        assert "AGENTS-MARKER-V1" in first and "CUSTOM-MARKER-V1" in first
        assert len(calls) == 1
        await drive("two")
        assert len(calls) == 1, "unchanged prompt must reuse cache"

        time.sleep(0.02)
        (ws / "AGENTS.md").write_text("AGENTS-MARKER-V2", encoding="utf-8")
        third = await drive("three")
        assert "AGENTS-MARKER-V2" in third and "AGENTS-MARKER-V1" not in third
        assert len(calls) == 2

        save_basic_settings(data_dir, {"custom_instructions": "CUSTOM-MARKER-V2"})
        fourth = await drive("four")
        assert "CUSTOM-MARKER-V2" in fourth and "CUSTOM-MARKER-V1" not in fourth
        assert len(calls) == 3

        time.sleep(0.02)
        (ws / "AGENTS.md").unlink()
        fifth = await drive("five")
        assert "AGENTS-MARKER-V2" not in fifth
        assert len(calls) == 4
    finally:
        await runtime.shutdown()


def test_skill_names_matches_list_skills_after_install_and_uninstall(tmp_path: Path):
    manager = SkillManager(tmp_path / "data")
    assert manager.skill_names() == []
    for name in ("zeta", "alpha"):
        source = tmp_path / f"{name}.md"
        source.write_text(
            f"---\nname: {name}\ndescription: description {name}\n---\nbody\n",
            encoding="utf-8",
        )
        manager.install_markdown(source)
    names = [item["name"] for item in manager.list_skills()]
    assert names == ["alpha", "zeta"]
    assert manager.skill_names() == names

    # 无效目录/符号链接目录不得出现在快速名单里。
    (manager.skills_dir / "broken").mkdir(parents=True, exist_ok=True)
    (manager.skills_dir / "link-dir").symlink_to(manager.skills_dir / "alpha", target_is_directory=True)
    assert manager.skill_names() == names == [item["name"] for item in manager.list_skills()]
    assert manager.uninstall("alpha") is True
    assert manager.skill_names() == ["zeta"] == [item["name"] for item in manager.list_skills()]


def test_save_checkpoint_returns_exact_persisted_row_and_preserves_defaults(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="t", workspace=str(tmp_path), mode="approval")["id"]
    for index in range(3):
        store.append_event(sid, "note", {"index": index})
    last_seq = store.last_event_seq(sid)
    run1 = store.create_run(sid, model="m", effort=None)["id"]
    run2 = store.create_run(sid, model="m", effort=None)["id"]
    run3 = store.create_run(sid, model="m", effort=None)["id"]

    first = checkpoints.save_checkpoint(
        store, run_id=run1, session_id=sid, phase="model_request",
    )
    assert first["last_event_seq"] == last_seq
    assert first["open_call_ids"] == []
    assert first["plan_mode"] is False
    assert first["resume_count"] == 0
    assert first == checkpoints.get_checkpoint(store, run1)

    second = checkpoints.save_checkpoint(
        store, run_id=run1, session_id=sid, phase="after_tool",
        open_call_ids=["c1", "c2"], plan_mode=True, mode="full",
    )
    assert second["last_event_seq"] == last_seq
    assert second["open_call_ids"] == ["c1", "c2"]
    assert second["plan_mode"] is True
    assert second["mode"] == "full"
    assert second == checkpoints.get_checkpoint(store, run1)

    # 新 run 省略 last_event_seq 时读取当前 MAX(seq)；显式值覆盖。
    store.append_event(sid, "note", {"index": 99})
    third = checkpoints.save_checkpoint(
        store, run_id=run2, session_id=sid, phase="preparing", last_event_seq=7,
        resume_count=3, open_call_ids=[], plan_mode=False,
    )
    assert third["last_event_seq"] == 7
    assert third["resume_count"] == 3
    assert third == checkpoints.get_checkpoint(store, run2)
    fourth = checkpoints.save_checkpoint(
        store, run_id=run3, session_id=sid, phase="preparing",
    )
    assert fourth["last_event_seq"] == store.last_event_seq(sid)
    assert fourth == checkpoints.get_checkpoint(store, run3)


def test_read_cache_target_expands_home_and_runtime_pre_resolve_agrees(tmp_path: Path):
    runtime = Runtime(
        EventStore(tmp_path / "h.sqlite3"),
        provider=None,  # type: ignore[arg-type]
        settings=Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False),
    )
    ws = tmp_path / "ws"
    ws.mkdir()
    assert runtime._read_cache_target(ws, "a.txt") == (ws / "a.txt").resolve()
    assert runtime._read_cache_target(ws, str(ws / "a.txt")) == (ws / "a.txt").resolve()
    assert runtime._read_cache_target(ws, "../b.txt") == (ws / ".." / "b.txt").resolve()
