from __future__ import annotations

import re
from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _function_body(source: str, name: str) -> str:
    start = source.index(f"function {name}(")
    opening = source.index("{", start)
    depth = 0
    quote = ""
    escaped = False
    i = opening
    while i < len(source):
        char = source[i]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif char in "'\"`":
            quote = char
        elif source.startswith("//", i):
            newline = source.find("\n", i)
            i = len(source) if newline < 0 else newline
        elif source.startswith("/*", i):
            closing = source.find("*/", i + 2)
            i = len(source) if closing < 0 else closing + 1
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1 : i]
        i += 1
    raise AssertionError(f"function {name} is not closed")


def _case_block(source: str, case_name: str) -> str:
    start = source.index(f'case "{case_name}":')
    rest = source[start + len(case_name) + 8 :]
    match = re.search(r'\n\s*case "', rest)
    return source[start : start + len(case_name) + 8 + (match.start() if match else len(rest))]


def test_conversation_column_and_turn_slots_follow_zcode_contract():
    app = _read("app.js")
    css = _read("zd-conversation.css")
    tokens = _read("zd-tokens.css")
    index = _read("index.html")

    assert "zd-conversation.css" in index
    for slot in ("user", "trace", "answers", "actions", "deliverables", "agents"):
        assert f'data-slot="{slot}"' in app
    assert 'data-turn-key="u' in app and 'data-turn-key="a' in app
    assert 'data-answer-id="' in app

    assert "max-width: var(--zd-content-max)" in css
    assert "padding-left: var(--zd-conversation-padding)" in css
    assert "padding-right: var(--zd-conversation-padding-mobile)" in css
    assert "--zd-content-max: 72rem" in tokens
    assert "--zd-conversation-padding-mobile: 16px" in tokens
    assert "margin: 0 0 14px" in css
    assert "#conversation > .turn.assistant-turn > .turn-slot:empty {" in css

    bubble = re.search(
        r"#conversation \.turn\.user-turn \.user-message \{(?P<body>.*?)\}",
        css,
        re.S,
    )
    assert bubble
    body = bubble.group("body")
    assert "border: 0;" in body
    assert "border-radius: var(--zd-radius-lg);" in body
    assert "background: var(--zd-user-bubble);" in body
    assert "font-size: var(--zd-text-base)" in body
    assert "max-width: 100%;" in body
    assert "padding: 12px 16px;" in body


