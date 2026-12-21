from __future__ import annotations

import re
from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _rule_selectors(css: str) -> list[str]:
    """Return selectors of ordinary rules, including rules nested in media blocks."""
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors: list[str] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        header = match.group(1).strip()
        if not header or header.startswith("@"):
            continue
        if re.fullmatch(r"(?:from|to|\d+(?:\.\d+)?%)", header):
            continue
        for part in re.split(r",(?![^(]*\))", header):
            part = part.strip()
            if part and not part.startswith("@"):
                selectors.append(part)
    return selectors


def _block(css: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^{}]*)\}", css)
    assert match, f"missing CSS rule: {selector}"
    return match.group(1)


def test_composer_breaks_out_to_1152_in_chat_and_672_in_draft():
    css = _read("zd-composer.css")
    tokens = _read("zd-tokens.css")
    assert "--zd-content-max: 72rem;" in tokens
    assert "--zd-draft-max: 42rem;" in tokens
    assert "#app.chat-mode .composer-inner { max-width: var(--zd-content-max); }" in css
    assert "#app.home-mode .composer-inner { max-width: var(--zd-draft-max); }" in css
    home_area = _block(css, "#app.home-mode .composer-area")
    assert "margin: 0 auto;" in home_area
    assert "padding: 0 var(--zd-conversation-padding);" in home_area
    assert "margin-bottom" not in home_area
    assert ".home-mode .stage" not in css
    assert "#app .composer-inner" in css and "max-width: var(--zd-content-max);" in _block(css, "#app .composer-inner")


def test_composer_shell_uses_zcode_input_border_radius_and_quiet_focus():
    css = _read("zd-composer.css")
    tokens = _read("zd-tokens.css")
    shell = _block(css, "#app .composer")
    assert "border: 0.5px solid var(--zd-input-border);" in shell
    assert "border-radius: var(--zd-radius-xl);" in shell
    assert "background: var(--zd-input);" in shell
    assert "box-shadow: var(--zd-shadow-composer);" in shell
    assert "gap: 12px;" in shell and "padding: 12px;" in shell
    assert "--zd-radius-xl: 16px;" in tokens
    focus = _block(css, "#app .composer:focus-within")
    assert "border-color: var(--zd-input-border-focused);" in focus
    assert "background: var(--zd-input-focused);" in focus
    assert "--zd-input-border-focused: rgba(13, 13, 13, 0.15);" in tokens
    assert "0 0 0" not in focus and "3px" not in focus
    prompt = _block(css, "#app .composer #prompt")
    assert "min-height: 40px;" in prompt and "max-height: 160px;" in prompt
    assert "border: 0;" in prompt and "background: transparent;" in prompt
    assert "overflow-y: auto;" in prompt
    assert "font-size: var(--zd-text-base);" in prompt
    assert "--zd-text-base: 14px;" in tokens
    mobile = css[css.index("@media (max-width: 650px)"):]
    assert "font-size: var(--zd-text-lg);" in mobile
    assert "--zd-text-lg: 16px;" in tokens
    assert "min-height: 40px;" in mobile
    assert "#app .composer { gap: 12px; padding: 12px; }" in mobile


