from __future__ import annotations

import asyncio
import os
import re
import urllib.request
from typing import Any, Callable
from urllib.parse import urlsplit

from ..updates import (
    DEFAULT_MANIFEST_URL,
    UpdateError,
    fetch_manifest,
    normalize_manifest,
    parse_version,
    read_app_version,
    version_is_newer,
)
from .base import ToolContext, ToolResult, ToolSpec, wrap_untrusted


README_MAX_BYTES = 256 * 1024
README_URL_TEMPLATE = (
    "https://raw.githubusercontent.com/zerobudian/budian-harness/{branch}/README.md"
)
_BRANCH_PATTERN = re.compile(r"[A-Za-z0-9._/-]+")


def _readme_url(branch: str) -> str:
    branch = str(branch or "").strip()
    if (
        not branch
        or not _BRANCH_PATTERN.fullmatch(branch)
        or ".." in branch
        or branch.startswith("/")
        or branch.endswith("/")
    ):
        raise UpdateError("更新清单分支名无效")
    return README_URL_TEMPLATE.format(branch=branch)


def fetch_github_readme(branch: str, timeout: float = 6.0) -> str:
    url = _readme_url(branch)
    request = urllib.request.Request(
        url,
        headers={"Accept": "text/plain", "User-Agent": "budian-harness-updater/1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise UpdateError(f"GitHub README 返回 HTTP {response.status}")
            final = urlsplit(response.geturl())
            if final.scheme != "https" or final.hostname != "raw.githubusercontent.com":
                raise UpdateError("GitHub README 跳转到了非预期域名")
            raw = response.read(README_MAX_BYTES + 1)
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001 - network boundary
        raise UpdateError(f"无法获取 GitHub README（{type(exc).__name__}）") from exc
    if len(raw) > README_MAX_BYTES:
        raise UpdateError("GitHub README 过大")
    return raw.decode("utf-8", "replace")


class CheckHarnessUpdateTool:
    """只读检查 Budian Harness 自身更新；不安装、不改更新状态。"""

    spec = ToolSpec(
        name="check_harness_update",
        description=(
            "检查 Budian Harness 自身更新：从官方更新站（CF 更新清单）获取远端最新版本、发布时间和更新日志，"
            "同时从 GitHub 获取该仓库最新 README，并与当前本地界面版本比较。"
            "每次调用都会直接请求远端，不使用 1 小时自动检查节流；"
            "只读检查，不安装更新、不写入更新状态。更新清单或 README 单独失败时会返回其余可用内容。"
        ),
        parameters={"type": "object", "properties": {}},
        read_only=True,
    )

    def __init__(
        self,
        *,
        manifest_url: str | None = None,
        fetcher: Callable[[str], dict[str, Any]] | None = None,
        readme_fetcher: Callable[[str], str] | None = None,
        timeout: float = 6.0,
    ) -> None:
        self.manifest_url = manifest_url or os.getenv(
            "BUDIAN_UPDATE_MANIFEST_URL", DEFAULT_MANIFEST_URL
        )
        self._fetcher = fetcher or (lambda url: fetch_manifest(url, timeout=timeout))
        self._readme_fetcher = readme_fetcher or (
            lambda branch: fetch_github_readme(branch, timeout=timeout)
        )

    @staticmethod
    def _current_version(ctx: ToolContext) -> str | None:
        runtime = getattr(ctx, "runtime", None)
        if runtime is None:
            return None
        version = getattr(runtime, "app_version", None)
        if version:
            return str(version)
        settings = getattr(runtime, "settings", None)
        return read_app_version(getattr(settings, "ui_dir", None))

    @staticmethod
    def _format_changelog(entries: Any) -> str:
        if not isinstance(entries, list):
            return ""
        blocks: list[str] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            version = str(entry.get("version") or "").strip() or "（未注明版本）"
            date = str(entry.get("date") or "").strip()
            lines = [f"### {version}" + (f" — {date}" if date else "")]
            changes = entry.get("changes")
            if isinstance(changes, list):
                lines.extend(
                    f"- {change}" for change in changes if str(change).strip()
                )
            if len(lines) == 1:
                lines.append("- （无变更条目）")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        manifest: dict[str, Any] | None = None
        manifest_error = ""
        try:
            payload = await asyncio.to_thread(self._fetcher, self.manifest_url)
            manifest = normalize_manifest(payload)
        except UpdateError as exc:
            manifest_error = str(exc)
        except Exception as exc:  # noqa: BLE001 - tool boundary
            manifest_error = f"{type(exc).__name__}: {exc}"
        current = self._current_version(ctx)
        latest = ""
        update_available: bool | None = None
        local_ahead: bool | None = None
        branch = "main"
        released_at = ""
        changelog: Any = []
        changes_text = ""
        if manifest is not None:
            latest = str(manifest.get("version") or "")
            if (
                current
                and parse_version(current) is not None
                and parse_version(latest) is not None
            ):
                update_available = version_is_newer(latest, current)
                local_ahead = version_is_newer(current, latest)
            branch = str((manifest.get("source") or {}).get("branch") or "main")
            released_at = str(manifest.get("released_at") or "").strip()
            changelog = manifest.get("changelog") or []
            changes_text = self._format_changelog(changelog)
        readme_text = ""
        readme_error = ""
        readme_url = ""
        try:
            readme_url = _readme_url(branch)
            raw_readme = await asyncio.to_thread(self._readme_fetcher, branch)
            readme_text = "" if raw_readme is None else str(raw_readme)
        except UpdateError as exc:
            readme_error = str(exc)
        except Exception as exc:  # noqa: BLE001 - tool boundary
            readme_error = f"无法获取 GitHub README（{type(exc).__name__}: {exc}）"
        if not readme_error and not readme_text.strip():
            readme_error = "GitHub README 为空"
        if manifest is None and not readme_text:
            return ToolResult(
                f"检查更新失败：{manifest_error}\nGitHub README 获取失败：{readme_error}",
                is_error=True,
                data={
                    "current_version": current,
                    "manifest_url": self.manifest_url,
                    "manifest_error": manifest_error,
                    "readme_ref": branch,
                    "readme_error": readme_error,
                },
            )
        lines = [f"当前本地版本：{current or '未知'}"]
        if manifest is not None:
            lines.append(f"CF 更新站最新版本：{latest or '未知'}")
            if update_available is None:
                lines.append("状态：无法比较（当前版本号不可用或格式无效）")
            elif update_available:
                lines.append("状态：有可用更新")
            elif local_ahead:
                lines.append("状态：当前版本高于远端清单（本地领先）")
            else:
                lines.append("状态：已是最新")
            lines.append(f"更新清单：{self.manifest_url}")
            if released_at:
                lines.append(
                    f"CF 更新站发布时间：{wrap_untrusted(str(released_at))}"
                )
            if changes_text:
                lines.extend(["", "CF 更新站更新日志：", wrap_untrusted(changes_text)])
        else:
            lines.append(f"CF 更新站检查失败：{manifest_error}")
            lines.append(f"更新清单：{self.manifest_url}")
        if readme_text:
            lines.extend([
                "",
                f"GitHub 最新 README（{branch} 分支）：",
                wrap_untrusted(readme_text),
            ])
        elif readme_error:
            lines.extend(["", f"GitHub README 获取失败：{readme_error}"])
        return ToolResult(
            "\n".join(lines),
            data={
                "current_version": current,
                "latest_version": latest or None,
                "update_available": update_available,
                "local_ahead": local_ahead,
                "released_at": released_at or None,
                "changelog": changelog,
                "commit": manifest.get("commit") if manifest is not None else None,
                "manifest_url": self.manifest_url,
                "manifest_error": manifest_error or None,
                "readme_ref": branch,
                "readme_url": readme_url or None,
                "readme_error": readme_error or None,
            },
        )
