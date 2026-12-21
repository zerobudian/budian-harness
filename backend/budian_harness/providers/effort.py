"""Known provider capability helpers shared by routing and the settings API."""

from __future__ import annotations

from urllib.parse import urlsplit


def is_opencode_go_base_url(base_url: str | None) -> bool:
    """Return True only for URLs under the official OpenCode Go endpoint."""

    if not isinstance(base_url, str) or not base_url.strip():
        return False
    parsed = urlsplit(base_url.strip())
    if parsed.scheme != "https" or parsed.hostname != "opencode.ai":
        return False
    path = parsed.path.rstrip("/")
    return path == "/inference/go" or path.startswith("/inference/go/")


def default_chat_effort_field(base_url: str | None) -> str | None:
    """Return a verified Chat effort field for known providers only.

    Unknown OpenAI-compatible endpoints must declare the field explicitly;
    guessing ``reasoning_effort`` for arbitrary servers can turn a valid
    request into an opaque 400.
    """

    if not isinstance(base_url, str) or not base_url.strip():
        return None
    parsed = urlsplit(base_url.strip())
    hostname = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/")
    if is_opencode_go_base_url(base_url):
        return "reasoning_effort"
    if hostname == "api.deepseek.com":
        return "reasoning_effort"
    if hostname in {"open.bigmodel.cn", "api.z.ai"} and path == "/api/paas/v4":
        return "reasoning_effort"
    if hostname in {"api.minimax.cn", "api.minimax.io"} and path == "/v1":
        return "reasoning_effort"
    return None


def effective_effort_field(
    base_url: str | None,
    protocol: str | None,
    declared: str | None,
) -> str | None:
    """Return the field a Chat adapter should use for this model."""

    if isinstance(declared, str) and declared.strip():
        return declared.strip()
    if protocol == "openai-chat":
        return default_chat_effort_field(base_url)
    # Anthropic / Responses expose effort through protocol-defined fields.
    return None
