from __future__ import annotations

import re
import zipfile
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any

from ..path_policy import (
    is_credential_path_resolved,
    is_pseudo_fs_resolved,
    is_under_data_dir,
)
from ..skills import SkillError
from .base import ToolContext, ToolResult, ToolSpec
from .files import _denied_path


def _skill_source_denied(ctx: ToolContext, source: Path) -> str | None:
    denied = _denied_path(ctx, source, resolved=True)
    if denied:
        return denied
    if is_pseudo_fs_resolved(source):
        return f"拒绝访问伪文件系统：{source}"
    if is_credential_path_resolved(source):
        return f"拒绝从敏感凭据路径安装 Skill：{source}"
    data_dir = getattr(ctx, "data_dir", None)
    if data_dir and is_under_data_dir(source, data_dir):
        return f"拒绝从应用数据目录安装 Skill：{source}"
    return None


def _skill_zip_member_denied(source: Path) -> str | None:
    """Reject archive members that target unsafe or credential-like paths."""

    if source.suffix.lower() != ".zip":
        return None
    try:
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                raw = info.filename
                if not isinstance(raw, str) or "\x00" in raw or "\\" in raw:
                    return None  # SkillManager rejects unsafe member paths
                path = PurePosixPath(raw)
                if raw.startswith("/") or path.is_absolute() or ".." in path.parts:
                    return None  # preserve SkillManager's "unsafe path" error
                if is_credential_path_resolved(Path("/__skill_archive__").joinpath(*path.parts)):
                    return f"压缩包包含敏感凭据路径成员：{raw!r}"
    except (OSError, zipfile.BadZipFile):
        return None  # SkillManager reports the concrete archive error later
    return None


class InstallSkillTool:
    spec = ToolSpec(
        name="install_skill",
        description="安装工作区 Skill（.md/.zip）；同名替换，不下载、不执行脚本。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "工作区内 Skill 文件路径"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        manager = getattr(ctx.runtime, "skill_manager", None)
        if manager is None:
            return ToolResult("当前运行时不支持 Skill。", is_error=True)
        raw = args.get("path")
        if not isinstance(raw, str) or not raw.strip():
            return ToolResult("请提供工作区内的本地 Skill 文件路径。", is_error=True)
        if raw.startswith(("//", "\\\\")) or (
            not Path(raw).is_absolute() and re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", raw.lstrip())
        ):
            return ToolResult("仅支持本地 Skill 文件路径，不接受 URL 或网络路径。", is_error=True)
        try:
            workspace = ctx.workspace.resolve(strict=True)
            source = (workspace / raw).resolve(strict=True)
            if not source.is_relative_to(workspace):
                return ToolResult("Skill 文件必须位于当前工作区内。", is_error=True)
            if not source.is_file():
                return ToolResult("Skill 路径必须指向普通文件。", is_error=True)
        except (OSError, RuntimeError, ValueError):
            return ToolResult("无法解析工作区内的 Skill 文件路径。", is_error=True)
        denied = _skill_source_denied(ctx, source)
        if denied:
            return ToolResult(denied, is_error=True)
        member_denied = _skill_zip_member_denied(source)
        if member_denied:
            return ToolResult(member_denied, is_error=True)
        try:
            installed = manager.install(source)
        except (SkillError, OSError) as exc:
            return ToolResult(f"Skill 安装失败：{exc}", is_error=True)
        return ToolResult(f"已安装 Skill：{installed['name']}。", data={"skill": installed})


class ReadSkillTool:
    spec = ToolSpec(
        name="read_skill",
        description="读取已安装 Skill 的完整 SKILL.md。",
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Skill 名"}},
            "required": ["name"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = getattr(ctx, "runtime", None)
        manager = getattr(runtime, "skill_manager", None) if runtime else None
        if manager is None:
            return ToolResult("当前运行时不支持 Skill。", is_error=True)
        skill = manager.get_skill(str(args["name"]))
        if skill is None:
            return ToolResult(f"Skill 不存在：{args['name']}", is_error=True)
        content = skill.get("content", "")
        return ToolResult(
            f"# Skill: {skill.get('name')}\n\n{content}",
            data={"skill": {key: value for key, value in skill.items() if key != "content"}},
        )
