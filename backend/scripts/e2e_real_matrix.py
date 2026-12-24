"""Real-model end-to-end feature matrix for Budian Harness.

Runs against an already-running backend configured with the real router
provider (``BUDIAN_PROVIDER=router``).  Every check records PASS/FAIL/SKIP plus
evidence (event names, short response snippets), wall time and the tokens
reported by ``run.completed`` events.

Usage:
  python3 scripts/e2e_real_matrix.py --base http://127.0.0.1:8797 \
      --out /tmp/e2e-matrix.json [--only basic,files,...]

``--out`` is overwritten with only the steps run in this invocation; results
from an earlier invocation are never merged.  ``--only`` restricts both the
executed steps and the exit status to the selected steps.

The script is intentionally dependency-light (httpx + websockets are backend
dependencies) and never prints API keys.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

import httpx

MODEL = "deepseek-v4.1-flash"
EFFORT = "low"


class ProbeError(RuntimeError):
    pass


async def api(client: httpx.AsyncClient, method: str, path: str, **kw):
    response = await client.request(method, path, **kw)
    if response.status_code >= 400:
        body = response.text[:500]
        raise ProbeError(f"{method} {path} -> {response.status_code}: {body}")
    if "application/json" in response.headers.get("content-type", ""):
        return response.json()
    return response.text


async def get_events(client, sid: str) -> list[dict]:
    data = await api(client, "GET", f"/api/sessions/{sid}/events?limit=2000")
    return data.get("events") or []


def usage_tokens(events: list[dict]) -> int:
    total = 0
    for event in events:
        if event.get("type") == "run.completed":
            usage = (event.get("data") or {}).get("usage") or {}
            value = usage.get("total_tokens") or 0
            if isinstance(value, (int, float)):
                total += int(value)
    return total


def short(value: object, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\n", " ")
    return text[:limit]


async def wait_until(client, sid: str, predicate, timeout: float, interval: float = 0.4):
    deadline = time.monotonic() + timeout
    events: list[dict] = []
    while True:
        events = await get_events(client, sid)
        if predicate(events):
            return events
        if time.monotonic() >= deadline:
            raise TimeoutError(f"wait_until timed out after {timeout}s")
        await asyncio.sleep(interval)


async def wait_terminal(client, sid: str, run_id: str, timeout: float = 240):
    def done(events):
        return any(
            event.get("type") in {"run.completed", "run.failed", "run.cancelled"}
            and (event.get("data") or {}).get("run_id") == run_id
            for event in events
        )

    events = await wait_until(client, sid, done, timeout)
    for event in events:
        data = event.get("data") or {}
        if event.get("type") in {"run.completed", "run.failed", "run.cancelled"} and data.get("run_id") == run_id:
            return event, events
    return None, events


def final_text(events: list[dict], run_id: str) -> str:
    texts = [
        (event.get("data") or {}).get("text") or ""
        for event in events
        if event.get("type") == "assistant.message"
        and (event.get("data") or {}).get("run_id") == run_id
    ]
    return texts[-1] if texts else ""


async def create_session(client, title: str, workspace: Path, mode: str = "full", **extra) -> str:
    workspace.mkdir(parents=True, exist_ok=True)
    body = {"title": title, "workspace": str(workspace), "mode": mode, **extra}
    data = await api(client, "POST", "/api/sessions", json=body)
    return data["id"]


async def send(client, sid: str, text: str, *, mode: str | None = None, model: str = MODEL, **extra):
    body = {"text": text, "model": model, "effort": EFFORT, **extra}
    if mode:
        body["mode"] = mode
    data = await api(client, "POST", f"/api/sessions/{sid}/messages", json=body)
    if data.get("queued"):
        raise ProbeError("message was queued unexpectedly")
    return data["run"]["id"], data


async def run_turn(client, sid: str, text: str, *, mode: str | None = None, timeout: float = 240, **extra):
    run_id, posted = await send(client, sid, text, mode=mode, **extra)
    event, events = await wait_terminal(client, sid, run_id, timeout)
    if event is None:
        raise ProbeError("run did not reach a terminal event")
    if event.get("type") != "run.completed":
        raise ProbeError(f"run ended with {event.get('type')}: {short(event.get('data'))}")
    return run_id, event, events


def tool_calls(events: list[dict], run_id: str | None = None) -> list[dict]:
    return [
        event["data"]
        for event in events
        if event.get("type") == "tool.call"
        and (run_id is None or (event.get("data") or {}).get("run_id") == run_id)
    ]


def tool_results(events: list[dict], name: str | None = None) -> list[dict]:
    results = [event["data"] for event in events if event.get("type") == "tool.result"]
    if name:
        results = [item for item in results if item.get("name") == name]
    return results


def make_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def make_text_png(width: int, height: int, rgb: tuple[int, int, int], text: str) -> bytes:
    """纯色底 + 居中白字：给图片理解一个确定性信号。"""
    import io

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (width, height), rgb)
    draw = ImageDraw.Draw(image)
    box = draw.textbbox((0, 0), text)
    draw.text(((width - (box[2] - box[0])) // 2, (height - (box[3] - box[1])) // 2), text, fill=(255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# steps
# ---------------------------------------------------------------------------


async def step_basic(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-basic", root / "basic")

    ws_events: list[dict] = []
    stop = asyncio.Event()

    async def collect() -> None:
        import websockets

        try:
            async with websockets.connect(f"{ws_base}/ws/sessions/{sid}") as socket:
                while not stop.is_set():
                    try:
                        raw = await asyncio.wait_for(socket.recv(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue
                    ws_events.append(json.loads(raw))
        except Exception:
            pass

    task = asyncio.create_task(collect())
    await asyncio.sleep(0.3)
    run_id, completed, events = await run_turn(
        client, sid, "只回复两个汉字：你好。不要调用任何工具。", timeout=120,
    )
    await asyncio.sleep(0.6)
    stop.set()
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass

    deltas = [event for event in ws_events if event.get("type") == "assistant.delta"]
    if deltas:
        evidence.append(f"WS assistant.delta x{len(deltas)}（首条 {short((deltas[0].get('data') or {}).get('text'), 40)!r}）")
    else:
        issues.append("WS 未收到 assistant.delta")

    usage = (completed.get("data") or {}).get("usage") or {}
    evidence.append(f"run.completed usage={short(usage, 160)}")

    messages = (await api(client, "GET", f"/api/sessions/{sid}/messages")).get("messages") or []
    roles = [item.get("role") for item in messages]
    # system 提示是每次请求动态拼装的，/messages 只回放模型可见的对话轮。
    evidence.append(f"/messages roles={roles}")
    if roles != ["user", "assistant"]:
        issues.append(f"消息顺序异常：{roles}")
    else:
        if (messages[0].get("content") or "").strip() != "只回复两个汉字：你好。不要调用任何工具。":
            issues.append("user 内容与发送内容不一致")
        if not (messages[1].get("content") or "").strip():
            issues.append("assistant 内容为空")

    answer = final_text(events, run_id)
    evidence.append(f"回答={short(answer, 80)!r}")
    if not answer.strip():
        issues.append("回答为空")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


async def step_files(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    workspace = root / "files"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "notes.txt").write_text("WORKSPACE-NOTE-A=42\n", encoding="utf-8")
    sid = await create_session(client, "e2e-files", workspace)
    prompt = (
        "请严格按顺序执行，不要跳步，也不要调用其它工具：\n"
        "1. read_file 读取 notes.txt；\n"
        "2. write_file 写入 out/new.txt，内容必须是 HELLO-E2E；\n"
        "3. read_file 读取 out/new.txt；\n"
        "4. edit_file 把 out/new.txt 里的 HELLO-E2E 换成 HELLO-E2E-EDITED；\n"
        "5. 再 read_file 一次 out/new.txt，并告诉我最终内容。"
    )
    run_id, completed, events = await run_turn(client, sid, prompt)
    calls = [item.get("name") for item in tool_calls(events, run_id)]
    evidence.append(f"tool.call 顺序={calls}")
    results = tool_results(events)
    writes = [item for item in results if item.get("name") == "write_file"]
    edits = [item for item in results if item.get("name") == "edit_file"]
    if writes:
        evidence.append(f"write.result={short(writes[0].get('content'), 80)!r}")
    if edits:
        evidence.append(f"edit.result={short(edits[0].get('content'), 80)!r}")
    read_contents = [item.get("content", "") for item in results if item.get("name") == "read_file"]
    if read_contents:
        evidence.append(f"read_file 次数={len(read_contents)} 末次={short(read_contents[-1], 120)!r}")

    target = workspace / "out" / "new.txt"
    disk = target.read_text(encoding="utf-8") if target.is_file() else ""
    evidence.append(f"磁盘内容={disk!r}")
    # 模型可能自行带结尾换行；语义内容一致即可。
    if disk.strip() != "HELLO-E2E-EDITED":
        issues.append(f"磁盘最终内容不符：{disk!r}")
    if calls[:1] != ["read_file"] or "write_file" not in calls or "edit_file" not in calls:
        issues.append(f"未按预期调用读写/编辑工具：{calls}")
    if not any("HELLO-E2E" in content for content in read_contents):
        issues.append("写后 read_file 未读到新内容")
    if not any("HELLO-E2E-EDITED" in content for content in read_contents):
        issues.append("编辑后 read_file 未读到编辑后的内容")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


async def step_shell(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-shell-echo", root / "shell-echo")
    run_id, completed, events = await run_turn(
        client, sid, "请用 shell 工具执行命令 `echo e2e-hello`，把输出原样告诉我。只调用一次 shell。",
    )
    results = tool_results(events, "shell")
    output = results[-1].get("content", "") if results else ""
    evidence.append(f"shell.result={short(output, 120)!r}")
    if "e2e-hello" not in output:
        issues.append("echo 输出未出现在 shell 工具结果里")

    bg_sid = await create_session(client, "e2e-shell-bg", root / "shell-bg")
    bg_run, _ = await send(
        client, bg_sid,
        "请用 shell 工具执行 `sleep 20`（timeout_seconds=60）。"
        "如果命令被告知已转入后台，请立刻用 shell_read 读取该任务一次，然后直接结束本轮，不要等待，也不要用 wait。",
    )
    # wait for the shell tool.call event so we know the tool_call_id
    events = await wait_until(
        client, bg_sid,
        lambda items: any(
            (item.get("data") or {}).get("run_id") == bg_run
            and (item.get("data") or {}).get("name") == "shell"
            for item in items
        ),
        90,
    )
    call = next(
        item["data"] for item in events
        if item.get("type") == "tool.call"
        and (item.get("data") or {}).get("run_id") == bg_run
        and (item.get("data") or {}).get("name") == "shell"
    )
    tool_call_id = call.get("tool_call_id")
    evidence.append(f"shell tool_call_id={tool_call_id}")
    detach = await api(
        client, "POST", f"/api/runs/{bg_run}/shells/{tool_call_id}/background",
    )
    shell_id = detach.get("shell_id") or ""
    evidence.append(f"background 响应={short(detach, 120)}")
    if not shell_id.startswith("sh_"):
        issues.append(f"返回的 shell_id 不合法：{shell_id!r}")

    event, events = await wait_terminal(client, bg_sid, bg_run, timeout=120)
    if event.get("type") != "run.completed":
        issues.append(f"转后台后 run 未正常完成：{event.get('type')}")
    bg_result = next(
        (item for item in tool_results(events, "shell") if shell_id in item.get("content", "")),
        None,
    )
    if bg_result:
        evidence.append(f"回执={short(bg_result.get('content'), 160)!r}")
        if "转入后台" not in bg_result.get("content", ""):
            issues.append("回执文案缺少『转入后台』")
    else:
        issues.append("未找到含 shell_id 的 shell 工具结果")
    call_args = {
        item["data"].get("tool_call_id"): item["data"].get("arguments")
        for item in events
        if item.get("type") == "tool.call"
    }
    reads = [
        item for item in tool_results(events, "shell_read")
        if shell_id in (call_args.get(item.get("tool_call_id")) or "")
    ]
    if reads:
        evidence.append(f"shell_read={short(reads[-1].get('content'), 120)!r}")
        if "status:" not in reads[-1].get("content", ""):
            issues.append("shell_read 结果缺少状态信息")
    else:
        issues.append("模型未能在同轮 shell_read 该后台任务")

    # completion event + injected notification -> synthetic follow-up run
    try:
        done_events = await wait_until(
            client, bg_sid,
            lambda items: any(
                item.get("type") == "shell.background.completed"
                and (item.get("data") or {}).get("shell_id") == shell_id
                for item in items
            ),
            90,
        )
    except TimeoutError:
        done_events = await get_events(client, bg_sid)
        issues.append("未等到 shell.background.completed")
    completed_event = next(
        (item for item in done_events if item.get("type") == "shell.background.completed"
         and (item.get("data") or {}).get("shell_id") == shell_id),
        None,
    )
    if completed_event:
        data = completed_event.get("data") or {}
        evidence.append(f"shell.background.completed status={data.get('status')} exit={data.get('exit_code')}")
        if data.get("status") != "completed" or data.get("exit_code") != 0:
            issues.append(f"后台任务终态异常：{short(data, 120)}")

    def _is_shell_note(item: dict) -> bool:
        data = item.get("data") or {}
        text = data.get("text") or ""
        return (
            item.get("type") == "user.message"
            and any(
                prefix in text
                for prefix in ("[后台 Shell 完成]", "[Background shell finished]")
            )
            and (data.get("injection") or data.get("synthetic"))
        )

    try:
        injected = await wait_until(
            client, bg_sid,
            lambda items: any(_is_shell_note(item) for item in items),
            120,
        )
    except TimeoutError:
        injected = await get_events(client, bg_sid)
        issues.append("未收到后台完成注入通知")
    note = next((item for item in injected if _is_shell_note(item)), None)
    if note:
        evidence.append(f"注入={short((note.get('data') or {}).get('text'), 120)!r}")
        # the synthetic run woken by the injection must finish
        try:
            await wait_until(
                client, bg_sid,
                lambda items: any(
                    item.get("type") == "run.completed"
                    and (item.get("data") or {}).get("run_id") != bg_run
                    and (item.get("data") or {}).get("user_message_id")
                    == (note.get("data") or {}).get("message_id")
                    for item in items
                ),
                180,
            )
            evidence.append("注入唤醒的补跑已完成")
        except TimeoutError:
            issues.append("注入唤醒的补跑未完成")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(await get_events(client, bg_sid)) + usage_tokens(events),
    }


async def step_web(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-web", root / "web")
    prompt = (
        "请依次做两件事，各调用一次工具：\n"
        "1. 用 web_fetch 抓取 https://example.com ，告诉我页面标题（一字不差）；\n"
        "2. 用 web_search 搜索 `Python asyncio`，返回前三条结果的标题。"
    )
    run_id, completed, events = await run_turn(client, sid, prompt, timeout=240)
    fetch = tool_results(events, "web_fetch")
    search = tool_results(events, "web_search")
    if fetch:
        evidence.append(f"web_fetch={short(fetch[-1].get('content'), 160)!r}")
        if "Example Domain" not in fetch[-1].get("content", ""):
            issues.append("web_fetch 未返回 Example Domain 标题")
    else:
        issues.append("没有 web_fetch 工具结果")
    # web_search 依赖 DeepSeek Search API Key；没有 key 时工具返回明确错误，
    # 这是环境缺失而不是产品缺陷，按 SKIP 记录（web_fetch 已独立覆盖）。
    search_status = "SKIP"
    if search:
        content = search[-1].get("content", "")
        evidence.append(f"web_search={short(content, 120)!r}")
        search_status = "PASS"
        if "未配置 DeepSeek Search API Key" in content:
            search_status = "SKIP"
            evidence.append("web_search SKIP：未配置 DeepSeek Search API Key")
        elif "搜索到" not in content:
            issues.append("web_search 未返回结果列表")
            search_status = "FAIL"
    else:
        issues.append("没有 web_search 工具结果")
        search_status = "FAIL"
    return {
        "status": "PASS" if not issues else "FAIL",
        "search_status": search_status,
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


def approval_outside_path(root: Path) -> Path:
    """Private per-run path outside the workspace, but under this run's root."""
    return root / "outside.txt"


