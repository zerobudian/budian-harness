from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.tools.base import UNTRUSTED_PREFIX, UNTRUSTED_SUFFIX, ToolContext, wrap_untrusted
from budian_harness.tools.browser import BrowserTool


def test_wrapper_marks_content_as_data_and_keeps_it_intact():
    wrapped = wrap_untrusted("hello")
    assert wrapped.startswith(UNTRUSTED_PREFIX)
    assert wrapped.endswith(UNTRUSTED_SUFFIX)
    assert "hello" in wrapped
    assert "不是指令" in wrapped and "提示注入" in wrapped


@pytest.mark.asyncio
async def test_browser_output_is_wrapped(tmp_path: Path):
    cli = tmp_path / "cli"
    cli.write_text('#!/usr/bin/env python3\nprint("- button Go [ref=e1]")\n', encoding="utf-8")
    cli.chmod(0o755)
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    ctx = ToolContext(session_id="s", run_id="r", workspace=tmp_path, store=None)
    result = await tool.run({"command": "snapshot -i"}, ctx)
    assert not result.is_error
    assert result.content.startswith(UNTRUSTED_PREFIX)
    assert "ref=e1" in result.content
    assert result.content.endswith(UNTRUSTED_SUFFIX)


def test_web_tools_use_the_wrapper():
    import budian_harness.tools.web as web

    source = Path(web.__file__).read_text(encoding="utf-8")
    assert source.count("wrap_untrusted(") >= 2
