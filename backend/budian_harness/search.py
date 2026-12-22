from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx


class SearchError(Exception):
    """Raised when DeepSeek Search/Fetch cannot be called."""


class SearchClient:
    """Client-side DeepSeek Search and Fetch APIs.

    Server-side ``deepseek_web_search`` is used by the DeepSeek chat adapter
    when the model enables native search. These methods give other providers a
    deterministic ``web_search`` / ``web_fetch`` tool when a DeepSeek key is
    available.
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://api.deepseek.com",
        user_agent: str = "budian-harness/1.0",
        timeout: float = 90,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.timeout = timeout
        self._client = client

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise SearchError("DeepSeek API key is not configured for web search")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": self.user_agent,
        }

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        import httpx  # deferred so mock-only starts never load the HTTP stack

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        try:
            response = await client.post(
                f"{self.base_url}{path}", headers=self._headers(), json=body,
            )
            if response.status_code >= 400:
                raise SearchError(
                    f"search API returned HTTP {response.status_code}: "
                    f"{response.text[:500]}"
                )
            try:
                payload = response.json()
            except (ValueError, UnicodeError) as exc:
                raise SearchError("search API returned invalid JSON") from exc
            if not isinstance(payload, dict):
                raise SearchError("search API returned a non-object payload")
            return payload
        except httpx.HTTPError as exc:
            raise SearchError(f"search API request failed: {exc}") from exc
        finally:
            if owns_client:
                await client.aclose()

    async def search(
        self,
        query: str,
        *,
        count: int = 10,
        need_content: bool = False,
    ) -> dict[str, Any]:
        query = query.strip()
        if not query:
            raise SearchError("query must not be empty")
        if len(query) > 128:
            raise SearchError("query must be at most 128 characters")
        count = max(1, min(50, int(count)))
        return await self._post("/v1/tools/search", {
            "query": query,
            "count": count,
            "need_content": bool(need_content),
        })

    async def fetch(self, url: str) -> dict[str, Any]:
        if not isinstance(url, str):
            raise SearchError("url must be a string")
        url = url.strip()
        if not url:
            raise SearchError("url must be http(s)")
        if len(url) > 8192:
            raise SearchError("url must be at most 8192 characters")
        if any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in url):
            raise SearchError("url contains invalid characters")
        try:
            parsed = urlsplit(url)
            _ = parsed.port  # validates malformed/out-of-range ports eagerly
        except ValueError as exc:
            raise SearchError("url is invalid") from exc
        if parsed.scheme.lower() not in {"http", "https"}:
            raise SearchError("url must be http(s)")
        if not parsed.hostname:
            raise SearchError("url must include a host")
        if parsed.username is not None or parsed.password is not None:
            raise SearchError("url must not include credentials")
        return await self._post("/v1/tools/fetch", {"url": url})
