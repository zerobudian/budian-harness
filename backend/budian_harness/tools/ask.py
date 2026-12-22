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
            "向用户提问（非阻塞）：可多题，每题 "
            f"0-{MAX_OPTIONS} 预设选项（A/B/C），allow_custom 可补充；"
            "立即返回，回答下轮注入。"
        ),
        allowed_in_plan=True,
        parameters={
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "description": "问题列表（≥1 题）",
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
                                "description": "预设选项（≤6 个，可空）",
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
                                            "description": "选项说明",
                                        },
                                    },
                                    "required": ["label"],
                                },
                            },
                            "allow_custom": {
                                "type": "boolean",
                                "description": "允许自定义补充，默认 false",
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
                "QuestionManager 未配置：当前上下文无法向用户提问（缺少 ctx.questions）。"
                "子代理请用 send_agent_message(target=parent) 联系主代理。",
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
