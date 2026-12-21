"""Static content contracts for the formal user agreement and internal version.

Guards the UI-only copy change:
- no "draft" wording remains in user-facing dist assets;
- the agreement opens its complete formal text in one click from every entry;
- the settings page and About page show the same internal build label/version;
- the old draft headings and old version numbers are gone.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

from budian_harness import __version__ as PACKAGE_VERSION

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _all_user_facing_text() -> str:
    parts = []
    for path in sorted(DIST.rglob("*")):
        if path.is_file() and path.suffix in {".html", ".js", ".css"}:
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _function_body(source: str, name: str) -> str:
    start = source.index(f"function {name}(")
    index = source.index("{", start)
    opening = index
    depth = 0
    mode: str | None = None
    in_class = False
    length = len(source)
    while index < length:
        char = source[index]
        nxt = source[index + 1] if index + 1 < length else ""
        if mode in {"'", '"', "`"}:
            if char == "\\":
                index += 2
                continue
            if char == mode:
                mode = None
            index += 1
            continue
        if mode == "//":
            if char == "\n":
                mode = None
            index += 1
            continue
        if mode == "/*":
            if char == "*" and nxt == "/":
                mode = None
                index += 2
                continue
            index += 1
            continue
        if mode == "regex":
            if char == "\\":
                index += 2
                continue
            if char == "[":
                in_class = True
            elif char == "]":
                in_class = False
            elif char == "/" and not in_class:
                mode = None
            elif char in "\r\n":
                mode = None
            index += 1
            continue
        if char in "'\"`":
            mode = char
            index += 1
            continue
        if char == "/" and nxt == "/":
            mode = "//"
            index += 2
            continue
        if char == "/" and nxt == "*":
            mode = "/*"
            index += 2
            continue
        if char == "/":
            # A slash right after an expression boundary starts a regex.
            prev = index - 1
            while prev >= 0 and source[prev].isspace():
                prev -= 1
            if prev < 0 or source[prev] in "(,=:[!&|?{};+-*~^%<>":
                mode = "regex"
                in_class = False
                index += 1
                continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening : index + 1]
        index += 1
    raise AssertionError(f"unterminated function: {name}")


def test_no_draft_wording_in_user_facing_ui():
    text = _all_user_facing_text()
    for stale in (
        "草案",
        "用户协议 · 草案",
        "使用条款与约定 · 草案",
        "完整条款草案",
        "协议要点",
        "后果自负",
    ):
        assert stale not in text


def test_agreement_opens_complete_text_in_one_click_from_every_entry():
    settings = _read("settings-page.js")
    app = _read("app.js")
    html = _read("index.html")
    css = _read("ui.css")

    assert "function agreementCopyMarkup()" in settings
    body = _function_body(settings, "agreementCopyMarkup")
    assert 'class="agreement-copy"' in body
    assert "<details" not in body and "</details>" not in body
    assert "summary" not in body
    assert "dialog(t('用户协议'),agreementCopyMarkup())" in settings
    assert "agreement-full" not in settings
    assert "agreement-full" not in html
    assert "agreement-full" not in css

    # About entry and first-run agreement link both use the shared full-text action.
    assert 'data-do="about-agreement"' in settings
    assert 'data-do="about-agreement"' in app
    assert 'class="agreement-link"' in app
    assert "我已阅读并同意" in app and "《用户协议》" in app


def test_agreement_is_formal_and_preserves_existing_facts():
    settings = _read("settings-page.js")
    body = _function_body(settings, "agreementCopyMarkup")
    assert "正式版 · 更新日期：2026年12月16日 · 版本 {version}" in body
    for heading in (
        "一、协议说明",
        "二、合法使用与用户确认",
        "三、用户责任",
        "四、代理与工具",
        "五、模型与第三方服务",
        "六、适用法律与用户权利",
        "七、免责声明与责任限制",
        "八、反馈与联系",
    ):
        assert heading in body
    for fact in (
        "请合法使用本产品，并遵守适用的法律法规及第三方服务条款。",
        "你需要确认自己有权访问和处理所选择的文件、工作区与账号。",
        "你需要对授权代理执行的操作以及使用生成结果的方式负责。",
        "代理可能读取或修改文件、执行命令和访问网络。",
        "相关服务、使用额度和数据处理受对应供应商的条款约束；请妥善管理 API Key 与登录凭据。",
        "本协议不排除或限制法律赋予你的消费者、隐私及其他不可放弃的权利。",
        "本产品按“现状”和“可用状态”提供",
        "如有使用体验建议、问题或疑问，可通过关于页面提供的邮箱联系我们。",
    ):
        assert fact in body


def test_release_version_is_shared_by_settings_and_about():
    settings = _read("settings-page.js")
    pyproject = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )
    expected_version = pyproject["project"]["version"]
    assert PACKAGE_VERSION == expected_version
    match = re.search(r"const APP_VERSION='([^']+)';", settings)
    assert match, "settings-page.js must declare APP_VERSION"
    assert match.group(1) == expected_version
    assert "'正式版 · 版本 {version}'" in settings

    basic = _function_body(settings, "renderBasicSettings")
    about = _function_body(settings, "renderAboutSettings")
    assert "releaseVersionText()" in basic
    assert "releaseVersionText()" in about
    assert "使用条款与约定 · 正式版" in about

    # The version has one source in dist; no stale internal version display remains.
    text = _all_user_facing_text()
    assert text.count(expected_version) == 1
    for stale in (
        "0.1.0",
        "1.0.0",
        "1.0.1-1214",
        "1.0.1-1215",
        "内部版",
        "内部版本号",
        "INTERNAL_VERSION",
        "1.0.0-1214",
        "内测版",
        "内部测试版",
    ):
        assert stale not in text


def test_compaction_marker_is_inline_and_success_is_not_a_toast():
    app = _read("app.js")
    bridge = _read("api-bridge.js")
    css = _read("feedback.css")
    index = _read("index.html")

    assert 'data-turn-kind="compaction"' in app
    assert "data-compaction=" in app
    assert "compaction-spinner" in app
    assert "正在压缩上下文" in app
    assert "已压缩上下文" in app
    assert "toast(t('上下文已压缩'))" not in app
    assert 'say(t("上下文已压缩' not in bridge
    assert 'case "context.compacting"' in bridge
    assert 'case "context.compaction_finished"' in bridge
    assert "beginCompactionMarker" in bridge
    assert "finishCompactionMarker" in bridge
    assert "clearCompactionRunning" in bridge
    assert ".compaction-turn" in css
    assert ".compaction-marker" in css
    assert ".compaction-spinner" in css
    assert "feedback.css?v=" in index


def test_about_website_is_a_formal_group_without_long_privacy_copy():
    """关于页官网入口要有独立分组与外链标识，不再展示长隐私描述，且不编造官网域名。"""
    settings = _read("settings-page.js")
    about = _function_body(settings, "renderAboutSettings")

    assert 'class="about-website"' in about
    assert 'id="aboutWebsiteHeading"' in about
    assert "官方网站" in about
    assert "项目官网" in about
    assert "budian harness 官网" in about
    assert "访问 budian harness 官方网站" in about
    assert "隐私说明" not in about
    assert "ipwho.is" not in about
    assert "YouTube" not in about
    assert "about-website-privacy" not in about
    assert 'data-do="about-website"' in about
    assert 'aria-label="' in about
    assert "将在新标签页打开" in about
    assert 'class="about-external" aria-hidden="true">↗' in about
    assert "点击时将连接第三方" not in settings

    for pair in (
        "'官方网站':'Official website'",
        "'budian harness 官网':'budian harness website'",
        "'将在新标签页打开':'Opens in a new tab'",
        "'访问 budian harness 官方网站':'Visit the budian harness website'",
    ):
        assert pair in settings

    # 没有真实官网域名时，不额外编造一个域名。
    for invented in ("budianharness.com", "budian-harness.com", "budian.dev"):
        assert invented not in about


def test_open_about_website_routes_through_ipwho_is_with_fallbacks():
    """官网入口保持浏览器直连 ipwho.is 的隐私设置，CN 打开 B 站，其余/失败打开 YouTube。"""
    settings = _read("settings-page.js")
    body = _function_body(settings, "openAboutWebsite")

    assert "/api/" not in body
    node = shutil.which("node")
    if node is None:
        import pytest

        pytest.skip("node is not installed")
    script = f"""
