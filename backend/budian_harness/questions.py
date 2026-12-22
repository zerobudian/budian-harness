"""Blocking "ask the user" question manager.

The agent asks one or more questions with preset options (A/B/C style).  The
tool call blocks on an ``asyncio.Future`` until the user answers, the request
times out, or the run is cancelled.  Every state change is emitted as an event
so the UI can render the question panel above the input box.

TODO(non-blocking): the PRD also allows advisory questions that do not block a
run.  That mode is intentionally not implemented yet; only the reliable
blocking path lives here.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from .ids import new_id

MAX_OPTIONS = 6
_LETTERS = "ABCDEF"
_CANCELLED = object()


class QuestionError(Exception):
    """Raised when a question payload or an answer is invalid."""


class QuestionManager:
    """Coordinate blocking questions between tools and the UI.

    ``emit`` follows the runtime convention ``emit(session_id, event_type,
    payload)``; when omitted, events are simply discarded.
    """

    def __init__(
        self,
        emit: Callable[[str, str, dict[str, Any]], Any] | None = None,
        timeout: float = 600,
    ):
        self.emit = emit
        self.timeout = timeout
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._run_pending: dict[str, set[str]] = {}
        self._meta: dict[str, dict[str, Any]] = {}

    # -- public API -------------------------------------------------------

    def create(
        self,
        session_id: str,
        run_id: str,
        questions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Register a non-blocking question and return immediately."""
        normalized = self._normalize_questions(questions)
        question_id = new_id("q")
        payload = {
            "question_id": question_id,
            "session_id": session_id,
            "run_id": run_id,
            "questions": normalized,
        }
        self._meta[question_id] = payload
        self._run_pending.setdefault(run_id, set()).add(question_id)
        try:
            self._emit(session_id, "question.asked", payload)
        except BaseException:
            self._discard(question_id, run_id)
            raise
        return payload

    async def ask(
        self,
        session_id: str,
        run_id: str,
        questions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Ask the user and block until answered or timed out."""

        normalized = self._normalize_questions(questions)
        question_id = new_id("q")
        payload = {
            "question_id": question_id,
            "session_id": session_id,
            "run_id": run_id,
            "questions": normalized,
        }
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        # 先登记 future 再发 question.asked：同步的 emit 处理器可能在事件回调里
        # 立即 answer/cancel_run，不能让那次结果落在尚未注册的 future 上。
        self._meta[question_id] = payload
        self._pending[question_id] = future
        self._run_pending.setdefault(run_id, set()).add(question_id)
        try:
            self._emit(session_id, "question.asked", payload)
        except BaseException:
            self._discard(question_id, run_id)
            if not future.done():
                future.cancel()
            raise
        question_id = payload["question_id"]

        timed_out = False
        timed_out_owned = False
        try:
            try:
                answers = await asyncio.wait_for(future, timeout=self.timeout)
            except asyncio.TimeoutError:
                timed_out = True
                # wait_for 取消 future 后，cancel_run 可能已在本次协程恢复前
                # 摘掉 meta 并发出 timeout(cancelled)。只有仍由本次持有 payload
                # 时才发最终 timeout，避免单次 ask 出现两条 timeout 事件。
                timed_out_owned = self._meta.get(question_id) is payload
                answers = None
        except asyncio.CancelledError:
            still_pending = self._meta.get(question_id) is payload
            self._discard(question_id, run_id)
            if still_pending:
                self._emit(session_id, "question.timeout", {
                    **payload,
                    "reason": "cancelled",
                })
            raise
        finally:
            self._discard(question_id, run_id)

        if timed_out:
            if timed_out_owned:
                self._emit(session_id, "question.timeout", {
                    **payload,
                    "reason": "timeout",
                })
            return {
                "status": "timeout",
                "question_id": question_id,
                "answers": [],
            }
        if answers is _CANCELLED:
            # cancel_run 已发出 question.timeout(reason=cancelled)，不再重复发。
            return {
                "status": "timeout",
                "question_id": question_id,
                "answers": [],
            }
        if answers is None:
            self._emit(session_id, "question.timeout", {
                **payload,
                "reason": "cancelled",
            })
            return {
                "status": "timeout",
                "question_id": question_id,
                "answers": [],
            }

        return {
            "status": "answered",
            "question_id": question_id,
            "answers": answers,
        }

    def answer_normalized(
        self, question_id: str, answers: list[dict[str, Any]],
    ) -> list[dict[str, Any]] | None:
        """Resolve a pending question and return the canonical stored answers."""

        payload = self._meta.get(question_id)
        if payload is None:
            return None
        future = self._pending.get(question_id)
        if future is not None and future.done():
            return None

        normalized = self._normalize_answers(payload["questions"], answers)
        run_id = payload.get("run_id")
        # 先清理状态再发 answered：即使 emit 抛错也不会留下幽灵 pending。
        self._discard(question_id, run_id)
        if future is not None and not future.done():
            future.set_result(normalized)
        self._emit(payload["session_id"], "question.answered", {
            **payload,
            "answers": normalized,
        })
        return normalized

    def answer(self, question_id: str, answers: list[dict[str, Any]]) -> bool:
        """Resolve a pending question.  Duplicate or stale answers return False."""

        return self.answer_normalized(question_id, answers) is not None

    def pending(self, session_id: str | None = None) -> list[dict[str, Any]]:
        """Return unresolved questions, optionally filtered by session."""

        return [
            dict(payload)
            for payload in self._meta.values()
            if session_id is None or payload.get("session_id") == session_id
        ]

    def cancel_run(self, run_id: str) -> None:
        """Unblock every question waiting for a cancelled run."""

        cancelled: list[dict[str, Any]] = []
        for question_id in list(self._run_pending.get(run_id, ())):
            payload = self._meta.pop(question_id, None)
            future = self._pending.pop(question_id, None)
            if future is not None and not future.done():
                # A sentinel result (instead of Future.cancel) keeps the tool
                # ``await`` from turning into a task cancellation.
                future.set_result(_CANCELLED)
            if payload is not None:
                cancelled.append(payload)
        self._run_pending.pop(run_id, None)
        for payload in cancelled:
            self._emit(payload["session_id"], "question.timeout", {
                **payload,
                "reason": "cancelled",
            })

    def _discard(self, question_id: str, run_id: Any) -> None:
        self._pending.pop(question_id, None)
        self._meta.pop(question_id, None)
        pending = self._run_pending.get(run_id)
        if pending is not None:
            pending.discard(question_id)
            if not pending:
                self._run_pending.pop(run_id, None)

    # -- validation -------------------------------------------------------

    @staticmethod
    def _normalize_questions(questions: Any) -> list[dict[str, Any]]:
        if not isinstance(questions, list) or not questions:
            raise QuestionError("至少需要提供 1 个问题。")

        normalized: list[dict[str, Any]] = []
        for index, raw in enumerate(questions, start=1):
            if not isinstance(raw, dict):
                raise QuestionError(f"第 {index} 个问题必须是对象。")
            text = raw.get("question")
            if not isinstance(text, str) or not text.strip():
                raise QuestionError(f"第 {index} 个问题的 question 不能为空。")

            raw_options = raw.get("options", [])
            if not isinstance(raw_options, list):
                raise QuestionError(f"第 {index} 个问题的 options 必须是数组。")
            if len(raw_options) > MAX_OPTIONS:
                raise QuestionError(
                    f"第 {index} 个问题最多支持 {MAX_OPTIONS} 个选项。"
                )

            options: list[dict[str, str]] = []
            labels: set[str] = set()
            for option_index, option in enumerate(raw_options, start=1):
                if not isinstance(option, dict):
                    raise QuestionError(
                        f"第 {index} 个问题的第 {option_index} 个选项必须是对象。"
                    )
                label = option.get("label")
                if not isinstance(label, str) or not label.strip():
                    raise QuestionError(
                        f"第 {index} 个问题的第 {option_index} 个选项 label 不能为空。"
                    )
                label = label.strip()
                if label in labels:
                    raise QuestionError(
                        f"第 {index} 个问题的选项 label 重复：{label}。"
                    )
                labels.add(label)
                item = {"label": label}
                description = option.get("description")
                if isinstance(description, str) and description.strip():
                    item["description"] = description.strip()
                options.append(item)

            allow_custom = raw.get("allow_custom", False)
            if not isinstance(allow_custom, bool):
                raise QuestionError(
                    f"第 {index} 个问题的 allow_custom 必须是布尔值。"
                )
            if not options and not allow_custom:
                raise QuestionError(
                    f"第 {index} 个问题没有选项时必须允许自定义回答（allow_custom=true）。"
                )

            normalized.append({
                "id": f"q{index}",
                "question": text.strip(),
                "options": options,
                "allow_custom": allow_custom,
            })
        return normalized

    @staticmethod
    def _normalize_answers(
        questions: list[dict[str, Any]],
        answers: Any,
    ) -> list[dict[str, Any]]:
        if not isinstance(answers, list) or not answers:
            raise QuestionError("answers 必须是非空数组。")

        by_id = {question["id"]: question for question in questions}
        seen: set[str] = set()
        normalized: list[dict[str, Any]] = []
        for index, raw in enumerate(answers, start=1):
            if not isinstance(raw, dict):
                raise QuestionError(f"第 {index} 个回答必须是对象。")
            answer_id = raw.get("question_id")
            if not isinstance(answer_id, str) or not answer_id:
                raise QuestionError(f"第 {index} 个回答缺少 question_id。")
            if answer_id not in by_id:
                raise QuestionError(f"未知的题号：{answer_id}。")
            if answer_id in seen:
                raise QuestionError(f"题号重复：{answer_id}。")
            seen.add(answer_id)

            question = by_id[answer_id]
            options = question["options"]
            labels = [option["label"] for option in options]

            raw_choice = raw.get("choice", "")
            if raw_choice is None:
                raw_choice = ""
            if not isinstance(raw_choice, str):
                raise QuestionError(f"题 {answer_id} 的 choice 必须是字符串。")
            choice = raw_choice.strip()
            if choice:
                choice = _canonical_choice(choice, labels)

            raw_custom = raw.get("custom_text")
            if raw_custom is None:
                raw_custom = ""
            if not isinstance(raw_custom, str):
                raise QuestionError(
                    f"题 {answer_id} 的 custom_text 必须是字符串。"
                )
            custom_text = raw_custom.strip()
            if custom_text and not question["allow_custom"]:
                raise QuestionError(f"题 {answer_id} 不允许自定义选项。")

            if not choice and not custom_text:
                raise QuestionError(
                    f"题 {answer_id} 必须选择预设选项或提供自定义内容。"
                )
            if choice and choice not in labels and not question["allow_custom"]:
                raise QuestionError(f"题 {answer_id} 的选项无效：{choice}。")

            item = {"question_id": answer_id, "choice": choice}
            if custom_text:
                item["custom_text"] = custom_text
            normalized.append(item)

        return normalized

    # -- events -----------------------------------------------------------

    def _emit(self, session_id: str, event_type: str, data: dict[str, Any]) -> None:
        if self.emit is not None:
            self.emit(session_id, event_type, data)


def _canonical_choice(choice: str, labels: list[str]) -> str:
    """Accept an exact label, a case-insensitive label, or an A/B/C letter."""

    if choice in labels:
        return choice
    folded = choice.casefold()
    matches = [label for label in labels if label.casefold() == folded]
    if len(matches) == 1:
        return matches[0]
    if len(choice) == 1:
        position = _LETTERS.find(choice.upper())
        if 0 <= position < len(labels):
            return labels[position]
    return choice


__all__ = ["MAX_OPTIONS", "QuestionError", "QuestionManager"]