def test_toolbar_keeps_28px_controls_28px_brand_send_and_44px_hit_areas():
    css = _read("zd-composer.css")
    attach = _block(css, '#app .composer-toolbar [data-do="attach"]')
    assert "width: 28px;" in attach and "height: 28px;" in attach
    assert "border-radius: var(--zd-radius-sm);" in attach
    permission = _block(css, "#app .composer-toolbar #permission")
    assert "height: 28px;" in permission
    context = _block(css, "#app .composer-toolbar #context")
    assert "width: 28px;" in context and "height: 28px;" in context
    model_control = _block(css, "#app .composer-toolbar #modelControl")
    assert "height: 28px;" in model_control
    assert "border-radius: var(--zd-radius-xs);" in model_control
    assert "--zd-radius-xs: 6px;" in _read("zd-tokens.css")
    send = _block(css, "#app .composer-toolbar #send")
    assert "flex: 0 0 28px;" in send and "width: 28px;" in send and "height: 28px;" in send
    assert "background: var(--zd-brand);" in send and "color: var(--zd-brand-foreground);" in send
    assert "inset: -8px;" in css
    assert "#app .composer-toolbar button { font-family: inherit; cursor: pointer; }" in css
    assert "flex-wrap: nowrap;" in _block(css, "#app .composer-toolbar")
    assert "gap: 4px;" in _block(css, "#app .composer-toolbar .tools")
    assert "gap: 6px;" in _block(css, "#app .composer-toolbar .tools + .tools")
    for match in re.finditer(r"#app \.composer-toolbar[^{]*\{([^{}]*)\}", css):
        assert "44px" not in match.group(1), "composer toolbar must not inherit the 44px override"
    assert "!important" not in css
    narrow = css[css.index("@media (max-width: 359px)"):]
    assert "#app .composer-toolbar #permission .tool-label" in narrow
    assert "#app .composer-toolbar #permission > svg:last-child" in narrow
    app = _read("app.js")
    assert "aria-label',permissionLabel" in app
    assert "$('permission').title=permissionLabel;" in app


def test_model_popover_is_288_with_a_full_height_model_list():
    css = _read("zd-composer.css")
    old_css = _read("model-picker.css")
    tokens = _read("zd-tokens.css")
    popover = _block(css, "#popover.model-popover")
    assert "width: 288px;" in popover
    assert "padding: 4px;" in popover
    assert "border-radius: var(--zd-radius-sm);" in popover
    assert "background: var(--zd-menu);" in popover
    assert "--zd-menu: #ffffff;" in tokens and "--zd-menu-hover: #f0f0f0;" in tokens
    assert "--zd-menu: #2b2b2b;" in tokens and "--zd-menu-hover: #363636;" in tokens
    assert "--zd-input-focused: #2b2b2b;" in tokens
    provider = _block(css, "#popover.model-popover .picker-provider")
    assert "min-height: 32px;" in provider
    models = _block(css, "#popover.model-popover .picker-models")
    assert "overflow-y" not in models
    model_list = _block(css, "#popover.model-popover .picker-model-list")
    assert "min-height: 0;" in model_list and "max-height: none;" in model_list
    assert "overflow-y: visible;" in model_list
    assert "max-height: 160px;" not in model_list
    model_row = _block(css, "#popover.model-popover .picker-model")
    assert "min-height: 32px;" in model_row
    assert "white-space: normal;" in _block(css, "#popover.model-popover .picker-model > span:first-child")
    assert "overflow-wrap: anywhere;" in _block(css, "#popover.model-popover .picker-model > span:first-child")
    assert "grid-template-columns" not in css
    assert ".model-popover { width:360px; }" not in old_css
    assert ".model-popover { width:min(270px" not in old_css
    picker = _read("model-picker.js")
    assert "fitName" not in picker
    app = _read("app.js")
    assert "'minimax-m4':'MiniMax M4'" in app and "'glm-5.4':'GLM-5.4'" in app
    assert "m.enabled===false" in picker
    assert "'glm-5.4':{context:1048576" in app and "enabled:false" in app


def test_attachment_and_mention_menus_are_compact_menu_surfaces():
    css = _read("zd-composer.css")
    app = _read("app.js")
    panel = _block(css, "#app .composer > .suggestions")
    assert "width: 288px;" in panel
    assert "max-height: min(240px, 40dvh);" in panel
    assert "background: var(--zd-menu);" in panel
    plus = _block(css, '#app .composer > .suggestions[data-mode="plus"]')
    assert "width: 264px;" in plus
    assert "max-height: min(220px, 36dvh);" in plus
    option = _block(css, "#app .reference-option")
    assert "min-height: 30px;" in option
    assert "font-size: var(--zd-text-base);" in option
    assert "background: var(--zd-menu-hover);" in _block(css, "#app .reference-option:hover,\n#app .reference-option:focus-visible")
    assert "panel.dataset.mode='plus';renderReferenceSuggestions('',false);" in app
    assert "const plusMode=$('suggestions').dataset.mode==='plus';" in app
    assert "icon('paperclip')" in app
    assert "'添加':'Add'" in app or '添加本地文件' in app