const makeFn = new Function(
  "window", "fetch", "AbortController", "setTimeout", "clearTimeout",
  "return async function ()" + {json.dumps(body)}
);
async function run(fetchImpl, blocked) {{
  const opened = [];
  let popupUrl = null, tabUrl = null;
  const popup = {{
    closed: false, opener: "sentinel",
    location: {{replace(url) {{ popupUrl = url; }}}}
  }};
  const window = {{
    open(url, target) {{ opened.push([url, target]); return blocked ? null : popup; }},
    location: {{assign(url) {{ tabUrl = url; }}}},
  }};
  const fn = makeFn(window, fetchImpl, AbortController, setTimeout, clearTimeout);
  await fn();
  return {{opened, popupUrl, tabUrl, opener: popup.opener}};
}}
(async () => {{
  try {{
    const cn = await run(async () => ({{ok: true, json: async () => ({{success: true, country_code: "CN"}})}}), false);
    const us = await run(async () => ({{ok: true, json: async () => ({{success: true, country_code: "US"}})}}), false);
    const blocked = await run(async () => ({{ok: true, json: async () => ({{success: true, country_code: "CN"}})}}), true);
    const failure = await run(async () => {{ throw new Error("network down"); }}, false);
    console.log("__RESULT__" + JSON.stringify({{cn, us, blocked, failure}}));
  }} catch (err) {{
    console.error(err);
    process.exit(1);
  }}
}})();
"""
    completed = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=20
    )
    line = next(
        raw for raw in completed.stdout.splitlines() if raw.startswith("__RESULT__")
    )
    data = json.loads(line[len("__RESULT__") :])
    assert data["cn"]["opened"] == [["about:blank", "_blank"]]
    assert data["cn"]["popupUrl"] == "https://b23.tv/F1ty7bh"
    assert data["cn"]["tabUrl"] is None and data["cn"]["opener"] is None
    assert data["us"]["popupUrl"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert data["us"]["tabUrl"] is None
    assert data["blocked"]["popupUrl"] is None
    assert data["blocked"]["tabUrl"] == "https://b23.tv/F1ty7bh"
    assert data["failure"]["popupUrl"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
