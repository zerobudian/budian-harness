from __future__ import annotations

import html as html_lib
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlsplit

import httpx

from .base import ToolContext, ToolResult, ToolSpec

# 直连抓取上限：2MB 原始字节 / 80k 输出字符，超长截断（与事件库存储上限协调）。
MAX_BYTES = 2_000_000
MAX_TEXT_CHARS = 80_000
FETCH_TIMEOUT = 20.0
MAX_REDIRECTS = 3
MAX_URL_CHARS = 8192
USER_AGENT = "budian-harness/1.0"
# RFC 2544 基准测试段；同时被 fake-ip DNS 代理（Clash 等）用作公网域名的占位解析。
# 域名解析落在该段视为代理环境放行；URL 直接写字面量 IP 则一律按严格规则拒绝。
FAKE_IP_RANGE = ipaddress.ip_network("198.18.0.0/15")

_DROP_BLOCK = re.compile(r"<(script|style|noscript|template|svg)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_BLOCK_TAGS = re.compile(r"</?(p|div|br|li|ul|ol|tr|table|h[1-6]|section|article|blockquote|pre|dt|dd|hr)\b[^>]*>", re.IGNORECASE)
_ANY_TAG = re.compile(r"<[^>]+>")
_WS_RUN = re.compile(r"[ \t\r\f\v]+")


def _guard_url(raw: str) -> str:
    """Validate an http(s) URL and reject private/loopback targets (SSRF guard).

    The backend serves authenticated endpoints on localhost (including a
    reveal-API-key route); the agent must never be able to point web_fetch at
    it. Every resolved address must be globally routable.
    """
    url = str(raw or "").strip()
    if len(url) > MAX_URL_CHARS:
        raise ValueError(f"URL 超过 {MAX_URL_CHARS} 字符上限。")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("仅支持 http/https URL。")
    host = parsed.hostname
    if not host:
        raise ValueError("URL 缺少主机名。")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        # URL 直接写字面量 IP：严格公网校验，无任何让步。
        if not literal.is_global:
            raise ValueError(f"拒绝访问非公网地址（{host}）：web_fetch 只允许抓取公网页面。")
        return url
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise ValueError(f"无法解析主机 {host}：{exc}") from exc
    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip in FAKE_IP_RANGE:
            # fake-ip DNS 环境：公网域名的占位解析，放行。
            continue
        if not ip.is_global:
            raise ValueError(f"拒绝访问非公网地址（{host} 解析到 {address}）：web_fetch 只允许抓取公网页面。")
    return url


def _html_to_text(page: str) -> tuple[str, str]:
    """Extract (title, readable text) from an HTML page; zero dependencies."""
    title_match = _TITLE_RE.search(page)
    title = html_lib.unescape(title_match.group(1)).strip() if title_match else ""
    body = _DROP_BLOCK.sub(" ", page)
    body = _BLOCK_TAGS.sub("\n", body)
    body = _ANY_TAG.sub(" ", body)
    body = html_lib.unescape(body)
    lines = []
    for line in body.split("\n"):
        line = _WS_RUN.sub(" ", line).strip()
        if line:
            lines.append(line)
    text = "\n".join(lines)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n\n[truncated]"
    return title, text


async def _direct_fetch(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Native HTTP crawl: manual redirects (each hop re-guarded), capped body."""
    target = _guard_url(url)
    final_url = target
    async with httpx.AsyncClient(
        timeout=FETCH_TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5"},
        transport=transport,
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            request = client.build_request("GET", target)
            response = await client.send(request, stream=True)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError(f"HTTP {response.status_code} 缺少 Location 头。")
                    # 相对地址补全后逐跳复检（防重定向绕过 SSRF 守卫）。
                    target = _guard_url(str(httpx.URL(target).join(location)))
                    final_url = target
                    continue
                if response.status_code >= 400:
                    raise ValueError(f"HTTP {response.status_code}：{response.reason_phrase}")
                chunks: list[bytes] = []
                total = 0
                truncated = False
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total >= MAX_BYTES:
                        chunks.append(chunk[: MAX_BYTES - (total - len(chunk))])
                        truncated = True
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks)
                content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                decoded = raw.decode("utf-8", "replace")
                if "html" in content_type:
                    title, text = _html_to_text(decoded)
                else:
                    title, text = "", decoded[:MAX_TEXT_CHARS] + ("\n\n[truncated]" if len(decoded) > MAX_TEXT_CHARS else "")
                return {
                    "title": title,
                    "text": text if text.strip() else "(页面没有可读文本，可能是纯前端渲染页)",
                    "final_url": final_url,
                    "status": response.status_code,
                    "content_type": content_type,
                    "bytes": len(raw),
                    "truncated": truncated,
                    "via": "direct",
                }
            finally:
                await response.aclose()
    raise ValueError(f"重定向超过 {MAX_REDIRECTS} 次上限。")


def _client(ctx: ToolContext):
    runtime = getattr(ctx, "runtime", None)
    return getattr(runtime, "search_client", None) if runtime else None


class WebSearchTool:
    spec = ToolSpec(
        name="web_search",
        description=(
            "使用 DeepSeek Search API 搜索实时网页，返回标题、URL、摘要与可选正文。"
            "适合需要最新信息或核实事实时使用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索词，最多 128 字符"},
                "count": {"type": "integer", "minimum": 1, "maximum": 50, "description": "结果数，默认 10"},
                "need_content": {"type": "boolean", "description": "是否返回网页正文，默认 false"},
            },
            "required": ["query"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        client = _client(ctx)
        if client is None:
            return ToolResult("未配置 DeepSeek Search API Key，无法联网搜索。", is_error=True)
        try:
            payload = await client.search(
                str(args["query"]),
                count=int(args.get("count", 10) or 10),
                need_content=bool(args.get("need_content")),
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            return ToolResult(f"搜索失败：{exc}", is_error=True)
        results = payload.get("results") or []
        if not results:
            return ToolResult("没有搜索到结果。")
        lines = [f"搜索到 {len(results)} 条结果："]
        for index, item in enumerate(results, start=1):
            title = item.get("title") or "(no title)"
            url = item.get("url") or ""
            summary = item.get("summary") or item.get("snippet") or ""
            lines.append(f"{index}. {title}\n   {url}\n   {summary[:800]}")
            content = item.get("content")
            if content:
                lines.append(f"   正文：{str(content)[:1500]}")
        text = "\n".join(lines)
        if len(text) > 50_000:
            text = text[:50_000] + "\n\n[truncated]"
        return ToolResult(text, data={"results": results})


class WebFetchTool:
    """读取已知 URL 的网页正文。

    主路径为后端原生直连抓取（模型只传 url，不依赖任何搜索 API，任何供应商可用）；
    仅当直连失败且配置了 DeepSeek Search API Key 时回退到 Fetch API（能渲染 JS 页）。
    SSRF 守卫：只允许公网地址，内网/本机一律拒绝。
    """

    spec = ToolSpec(
        name="web_fetch",
        description=(
            "读取一个已知 URL 的网页，返回标题与正文文本。"
            "默认由后端直接抓取公网页面（不依赖搜索 API）；直连失败且已配置 DeepSeek Key 时自动回退 Fetch API。"
            "适合查阅官方文档、API 说明等已知地址的内容，不要凭记忆猜测网页内容。"
        ),
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http(s) 公网 URL，最多 8192 字符"}},
            "required": ["url"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = str(args.get("url") or "").strip()
        if not url:
            return ToolResult("缺少 url 参数。", is_error=True)
        direct_error = ""
        try:
            payload = await _direct_fetch(url)
        except Exception as exc:  # noqa: BLE001 - tool boundary
            direct_error = str(exc)
            payload = None
        if payload is not None:
            title = payload.get("title") or ""
            head = (f"# {title}\n" if title else "")
            meta = (
                f"[直连抓取 · HTTP {payload.get('status')}"
                f"{' · 截断' if payload.get('truncated') else ''}"
                f" · {payload.get('bytes', 0)}B · {payload.get('content_type') or '未知类型'}]\n"
            )
            return ToolResult(
                head + meta + str(payload.get("text") or ""),
                data={"title": title, "url": url, "via": "direct", "final_url": payload.get("final_url")},
            )
        # 直连失败：有 DeepSeek Fetch API 配置时回退（可渲染 JS 页）。
        client = _client(ctx)
        if client is not None:
            try:
                fallback = await client.fetch(url)
            except Exception as exc:  # noqa: BLE001
                return ToolResult(
                    f"直连抓取失败：{direct_error}\nDeepSeek Fetch API 回退也失败：{exc}",
                    is_error=True,
                )
            title = fallback.get("title") or ""
            content = fallback.get("content") or ""
            text = (f"# {title}\n\n" if title else "") + str(content)
            if len(text) > MAX_TEXT_CHARS:
                text = text[:MAX_TEXT_CHARS] + "\n\n[truncated]"
            return ToolResult(
                f"[直连抓取失败，已回退 DeepSeek Fetch API]\n{text}",
                data={"title": title, "url": url, "via": "deepseek-fetch"},
            )
        return ToolResult(
            f"直连抓取失败：{direct_error}\n（未配置 DeepSeek Search API Key，无回退路径。）",
            is_error=True,
        )