def test_conversation_visuals_follow_zcode_source():
    """对话内容区的字阶、圆角、流式间距和过程行对齐 ZCode 源码。"""
    css = _read("zd-conversation.css")
    tokens = _read("zd-tokens.css")

    assert "--zd-user-bubble: rgba(13, 13, 13, 0.05);" in tokens
    assert "--zd-user-bubble: rgba(255, 255, 255, 0.08);" in tokens
    assert "--zd-tag: #e6e6e6;" in tokens
    assert "--zd-icon-blue: #0066dd;" in tokens
    assert "max-width: var(--zd-user-max);" in css
    assert "@media (min-width: 624px)" in css

    answer = css.split("#conversation .turn .answer {", 1)[1].split("}", 1)[0]
    assert "line-height: 1.75;" in answer
    assert "letter-spacing: 0.025em;" in answer
    heading = css.split("#conversation .answer .md-h {", 1)[1].split("}", 1)[0]
    assert "margin: 24px 0 16px;" in heading
    assert "#conversation .answer .md-h1 { font-size: var(--zd-text-xl); }" in css
    assert "#conversation .answer .md-h2 { font-size: var(--zd-text-lg); }" in css
    assert "font-weight: 500;" in css.split("#conversation .answer .md-h5", 1)[1]
    assert "font-weight: 400;" in css.split("#conversation .answer .md-h6", 1)[1]
    assert "background: color-mix(in srgb, var(--zd-tag) 50%, transparent);" in css
    assert "font-size: var(--zd-text-sm);" in css.split(
        "#conversation .answer .md-code-inline {", 1
    )[1].split("}", 1)[0]
    code_block = css.split("#conversation .answer .md-code-wrap {", 1)[1].split("}", 1)[0]
    assert "background: var(--zd-card);" in code_block
    assert "border: 1px solid var(--zd-border);" in code_block
    code_head = css.split("#conversation .answer .md-code-head {", 1)[1].split("}", 1)[0]
    assert "border-bottom: 0;" in code_head
    assert "padding: 8px 8px 0 12px;" in code_head
    assert "text-transform: none;" in css.split(
        "#conversation .answer .md-code-lang {", 1
    )[1].split("}", 1)[0]
    assert "font-size: var(--zd-text-base);" in css.split(
        "#conversation .answer pre.md-code {", 1
    )[1].split("}", 1)[0]
    assert "border-collapse: separate;" in css
    assert "border-spacing: 0;" in css
    assert "color: var(--zd-icon-blue);" in css
    assert "text-decoration: underline dotted;" in css

    flow = css.split("#conversation > .turn.assistant-turn > .turn-slot + .turn-slot", 1)[1]
    assert "margin-top: 6px;" in flow.split("}", 1)[0]
    assert (
        '#conversation > .turn.assistant-turn > .turn-slot.answers-slot.is-final-answer {'
        in css
    )
    assert "margin-top: 12px;" in css.split(
        "#conversation > .turn.assistant-turn > .turn-slot.answers-slot.is-final-answer", 1
    )[1].split("}", 1)[0]
    assert "margin-top: 4px;" in css.split(
        "#conversation > .turn.assistant-turn > .turn-slot.actions-slot", 1
    )[1].split("}", 1)[0]
    assert "actions-slot + .turn-slot" in css
    assert "margin-top: 10px;" in css.split(
        "#conversation > .turn.assistant-turn > .actions-slot + .turn-slot", 1
    )[1].split("}", 1)[0]
    assert ':has(.answer[data-stream-answer="true"])' in css
    assert ':has(.run-trace[data-trace-live="true"])' in css
    assert ':has(.active-line:not(.run-finished))' in css
    action = css.split("#conversation .zd-action {", 1)[1].split("}", 1)[0]
    assert "width: 24px;" in action
    assert "height: 24px;" in action
    hit = css.split("#conversation .zd-action::after", 1)[1].split("}", 1)[0]
    assert "inset: -8px;" in hit

    trace = css.split("#conversation .run-trace {", 1)[1].split("}", 1)[0]
    assert "margin: 0;" in trace
    assert "padding: 0;" in trace
    assert "border: 0;" in trace
    head = css.split("#conversation .trace.run-trace > .run-trace-heading {", 1)[1].split("}", 1)[0]
    assert "font-size: var(--zd-text-base);" in head
    assert "padding: 0 0 6px;" in head
    assert "border-bottom: 1px solid color-mix(in srgb, var(--zd-border) 50%, transparent);" in head
    hover = css.split("#conversation .trace.run-trace > .run-trace-heading:hover {", 1)[1].split("}", 1)[0]
    assert "background" not in hover
    assert "display: none;" in css.split("#conversation .run-trace-state .budian {", 1)[1].split("}", 1)[0]
    assert "display: none;" in css.split("#conversation .run-trace-dot {", 1)[1].split("}", 1)[0]
    assert (
        '#conversation .run-trace:not([open]) > .run-trace-heading .run-trace-overview,'
        in css
    )
    assert (
        '#conversation .run-trace:not([open]) > .run-trace-heading .run-trace-stats {'
        in css
    )
    assert "margin-left: 0;" in css.split(
        "#conversation .run-trace-chevron {", 1
    )[1].split("}", 1)[0]
    steps = css.split("#conversation .run-trace-steps {", 1)[1].split("}", 1)[0]
    assert "gap: 4px;" in steps
    assert "margin: 6px 0 0;" in steps
    assert "padding: 0;" in steps
    assert "border-left: 0;" in steps

    thinking = css.split("#conversation .thinking-toggle:hover {", 1)[1].split("}", 1)[0]
    assert "background: transparent;" in thinking
    thinking_row = css.split("#conversation .thinking-toggle,", 1)[1]
    assert "font-size: var(--zd-text-base);" in thinking_row.split("}", 1)[0]
    tool = css.split("#conversation .run-tool > summary {", 1)[1].split("}", 1)[0]
    assert "font-size: var(--zd-text-base);" in tool
    assert "background: transparent;" in tool
    tool_hover = css.split("#conversation .run-tool > summary:hover {", 1)[1].split("}", 1)[0]
    assert "background: transparent;" in tool_hover
    assert "opacity: 0;" in css.split("#conversation .thinking-chevron {", 1)[1].split("}", 1)[0]
    assert "opacity: 0;" in css.split("#conversation .run-tool > summary > svg:first-child {", 1)[1].split("}", 1)[0]
    assert ":hover .thinking-chevron" in css
    assert ":hover > svg:first-child" in css
    assert "background: color-mix(in srgb, var(--zd-surface) 40%, transparent);" in css


