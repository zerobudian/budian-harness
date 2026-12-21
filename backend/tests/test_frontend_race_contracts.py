"""前端竞态与渲染契约中仍需锁定的内部不变量。

运行中切回会话、按 id 撤回队列、队列索引同步、弱网保留 pending、旧 transient
与迟到回执、停止回执、思考回放重建都已改为真实行为测试，见
test_phase3_node.py 的 Node VM 场景。这里只保留难以稳定复现或属于渲染性能、
可访问性、局部补丁签名的源码契约：

- 事件处理异常时回滚 lastSeq，避免事件永久丢失；
- live region 的可访问性标记与“只播报新事件”的新鲜度判断；
- 回填期间渲染合批的定时策略（性能约束）；
- 过程/思考展开选择进入槽位签名，局部补丁不能复用旧节点。
"""

from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_read_screen_announcement_skips_replayed_history():
    html = _read("index.html")
    bridge = _read("api-bridge.js")
    # 视觉隐藏的 live region，且不占布局（sr-only 由 ui.css 提供）
    assert 'id="liveNote"' in html and 'aria-live="polite"' in html
    assert "sr-only" in (DIST / "ui.css").read_text(encoding="utf-8")
    # 只有「刚刚发生」的事件才播报：靠 created_at 判断，而不是建连时长
    assert "function isFreshEvent(event)" in bridge
    assert 'else if (isFreshEvent(event)) announce(t("回复已完成"));' in bridge


def test_failed_event_rolls_back_last_seq():
    bridge = _read("api-bridge.js")
    assert "const prevSeq = meta.lastSeq;" in bridge
    assert "meta.lastSeq = prevSeq;" in bridge
    # 回滚必须发生在捕获事件处理异常的 catch 块内部，而不是任意后续位置
    warn_at = bridge.index('warn("event " + type, e);')
    catch_at = bridge.rfind("catch", 0, warn_at)
    assert catch_at != -1, "warning must live in a catch block"
    open_brace = bridge.index("{", catch_at)
    depth = 0
    end = None
    for index in range(open_brace, len(bridge)):
        char = bridge[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    assert end is not None
    block = bridge[open_brace:end + 1]
    assert 'warn("event " + type, e);' in block
    assert "meta.lastSeq = prevSeq;" in block


def test_replay_backfill_render_batching():
    """回填合批：12k 事件实测 20s 阻塞 → 16s，靠的是 after=0 期间拉长渲染间隔。"""
    bridge = _read("api-bridge.js")
    assert "bridge.replaying" in bridge
    assert "Math.max(wait, 140)" in bridge, "回填期间必须放大渲染间隔"
    assert 'payload.type === "replay.completed"' in bridge, "收到回填结束要立即补渲染"
    assert "replayIdleTimer" in bridge, "小会话没有 replay.completed，需要静默判定"


def test_completed_trace_defaults_closed_and_choices_survive_slot_signatures():
    """ZCode 式分段：已完成过程默认收起；用户选择按 trace/思考步保存，且进入槽位签名。

    旧实现用全局 cotExpandedStep/cotCollapsedSteps 驱动整段 renderFeed()；
    现在选择存入 traceOpenChoice/cotOpenChoice，traceSlotSignature 与
    traceStepFingerprint 必须感知它们，否则局部补丁会复用旧节点，表现为点了没反应。
    """
    app = _read("app.js")
    assert "cotExpandedStep" not in app
    assert "cotCollapsedSteps" not in app
    for marker in (
        "const traceOpenChoice=new Map();",
        "const cotOpenChoice=new Map();",
        "function resolveTraceOpen",
        "function resolveCotOpen",
        "function traceSlotSignature",
    ):
        assert marker in app, marker

    trace = app.split("function resolveTraceOpen", 1)[1].split("\n}", 1)[0]
    assert "if(chosen)" in trace
    assert "return Boolean(chosen.open)" in trace
    assert "return Boolean(live)" in trace
    cot = app.split("function resolveCotOpen", 1)[1].split("\n}", 1)[0]
    assert "cotOpenChoice.get(step.id)" in cot
    assert "typeof chosen==='boolean'" in cot
    assert "return Boolean(live&&step.active&&hasPublicReasoning(step))" in cot

    fingerprint = app.split("function traceStepFingerprint", 1)[1].split("\n}", 1)[0]
    assert "resolveCotOpen(step,live)" in fingerprint
    signature = app.split("function traceSlotSignature", 1)[1].split("\n}", 1)[0]
    assert "resolveTraceOpen(payload.key" in signature

    # 仅消息身份进 assistantSignature；工具/思考过程变化由各槽位签名处理。
    answers = app.split("function assistantSignature", 1)[1].split("\n}", 1)[0]
    for forbidden in ("tools", "open", "cot", "streaming"):
        assert forbidden not in answers

    assert "traceOpenChoice.set(trace.dataset.traceKey,{open:!trace.open,runId:trace.dataset.runId||''});" in app
    assert "cotOpenChoice.set(value,!open);" in app
