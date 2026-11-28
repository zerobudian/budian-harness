"""``ask_user`` tool: block on the question manager and summarize the answer."""

from __future__ import annotations

import json
from typing import Any

from ..questions import MAX_OPTIONS, QuestionError, QuestionManager
from .base import ToolContext, ToolResult, ToolSpec


class AskUserTool:
    """Ask the user one or more multiple-choice questions.

    The manager is attached to the dynamically extended ``ToolContext`` as
    ``ctx.questions`` (``ToolContext`` uses ``slots=True``, so the runtime is
    expected to provide a context subclass or equivalent object carrying it).
    """

    spec = ToolSpec(
        name="ask_user",
        description=(
            "向用户提问（非阻塞）。支持一次提交多个问题，每题可带 "
            f"0-{MAX_OPTIONS} 个预设选项（UI 显示为 A/B/C），并可用 allow_custom "
            "允许用户补充自定义选项。调用后立即返回，用户回答会在下一轮工具调用时注入。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "description": "要询问用户的问题列表，至少 1 题",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {
                                "type": "string",
                                "description": "问题文本",
                            },
                            "options": {
                                "type": "array",
                                "description": "预设选项，最多 6 个；可为空数组",
                                "maxItems": MAX_OPTIONS,
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {
                                            "type": "string",
                                            "description": "选项文本",
                                        },
                                        "description": {
                                            "type": "string",
                                            "description": "选项补充说明",
                                        },
                                    },
                                    "required": ["label"],
                                },
                            },
                            "allow_custom": {
                                "type": "boolean",
                                "description": "是否允许用户补充自定义选项，默认 false",
                            },
                        },
                        "required": ["question"],
                    },
                },
            },
            "required": ["questions"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        manager = getattr(ctx, "questions", None)
        if manager is None:
            return ToolResult(
                "QuestionManager 未配置：当前上下文无法向用户提问（缺少 ctx.questions）。",
                is_error=True,
            )
        if not isinstance(manager, QuestionManager) and not hasattr(manager, "create"):
            return ToolResult(
                "ctx.questions 不是有效的 QuestionManager。",
                is_error=True,
            )

        raw_questions = args.get("questions")
        if not isinstance(raw_questions, list):
            return ToolResult("questions 必须是数组。", is_error=True)

        try:
            result = manager.create(ctx.session_id, ctx.run_id, raw_questions)
        except QuestionError as exc:
            return ToolResult(f"问题参数无效：{exc}", is_error=True)

        content = (
            f"问题已排队，等待用户回答（{result['question_id']}）。"
            "你可以继续工作，回答会在下一轮工具调用时通知你。\n\n"
            + json.dumps(result, ensure_ascii=False)
        )
        return ToolResult(content, is_error=False, data={"status": "pending", **result})


def _render(result: dict[str, Any], questions: list[Any]) -> str:
    status = result.get("status")
    if status == "timeout":
        lines = ["等待用户回答超时，用户未作答。"]
        texts = [
            str(item.get("question", "")).strip()
            for item in questions
            if isinstance(item, dict)
        ]
        if texts:
            lines.append("未回答的问题：")
            lines.extend(f"{index}. {text}" for index, text in enumerate(texts, start=1))
        lines.append("")
        lines.append(json.dumps(result, ensure_ascii=False))
        return "\n".join(lines)

    answers = result.get("answers") or []
    lines = [f"用户已回答 {len(answers)} 道问题："]
    for answer in answers:
        if not isinstance(answer, dict):
            continue
        question_id = str(answer.get("question_id") or "")
        text = _question_text(questions, question_id)
        choice = str(answer.get("choice") or "").strip()
        custom = str(answer.get("custom_text") or "").strip()
        if choice and custom:
            reply = f"{choice}（补充：{custom}）"
        elif custom:
            reply = f"自定义：{custom}"
        else:
            reply = choice or "（未选择）"
        prefix = f"{question_id}: " if question_id else ""
        lines.append(f"- {prefix}{text or '（问题）'} → {reply}")
    lines.append("")
    lines.append(json.dumps(result, ensure_ascii=False))
    return "\n".join(lines)


def _question_text(questions: list[Any], question_id: str) -> str:
    if question_id.startswith("q"):
        try:
            index = int(question_id[1:]) - 1
        except ValueError:
            return ""
        if 0 <= index < len(questions):
            item = questions[index]
            if isinstance(item, dict):
                return str(item.get("question", "")).strip()
    return ""


__all__ = ["AskUserTool"]