def test_incremental_patch_keeps_answer_roots_and_slot_signatures():
    app = _read("app.js")
    patch = _function_body(app, "patchConversation")
    answers = _function_body(app, "syncAnswersSlot")
    signature = _function_body(app, "assistantSignature")

    assert "syncSegmentNode" in patch
    assert "segmentFreshHtml" in patch
    assert "conversation.innerHTML" not in patch
    assert "insertBefore" in patch
    assert "syncTraceSlot" in _function_body(app, "syncAssistantSegment")

    assert "const byId=new Map" in answers
    assert "answerSlot.querySelector('.answer')" in answers
    assert "updateAnswerElement(answer,text)" in answers
    assert "slot.innerHTML" not in answers
    assert "message.id" in signature
    for forbidden in ("tools", "open", "cot", "streaming"):
        assert forbidden not in signature

    assert "function traceSlotSignature" in app
    assert "function answersSlotSignature" in app
    assert "segmentSyncSignature" in app
    assert "window.zdUpdateAnswerElement" in app


def test_trace_and_cot_choices_are_maps_with_user_priority():
    app = _read("app.js")
    bridge = _read("api-bridge.js")

    for marker in (
        "traceOpenChoice",
        "cotOpenChoice",
        "resolveTraceOpen",
        "resolveCotOpen",
        "function resetConversationOverrides",
        "window.zdReasoningExpanded",
    ):
        assert marker in app
    assert "cotExpandedStep" not in app
    assert "cotCollapsedSteps" not in app

    trace = _function_body(app, "resolveTraceOpen")
    assert "if(chosen)" in trace
    assert "return Boolean(chosen.open)" in trace
    assert "return Boolean(live)" in trace
    cot = _function_body(app, "resolveCotOpen")
    assert "typeof chosen==='boolean'" in cot
    assert "live&&step.active&&hasPublicReasoning(step)" in cot

    read = _function_body(app, "readTraceView")
    assert "open:" not in read and "live:" not in read
    assert "tools:new Set" in read and "scroll:new Map" in read
    assert "window.zdConversationRunStarted" in app
    assert "window.zdConversationRunStarted" in bridge
    assert "window.zdConversationResetOverrides" in app


def test_reasoning_delta_only_paints_when_expanded_and_never_schedules_per_delta():
    app = _read("app.js")
    bridge = _read("api-bridge.js")
    reasoning = _case_block(bridge, "assistant.reasoning.delta")

    assert "window.zdReasoningExpanded" in reasoning
    assert "node && step && expanded" in reasoning
    assert "node.textContent = step.reasoning" in reasoning
    assert "meta.reasoningPrompted.has(stepId)" in reasoning
    assert reasoning.count("scheduleRender(") == 1
    assert "window.zdReasoningExpanded" in app

    trace = _function_body(app, "renderRunTrace")
    assert "resolveCotOpen(step,live)" in trace
    assert "thinking-icon" in trace
    assert "icon('brain')" in trace
    assert "thinking-orb" not in app
    assert "traceOpenChoice" in trace


def test_message_tools_default_collapsed_and_thinking_auto_collapses():
    """消息里的工具卡默认折叠（运行中的 shell 也不再自动展开）；思考活跃时展开、
    active 结束后自动收起；已完成的过程默认收起。"""
    app = _read("app.js")
    assert "shellAutoShown" not in app
    trace = _function_body(app, "renderRunTrace")
    assert "autoOpen" not in trace
    assert "view?.tools.has(step.id||('tool-'+index))?'open':''" in trace
    cot = _function_body(app, "resolveCotOpen")
    assert "return Boolean(live&&step.active&&hasPublicReasoning(step))" in cot
    tr = _function_body(app, "resolveTraceOpen")
    assert "return Boolean(live)" in tr


