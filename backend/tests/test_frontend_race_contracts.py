"""前端竞态路径的源码契约（2026-12-14 审查后固化的四处行为）。

这些行为发生在「运行中导航」「队列撤回 / 插话」「弱网重发」这类难以在
测试里稳定复现的时序上，所以锁住源码里的关键判定，防止回归：

1. 运行中切会话：只拦「别的」会话，必须放行正在运行的那个；
   否则从首页（home 不拦）出去就再也回不来，只能按发送键取消运行。
2. 队列撤回 / 插话按队列 id 定位，不再按文本匹配（重复文本会撤错）。
3. 本地 splice 队列时同步 splice 权威 id 数组，索引才不会错位。
4. 弱网错误分支若判断请求可能已到后端，必须保留 pending 记录，
   否则 user.message 回执找不到对账对象，同一条用户消息会被再 push 一次。
"""

from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_switching_back_to_running_session_is_allowed():
    app = _read("app.js")
    assert "case 'session': if(busy&&value!==active){toast(t('请先停止当前运行，再切换会话'));break;}" in app


def test_queue_withdraw_targets_queue_id_not_text():
    bridge = _read("api-bridge.js")
    # 撤回入口把 id 传下去
    assert "withdrawQueued(sid, queueId, text)" in bridge
    # 有 id 就直接按 id 删；只有拿不到 id 时才退回文本匹配
    assert "let id = queueId;" in bridge
    assert "if (!id) {" in bridge


def test_local_queue_splice_keeps_authoritative_ids_in_sync():
    bridge = _read("api-bridge.js")
    assert "bridge.queueIds.splice(index, 1)" in bridge


def test_network_error_keeps_pending_when_run_may_be_alive():
    bridge = _read("api-bridge.js")
    # pending 清理必须落在「没有活跃 run」的分支里
    alive = bridge.index('say(t("网络中断，运行仍在继续"));')
    cleanup = bridge.index("removePendingByMsg(msg);", bridge.index("} catch (e) {", bridge.index("let result;")))
    assert cleanup > alive, "网络错误分支提前删了 pending，会造成用户消息重复"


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
    # 回滚必须发生在 catch 里，而不是正常路径
    tail = bridge[bridge.index('warn("event " + type, e);') - 200 :]
    assert "meta.lastSeq = prevSeq;" in tail


def test_replay_backfill_render_batching():
    """回填合批：12k 事件实测 20s 阻塞 → 16s，靠的是 after=0 期间拉长渲染间隔。"""
    bridge = _read("api-bridge.js")
    assert "bridge.replaying" in bridge
    assert "Math.max(wait, 140)" in bridge, "回填期间必须放大渲染间隔"
    assert 'payload.type === "replay.completed"' in bridge, "收到回填结束要立即补渲染"
    assert "replayIdleTimer" in bridge, "小会话没有 replay.completed，需要静默判定"


def test_reasoning_replay_rebuilds_thinking_step():
    """刷新后历史只有 assistant.message.reasoning，没有 reasoning.delta。

    若只在已存在 think- 步骤时才挂正文，思考行会永远消失、无法展开；
    回放必须按 message_id + step 重建步骤。
    """
    bridge = _read("api-bridge.js")
    assert "let thought = message.tools.find(item => item && item.id === stepId);" in bridge
    assert 'thought = { type: "thinking", id: stepId, seconds: null, active: false };' in bridge
    assert "thought.reasoning = thought.reasoning || data.reasoning;" in bridge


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


def test_stale_transient_after_replayed_terminal_cannot_resurrect_busy():
    """P0：终端事件之后补发的旧 transient（assistant.delta / run.status）不能把 busy 点亮。

    WS 重连回放时，回放期间排队的 transient 没有 seq，旧实现会在已回放的
    run.completed 之后把它转发给前端；前端 assistant.delta 又 setBusy(true)，
    而不会再有第二个终态事件，页面就永久卡在“运行中”。
    """
    bridge = _read("api-bridge.js")
    assert (
        'if (event.transient && typeof event.anchor_seq === "number" && event.anchor_seq < meta.lastSeq) return;'
        in bridge
    ), "前端必须丢弃落后于已处理序号（anchor_seq）的旧 transient"
    assert "terminalEpoch: 0," in bridge
    assert bridge.count("meta.terminalEpoch += 1;") >= 3, "四个终态路径都应推进终态代次"


def test_late_202_409_receipts_cannot_rearm_busy_after_terminal():
    """发送请求在途期间 run 已终态时，迟到的 202/409 不能再次 setBusy(true)。"""
    bridge = _read("api-bridge.js")
    assert "const requestTerminalEpoch = meta.terminalEpoch;" in bridge
    guard = "if (isVisibleSession(sid) && meta.terminalEpoch === requestTerminalEpoch) setBusy(true);"
    assert bridge.count(guard) == 2, "202 与 409 两个分支都必须比对终态代次"


def test_cancel_ack_for_terminal_run_clears_stuck_busy():
    """取消请求返回“run 已终态”时，若终态事件丢失，必须按回执清 busy。

    反馈 P0 里用户正是按停止键也无法退出运行中（旧实现只提示“已请求停止运行”）。
    """
    bridge = _read("api-bridge.js")
    assert "const finishEnded = () => {" in bridge
    assert "if (meta.activeRunId !== runId) return;" in bridge, "期间已有新 run 时不能误清"
    assert (
        'payload.cancelled === false && ["completed", "failed", "cancelled", "interrupted"].includes(status)'
        in bridge
    )
