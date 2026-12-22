from __future__ import annotations

import asyncio
import html as html_lib
import ipaddress
import json
import re
import socket
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from .base import ToolContext, ToolResult, ToolSpec, wrap_untrusted

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

# 直连抓取上限：2MB 原始字节 / 80k 输出字符，超长截断（与事件库存储上限协调）。
MAX_BYTES = 2_000_000
MAX_TEXT_CHARS = 80_000
FETCH_TIMEOUT = 20.0
DOH_TIMEOUT = 3.0
MAX_REDIRECTS = 3
MAX_URL_CHARS = 8192
USER_AGENT = "budian-harness/1.0"
SEARCH_OUTPUT_CHARS = 50_000
SEARCH_SUMMARY_CHARS = 800
SEARCH_CONTENT_CHARS = 1500

# HTML 解析边界（审计 2026-12-16 H14）：输入、标签数量都有硬上限；解析本身是
# 单遍线性扫描，并且由线程+硬超时兜底，避免畸形页面阻塞事件循环。
MAX_HTML_CHARS = 2_000_000
MAX_HTML_TAGS = 200_000
HTML_PARSE_TIMEOUT = 5.0
_DROP_TAGS = frozenset({"script", "style", "noscript", "template", "svg"})
_BLOCK_TAGS = frozenset({
    "p", "div", "br", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "blockquote", "pre", "dt", "dd", "hr",
})
_WS_RUN = re.compile(r"[ \t\r\f\v]+")


class FetchPolicyError(ValueError):
    """A target could not be proven safe for a direct request."""


class ResolverUnavailable(Exception):
    """The DoH transport failed before a usable answer was received."""


_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


def _is_fake_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return isinstance(ip, ipaddress.IPv4Address) and ip in _FAKE_IP


def _public_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not (getattr(ip, "scope_id", None) is not None or not ip.is_global
                or _is_fake_ip(ip)
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified
                or (isinstance(ip, ipaddress.IPv6Address)
                    and (ip.ipv4_mapped is not None or ip.sixtofour is not None
                         or ip.teredo is not None
                         or ip in ipaddress.ip_network("64:ff9b::/96")
                         or ip in ipaddress.ip_network("64:ff9b:1::/48"))))


def _dns_name(name: str) -> str:
    if not isinstance(name, str):
        raise FetchPolicyError("DoH 响应无效。")
    name = name.rstrip(".").lower()
    if len(name) > 253 or not name or any(
        not re.fullmatch(r"[a-z0-9_-]{1,63}", label) for label in name.split(".")
    ):
        raise FetchPolicyError("DoH 响应域名无效。")
    return name


def _send_doh_query(client: httpx.Client, request: Any, content_types: frozenset[str]) -> dict:
    response = client.send(request, stream=True)
    try:
        response_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if (response.status_code != 200 or response_type not in content_types
                or response.headers.get("content-encoding", "identity").lower() not in ("", "identity")):
            raise FetchPolicyError("DoH 响应无效。")
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > 65536:
                raise FetchPolicyError("DoH 响应过大。")
        try:
            result = json.loads(body)
        except (ValueError, UnicodeError) as exc:
            raise FetchPolicyError("DoH 响应无效。") from exc
        if not isinstance(result, dict):
            raise FetchPolicyError("DoH 响应无效。")
        return result
    finally:
        response.close()


def _cloudflare_query(client: httpx.Client, name: str, qtype: int) -> dict:
    # The TCP destination is a literal bootstrap IP, while Host and SNI retain
    # Cloudflare's identity for certificate verification. No system DNS/proxy.
    request = client.build_request(
        "GET", "https://1.1.1.1/dns-query", params={"name": name, "type": str(qtype)},
        headers={"Host": "cloudflare-dns.com", "Accept": "application/dns-json", "Accept-Encoding": "identity"},
    )
    request.extensions["sni_hostname"] = "cloudflare-dns.com"
    return _send_doh_query(client, request, frozenset({"application/dns-json"}))