def test_user_media_sits_above_bubble_and_empty_bubble_is_omitted():
    app = _read("app.js")
    slot = _function_body(app, "userSlotInnerHtml")

    assert "const media=userImagesMarkup(user.images);" in slot
    assert "const files=userFileReferencesMarkup(user.references);" in slot
    assert "return meta+'<div class=\"user-media\">'+media+'</div>'+(bubble?bubble:'')+files+actions;" in slot
    assert "turn-meta sr-only" in slot
    assert "title=\"'+escapeHTML(formatTurnTime(user.ts)||t('你'))" in slot
    assert 'data-do="user-image"' in app
    assert 'data-image-name="' in app
    turn_user = _function_body(app, "turnUserMarkup")
    assert "if(!text&&!hasImages&&!hasFiles)return '';" in turn_user
    assert "const hasFiles=Array.isArray(turn.user.references)" in turn_user
    assert "hasImages=Array.isArray(turn.user.images)" in _function_body(app, "turnUserMarkup")


def test_markdown_images_are_protocol_restricted_lazy_and_open_lightbox():
    app = _read("app.js")
    inline = _function_body(app, "mdInline")
    safe = _function_body(app, "mdSafeImageUrl")

    assert "/^https?:\\/\\//i.test(value)" in safe
    assert "/^\\/api\\/files(?:\\?|$)/.test(value)" in safe
    assert "javascript:" not in safe
    assert "data-do=\"user-image\"" in inline
    assert 'loading="lazy"' in inline
    assert 'decoding="async"' in inline
    assert "window.zdUpdateAnswerContent" in app
    assert "window.answerInnerHTML" in app


def test_lightbox_has_escape_backdrop_error_scroll_lock_focus_trap_and_restore():
    app = _read("app.js")
    bridge = _read("api-bridge.js")
    ensure = _function_body(app, "ensureImageLightbox")
    close = _function_body(app, "closeImageLightbox")
    open_fn = app[app.index("window.zdOpenImage=function") : app.index("function copyTurnText")]

    assert "aria-modal" in ensure and "role','dialog'" in ensure
    assert "image-lightbox-error" in ensure
    assert "img.addEventListener('error'" in ensure
    assert "Escape" in open_fn and "Tab" in open_fn and "shiftKey" in open_fn
    assert "lastFocus" in open_fn
    assert "body.classList.add('image-lightbox-open')" in open_fn
    assert "body.classList.remove('image-lightbox-open')" in close
    assert "last.focus" in close
    assert "event.target===overlay" in ensure
    assert "window.zdOpenImage=function(source,name)" in app
    assert "bridge.ready" not in app
    assert "showImageLightbox" not in bridge
    assert '[data-do="user-image"]' not in bridge


def test_shared_copy_helper_is_used_by_code_answer_and_user_actions():
    app = _read("app.js")
    helper = _function_body(app, "zdCopyText")
    i18n = _read("i18n.js")

    assert "navigator.clipboard" in helper
    assert "document.execCommand('copy')" in helper
    assert "window.zdCopyText=zdCopyText" in app
    assert "case 'copy-user':" in app and "case 'copy-answer':" in app
    assert "data-copy-turn=\"" in app or "data-copy-turn='" in app
    assert "el?.dataset.copyTurn??value" in app
    assert "actionsSlotHtml(turn.userIndex,t('复制回答'))" in app
    assert "actionsSlotHtml(payload.first.index" not in app
    assert "actionsSlotHtml(turn.assistants[0].index" not in app
    assert "zdCopyText(code).then" in app
    assert "aria-live=\"polite\"" in app
    assert "setCopyActionState" in app
    for key in ("复制回答", "预览图片 {name}", "关闭图片预览", "图片加载失败"):
        assert f'"{key}"' in i18n


def test_streaming_cursor_orb_and_legacy_state_are_gone():
    app = _read("app.js")
    bridge = _read("api-bridge.js")
    css = _read("zd-conversation.css")

    for source in (app, bridge, css):
        assert "streaming-answer" not in source
        assert "thinking-orb" not in source
        assert "justFinished" not in source
    # ZCode 运行态只用文案扫光与新内容入场，不再有旋转光标/球；降级时强制静止。
    assert css.count("@keyframes") == 2
    assert "@keyframes zd-conversation-enter" in css
    assert "@keyframes zd-conversation-shimmer" in css
    assert "animation: zd-conversation-shimmer" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "animation: none" in css