def test_quota_always_has_three_vertical_rows_and_no_old_grid():
    css = _read("zd-composer.css")
    old_css = _read("model-picker.css")
    picker = _read("model-picker.js")
    assert "const windows=[['rolling',t('5h 窗口')],['weekly',t('周额度')],['monthly',t('月额度')]];" in picker
    assert "hasUsage?windows.map" not in picker
    assert "const rows=windows.map" in picker
    assert "percent===null?'—':percent+'%'" in picker
    assert "quota-reset" in picker and "meter?.resetsAt?formatQuotaReset(meter.resetsAt):'—'" in picker
    quota = _block(css, "#popover.model-popover .quota-row")
    assert "display: flex;" in quota and "flex-direction: column;" in quota
    assert "grid-template-columns" not in quota
    assert "padding: 5px 0;" in quota and "gap: 3px;" in quota
    assert "height: 6px;" in _block(css, "#popover.model-popover .quota-bar")
    assert "font-size: var(--zd-text-sm);" in _block(css, "#popover.model-popover .quota-name")
    assert "font-variant-numeric: tabular-nums;" in quota
    assert "font-size: 11px;" in _block(css, "#popover.model-popover .quota-reset")
    # Reset time shares the label/percent line so the three rows stay compact.
    assert '<span class="quota-head"><span class="quota-name">' in picker
    assert '<span class="quota-reset">' in picker and '<span class="quota-percent">' in picker
    head = _block(css, "#popover.model-popover .quota-head")
    assert "justify-content: space-between;" not in head
    assert "min-height: 24px;" in _block(css, "#popover.model-popover .quota-footer")
    assert re.search(r"quota-row[^{]*\{[^}]*grid-template-columns", old_css) is None
    assert "grid-template-columns:89px" not in old_css
    assert "grid-template-columns:76px 41px" not in old_css
    assert "quota-refresh" in picker and "button('picker-quota-refresh'" in picker
    assert "goQuotaKey()" in picker and "quotaCache" in picker


def test_slider_uses_zcode_24px_track_and_28px_thumb_and_keeps_accessibility():
    css = _read("zd-composer.css")
    old_css = _read("model-picker.css")
    picker = _read("model-picker.js")
    slider = _block(css, "#popover.model-popover .thinking-slider")
    assert "--thumb: 28px;" in slider
    track = _block(css, "#popover.model-popover .thinking-track")
    assert "height: 24px;" in track
    assert "width: 28px;" in _block(css, "#popover.model-popover .thinking-thumb")
    assert "--thumb:28px" in old_css and "--thumb:30px" not in old_css
    assert "height:32px" in _block(old_css, ".thinking-track")
    assert 'aria-valuetext="' in picker
    assert 'id="effortRange"' in picker
    assert "(efforts.length===1?'disabled':'')" in picker
    assert "['ArrowLeft','ArrowDown','ArrowRight','ArrowUp','Home','End']" in picker
    assert "updatePickerEffort(event.target.value,true)" in picker
    assert "prefers-reduced-motion" in css and "prefers-reduced-motion" in old_css
    # Particles are back: meteor markup and visible comet/spark animations.
    assert '<div class="thinking-particles" aria-hidden="true">' in picker
    assert "effortParticleMarkup(sparkCount)" in picker
    assert ".thinking-particles { display: none; }" not in css
    assert "#popover.model-popover .thinking-slider .thinking-particles" in css
    assert "animation: thinking-rocket" in css and "animation: thinking-spark" in css
    assert "#popover.model-popover .thinking-slider .thinking-particles [hidden] { display: none; }" in css
    assert ".thinking-stops em { display: none; }" in css
    fill = css.split("#popover.model-popover .thinking-fill,", 1)[1].split("}", 1)[0]
    assert "linear-gradient(100deg," in fill
    assert "var(--fill-a, #3479e3)" in fill
    assert "var(--fill-b, #5f93ee) 58%" in fill
    assert "var(--fill-c, #7aa8f2)" in fill
    assert "var(--zd-success)" not in fill


