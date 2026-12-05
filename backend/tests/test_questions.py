from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import pytest

from budian_harness.questions import QuestionError, QuestionManager
from budian_harness.tools.ask import AskUserTool
from budian_harness.tools.base import ToolContext


def _manager(timeout: float = 5) -> tuple[QuestionManager, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []

    def emit(session_id: str, event_type: str, data: dict[str, Any]) -> None:
        events.append({
            "session_id": session_id,
            "type": event_type,
            "data": data,
        })

    return QuestionManager(emit=emit, timeout=timeout), events


async def _wait_pending(
    manager: QuestionManager,
    count: int = 1,
    session_id: str | None = None,
) -> list[dict[str, Any]]:
    for _ in range(200):
        items = manager.pending(session_id)
        if len(items) >= count:
            return items
        await asyncio.sleep(0)
    raise AssertionError("question did not become pending")


@dataclass(slots=True)
class _QuestionContext(ToolContext):
    questions: Any = None


def _context(
    manager: QuestionManager,
    tmp_path,
    *,
    session_id: str = "ses_ask",
    run_id: str = "run_ask",
) -> _QuestionContext:
    return _QuestionContext(
        session_id=session_id,
        run_id=run_id,
        workspace=tmp_path,
        store=None,
        questions=manager,
    )


async def test_ask_blocks_until_answered_and_emits_events(tmp_path):
    manager, events = _manager()
    task = asyncio.create_task(manager.ask("ses_1", "run_1", [{
        "question": "选择部署方式？",
        "options": [
            {"label": "本地", "description": "只在本机运行"},
            {"label": "远程"},
        ],
        "allow_custom": True,
    }]))
    pending = await _wait_pending(manager, session_id="ses_1")
    assert not task.done()

    payload = pending[0]
    assert payload["session_id"] == "ses_1"
    assert payload["run_id"] == "run_1"
    assert payload["question_id"]
    assert payload["questions"] == [{
        "id": "q1",
        "question": "选择部署方式？",
        "options": [
            {"label": "本地", "description": "只在本机运行"},
            {"label": "远程"},
        ],
        "allow_custom": True,
    }]

    asked = [event for event in events if event["type"] == "question.asked"]
    assert len(asked) == 1
    assert asked[0]["session_id"] == "ses_1"
    assert {
        "session_id", "run_id", "question_id", "questions",
    } <= set(asked[0]["data"])

    assert manager.answer(payload["question_id"], [
        {"question_id": "q1", "choice": "远程"},
    ]) is True

    result = await asyncio.wait_for(task, timeout=1)
    assert result["status"] == "answered"
    assert result["question_id"] == payload["question_id"]
    assert result["answers"] == [{"question_id": "q1", "choice": "远程"}]
    assert manager.pending() == []

    answered = [event for event in events if event["type"] == "question.answered"]
    assert len(answered) == 1
    assert answered[0]["data"]["answers"] == [
        {"question_id": "q1", "choice": "远程"},
    ]
    assert {
        "session_id", "run_id", "question_id", "questions",
    } <= set(answered[0]["data"])


async def test_multiple_questions_and_custom_answer():
    manager, _ = _manager()
    task = asyncio.create_task(manager.ask("ses_multi", "run_multi", [
        {
            "question": "选择语言？",
            "options": [{"label": "Python"}, {"label": "Rust"}],
        },
        {
            "question": "还有别的偏好吗？",
            "options": [],
            "allow_custom": True,
        },
    ]))
    pending = await _wait_pending(manager)
    question_id = pending[0]["question_id"]
    assert [item["id"] for item in pending[0]["questions"]] == ["q1", "q2"]

    assert manager.answer(question_id, [
        {"question_id": "q1", "choice": "B"},
        {"question_id": "q2", "choice": "", "custom_text": "希望有类型提示"},
    ]) is True

    result = await asyncio.wait_for(task, timeout=1)
    assert result["status"] == "answered"
    assert result["answers"] == [
        {"question_id": "q1", "choice": "Rust"},
        {"question_id": "q2", "choice": "", "custom_text": "希望有类型提示"},
    ]


async def test_timeout_returns_timeout_status():
    manager, events = _manager(timeout=0.05)
    result = await manager.ask("ses_timeout", "run_timeout", [{
        "question": "继续吗？",
        "options": [{"label": "是"}, {"label": "否"}],
    }])

    assert result["status"] == "timeout"
    assert result["question_id"]
    assert result["answers"] == []
    assert manager.pending() == []
    timeouts = [event for event in events if event["type"] == "question.timeout"]
    assert len(timeouts) == 1
    assert timeouts[0]["data"]["reason"] == "timeout"
    assert {
        "session_id", "run_id", "question_id", "questions",
    } <= set(timeouts[0]["data"])


@pytest.mark.parametrize("questions", [
    [],
    [{}],
    [{"question": "   "}],
    [{"question": "q", "options": "A"}],
    [{"question": "q", "options": [{"label": "A"}] * 7}],
    [{"question": "q", "options": [{"label": "A"}, {"label": "A"}]}],
    [{"question": "q", "options": [{"label": "  "}]}],
    [{"question": "q", "options": [], "allow_custom": "yes"}],
    ["not-an-object"],
])
async def test_invalid_questions_raise_without_pending(questions):
    manager, events = _manager()
    with pytest.raises(QuestionError):
        await manager.ask("ses_bad", "run_bad", questions)
    assert manager.pending() == []
    assert events == []


async def test_invalid_answers_keep_question_pending_then_valid_answer_works():
    manager, _ = _manager()
    task = asyncio.create_task(manager.ask("ses_bad_answer", "run_bad_answer", [{
        "question": "选择",
        "options": [{"label": "A"}, {"label": "B"}],
    }]))
    question_id = (await _wait_pending(manager))[0]["question_id"]

    with pytest.raises(QuestionError):
        manager.answer(question_id, [{"question_id": "q9", "choice": "A"}])
    with pytest.raises(QuestionError):
        manager.answer(question_id, [{"question_id": "q1", "choice": "Z"}])
    with pytest.raises(QuestionError):
        manager.answer(question_id, [])
    assert not task.done()
    assert len(manager.pending()) == 1

    assert manager.answer(question_id, [{"question_id": "q1", "choice": "A"}]) is True
    result = await asyncio.wait_for(task, timeout=1)
    assert result["status"] == "answered"


async def test_duplicate_answer_returns_false():
    manager, events = _manager()
    task = asyncio.create_task(manager.ask("ses_dup", "run_dup", [{
        "question": "继续吗？",
        "options": [{"label": "是"}],
    }]))
    question_id = (await _wait_pending(manager))[0]["question_id"]

    assert manager.answer(question_id, [{"question_id": "q1", "choice": "是"}]) is True
    assert manager.answer(question_id, [{"question_id": "q1", "choice": "是"}]) is False

    await asyncio.wait_for(task, timeout=1)
    assert manager.answer(question_id, [{"question_id": "q1", "choice": "是"}]) is False
    answered = [event for event in events if event["type"] == "question.answered"]
    assert len(answered) == 1


async def test_pending_filters_by_session_and_clears():
    manager, _ = _manager()
    first = asyncio.create_task(manager.ask("ses_a", "run_a", [{
        "question": "A 的问题",
        "options": [{"label": "好"}],
    }]))
    second = asyncio.create_task(manager.ask("ses_b", "run_b", [{
        "question": "B 的问题",
        "options": [{"label": "好"}],
    }]))
    await _wait_pending(manager, count=2)

    assert len(manager.pending()) == 2
    assert [item["session_id"] for item in manager.pending("ses_a")] == ["ses_a"]
    assert [item["session_id"] for item in manager.pending("ses_b")] == ["ses_b"]
    assert manager.pending("ses_missing") == []

    manager.answer(manager.pending("ses_a")[0]["question_id"], [
        {"question_id": "q1", "choice": "好"},
    ])
    await asyncio.wait_for(first, timeout=1)
    assert [item["session_id"] for item in manager.pending()] == ["ses_b"]

    manager.cancel_run("run_b")
    result = await asyncio.wait_for(second, timeout=1)
    assert result["status"] == "timeout"
    assert manager.pending() == []


async def test_cancel_run_only_unblocks_matching_run():
    manager, events = _manager()
    cancelled = asyncio.create_task(manager.ask("ses_c", "run_cancel", [{
        "question": "会被取消",
        "options": [{"label": "好"}],
    }]))
    kept = asyncio.create_task(manager.ask("ses_c", "run_keep", [{
        "question": "继续等待",
        "options": [{"label": "好"}],
    }]))
    await _wait_pending(manager, count=2)

    manager.cancel_run("run_cancel")
    assert [item["run_id"] for item in manager.pending()] == ["run_keep"]
    result = await asyncio.wait_for(cancelled, timeout=1)
    assert result["status"] == "timeout"
    assert result["answers"] == []

    remaining = manager.pending()
    assert len(remaining) == 1
    assert remaining[0]["run_id"] == "run_keep"
    assert not kept.done()

    timeout_events = [
        event for event in events
        if event["type"] == "question.timeout"
        and event["data"]["run_id"] == "run_cancel"
    ]
    assert len(timeout_events) == 1
    assert timeout_events[0]["data"]["reason"] == "cancelled"

    manager.answer(remaining[0]["question_id"], [{"question_id": "q1", "choice": "好"}])
    kept_result = await asyncio.wait_for(kept, timeout=1)
    assert kept_result["status"] == "answered"


async def test_ask_user_tool_returns_summary_and_json(tmp_path):
    manager, events = _manager()
    tool = AskUserTool()
    assert tool.spec.name == "ask_user"

    result = await asyncio.wait_for(tool.run({
        "questions": [{
            "question": "使用哪个数据库？",
            "options": [
                {"label": "SQLite", "description": "本地文件"},
                {"label": "Postgres"},
            ],
            "allow_custom": True,
        }],
    }, _context(manager, tmp_path)), timeout=1)

    assert result.is_error is False
    assert result.data["status"] == "pending"
    assert "问题已排队" in result.content
    assert (
        json.loads(result.content.rsplit("\n\n", 1)[-1])["question_id"]
        == result.data["question_id"]
    )

    pending = manager.pending("ses_ask")
    assert len(pending) == 1
    question_id = pending[0]["question_id"]
    assert result.data["question_id"] == question_id
    assert pending[0]["questions"] == [{
        "id": "q1",
        "question": "使用哪个数据库？",
        "options": [
            {"label": "SQLite", "description": "本地文件"},
            {"label": "Postgres"},
        ],
        "allow_custom": True,
    }]

    assert manager.answer(question_id, [
        {"question_id": "q1", "choice": "SQLite", "custom_text": "先用本地"},
    ]) is True

    assert manager.pending() == []
    answered = [event for event in events if event["type"] == "question.answered"]
    assert len(answered) == 1
    assert answered[0]["data"]["question_id"] == question_id
    assert answered[0]["data"]["answers"] == [
        {"question_id": "q1", "choice": "SQLite", "custom_text": "先用本地"},
    ]


async def test_ask_user_tool_returns_pending_without_blocking(tmp_path):
    manager, events = _manager(timeout=600)
    tool = AskUserTool()

    result = await asyncio.wait_for(tool.run({
        "questions": [{"question": "还在吗？", "options": [{"label": "在"}]}],
    }, _context(manager, tmp_path)), timeout=0.5)

    assert result.is_error is False
    assert result.data["status"] == "pending"
    assert "问题已排队" in result.content
    assert (
        json.loads(result.content.rsplit("\n\n", 1)[-1])["question_id"]
        == result.data["question_id"]
    )

    pending = manager.pending("ses_ask")
    assert len(pending) == 1
    assert pending[0]["question_id"] == result.data["question_id"]
    # 未回答前只发出 asked，不会产生 answered/timeout。
    assert [event["type"] for event in events] == ["question.asked"]


async def test_ask_user_tool_requires_question_manager(tmp_path):
    ctx = ToolContext(
        session_id="ses_missing",
        run_id="run_missing",
        workspace=tmp_path,
        store=None,
    )
    result = await AskUserTool().run({
        "questions": [{"question": "有人吗？", "options": []}],
    }, ctx)
    assert result.is_error is True
    assert "QuestionManager" in result.content