def _resolve_via_doh(host: str, query) -> list:
    """Resolve both families via a DoH query function, following bounded CNAMEs."""
    import httpx  # only web_fetch needs the HTTP client; keep imports off the boot path

    addresses = []
    try:
        with httpx.Client(timeout=min(DOH_TIMEOUT, FETCH_TIMEOUT / 2), trust_env=False, follow_redirects=False) as client:
            for qtype in (1, 28):
                name = _dns_name(host)
                seen = set()
                for _ in range(9):
                    if name in seen:
                        raise FetchPolicyError("DoH CNAME 循环。")
                    seen.add(name)
                    result = query(client, name, qtype)
                    if type(result.get("Status")) is not int or result["Status"] != 0 or result.get("TC") is not False:
                        raise FetchPolicyError("DoH 响应状态无效。")
                    questions = result.get("Question")
                    if (not isinstance(questions, list) or len(questions) != 1 or not isinstance(questions[0], dict)
                            or _dns_name(questions[0].get("name")) != name
                            or type(questions[0].get("type")) is not int or questions[0]["type"] != qtype):
                        raise FetchPolicyError("DoH 问题不匹配。")
                    records = result.get("Answer", [])
                    if not isinstance(records, list) or len(records) > 128:
                        raise FetchPolicyError("DoH 应答无效。")
                    by_name = {}
                    for record in records:
                        if not isinstance(record, dict) or type(record.get("type")) is not int or record["type"] not in (1, 28, 5):
                            raise FetchPolicyError("DoH 记录无效。")
                        owner = _dns_name(record.get("name"))
                        kind, data = record["type"], record.get("data")
                        if kind == 5:
                            value = _dns_name(data)
                        else:
                            if not isinstance(data, str):
                                raise FetchPolicyError("DoH 地址无效。")
                            value = ipaddress.ip_address(data)
                            if value.version != (4 if kind == 1 else 6) or not _public_address(value):
                                raise FetchPolicyError("拒绝访问非公网地址。")
                        by_name.setdefault(owner, []).append((kind, value))
                    current = name
                    local_seen = set()
                    while current in by_name:
                        if current in local_seen:
                            raise FetchPolicyError("DoH CNAME 循环。")
                        local_seen.add(current)
                        entries = by_name.pop(current)
                        aliases = [value for kind, value in entries if kind == 5]
                        ips = [value for kind, value in entries if kind != 5]
                        if aliases:
                            if len(aliases) != 1 or ips:
                                raise FetchPolicyError("DoH CNAME 无效。")
                            current = aliases[0]
                        else:
                            if any(kind != qtype for kind, _ in entries):
                                raise FetchPolicyError("DoH 地址类型无效。")
                            addresses.extend(ips)
                            break
                    if by_name:
                        raise FetchPolicyError("DoH 应答包含无关记录。")
                    if current != name and current not in local_seen:
                        name = current
                        continue
                    break
                else:
                    raise FetchPolicyError("DoH CNAME 过长。")
        if not addresses:
            raise FetchPolicyError("DoH 未返回公网地址。")
        return addresses
    except FetchPolicyError:
        raise
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        raise ResolverUnavailable("DoH 传输不可用。") from exc
    except (httpx.HTTPError, ValueError, TypeError, UnicodeError) as exc:
        raise FetchPolicyError("无法安全使用 DoH 解析主机。") from exc


def _cloudflare_resolve(host: str) -> list:
    """Resolve both families via verified Cloudflare DoH, following bounded CNAMEs."""
    return _resolve_via_doh(host, _cloudflare_query)


_DOH_HOST_ENDPOINTS = (
    ("https://cloudflare-dns.com/dns-query", frozenset({"application/dns-json"})),
    ("https://dns.google/resolve", frozenset({"application/dns-json", "application/json"})),
)


def _host_doh_query(client: httpx.Client, endpoint: str, name: str, qtype: int,
                    content_types: frozenset[str]) -> dict:
    request = client.build_request(
        "GET", endpoint, params={"name": name, "type": str(qtype)},
        headers={"Accept": "application/dns-json", "Accept-Encoding": "identity"},
    )
    return _send_doh_query(client, request, content_types)