def test_mobile_uses_the_same_compact_anchored_model_popover():
    app = _read("app.js")
    css = _read("zd-composer.css")
    assert "function modelSheetRequested()" not in app
    assert "model-sheet" not in css
    assert "$('popover').classList.toggle('model-popover'" in app
    assert "composerHost.closest('.composer-inner')" in app
    assert "const composerMenu=" in app and "anchor.id==='context'" in app
    assert "pop.style.bottom=(container.height+6)+'px';" not in app
    # The touch picker keeps the ZCode 288px menu and lets all models show.
    assert "width: 288px;" in _block(css, "#popover.model-popover")
    assert "max-height: none;" in _block(css, "#popover.model-popover .picker-model-list")
    assert "max-width: calc(100vw - 24px);" in _block(css, "#popover.model-popover")
    assert "@media (max-width: 650px), (hover: none) and (pointer: coarse)" in css
    picker = _read("model-picker.js")
    assert "class=\"picker-grip\"" in picker and "class=\"picker-body\"" in picker
    assert "class=\"picker-model-list\"" in picker and "class=\"picker-head\"" in picker
    assert "event.key==='Escape'" in picker and "$('modelControl').focus()" in picker


def test_attachment_rendering_has_object_url_states_retry_and_lightbox_data():
    app = _read("app.js")
    bridge = _read("api-bridge.js")
    css = _read("zd-composer.css")
    references = app[app.index("function renderReferences"):]
    references = references[:references.index("document.addEventListener('approval-demo'")]
    assert 'class="chip"' not in app
    for marker in (
        "ref-chip",
        "ref-image",
        "attachment-preview",
        "attachment-spinner",
        "attachment-retry",
        'data-do="user-image"',
        'data-do="retry-ref"',
        "aria-busy=\"true\"",
        "预览图片 {name}",
        "上传失败",
    ):
        assert marker in references
    assert "URL.revokeObjectURL" in app
    # 共享灯箱由 app.js 的公共 helper 提供，但不在 references 渲染器里自建一套。
    assert "showImageLightbox" not in references
    assert "window.zdOpenImage" not in references
    assert "window.zdOpenImage=function" in app
    assert "beginAttachmentUpload" in bridge
    assert "URL.createObjectURL(file)" in bridge
    assert "item.objectUrl" in bridge and "item.retry" in bridge and "item.file" in bridge
    assert "item.state = \"uploading\"" in bridge
    assert "item.state = \"error\"" in bridge and "item.state = \"ready\"" in bridge
    assert "URL.revokeObjectURL(item.objectUrl)" in bridge
    assert "await Promise.all(files.map(item => item.promise))" in bridge
    image = _block(css, "#app .ref-image")
    assert "width: 48px;" in image and "height: 48px;" in image
    assert "border-radius: var(--zd-radius-md);" in image
    assert "--zd-radius-md: 10px;" in _read("zd-tokens.css")
    assert "#app .ref-image.is-error { border-color: var(--zd-destructive); }" in css
    assert "width: 24px;" in _block(css, "#app .ref-remove")
    assert "width: 18px;" in _block(css, "#app .ref-remove::before")
    chip = _block(css, "#app .ref-chip")
    assert "height: 30px;" in chip
    assert "data-do=\"user-image\"" in references and "const ready=state==='ready'&&ref.path;" in references
    assert "const item = { name: file.name" in bridge and "objectUrl: null" in bridge


def test_i18n_attachment_keys_have_english_copy():
    i18n = _read("i18n.js")
    pairs = {
        "上传中": "Uploading",
        "上传失败": "Upload failed",
        "附件上传失败": "Attachment upload failed",
        "重试": "Retry",
        "移除 {name}": "Remove {name}",
        "预览图片 {name}": "Preview image {name}",
        "图片附件": "Image attachments",
    }
    for zh, en in pairs.items():
        assert f'"{zh}": "{en}"' in i18n


