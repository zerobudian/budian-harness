from __future__ import annotations

from typing import Any

from .base import Tool, openai_tool_spec
from .agents import (
    BroadcastAgentMessageTool,
    KillAgentTool,
    ListAgentsTool,
    SendAgentMessageTool,
    SpawnAgentTool,
)
from .assignments import (
    AcceptAssignmentTool,
    CancelAssignmentTool,
    ListAssignmentsTool,
    ReworkAssignmentTool,
)
from .ask import AskUserTool
from .browser import BrowserTool
from .directives import UpdateDirectivesTool
from .experience import UpdateExperienceTool
from .files import (
    EditFileTool,
    GlobTool,
    GrepTool,
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
)
from .repo_map import RepoMapTool
from .history import ReadHistoryTool, SearchHistoryTool
from .image import ReadImageTool
from .present import PresentFilesTool
from .schedule import ScheduleTaskTool
from .skill import InstallSkillTool, ReadSkillTool
from .update import CheckHarnessUpdateTool
from .web import WebFetchTool, WebSearchTool
from .shell import (
    ShellManager,
    ShellReadTool,
    ShellStartTool,
    ShellStopTool,
    ShellTool,
    WaitTool,
)
from .state import (
    BlockGoalTool,
    CompleteGoalTool,
    DeleteGoalTool,
    EditGoalTool,
    PauseGoalTool,
    ResumeGoalTool,
    SetGoalTool,
    StartGoalTool,
    UpdatePlanTool,
)


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self._tools = {tool.spec.name: tool for tool in tools}

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def tool_list(self) -> list[Tool]:
        return list(self._tools.values())

    def specs(self) -> list[dict[str, Any]]:
        return [openai_tool_spec(tool.spec) for tool in self._tools.values()]

    def spec(self, name: str):
        tool = self._tools.get(name)
        return tool.spec if tool else None


def default_registry(shells: ShellManager, mcp_manager=None) -> ToolRegistry:
    tools = [
        ReadFileTool(),
        WriteFileTool(),
        EditFileTool(),
        ListDirTool(),
        GlobTool(),
        GrepTool(),
        RepoMapTool(),
        ShellTool(shells),
        ShellStartTool(shells),
        ShellReadTool(shells),
        ShellStopTool(shells),
        WaitTool(),
        UpdatePlanTool(),
        SetGoalTool(),
        EditGoalTool(),
        StartGoalTool(),
        CompleteGoalTool(),
        BlockGoalTool(),
        PauseGoalTool(),
        ResumeGoalTool(),
        DeleteGoalTool(),
        AskUserTool(),
        SpawnAgentTool(),
        SendAgentMessageTool(),
        BroadcastAgentMessageTool(),
        ListAgentsTool(),
        KillAgentTool(),
        ListAssignmentsTool(),
        AcceptAssignmentTool(),
        ReworkAssignmentTool(),
        CancelAssignmentTool(),
        SearchHistoryTool(),
        ReadHistoryTool(),
        ReadSkillTool(),
        InstallSkillTool(),
        ReadImageTool(),
        PresentFilesTool(),
        ScheduleTaskTool(),
        WebSearchTool(),
        WebFetchTool(),
        CheckHarnessUpdateTool(),
        BrowserTool(),
        UpdateDirectivesTool(),
        UpdateExperienceTool(),
    ]
    if mcp_manager is not None and mcp_manager.has_servers():
        from .mcp import MCPCallTool, MCPListTool
        tools.extend([MCPListTool(mcp_manager), MCPCallTool(mcp_manager)])
    return ToolRegistry(tools)