def test_new_css_is_scoped_uses_only_zcode_variables_and_no_important():
    css = _read("zd-conversation.css")
    variables = set(re.findall(r"var\((--[a-zA-Z0-9-]+)\)", css))

    assert variables
    assert all(name.startswith("--zd-") for name in variables)
    assert "!important" not in css
    for legacy, field in (("--ink", "color"), ("--muted", "color"), ("--line", "border")):
        assert legacy not in css, f"legacy token {legacy} leaked into {field} styles"
    assert "#conversation" in css
    assert "#imageLightbox" in css
    assert "max-height: 240px" in css
    assert "white-space: pre-wrap" in css
    assert "overflow-x: auto" in css


def test_process_segments_split_when_assistant_text_starts():
    """一个回合按 assistant 正文切成多个过程段：过程被正文截断，之后另起新过程。"""
    app = _read("app.js")
    flow = _function_body(app, "assistantFlowState")

    assert "const hasText=Boolean(String(message.text??''));" in flow
    assert "if(!hasText){pushSteps(steps,entry);continue;}" in flow
    # ZCode 的 render-unit 边界会过滤空 reasoning 行（isVisibleAssistantWorkRow），
    # live 由 run.status 创建的占位思考不能在回放时凭空消失。
    assert ".filter(step=>!(step&&step.type==='thinking'&&!hasPublicReasoning(step)))" in flow
    # 同一消息内：思考在正文前、工具调用在正文后；新数据以 afterText 为准。
    assert "typeof step.afterText==='boolean'?step.afterText:Boolean(step&&step.type==='tool')" in flow
    assert "if(pre.length)pushSteps(pre,entry);" in flow
    assert "current=null;" in flow
    assert "blocks.push({kind:'answer',key:'answer:'+id,id,entry});" in flow
    assert "if(post.length)pushSteps(post,entry);" in flow
    # 过程段 key 由首步骤 id 决定，流式追加/跨消息合并时节点与用户开合选择保持稳定。
    assert "const traceKey='seg:'+firstId;" in flow
    # 只有最后一个过程块是进行中的；被正文截断的过程视为已完成，自动收起。
    assert "const live=turnLive&&i===blocks.length-1;" in flow
    assert "const runStatus=live?'running':(turnLive?'completed':(last.message.runStatus||''));" in flow

    trace = _function_body(app, "traceBlockHtml")
    answer_block = _function_body(app, "answerBlockHtml")
    assert 'class="turn-slot trace-slot" data-slot="trace"' in trace
    assert "renderRunTrace(block.payload,block.payload.key,block.live)" in trace
    assert 'class="turn-slot answers-slot' in answer_block
    assert "is-final-answer" in answer_block
    assert "answerSlotHtml(entry)" in answer_block
    assert 'data-flow-key="' in trace and "escapeHTML(block.key)" in trace
    assert 'data-flow-key="answer:' in answer_block
    assert "key:'trace:'+traceKey" in flow

    markup = _function_body(app, "turnAssistantMarkup")
    assert "assistantFlowHtml(state)" in markup
    # 每段仍是 details.run-trace，并保留 actions/deliverables/agents 槽位。
    assert 'class="turn assistant-turn"' in markup
    for slot in ("actions", "deliverables", "agents"):
        assert f'data-slot="{slot}"' in markup
    assert "const trace=payload.tools.length?" not in markup

    signature = app.split("function traceSlotSignature", 1)[1].split("\n}", 1)[0]
    assert "resolveTraceOpen(payload.key" in signature
    assert ".join('~~')" in signature