def test_new_css_is_strictly_scoped_and_old_composer_rules_are_gone():
    css = _read("zd-composer.css")
    old_css = _read("model-picker.css")
    selectors = _rule_selectors(css)
    assert selectors
    for selector in selectors:
        assert selector.startswith(("#app", "#popover.model-popover", "#popover.composer-popover")), selector
        for banned in (".settings-page", ".usage-page", ".onboarding", "#onboarding", ".icon-btn", ".text-btn", ".primary", ".field"):
            assert banned not in selector, f"unscoped selector leaks frozen UI: {selector}"
    for banned in (".settings-page", ".usage-page", ".onboarding", "#onboarding"):
        assert banned not in css
    assert "!important" not in css
    old_selectors = _rule_selectors(old_css)
    owned = re.compile(r"\.model-popover|\.model-picker|\.picker-|\.quota-|\.composer(?![\w])|\.references|\.reference-|\.suggestions|\.queue|#send|#prompt|#permission|#modelControl|#context\b")
    leftovers = [selector for selector in old_selectors if owned.search(selector)]
    assert not leftovers, leftovers[:20]
    assert ".thinking-slider" in old_css
    assert "prefers-reduced-motion" in old_css


def test_queue_suggestions_context_and_bridge_sheet_use_scoped_surfaces():
    css = _read("zd-composer.css")
    bridge = _read("api-bridge.js")
    for selector in (
        "#app #queue",
        "#app .queue-item",
        "#app .composer-status",
        "#app .context-strip",
        "#app .context-chip",
        "#app .composer > .suggestions",
        "#app .reference-option",
        "#app .stage .bridge-sheet",
        "#app .composer-note",
    ):
        assert selector in css
    assert "max-width: calc(100vw - 32px);" in _block(css, "#app .composer > .suggestions")
    assert "border-radius: var(--zd-radius-md);" in _block(css, "#app .queue-item")
    panel = _block(css, "#app #queue")
    assert "border-radius: var(--zd-radius-xl) var(--zd-radius-xl) 0 0;" in panel
    assert "#app #queue:not([hidden]) + .composer" in css
    assert "renderApproval" in bridge and "renderQuestion" in bridge
    assert 'node.className = "bridge-sheet"' in bridge


def test_index_keeps_shared_zd_css_order_and_composer_hooks():
    html = _read("index.html")
    for name in ("zd-tokens.css", "zd-home-shell.css", "zd-conversation.css", "zd-composer.css"):
        assert re.search(rf'href="{re.escape(name)}\?v=[^"]+"', html), name
    assert html.index("zd-tokens.css") < html.index("zd-composer.css") < html.index("app.js")
    for marker in ('id="composerArea"', 'id="composer"', 'id="send"', 'id="references"', 'id="queue"', 'id="suggestions"'):
        assert marker in html


def test_composer_popovers_anchor_to_composer_on_both_desktop_and_touch():
    css = _read("zd-composer.css")
    popover = _block(css, "#popover.composer-popover")
    # menu() mounts composer menus in the viewport layer and computes fixed
    # coordinates from the trigger rect, so this layer must be fixed.
    assert "position: fixed;" in popover
    assert "position: absolute;" not in popover
    assert "z-index: 12;" in popover
    context = _block(css, "#popover.composer-popover.context-popover")
    assert "border-radius: var(--zd-radius-lg);" in context
    assert "model-sheet" not in css


def test_tall_model_popover_uses_space_above_the_composer_and_scrolls():
    app = _read("app.js")
    # A quota row set makes the picker taller than the space above the shell.
    # It must stay above the prompt and scroll internally instead of covering it.
    assert "const inner=composerHost.closest('.composer-inner')||composerHost;" in app
    assert "const boundaryTop=innerRect.top-gap;" in app
    assert "const available=Math.max(96,Math.floor(boundaryTop-viewportTop));" in app
    assert "pop.style.maxHeight=Math.min(naturalHeight,available)+'px';" in app
    assert "pop.style.overflowY=naturalHeight>available?'auto':'';" in app
    assert "pop.style.top=Math.round(Math.max(viewportTop,boundaryTop-pop.offsetHeight))+'px';" in app
    # Model and context center on their trigger; permission aligns to its left edge.
    assert "const aligned=anchor.id==='permission'?rect.left:rect.left+rect.width/2-width/2;" in app
    assert "pop.style.bottom=(container.height+6)+'px';" not in app
    assert "pop.style.top=(8-container.top)+'px';" not in app