def _hostname_doh_resolve(host: str) -> list:
    """Re-resolve through a trusted DoH provider addressed by hostname.

    This path is only used when the local resolver returned fake-IP addresses.
    Reaching the DoH provider may itself use that local resolver, but TLS
    certificate verification authenticates the provider and every answer is
    strictly validated before use. Transport failures may try the next
    provider; malformed or unsafe answers fail closed without fallback.
    """
    last_error = None
    for endpoint, content_types in _DOH_HOST_ENDPOINTS:
        def query(client, name, qtype, endpoint=endpoint, content_types=content_types):
            return _host_doh_query(client, endpoint, name, qtype, content_types)
        try:
            return _resolve_via_doh(host, query)
        except ResolverUnavailable as exc:
            last_error = exc
    raise ResolverUnavailable("受控 DoH 传输不可用。") from last_error


def _resolve_target(raw: str) -> tuple[str, str]:
    """Validate every DNS answer and return the URL and one pinned address."""
    import httpx

    url = str(raw or "").strip()
    if len(url) > MAX_URL_CHARS:
        raise FetchPolicyError(f"URL 超过 {MAX_URL_CHARS} 字符上限。")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if parsed.scheme not in {"http", "https"}:
            raise FetchPolicyError("仅支持 http/https URL。")
        if not host:
            raise FetchPolicyError("URL 缺少主机名。")
        if parsed.username is not None or parsed.password is not None:
            raise FetchPolicyError("URL 不允许包含用户凭据。")
        # Reject ambiguous or malformed URL syntax before asking DNS.
        normalized = httpx.URL(url)
        host = normalized.raw_host.decode("ascii")
    except (ValueError, UnicodeError, httpx.InvalidURL) as exc:
        if isinstance(exc, FetchPolicyError):
            raise
        raise FetchPolicyError("URL 格式无效。") from exc
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        addresses = [literal]
    else:
        try:
            addresses = _cloudflare_resolve(host)
        except ResolverUnavailable:
            # Only transport failure permits fallback; never bypass an unsafe answer.
            try:
                infos = socket.getaddrinfo(host, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
                addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
            except (OSError, ValueError, IndexError, TypeError) as exc:
                raise FetchPolicyError("无法安全解析主机。") from exc
            # Some networks (notably Android fake-IP proxies) make the local
            # resolver return 198.18.0.0/15 for public domains. Never treat
            # those addresses as safe or connect to them; re-resolve through a
            # controlled DoH provider and validate every returned address.
            if any(_is_fake_ip(ip) for ip in addresses):
                if any(not _public_address(ip) and not _is_fake_ip(ip) for ip in addresses):
                    raise FetchPolicyError("拒绝访问非公网地址：web_fetch 只允许抓取公网页面。")
                try:
                    addresses = _hostname_doh_resolve(host)
                except (ResolverUnavailable, FetchPolicyError) as exc:
                    raise FetchPolicyError(f"本机 DNS 返回 fake-IP 保留段，DoH 复核失败：{exc}") from exc
    if not addresses:
        raise FetchPolicyError("无法安全解析主机。")
    if any(not _public_address(ip) for ip in addresses):
        raise FetchPolicyError("拒绝访问非公网地址：web_fetch 只允许抓取公网页面。")
    return url, str(addresses[0])


def _guard_url(raw: str) -> str:
    return _resolve_target(raw)[0]


def _tag_name(page: str, pos: int) -> tuple[str, int] | None:
    """读取从 pos 开始的标签名，返回 (小写标签名, 名称结束位置)；语法无效时返回 None。"""
    start = pos
    n = len(page)
    while pos < n:
        char = page[pos]
        if char.isascii() and (char.isalnum() or char in "-_:"):
            pos += 1
            continue
        break
    if pos == start:
        return None
    if pos < n and not (page[pos].isspace() or page[pos] in "/>"):
        # 例如 ``<a:b:c`` 之外的情况：名称后紧跟非法字符，不视为标签。
        return None
    return page[start:pos].lower(), pos


def _tag_end(page: str, pos: int) -> int:
    """从标签内部位置扫描到匹配的 ``>``（跳过引号内的 ``>``），返回其后位置；未闭合返回 -1。"""
    quote = ""
    n = len(page)
    i = pos
    while i < n:
        char = page[i]
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == ">":
            return i + 1
        i += 1
    return -1


def _closing_tag(page: str, tag: str, pos: int) -> tuple[int, int] | None:
    """线性查找下一个 ``</tag ...>``，返回 (内容结束, 标签后位置)；找不到返回 None。

    每次 ``find`` 都从上一个候选之后继续，所有候选合计只扫描输入一遍。
    """
    n = len(page)
    i = pos
    while True:
        index = page.find("</", i)
        if index < 0:
            return None
        name_pos = index + 2
        while name_pos < n and page[name_pos].isspace():
            name_pos += 1
        parsed = _tag_name(page, name_pos)
        if parsed is not None:
            name, name_end = parsed
            if name == tag:
                end = _tag_end(page, name_end)
                if end < 0:
                    return None
                return index, end
        i = index + 2


def _html_to_text(page: str, *, deadline: float | None = None) -> tuple[str, str]:
    """单遍线性扫描提取 (title, 可读文本)，零依赖。

    审计（2026-12-16）H14：旧实现用懒匹配正则处理 ``<script>``/``<title>``，
    未闭合标签会导致二次复杂度回扫并冻结事件循环。这里每个字符至多被常数次
    访问；未闭合的丢弃块/标签直接终止扫描，不做回扫。输入字符数、标签数量均有
    上限；``deadline`` 为单调时钟截止时间，超时抛出 ``TimeoutError`` 以便线程尽快退出。
    """
    if len(page) > MAX_HTML_CHARS:
        page = page[:MAX_HTML_CHARS]
    n = len(page)
    chunks: list[str] = []
    title = ""
    title_found = False
    tag_count = 0
    i = 0

    def expired() -> bool:
        return deadline is not None and time.monotonic() > deadline

    while i < n:
        if expired():
            raise TimeoutError("HTML 解析超时。")
        start = page.find("<", i)
        if start < 0:
            chunks.append(page[i:])
            break
        if start > i:
            chunks.append(page[i:start])
        if page.startswith("<!--", start):
            end = page.find("-->", start + 4)
            if end < 0:
                break
            i = end + 3
            continue
        if page.startswith("<![CDATA[", start):
            end = page.find("]]>", start + 9)
            if end < 0:
                chunks.append(page[start + 9:])
                break
            chunks.append(page[start + 9:end])
            i = end + 3
            continue
        if page.startswith("<!", start) or page.startswith("<?", start):
            end = page.find(">", start + 2)
            if end < 0:
                break
            i = end + 1
            continue
        closing = page.startswith("</", start)
        parsed = _tag_name(page, start + (2 if closing else 1))
        if parsed is None:
            # 不是标签的 ``<``（如 "a < b"），按普通文本保留。
            chunks.append("<")
            i = start + 1
            continue
        name, name_end = parsed
        end = _tag_end(page, name_end)
        if end < 0:
            # 未闭合标签：快速失败，不再尝试闭合扫描。
            break
        tag_count += 1
        if tag_count > MAX_HTML_TAGS:
            break
        if name == "title" and not closing and not title_found:
            closing_at = _closing_tag(page, "title", end)
            if closing_at is None:
                title = html_lib.unescape(page[end:]).strip()[:1000]
                title_found = True
                break
            content_end, after = closing_at
            title = html_lib.unescape(page[end:content_end]).strip()[:1000]
            title_found = True
            i = after
            continue
        if name in _DROP_TAGS:
            if closing:
                i = end
                continue
            closing_at = _closing_tag(page, name, end)
            if closing_at is None:
                # 未闭合的 script/style 等：丢弃剩余内容并快速结束。
                break
            i = closing_at[1]
            continue
        if name in _BLOCK_TAGS:
            chunks.append("\n")
        else:
            chunks.append(" ")
        i = end

    if expired():
        raise TimeoutError("HTML 解析超时。")
    body = html_lib.unescape("".join(chunks))
    lines = []
    for line in body.split("\n"):
        line = _WS_RUN.sub(" ", line).strip()
        if line:
            lines.append(line)
    text = "\n".join(lines)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n\n[truncated]"
    return title, text


async def _html_to_text_async(page: str, *, timeout: float | None = None) -> tuple[str, str]:
    """在线程里执行 HTML 文本提取，并加不依赖协作的硬超时。"""
    limit = HTML_PARSE_TIMEOUT if timeout is None else timeout
    future = asyncio.to_thread(_html_to_text, page, deadline=time.monotonic() + limit)
    try:
        return await asyncio.wait_for(future, limit)
    except asyncio.TimeoutError as exc:
        raise TimeoutError(f"HTML 解析超时（{limit:g} 秒）。") from exc


async def _direct_fetch(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Bound the whole request including DNS and all redirects."""
    async with asyncio.timeout(FETCH_TIMEOUT):
        return await _direct_fetch_inner(url, transport=transport)


async def _direct_fetch_inner(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    import httpx

    target = url
    for hop in range(MAX_REDIRECTS + 1):
        target, address = await asyncio.to_thread(_resolve_target, target)
        final_url = target
        # A fresh pool per hop prevents sharing an IP-keyed TLS connection
        # between different hostnames with different certificate identities.
        async with httpx.AsyncClient(
            timeout=FETCH_TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5", "Accept-Encoding": "identity"},
            transport=transport,
        ) as client:
            request = client.build_request("GET", target)
            hostname = request.url.raw_host.decode("ascii")
            # Build first to preserve the original authority in Host; only the
            # TCP destination changes. httpcore uses this for SNI and TLS checks.
            request.url = request.url.copy_with(host=address)
            request.extensions["sni_hostname"] = hostname
            response = await client.send(request, stream=True)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError(f"HTTP {response.status_code} 缺少 Location 头。")
                    # 相对地址补全后逐跳复检（防重定向绕过 SSRF 守卫）。
                    if hop == MAX_REDIRECTS:
                        raise FetchPolicyError(f"重定向超过 {MAX_REDIRECTS} 次上限。")
                    try:
                        target = str(httpx.URL(target).join(location))
                    except (ValueError, httpx.InvalidURL) as exc:
                        raise FetchPolicyError("重定向地址无效。") from exc
                    continue
                if response.status_code >= 400:
                    raise ValueError(f"HTTP {response.status_code}：{response.reason_phrase}")
                # 不接受压缩响应，避免解压炸弹在大小检查前占用大量内存。
                encoding = response.headers.get("content-encoding", "identity").strip().lower()
                if encoding not in {"", "identity"}:
                    raise ValueError("不支持压缩响应，请求已中止。")
                chunks: list[bytes] = []
                total = 0
                truncated = False
                async for chunk in response.aiter_bytes():
                    if not chunk:
                        continue
                    remaining = MAX_BYTES - total
                    if len(chunk) > remaining:
                        if remaining > 0:
                            chunks.append(chunk[:remaining])
                            total = MAX_BYTES
                        truncated = True
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                raw = b"".join(chunks)
                content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                decoded = raw.decode("utf-8", "replace")
                if "html" in content_type:
                    title, text = await _html_to_text_async(decoded)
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


def _search_text(value: Any) -> str:
    """Coerce third-party scalar fields to text without crashing the tool."""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def _format_search_results(results: list[dict[str, Any]]) -> str:
    """Render search results deterministically within the output budget.

    Duplicate URLs are merged in first-seen order, and truncation happens at
    whole-result boundaries (or by trimming fields before assembling) so the
    final source is never cut mid-block or mid-URL.
    """
    entries: list[tuple[str, str, str, str]] = []
    seen_urls: set[str] = set()
    duplicates = 0
    for item in results:
        title = _search_text(item.get("title")).strip() or "(no title)"
        url = _search_text(item.get("url")).strip()
        if url:
            if url in seen_urls:
                duplicates += 1
                continue
            seen_urls.add(url)
        summary = _search_text(item.get("summary")) or _search_text(item.get("snippet"))
        content = _search_text(item.get("content"))
        entries.append((title, url, summary, content))
    header = f"搜索到 {len(entries)} 条结果"
    if duplicates:
        header += f"（已合并 {duplicates} 条重复链接）"
    text = header + "："
    truncated = False

    def render(
        number: int, title: str, url: str, summary: str, content: str
    ) -> str:
        lines = [
            f"{number}. {title}",
            f"   {url}",
            f"   {summary[:SEARCH_SUMMARY_CHARS]}",
        ]
        if content:
            lines.append(f"   正文：{content[:SEARCH_CONTENT_CHARS]}")
        return "\n".join(lines)

    for number, (title, url, summary, content) in enumerate(entries, 1):
        addition = "\n" + render(number, title, url, summary, content)
        if len(text) + len(addition) <= SEARCH_OUTPUT_CHARS:
            text += addition
            continue
        truncated = True
        if number == 1:
            # Keep the first result's complete URL, trimming only the title
            # and variable-length fields so the source link survives intact.
            remaining = SEARCH_OUTPUT_CHARS - len(text) - 1  # "\n" + block
            prefix = f"{number}. "
            url_line = f"\n   {url}"
            fixed = len(prefix) + len(url_line)
            if fixed <= remaining:
                title_room = remaining - fixed
                if len(title) > title_room:
                    display_title = (
                        title[:title_room - 1] + "…" if title_room > 0 else ""
                    )
                else:
                    display_title = title
                block = prefix + display_title + url_line
                room = remaining - len(block)
                if summary and room > 0:
                    snippet = summary[: max(0, room - len("\n   "))]
                    if snippet:
                        block += "\n   " + snippet
                        room -= len("\n   ") + len(snippet)
                if content and room > 0:
                    marker = "\n   正文："
                    available = room - len(marker)
                    if available > 0:
                        block += marker + content[:available]
                text += "\n" + block
        break
    if truncated:
        text += "\n\n[truncated]"
    return text


class WebSearchTool:
    spec = ToolSpec(
        name="web_search",
        description=(
            "用 DeepSeek Search API 搜索实时网页，返回标题、URL、摘要与可选正文；"
            "适合最新信息或核实事实。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索词（≤128 字符）"},
                "count": {"type": "integer", "minimum": 1, "maximum": 50, "description": "结果数，默认 10"},
                "need_content": {"type": "boolean", "description": "返回网页正文，默认 false"},
            },
            "required": ["query"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        client = _client(ctx)
        if client is None:
            return ToolResult("未配置 DeepSeek Search API Key，无法联网搜索。", is_error=True)
        need_content_raw = args.get("need_content", False)
        if not isinstance(need_content_raw, bool):
            return ToolResult("need_content 必须是布尔值。", is_error=True)
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            return ToolResult("缺少 query 参数或 query 为空。", is_error=True)
        if len(query.strip()) > 128:
            return ToolResult("query 不能超过 128 字符。", is_error=True)
        count = args.get("count", 10)
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 1 <= count <= 50
        ):
            return ToolResult(
                f"count 必须是 1 到 50 之间的整数（收到 {count!r}）。",
                is_error=True,
            )
        try:
            payload = await client.search(
                query,
                count=count,
                need_content=need_content_raw,
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            # The search API is a third party: its error text may quote remote
            # content, so it is marked as data too.
            return ToolResult(wrap_untrusted(f"搜索失败：{exc}"), is_error=True)
        if not isinstance(payload, dict):
            return ToolResult(
                wrap_untrusted("搜索失败：搜索 API 返回了无效响应。"), is_error=True
            )
        results = payload.get("results")
        if results is None:
            results = []
        if not isinstance(results, list):
            return ToolResult(
                wrap_untrusted("搜索失败：搜索 API 返回的结果格式无效。"), is_error=True
            )
        if not results:
            return ToolResult("没有搜索到结果。")
        entries = [item for item in results if isinstance(item, dict)]
        if not entries:
            return ToolResult(
                wrap_untrusted("搜索失败：搜索 API 返回的结果条目无效。"), is_error=True
            )
        text = _format_search_results(entries)
        return ToolResult(wrap_untrusted(text), data={"results": results})


class WebFetchTool:
    """读取已知 URL 的网页正文。

    审批策略（2026-12-21）：approval 模式下联网外发工具每次都需要显式人工
    审批（由 ``permissions.dynamic_sensitive_reason`` 判定，不继承 origin 级
    allow_always 规则），避免模型把刚读到的本地凭据/私有内容放进 URL 查询串
    静默外带；full 模式与用户在审批卡上的显式 allow 流程不受影响。

    主路径为后端原生直连抓取（模型只传 url，不依赖任何搜索 API，任何供应商可用）；
    直连以非安全原因失败且配置了 DeepSeek Key 时，自动回退 DeepSeek Fetch API（可渲染 JS 页）。
    SSRF 守卫：只允许公网地址，内网/本机一律拒绝；被安全策略拒绝的地址不会发送到远端。
    域名默认发送至 Cloudflare DoH；仅传输不可用时回退系统 DNS，
    系统 DNS 返回 fake-IP 保留段时改用受控 DoH 复核；所有解析结果仍必须为
    公网地址，无效或不安全的应答直接拒绝。
    """

    spec = ToolSpec(
        name="web_fetch",
        description=(
            "读取已知 URL 的标题与正文。默认后端直连；非安全失败且配置 DeepSeek Key 时回退 Fetch API，安全拒绝不外发。"
            "域名默认 Cloudflare DoH，回退系统 DNS；fake-IP 用受控 DoH 复核并拒绝不安全结果。"
            "适合查官方文档/API，勿凭记忆猜网页。"
        ),
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http(s) 公网 URL（≤8192 字符）"}},
            "required": ["url"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = str(args.get("url") or "").strip()
        if not url:
            return ToolResult("缺少 url 参数。", is_error=True)
        direct_error = ""
        safety_error = False
        try:
            payload = await _direct_fetch(url)
        except FetchPolicyError as exc:
            # A local safety rejection must not be forwarded to the remote
            # Fetch API, whose resolver/redirect handling we cannot pin.
            safety_error = True
            direct_error = str(exc) or type(exc).__name__
            payload = None
        except TimeoutError:
            direct_error = f"抓取超时（{FETCH_TIMEOUT:g} 秒）"
            payload = None
        except Exception as exc:  # noqa: BLE001 - tool boundary
            direct_error = str(exc) or type(exc).__name__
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
                wrap_untrusted(head + meta + str(payload.get("text") or "")),
                data={"title": title, "url": url, "via": "direct", "final_url": payload.get("final_url")},
            )
        if not safety_error:
            client = _client(ctx)
            if client is not None:
                try:
                    fallback = await client.fetch(url)
                    if not isinstance(fallback, dict):
                        raise ValueError("Fetch API returned a non-object payload")
                except Exception as exc:  # noqa: BLE001 - third-party boundary
                    return ToolResult(
                        wrap_untrusted(
                            f"直连抓取失败：{direct_error}\nDeepSeek Fetch API 回退也失败：{exc}"
                        ),
                        is_error=True,
                    )
                title = fallback.get("title") or ""
                content = fallback.get("content") or ""
                text = (f"# {title}\n\n" if title else "") + str(content)
                if len(text) > MAX_TEXT_CHARS:
                    text = text[:MAX_TEXT_CHARS] + "\n\n[truncated]"
                return ToolResult(
                    wrap_untrusted(
                        f"直连抓取失败：{direct_error}\n[已回退 DeepSeek Fetch API]\n{text}"
                    ),
                    data={"title": title, "url": url, "via": "deepseek-fetch"},
                )
        # The error text can quote the remote server (status line, body), so it
        # is untrusted data just like a successful page.
        reason = (
            "（安全原因，未发送到远端 Fetch API。）"
            if safety_error
            else "（未配置 DeepSeek Search API Key，无回退路径。）"
        )
        return ToolResult(
            wrap_untrusted(f"直连抓取失败：{direct_error}\n{reason}"),
            is_error=True,
        )