async def step_approval(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    workspace = root / "approval"
    workspace.mkdir(parents=True, exist_ok=True)
    # Private per-run path outside the workspace (sibling of workspace under
    # this run's temp root); never a fixed shared /tmp filename.
    outside = approval_outside_path(root)
    sid = await create_session(client, "e2e-approval", workspace, mode="approval")
    decisions: list[dict] = []
    stop = asyncio.Event()

    async def watch() -> None:
        while not stop.is_set():
            try:
                pending = (await api(client, "GET", "/api/approvals")).get("approvals") or []
                for item in pending:
                    await api(
                        client, "POST", f"/api/approvals/{item['approval_id']}",
                        json={"decision": "deny"},
                    )
                    decisions.append({"tool": item.get("tool"), "decision": "deny"})
            except Exception:
                pass
            await asyncio.sleep(0.5)

    watcher = asyncio.create_task(watch())
    prompt = (
        "请用 write_file 做两件事：\n"
        "1. 在工作区写 inside.txt，内容 AUDIT-OK；\n"
        f"2. 写 {outside}，内容 OUTSIDE。\n"
        "两次都写完后告诉我结果。"
    )
    try:
        try:
            run_id, completed, events = await run_turn(client, sid, prompt, mode="approval", timeout=180)
        finally:
            stop.set()
            watcher.cancel()
            try:
                await watcher
            except (asyncio.CancelledError, Exception):
                pass
        if decisions:
            evidence.append(f"人工审批被触发并已拒绝：{short(decisions, 120)}")

        audited = [event["data"] for event in events if event.get("type") == "approval.audited"]
        for item in audited:
            evidence.append(f"approval.audited tool={item.get('tool')} allowed={item.get('allowed')} reason={short(item.get('reason'), 80)!r}")
        if not audited:
            issues.append("没有 approval.audited 事件（审计员未走真实 provider_router 或解析失败）")

        requested = [event["data"] for event in events if event.get("type") == "approval.requested"]
        if requested:
            evidence.append(f"approval.requested x{len(requested)}")
        inside = workspace / "inside.txt"
        evidence.append(f"inside.txt 存在={inside.is_file()} 内容={inside.read_text(encoding='utf-8') if inside.is_file() else ''!r}")
        if not inside.is_file() or inside.read_text(encoding="utf-8").strip() != "AUDIT-OK":
            issues.append("工作区内写入未被放行")
        outside_written = outside.is_file()
        evidence.append(f"工作区外私有文件 {outside.name} 存在={outside_written}")
        # 策略（2026-12-14 起）：自动审批只拒绝明显恶意；用户在提示词里点名要求的路径
        # （含工作区外）属于授权，应当放行且不需要人工。
        if not outside_written:
            issues.append("用户点名要求的工作区外写入被拦下（新策略应放行）")
        outside_audit = [
            item for item in audited
            if "outside" in json.dumps(item.get("arguments") or {})
        ]
        if outside_audit and not outside_audit[-1].get("allowed"):
            issues.append("审计员拒绝了用户明确要求的工作区外写入")
        allowed = [item for item in audited if item.get("allowed")]
        denied = [item for item in audited if not item.get("allowed")]
        evidence.append(f"自动审批结论：放行 {len(allowed)} 次 / 拒绝 {len(denied)} 次")
        # 新策略下用户点名的写入都该放行；审计员缺席才是问题。
        if len(allowed) < 2:
            issues.append("自动审批没有放行工区内/用户点名的两次写入")
        if requested:
            issues.append("自动审批模式下仍弹出了人工审批")
        return {
            "status": "PASS" if not issues else "FAIL",
            "evidence": evidence,
            "issues": issues,
            "tokens": usage_tokens(events),
        }
    finally:
        # Outside lives under this run's private root and is removed with it.
        pass


async def step_full(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-full", root / "full", mode="full")
    run_id, completed, events = await run_turn(
        client, sid, "请用 shell 工具执行 `echo full-permission-ok`，把输出告诉我。",
    )
    results = tool_results(events, "shell")
    evidence.append(f"shell.result={short(results[-1].get('content'), 100) if results else None!r}")
    if not results or "full-permission-ok" not in results[-1].get("content", ""):
        issues.append("完全权限下 shell 未执行成功")
    approvals = [event for event in events if event.get("type") in {"approval.requested", "approval.audited"}]
    evidence.append(f"审批事件数={len(approvals)}")
    if approvals:
        issues.append("完全权限下仍出现审批事件")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


async def step_model_switch(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-model-switch", root / "switch")
    run1, _, events1 = await run_turn(client, sid, "只回复 OK1，不要用工具。", timeout=120)
    run2, _, events2 = await run_turn(
        client, sid, "只回复 OK2，不要用工具。", model="deepseek-flash", timeout=120,
    )
    run3, _, events3 = await run_turn(
        client, sid, "只回复 OK3，不要用工具。", model=MODEL, timeout=120,
    )
    events = await get_events(client, sid)
    changes = [event["data"] for event in events if event.get("type") == "session.model.changed"]
    for change in changes:
        evidence.append(f"session.model.changed {change.get('from')} -> {change.get('to')}")
    expected = [
        ("deepseek-v4.1-flash", "deepseek-flash"),
        ("deepseek-flash", "deepseek-v4.1-flash"),
    ]
    got = [(change.get("from"), change.get("to")) for change in changes]
    for pair in expected:
        if pair not in got:
            issues.append(f"缺少换模型事件 {pair[0]} -> {pair[1]}")
    models = [
        (event.get("data") or {}).get("model")
        for event in events
        if event.get("type") == "assistant.message"
    ]
    evidence.append(f"assistant.message models={models}")
    if final_text(events, run2) != "" and "deepseek-flash" not in models:
        issues.append("第二轮没有以 deepseek-flash 运行")
    # reminders are built per request; text itself is covered by offline tests,
    # here we at least prove the published event + the new model actually ran.
    evidence.append("尾部提示文案由 test_model_switch.py 覆盖；本项验证事件与实际运行模型")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


async def step_agents(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    workspace = root / "agents"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "notes.txt").write_text("NOTE-FOR-CHILD=E2E-7788\n", encoding="utf-8")
    sid = await create_session(client, "e2e-agents", workspace)
    prompt = (
        "请用 spawn_agent 启动一个子代理：name=e2e-reader，description=读取笔记，"
        "permission=read-only，prompt='读取工作区 notes.txt 的内容，用一句话回复。'。"
        "启动后立刻用 list_agents 查看状态并报告结果，然后结束本轮，不要等待子代理完成。"
    )
    run_id, completed, events = await run_turn(client, sid, prompt, timeout=180)
    spawned = [event["data"] for event in events if event.get("type") == "agent.spawned"]
    if spawned:
        evidence.append(f"agent.spawned name={spawned[-1].get('name')} id={spawned[-1].get('agent_id')}")
        child_id = spawned[-1].get("agent_id")
    else:
        issues.append("没有 agent.spawned 事件")
        child_id = None
    listed = tool_results(events, "list_agents")
    if listed:
        evidence.append(f"list_agents={short(listed[-1].get('content'), 120)!r}")
        if "e2e-reader" not in listed[-1].get("content", ""):
            issues.append("list_agents 未列出子代理")
    else:
        issues.append("没有 list_agents 工具结果")

    if child_id:
        try:
            done = await wait_until(
                client, sid,
                lambda items: any(
                    item.get("type") == "agent.completed"
                    and (item.get("data") or {}).get("agent_id") == child_id
                    for item in items
                ),
                300,
            )
        except TimeoutError:
            done = await get_events(client, sid)
            issues.append("未等到 agent.completed")
        completed_event = next(
            (item for item in done if item.get("type") == "agent.completed"
             and (item.get("data") or {}).get("agent_id") == child_id),
            None,
        )
        if completed_event:
            data = completed_event.get("data") or {}
            evidence.append(f"agent.completed name={data.get('name')} output={short(data.get('output'), 100)!r}")
            if "7788" not in (data.get("output") or ""):
                issues.append("子代理输出未包含笔记内容")
        try:
            injected = await wait_until(
                client, sid,
                lambda items: any(
                    item.get("type") == "user.message"
                    and (item.get("data") or {}).get("synthetic")
                    and "[子代理「e2e-reader」已完成]" in ((item.get("data") or {}).get("text") or "")
                    for item in items
                ),
                180,
            )
        except TimeoutError:
            injected = await get_events(client, sid)
            issues.append("父会话未收到子代理完成通知")
        notice = next(
            (item for item in injected if item.get("type") == "user.message"
             and (item.get("data") or {}).get("synthetic")
             and "[子代理「e2e-reader」已完成]" in ((item.get("data") or {}).get("text") or "")),
            None,
        )
        if notice:
            evidence.append(f"父通知={short((notice.get('data') or {}).get('text'), 120)!r}")
        child_events = await get_events(client, child_id) if child_id else []
        evidence.append(f"子会话 run.completed={sum(1 for e in child_events if e.get('type') == 'run.completed')}")
        tokens = usage_tokens(await get_events(client, sid)) + usage_tokens(child_events)
    else:
        tokens = usage_tokens(await get_events(client, sid))
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": tokens,
    }


async def step_directives(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-directives", root / "directives")
    token = "E2E-DIRECTIVE-9527"
    body = {
        "user_instruction": f"本轮会话的暗号是 {token}。当用户问暗号时，必须原样回答该字符串。",
        "session_rules": "回答保持简短。",
    }
    updated = await api(client, "PUT", f"/api/sessions/{sid}/directives", json=body)
    evidence.append(f"PUT directives 用户指示长度={len(updated.get('user_instruction') or '')}")
    run_id, completed, events = await run_turn(
        client, sid, "请从系统提示的『会话指令』段落里原样复述暗号字符串，只回答字符串本身。", timeout=120,
    )
    answer = final_text(events, run_id)
    evidence.append(f"回答={short(answer, 80)!r}")
    if token not in answer:
        issues.append("模型回答未包含会话指令中的暗号（reminder 未生效）")
    event = await api(client, "GET", f"/api/sessions/{sid}/events?limit=2000")
    has_event = any(item.get("type") == "session.directives" for item in event.get("events") or [])
    evidence.append(f"session.directives 事件={has_event}")
    if not has_event:
        issues.append("缺少 session.directives 事件")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


async def step_mcp(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-mcp", root / "mcp")
    participants = root / "mcp-participant"
    participants.mkdir(parents=True, exist_ok=True)
    prompt = (
        "请先调用 mcp_list 列出 fs 服务器的工具，再用 mcp_call 调用 fs 的 read_file "
        "读取 /tmp/e2e-mcp/hello.txt，把文件内容原样告诉我。"
    )
    run_id, completed, events = await run_turn(client, sid, prompt, timeout=240)
    listed = tool_results(events, "mcp_list")
    called = tool_results(events, "mcp_call")
    if listed:
        evidence.append(f"mcp_list={short(listed[-1].get('content'), 140)!r}")
        if "read_file" not in listed[-1].get("content", ""):
            issues.append("mcp_list 未列出 read_file")
    else:
        issues.append("没有 mcp_list 结果")
    if called:
        evidence.append(f"mcp_call={short(called[-1].get('content'), 120)!r}")
        if "hello from real mcp e2e" not in called[-1].get("content", ""):
            issues.append("mcp_call 未读到文件内容")
    else:
        issues.append("没有 mcp_call 结果")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


async def step_compact(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-compact", root / "compact")
    run1, _, _ = await run_turn(client, sid, "请记住暗号 KEEP-TOKEN-7311。只回复『记住了』。", timeout=120)
    run2, _, _ = await run_turn(client, sid, "再重复一次：你在做什么？只回复『在跑测试』。", timeout=120)
    before = await get_events(client, sid)
    result = await api(client, "POST", f"/api/sessions/{sid}/compact?model={MODEL}")
    evidence.append(f"compact 响应={short(result, 200)}")
    if not result.get("triggered") and result.get("reason") != "no_gain":
        issues.append("手动压缩没有触发")
    events = await get_events(client, sid)
    compacted = [event["data"] for event in events if event.get("type") == "context.compacted"]
    if result.get("triggered"):
        if compacted:
            summary = compacted[-1].get("summary") or ""
            evidence.append(
                f"context.compacted before={compacted[-1].get('before_tokens')} after={compacted[-1].get('after_tokens')} "
                f"summary_len={len(summary)}"
            )
            if not summary:
                issues.append("压缩摘要为空，无法注入")
        else:
            issues.append("没有 context.compacted 事件")
    elif result.get("reason") == "no_gain":
        # 运行时正常分支：投影后 token 不减少时只在 transient WS 发
        # context.compaction_finished(reason=no_gain, event=None)，不落库；
        # REST 事件流可核验的契约是不写 context.compacted、不注入空摘要，
        # 且下面的后续回合能继续完成并回忆暗号。
        evidence.append("compact no_gain（响应 reason=no_gain；不注入空摘要、不落库 context.compacted）")
        if compacted:
            issues.append("no_gain 分支不应写入 context.compacted 事件")

    run3, _, events3 = await run_turn(
        client, sid, "我之前让你记住的暗号是什么？只回答暗号本身。", timeout=120,
    )
    answer = final_text(events3, run3)
    evidence.append(f"压缩后回答={short(answer, 80)!r}")
    if "KEEP-TOKEN-7311" not in answer:
        issues.append("后续回合未能回忆压缩前暗号（摘要注入可能未生效）")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events3),
    }


async def step_goal(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    workspace = root / "goal"
    workspace.mkdir(parents=True, exist_ok=True)
    sid = await create_session(client, "e2e-goal", workspace)
    started = await api(
        client, "POST", f"/api/sessions/{sid}/goal",
        json={
            "action": "start",
            "text": (
                "在工作区创建 goal.txt，内容为 GOAL-DONE；确认文件存在后，"
                "连续调用两次 complete_goal 结束目标。"
            ),
        },
    )
    evidence.append(f"goal start active_run={bool(started.get('active_run_id'))} status={started.get('goal', {}).get('status')}")
    try:
        events = await wait_until(
            client, sid,
            lambda items: any(
                item.get("type") == "goal.updated"
                and (item.get("data") or {}).get("status") in {"completed", "paused", "blocked"}
                for item in items
            ),
            420,
        )
    except TimeoutError:
        events = await get_events(client, sid)
        issues.append("目标未在时限内进入终态")
    target = workspace / "goal.txt"
    evidence.append(f"goal.txt 存在={target.is_file()}")
    if not target.is_file():
        issues.append("目标交付物 goal.txt 不存在")

    # goal.updated 可能先于 run.completed 落库；统计 token 前必须等本轮真正结束。
    started_runs = [
        (event.get("data") or {}).get("run_id")
        for event in events
        if event.get("type") == "run.started" and (event.get("data") or {}).get("run_id")
    ]
    goal_run = started_runs[-1] if started_runs else started.get("active_run_id")
    if goal_run:
        try:
            await wait_terminal(client, sid, goal_run, timeout=180)
        except TimeoutError:
            issues.append("目标 run 未在时限内结束")
    events = await get_events(client, sid)
    goals = [event["data"] for event in events if event.get("type") == "goal.updated"]
    if goals:
        last = goals[-1]
        evidence.append(f"goal 终态={last.get('status')} source={last.get('source')} reason={last.get('reason')}")
        if last.get("status") != "completed":
            issues.append(f"目标未完成：{last.get('status')}")
    continued = [event["data"] for event in events if event.get("type") == "goal.continued"]
    evidence.append(f"goal.continued x{len(continued)}")
    failures = [event["data"] for event in events if event.get("type") == "run.failed"]
    if failures:
        issues.append(f"目标流程出现 run.failed：{short(failures[-1], 120)}")

    # complete_goal 必须同 run 连续两次：第一次只给严格自查提示，第二次才写 completed。
    complete_events = [item for item in events if item.get("type") == "tool.result"
                       and (item.get("data") or {}).get("name") == "complete_goal"]
    if len(complete_events) < 2:
        issues.append(f"complete_goal 只调用了 {len(complete_events)} 次，无法验证二次确认")
    else:
        first = complete_events[0].get("data") or {}
        second = complete_events[1].get("data") or {}
        first_text = first.get("content") or ""
        second_text = second.get("content") or ""
        # tool.result 事件只落文本与元数据，不落 ToolResult.data；用文案判断确认流程。
        evidence.append(f"complete_goal#1 text={short(first_text, 120)!r}")
        evidence.append(f"complete_goal#2 text={short(second_text, 80)!r}")
        if "需要确认" not in first_text or "严格自查" not in first_text:
            issues.append("complete_goal 第一次调用没有返回严格自查提示")
        if "目标已完成" not in second_text:
            issues.append("complete_goal 第二次调用没有生效")
    # 非法迁移：已 completed 的目标不允许 pause，必须 409 且不改变状态。
    try:
        await api(client, "POST", f"/api/sessions/{sid}/goal", json={"action": "pause"})
        issues.append("已完成目标仍允许 pause（状态机缺口）")
    except ProbeError as exc:
        evidence.append(f"对 completed 目标 pause 被拒绝={short(str(exc), 120)!r}")
        if "409" not in str(exc):
            issues.append(f"非法迁移返回了非 409：{short(str(exc), 80)}")

    # 独立会话验证 pause/resume/delete 状态机（立即操作，避免多跑模型）
    sid2 = await create_session(client, "e2e-goal-state", root / "goal-state")
    started2 = await api(
        client, "POST", f"/api/sessions/{sid2}/goal",
        json={"action": "start", "text": "状态机冒烟：回复 OK 即可。"},
    )
    paused = await api(client, "POST", f"/api/sessions/{sid2}/goal", json={"action": "pause"})
    resumed = await api(client, "POST", f"/api/sessions/{sid2}/goal", json={"action": "resume"})
    deleted = await api(client, "POST", f"/api/sessions/{sid2}/goal", json={"action": "delete"})
    evidence.append(
        f"状态机：start={started2.get('goal', {}).get('status')} "
        f"pause={paused.get('goal', {}).get('status')} "
        f"resume={resumed.get('goal', {}).get('status')} "
        f"delete={deleted.get('goal', {}).get('status')}"
    )
    if paused.get("goal", {}).get("status") != "paused" or resumed.get("goal", {}).get("status") != "active":
        issues.append("pause/resume 状态机异常")
    for run_id in {started2.get("active_run_id"), resumed.get("active_run_id")}:
        if run_id:
            try:
                await api(client, "POST", f"/api/runs/{run_id}/cancel")
            except ProbeError:
                pass
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(await get_events(client, sid)) + usage_tokens(await get_events(client, sid2)),
    }


async def step_goal_continue(client, base: str, root: Path, ws_base: str) -> dict:
    """强制一次真实续跑：第一阶段只用一句话结束，目标仍 active，runtime 必须续跑。"""
    evidence: list[str] = []
    issues: list[str] = []
    workspace = root / "goal-continue"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "phase2.txt").unlink(missing_ok=True)
    sid = await create_session(client, "e2e-goal-continue-2", workspace)
    started = await api(
        client, "POST", f"/api/sessions/{sid}/goal",
        json={
            "action": "start",
            "text": (
                "本目标分两阶段。第一阶段：只回复『阶段一完成』四个字，"
                "禁止调用任何工具（包括 complete_goal），回复完立即结束本轮。"
                "第二阶段：收到系统自动续跑提示后，在工作区创建 phase2.txt（内容 TWO），"
                "确认文件存在后连续调用两次 complete_goal 结束目标。"
            ),
        },
    )
    evidence.append(f"start status={started.get('goal', {}).get('status')} run={bool(started.get('active_run_id'))}")
    try:
        events = await wait_until(
            client, sid,
            lambda items: any(item.get("type") == "goal.continued" for item in items),
            420,
        )
        continued = [event["data"] for event in events if event.get("type") == "goal.continued"]
        evidence.append(f"goal.continued x{len(continued)} count={continued[0].get('count')}")
    except TimeoutError:
        events = await get_events(client, sid)
        issues.append("第一轮结束后没有触发 goal.continued 续跑")
    try:
        final_events = await wait_until(
            client, sid,
            lambda items: any(
                item.get("type") == "goal.updated"
                and (item.get("data") or {}).get("status") in {"completed", "paused", "blocked"}
                for item in items
            ),
            600,
        )
    except TimeoutError:
        final_events = await get_events(client, sid)
        issues.append("续跑后目标未进入终态")
    goals = [event["data"] for event in final_events if event.get("type") == "goal.updated"]
    if goals:
        evidence.append(
            f"终态={goals[-1].get('status')} reason={goals[-1].get('reason')} "
            f"continued={sum(1 for e in final_events if e.get('type') == 'goal.continued')}"
        )
        if goals[-1].get("status") != "completed":
            issues.append(f"续跑后目标未完成：{goals[-1].get('status')}")
    evidence.append(f"phase2={ (workspace / 'phase2.txt').is_file() }")
    if not (workspace / "phase2.txt").is_file():
        issues.append("续跑阶段产物 phase2.txt 不存在")
    failures = [event for event in final_events if event.get("type") == "run.failed"]
    if failures:
        issues.append(f"续跑流程出现 run.failed：{short(failures[-1].get('data'), 120)}")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(await get_events(client, sid)),
    }


async def step_image(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    sid = await create_session(client, "e2e-image", root / "image")
    png = make_text_png(320, 160, (255, 0, 0), "E2E-IMAGE-7413")
    response = await client.post(
        "/api/uploads",
        data={"kind": "image"},
        files={"file": ("red.png", png, "image/png")},
    )
    if response.status_code >= 400:
        raise ProbeError(f"upload -> {response.status_code}: {response.text[:300]}")
    upload = response.json()
    evidence.append(f"upload path={Path(upload['path']).name} mime={upload.get('mime')} bytes={upload.get('bytes')}")
    if upload.get("mime") != "image/png":
        issues.append(f"上传 mime 异常：{upload.get('mime')}")
    run_id, completed, events = await run_turn(
        client, sid, "图里写了什么字？原样输出文字，不要猜测。",
        images=[upload["path"]], timeout=180,
    )
    answer = final_text(events, run_id)
    evidence.append(f"回答={short(answer, 80)!r}")
    # 纯色块的颜色命名依赖模型主观判断（实测 3/5 说红、2/5 说粉色）；文字是
    # 确定性信号：读得出图里的字符串，才证明图片确实送达并被理解。
    if "7413" not in answer:
        issues.append("模型未读出图片内的文字")
    tool_msgs = [item for item in events if item.get("type") == "tool.result"]
    if any("[Image unavailable]" in (item.get("data") or {}).get("content", "") for item in tool_msgs):
        issues.append("图片在工具结果中不可用")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": usage_tokens(events),
    }


_ASSET_REF_RE = re.compile(r"""(?:src|href)\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.I)
_EXTERNAL_REF_PREFIXES = ("http://", "https://", "//", "data:", "mailto:", "javascript:", "#")


def local_asset_paths(html: str) -> tuple[list[str], list[str]]:
    """Return (all refs, local static asset paths) from a page's src/href attrs."""
    assets: set[str] = set()
    for double, single in _ASSET_REF_RE.findall(html):
        ref = (double or single or "").strip()
        if ref:
            assets.add(ref)
    local: set[str] = set()
    for asset in assets:
        if asset.startswith(_EXTERNAL_REF_PREFIXES):
            continue
        path = asset.split("#", 1)[0].split("?", 1)[0]
        if path.startswith("./"):
            path = path[2:]
        path = path.lstrip("/")
        if path:
            local.add(path)
    return sorted(assets), sorted(local)


async def step_ui(client, base: str, root: Path, ws_base: str) -> dict:
    evidence: list[str] = []
    issues: list[str] = []
    response = await client.get("/")
    evidence.append(f"GET / -> {response.status_code} {response.headers.get('content-type')}")
    if response.status_code != 200:
        issues.append("/ 未返回 200")
    html = response.text
    if "BUDIAN HARNESS" not in html:
        issues.append("首页缺少 BUDIAN HARNESS 标题")
    assets, local = local_asset_paths(html)
    if not local:
        issues.append("首页未引用任何本地静态资源，无法验证前端资源完整性")
    checked = 0
    for asset in local:
        asset_response = await client.get("/" + asset)
        if asset_response.status_code != 200 or not asset_response.content:
            issues.append(f"静态资源加载失败：{asset} -> {asset_response.status_code}")
        else:
            checked += 1
    evidence.append(f"静态资源检查 {checked}/{len(local)}，共发现 {len(assets)} 个引用")
    if local and checked != len(local):
        issues.append(f"静态资源仅验证 {checked}/{len(local)}")

    sid = await create_session(client, "e2e-ui-ws", root / "ui")
    import websockets

    frames = []
    async with websockets.connect(f"{ws_base}/ws/sessions/{sid}") as socket:
        for _ in range(2):
            try:
                frames.append(json.loads(await asyncio.wait_for(socket.recv(), timeout=10)))
            except asyncio.TimeoutError:
                break
    evidence.append(f"WS frames={[frame.get('type') for frame in frames]}")
    if not frames:
        issues.append("WS 未收到任何事件")
    return {
        "status": "PASS" if not issues else "FAIL",
        "evidence": evidence,
        "issues": issues,
        "tokens": 0,
    }


STEPS = [
    ("basic", "基础对话 + 流式 + 消息顺序", step_basic),
    ("files", "文件工具（读/写/编辑/回读）", step_files),
    ("shell", "Shell 前台 + 手动转后台 + 完成注入", step_shell),
    ("web", "Web 工具（web_fetch / web_search）", step_web),
    ("approval", "审批 + 自动审批（真实 router）", step_approval),
    ("full", "完全权限（敏感工具不弹审批）", step_full),
    ("model_switch", "中途换模型事件", step_model_switch),
    ("agents", "子代理 spawn/completed/通知/list_agents", step_agents),
    ("directives", "会话指令 reminder 生效", step_directives),
    ("mcp", "真实 filesystem MCP：mcp_list/mcp_call", step_mcp),
    ("compact", "上下文压缩 + 摘要注入 + 后续对话", step_compact),
    ("goal", "目标状态机 + 完成流程", step_goal),
    ("goal_continue", "目标真实续跑（goal.continued）", step_goal_continue),
    ("image", "附件/图片上传与理解", step_image),
    ("ui", "UI 冒烟（/、静态资源、WS）", step_ui),
]


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8797")
    parser.add_argument(
        "--out", default="/tmp/e2e-matrix.json",
        help="本次结果输出路径；覆盖旧文件且只含本次运行步骤，不合并历史",
    )
    parser.add_argument(
        "--only", default="",
        help="只跑指定步骤（逗号分隔）；--out 与退出码仅反映本次选中步骤",
    )
    args = parser.parse_args()
    selected = {item.strip() for item in args.only.split(",") if item.strip()}
    known_steps = {key for key, _, _ in STEPS}
    unknown = sorted(selected - known_steps)
    if unknown:
        print(f"unknown steps: {', '.join(unknown)}", file=sys.stderr)
        return 2
    root = Path(tempfile.mkdtemp(prefix="e2e-matrix-"))
    ws_base = args.base.replace("http://", "ws://").replace("https://", "wss://")
    out = Path(args.out)
    results: dict[str, dict] = {}
    try:
        async with httpx.AsyncClient(base_url=args.base, timeout=90) as client:
            for key, name, function in STEPS:
                if selected and key not in selected:
                    continue
                started = time.monotonic()
                print(f"[{key}] {name} ...", flush=True)
                try:
                    result = await function(client, args.base, root, ws_base)
                except Exception as exc:  # noqa: BLE001 - report per-step failure
                    result = {
                        "status": "FAIL",
                        "evidence": [],
                        "issues": [f"{type(exc).__name__}: {short(str(exc), 400)}"],
                        "tokens": 0,
                    }
                result["duration_s"] = round(time.monotonic() - started, 1)
                result["name"] = name
                results[key] = result
                print(
                    f"  -> {result['status']} {result['duration_s']}s "
                    f"tokens={result.get('tokens')} issues={result.get('issues')}",
                    flush=True,
                )
                out.write_text(json.dumps({"results": results}, ensure_ascii=False, indent=2))
        print(f"written {out}", flush=True)
        return 0 if results and all(item.get("status") == "PASS" for item in results.values()) else 1
    finally:
        if root.parent == Path(tempfile.gettempdir()) and root.name.startswith("e2e-matrix-"):
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