def test_bridge_marks_step_position_relative_to_assistant_text():
    """桥接层记录步骤在正文前/后，流式与历史回放都能复现同一分段。"""
    bridge = _read("api-bridge.js")
    upsert = _function_body(bridge, "upsertCallStep")
    start = _function_body(bridge, "startThinking")
    message_case = _case_block(bridge, "assistant.message")
    changed_case = _case_block(bridge, "file.changed")

    assert "Boolean(message && message.text)" in upsert
    assert "afterText: Boolean(message && message.text)" in start
    assert "typeof afterText === \"boolean\" ? afterText : Boolean(message && message.text)" in upsert
    assert "thought.afterText = Boolean(data.reasoning_after_text);" in message_case
    assert 'thought.afterText = false;' not in message_case
    # 历史回放重建的思考步骤仍以既有契约形态创建。
    assert 'thought = { type: "thinking", id: stepId, seconds: null, active: false };' in message_case
    assert "afterText: Boolean(message.text)" in changed_case
    # 工具也按运行时记录的相对正文位置重建，支持同消息内工具在前/在后及并行调用。
    assert "typeof data.tool_calls_after_text[index] === \"boolean\"" in message_case
    assert "data.tool_calls.forEach((call, index) => {" in message_case
    assert "Array.isArray(data.tool_calls_after_text)" in message_case

    delta = _case_block(bridge, "assistant.reasoning.delta")
    assert "if (!step.reasoning && message.text) step.afterText = true;" in delta


def test_segmented_flow_sync_keeps_answer_identity_and_trace_overrides():
    """分段只补齐/重排流程块，不重建 answer 根节点；过程开合覆盖仍由 traceOpenChoice 驱动。"""
    app = _read("app.js")
    answers = _function_body(app, "syncAnswersSlot")
    sync = _function_body(app, "syncAssistantSegment")
    order = _function_body(app, "syncAssistantFlowOrder")

    assert "const existing=" in answers
    assert "const byId=new Map" in answers
    assert "answerSlot.querySelector('.answer')" in answers
    assert "updateAnswerElement(answer,text)" in answers
    assert "node.appendChild(block)" in answers
    assert "slot.innerHTML" not in answers
    assert "message.id" in answers
    assert "syncTraceSlot(node,turn)" in sync
    assert "syncAnswersSlot(node,turn)" in sync
    assert "syncAssistantFlowOrder(node,turn)" in sync
    assert "child.dataset.flowKey" in order
    assert "insertBefore" in order
    assert "traceOpenChoice.set(trace.dataset.traceKey,{open:!trace.open,runId:trace.dataset.runId||''});" in app


def test_new_model_and_tool_content_enters_once_and_respects_reduced_motion():
    app = _read("app.js")
    css = _read("zd-conversation.css")

    enter = css.split("@keyframes zd-conversation-enter {", 1)[1].split("\n}\n", 1)[0]
    assert "opacity: 0;" in enter
    assert "transform: translateY(4px);" in enter
    assert "scale(" not in enter
    assert "animation: zd-conversation-enter 190ms cubic-bezier(0.22, 1, 0.36, 1) both;" in css
    assert "#conversation .run-tool.is-enter," in css
    assert "#conversation .thinking-step.is-enter" in css
    reduced = css.split("@media (prefers-reduced-motion: reduce) {", 1)[1].split("}", 1)[0]
    assert "#conversation .is-enter" in reduced and "animation: none" in reduced

    allowed = _function_body(app, "enterMotionAllowed")
    assert "replaying" in allowed and "prefers-reduced-motion: reduce" in allowed
    entering = _function_body(app, "markEntering")
    assert "ENTER_ANIMATION_CLASS" in entering and "ENTER_ANIMATION_CLEANUP_MS" in entering
    update = _function_body(app, "updateAnswerElement")
    assert "const freshNodes=[];" in update
    assert "if(!old)freshNodes.push(next);" in update
    assert "for(const node of freshNodes)markEntering(node);" in update
    trace = _function_body(app, "syncTraceSlot")
    assert "previousIds" in trace
    assert "markTraceEntering(wrapper,previousIds)" in trace
    answers = _function_body(app, "syncAnswersSlot")
    assert "markAnswerEntering(block.querySelector('.answer'));" in answers
    patch = _function_body(app, "patchConversation")
    assert "if(segment.kind==='assistant')markAssistantEntering(fresh);" in patch
    earlier = _function_body(app, "loadEarlierFeed")
    assert "enterMotionSuppressed=true;" in earlier
    assert "enterMotionSuppressed=false;" in earlier
    assert "data-enter-id" in _function_body(app, "renderRunTrace")
