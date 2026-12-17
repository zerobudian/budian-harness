"""红队 R2B 回归：附件放大截断（R2B-02）、自定义指令净化与后置（R2B-03）、
孤立代理对 422（R2B-04）、WS after clamp（F-04 残差）。"""
from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import build_system_prompt, sanitize_custom_instructions


def test_skill_multipart_body_has_its_own_limit(tmp_path):
    import io
    import zipfile

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_STORED) as z:
        z.writestr('SKILL.md', '---\nname: large-skill\ndescription: test\n---\n\nbody\n')
        for i in range(4):
            z.writestr(f'payload-{i}.bin', b'x' * 750_000)
    with TestClient(create_app(Settings(data_dir=tmp_path / 'data', provider='mock', serve_ui=False), provider=MockProvider())) as client:
        response = client.post('/api/skills', files={'file': ('skill.zip', archive.getvalue(), 'application/zip')})
        assert response.status_code == 200, response.text
        too_big = client.post('/api/skills', files={'file': ('skill.md', b'x' * 6_000_001, 'text/plain')})
        assert too_big.status_code == 413
        chunked = client.post('/api/skills', content=iter([b'x']), headers={'transfer-encoding': 'chunked'})
        assert chunked.status_code == 411
        json_too_big = client.post('/api/sessions', content=b'x' * 2_000_001)
        assert json_too_big.status_code == 413


def test_attachment_is_reference_only_and_points_to_file(tmp_path):
    """附件不再内联正文，模型按需读取，避免大事件和未授权内容注入。"""
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=MockProvider())) as client:
        sid = client.post("/api/sessions", json={"title": "big"}).json()["id"]
        upload_dir = tmp_path / "data" / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        big = upload_dir / "big.txt"
        big.write_text("A" * 300_000, encoding="utf-8")
        response = client.post(f"/api/sessions/{sid}/messages", json={
            "text": "读一下", "attachments": [{"path": str(big), "name": "big.txt"}],
        })
        assert response.status_code == 200, response.text
        events = client.get(f"/api/sessions/{sid}/events?limit=50").json()["events"]
        user_events = [e for e in events if e["type"] == "user.message"]
        text = user_events[0]["data"]["text"]
        assert len(text) < 2000
        assert "[File reference] " in text and str(big) in text
        assert "A" * 100 not in text


def test_custom_instructions_sanitized_and_after_honesty():
    """R2B-03：Cc/Cf 被剔除；指令位于诚实原则之后；子代理不混入成年身份行。"""
    dirty = "正常\u0000文本\u200b\u202e反转\u000b隐藏\n换行\t制表"
    clean = sanitize_custom_instructions(dirty)
    for bad in ("\u0000", "\u200b", "\u202e", "\u000b"):
        assert bad not in clean
    assert "\n" in clean and "\t" in clean
    prompt = build_system_prompt(None, custom_instructions=dirty)
    assert prompt.index("Be honest") < prompt.index("User custom instructions")
    assert "\u202e" not in prompt and "\u0000" not in prompt
    child = build_system_prompt(
        None, agent_name="w", agent_permission="read-only",
        parent_session_id="p", custom_instructions="子代理也要遵守",
    )
    assert 'You are the Budian Harness subagent "w"' in child
    assert "You are the main agent of Budian Harness" not in child
    assert "子代理也要遵守" in child


def test_lone_surrogate_returns_422_with_security_headers(tmp_path):
    """R2B-04：孤立代理对曾让校验错误回显 UnicodeEncodeError → 裸 500（缺安全头）。"""
    with TestClient(
        create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=MockProvider()),
        raise_server_exceptions=False,
    ) as client:
        response = client.post(
            "/api/sessions/ses_x/messages",
            content='{"text": "\\ud800"}',
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422, response.status_code
        assert response.headers.get("content-security-policy")


def test_ws_after_query_is_clamped(tmp_path):
    """F-04 残差：WS ?after=2^63 曾在 sqlite 层 OverflowError。"""
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=MockProvider())) as client:
        sid = client.post("/api/sessions", json={"title": "ws-clamp"}).json()["id"]
        with client.websocket_connect(f"/ws/sessions/{sid}?after=9223372036854775808"):
            pass  # clamp 后应正常建立，不再 OverflowError


def test_oversized_json_body_is_413_not_parsed(tmp_path):
    """R2B-05：3MB JSON 体应在中间件层 413 拒绝，不进入解析。"""
    with TestClient(
        create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=MockProvider()),
        raise_server_exceptions=False,
    ) as client:
        big = '{"text": "' + "A" * 3_000_000 + '"}'
        response = client.post("/api/sessions/ses_x/messages", content=big, headers={"Content-Type": "application/json"})
        assert response.status_code == 413, response.status_code
        assert response.headers.get("content-security-policy")
        # 分块传输或未知长度不能绕过上限，即使也伪造 Content-Length。
        for headers in (
            {"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
            {"Content-Type": "application/json", "Transfer-Encoding": "chunked", "Content-Length": "2"},
        ):
            chunked = client.post("/api/sessions", content=iter([b'{"title":"', b'A' * 2_100_000, b'"}']), headers=headers)
            assert chunked.status_code == 411
            assert chunked.headers.get("content-security-policy")
        # 正常大小请求不受影响
        ok = client.post("/api/sessions", json={"title": "正常大小"})
        assert ok.status_code == 200
