"""全局缓存预热（provider 侧 KV / prompt cache keep-alive）。

背景：部分供应商会在很短时间窗口内丢弃前缀缓存（例如 Anthropic 的默认
prompt cache TTL 是 5 分钟，每次命中会刷新）。会话闲置超过这个窗口后，下一次
请求要从头重算整个前缀，首 token 延迟和费用都会明显上升。

做法：后台按固定间隔（默认 300 秒），对「本进程内最近真实请求过的会话」重放
**逐字节相同的前缀**（system + 历史 + 上次请求的尾部 reminder），再追加一个极小
的 "OK" 用户消息，并把 max_tokens 压到 1。供应商侧看到的是同一个前缀，于是会
重新读取并刷新缓存 TTL；响应内容直接丢弃。

为什么只重放「本进程实际发送过的请求」：缓存按前缀字节严格匹配，只有真正发出去
过的字节序列才能保证一致。重启后内存里没有记录，就不预热——这是诚实的行为，
不假装能命中。

硬性约束：
- 不写事件库、不推送 WebSocket、不改会话/运行状态（事件日志保持 append-only）；
- 会话正在运行时跳过，避免和真实请求争用、也避免插入并发请求；
- 服务关闭时随 lifespan 一起取消；
- 只做「重放」：供应商是否真的缓存、TTL 多长、缓存是否计费，取决于供应商，
  本模块不承诺命中率。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .providers.base import ChatRequest, Message


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass(slots=True)
class _Prefix:
    """一次真实请求的前缀快照（只存引用，不复制字符串内容）。"""

    model: str
    effort: str | None
    messages: list[Message]
    tools: list[dict[str, Any]] | None
    tool_ir: list[Any] | None
    server_tools: list[dict[str, Any]] | None
    recorded_at: str


class CachePrewarmer:
    """按间隔重放最近请求前缀，保持供应商侧缓存活跃。"""

    #: 供应商名里这些表示「离线 / 无真实上游」，预热没有意义。
    _OFFLINE_PROVIDERS = {"mock", "offline"}

    def __init__(
        self,
        runtime: Any,
        *,
        interval: float = 300.0,
        max_sessions: int = 3,
        max_tokens: int = 1,
        enabled: bool = True,
        timeout: float = 90.0,
    ) -> None:
        self._runtime = runtime
        self.interval = max(1.0, float(interval))
        self.max_sessions = max(1, int(max_sessions))
        self.max_tokens = max(1, int(max_tokens))
        self.enabled = bool(enabled)
        self.timeout = max(1.0, float(timeout))
        self._prefixes: dict[str, _Prefix] = {}
        self._stopped = asyncio.Event()
        self._running = False
        self._stats: dict[str, Any] = {
            "runs": 0,
            "attempts": 0,
            "ok": 0,
            "failed": 0,
            "skipped": 0,
            "prompt_tokens": 0,
            "cache_hit_tokens": 0,
            "last_run_at": None,
            "last_error": None,
        }

    # -- 记录真实请求前缀 -------------------------------------------------
    def record(
        self,
        *,
        session_id: str,
        model: str,
        effort: str | None,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_ir: list[Any] | None = None,
        server_tools: list[dict[str, Any]] | None = None,
    ) -> None:
        """记录一次真实请求的完整消息前缀（在 _execute 组装好请求后调用）。

        只保留最近 ``max_sessions`` 个会话；超出时淘汰最久未记录的。
        """
        if not messages:
            return
        self._prefixes.pop(session_id, None)
        self._prefixes[session_id] = _Prefix(
            model=model,
            effort=effort,
            messages=list(messages),
            tools=tools,
            tool_ir=tool_ir,
            server_tools=server_tools,
            recorded_at=_now_iso(),
        )
        while len(self._prefixes) > self.max_sessions:
            oldest = min(self._prefixes, key=lambda key: self._prefixes[key].recorded_at)
            self._prefixes.pop(oldest, None)

    def forget(self, session_id: str) -> None:
        self._prefixes.pop(session_id, None)

    # -- 选择可预热的会话 -------------------------------------------------
    def _busy(self, session_id: str) -> bool:
        lock = getattr(self._runtime, "_session_locks", {}).get(session_id)
        if lock is not None and lock.locked():
            return True
        # The session lock only covers the short start_run window; a live run
        # is tracked in the store for its whole lifetime.  Check both so a
        # shadow request never races an active run.
        store = getattr(self._runtime, "store", None)
        active_run = getattr(store, "active_run", None)
        if callable(active_run):
            try:
                if active_run(session_id) is not None:
                    return True
            except Exception:
                # If run state cannot be determined, skip conservatively
                # instead of risking a concurrent request.
                return True
        return False

    def _provider_for(self, model: str) -> Any | None:
        router = getattr(self._runtime, "provider_router", None)
        if router is not None:
            try:
                return router.resolve(model).adapter
            except Exception:
                return None
        return getattr(self._runtime, "provider", None)

    def _ordered_prefixes(self) -> list[tuple[str, _Prefix]]:
        """按最近记录时间倒序（是否可预热在 run_once 里逐条判定并计入 skipped）。"""
        return sorted(
            self._prefixes.items(),
            key=lambda item: item[1].recorded_at,
            reverse=True,
        )

    async def _cancel_prewarm_task(self, task: "asyncio.Task[Any]") -> None:
        """Cancel a shadow request and briefly await its cleanup."""

        if task.done():
            return
        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=1.0)
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            pass

    # -- 单轮预热 ---------------------------------------------------------
    async def run_once(self) -> dict[str, Any]:
        """对所有候选会话各发一次极小请求；返回本轮摘要。"""
        if not self.enabled:
            return {"attempts": 0, "ok": 0, "failed": 0, "skipped": 0, "disabled": True}
        if self._running:
            return {"attempts": 0, "ok": 0, "failed": 0, "skipped": 0, "busy": True}
        self._running = True
        attempts = ok = failed = skipped = 0
        try:
            for session_id, prefix in self._ordered_prefixes():
                if attempts >= self.max_sessions:
                    break
                session = None
                try:
                    session = self._runtime.store.get_session(session_id)
                except Exception:
                    session = None
                # 已删除 / 归档 / 正在运行：跳过并计数，不打扰真实会话。
                if not session or session.get("archived"):
                    skipped += 1
                    continue
                if self._busy(session_id):
                    skipped += 1
                    continue
                provider = self._provider_for(prefix.model)
                if provider is None or getattr(provider, "name", "") in self._OFFLINE_PROVIDERS:
                    skipped += 1
                    continue
                attempts += 1
                request = ChatRequest(
                    model=prefix.model,
                    messages=[*prefix.messages, Message(role="user", content="OK")],
                    session_id=session_id,
                    effort=prefix.effort,
                    max_tokens=self.max_tokens,
                    tools=prefix.tools,
                    tool_ir=prefix.tool_ir,
                    server_tools=prefix.server_tools,
                )
                # Register the shadow request synchronously before yielding so
                # a real run starting concurrently can cancel it (audit L3).
                prewarm_task = asyncio.create_task(self._consume(provider, request))
                register = getattr(
                    self._runtime, "_register_shadow_stream", None,
                )
                registered = False
                if callable(register):
                    try:
                        register(session_id, prewarm_task)
                        registered = True
                    except Exception:
                        registered = False
                try:
                    try:
                        await asyncio.wait_for(
                            asyncio.shield(prewarm_task), timeout=self.timeout,
                        )
                    except asyncio.TimeoutError as exc:
                        await self._cancel_prewarm_task(prewarm_task)
                        failed += 1
                        self._stats["last_error"] = (
                            f"{type(exc).__name__}: {exc}"[:300]
                        )
                        continue
                    except asyncio.CancelledError:
                        current = asyncio.current_task()
                        cancelled_by_runtime = (
                            prewarm_task.cancelled()
                            and not (
                                current is not None and current.cancelling()
                            )
                        )
                        if cancelled_by_runtime:
                            skipped += 1
                            continue
                        await self._cancel_prewarm_task(prewarm_task)
                        raise
                    except Exception as exc:
                        failed += 1
                        self._stats["last_error"] = (
                            f"{type(exc).__name__}: {exc}"[:300]
                        )
                        continue
                    if prewarm_task.cancelled():
                        skipped += 1
                    elif prewarm_task.exception() is not None:
                        exc = prewarm_task.exception()
                        failed += 1
                        self._stats["last_error"] = (
                            f"{type(exc).__name__}: {exc}"[:300]
                        )
                    else:
                        ok += 1
                finally:
                    unregister = getattr(
                        self._runtime, "_unregister_shadow_stream", None,
                    )
                    if registered and callable(unregister):
                        try:
                            unregister(session_id, prewarm_task)
                        except Exception:
                            pass
        finally:
            self._running = False
            self._stats["runs"] += 1
            self._stats["attempts"] += attempts
            self._stats["ok"] += ok
            self._stats["failed"] += failed
            self._stats["skipped"] += skipped
            self._stats["last_run_at"] = _now_iso()
        return {
            "attempts": attempts,
            "ok": ok,
            "failed": failed,
            "skipped": skipped,
            "prompt_tokens": self._stats["prompt_tokens"],
            "cache_hit_tokens": self._stats["cache_hit_tokens"],
        }

    async def _consume(self, provider: Any, request: ChatRequest) -> None:
        """读完整个流（让请求完整结束），只保留用量统计，丢弃正文。"""
        prompt_tokens = 0
        cache_hit_tokens = 0

        def count(value: Any) -> int:
            if isinstance(value, bool):
                return 0
            try:
                return max(0, int(value or 0))
            except (TypeError, ValueError):
                return 0

        async for chunk in provider.stream(request):
            usage = getattr(chunk, "usage", None)
            if not isinstance(usage, dict):
                continue
            # Anthropic 在 message_start / message_delta 各发一份累计 usage
            # （prompt/cache 字段重复），同一流内按累计快照取最大值而不是相加。
            prompt_tokens = max(prompt_tokens, count(usage.get("prompt_tokens")))
            # 不同供应商的缓存命中字段名不同：DeepSeek 用 prompt_cache_hit_tokens，
            # Anthropic 用 cache_read_input_tokens。
            hit = count(usage.get("prompt_cache_hit_tokens"))
            if not hit:
                hit = count(usage.get("cache_read_input_tokens"))
            cache_hit_tokens = max(cache_hit_tokens, hit)
        if prompt_tokens:
            self._stats["prompt_tokens"] += prompt_tokens
        if cache_hit_tokens:
            self._stats["cache_hit_tokens"] += cache_hit_tokens

    # -- 后台循环 ---------------------------------------------------------
    async def loop(self) -> None:
        """按 interval 循环；停止信号到来立即退出（lifespan 取消时也安全）。"""
        while not self._stopped.is_set():
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self.interval)
                return  # 收到停止信号
            except asyncio.TimeoutError:
                pass
            if self._stopped.is_set():
                return
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # 任何意外都不能让后台任务静默死掉
                self._stats["last_error"] = f"{type(exc).__name__}: {exc}"[:300]

    def stop(self) -> None:
        self._stopped.set()

    # -- 观测 -------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "interval_seconds": self.interval,
            "max_sessions": self.max_sessions,
            "max_tokens": self.max_tokens,
            "tracked_sessions": len(self._prefixes),
            **self._stats,
        }
