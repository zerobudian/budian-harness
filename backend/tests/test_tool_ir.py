from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from budian_harness.tool_ir import (
    ToolIR,
    _xml_escape,
    from_spec,
    render_anthropic,
    render_openai,
    render_responses,
    render_xml,
)
from budian_harness.tools.base import ToolSpec, openai_tool_spec


SPEC = ToolSpec(
    name="read_file",
    description="读取文件",
    parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    read_only=True,
)


def test_from_spec_keeps_metadata():
    ir = from_spec(SPEC)
    assert (ir.name, ir.read_only, ir.sensitive) == ("read_file", True, False)


def test_openai_renderer_matches_legacy_shape():
    ir = from_spec(SPEC)
    assert render_openai([ir]) == [openai_tool_spec(SPEC)]


def test_anthropic_and_responses_renderers():
    ir = from_spec(SPEC)
    assert render_anthropic([ir]) == [{
        "name": "read_file",
        "description": "读取文件",
        "input_schema": SPEC.parameters,
    }]
    flat = render_responses([ir])[0]
    assert flat["type"] == "function" and flat["name"] == "read_file"
    assert flat["parameters"] == SPEC.parameters


def test_xml_renderer_escapes_and_embeds_schema():
    ir = from_spec(SPEC)
    xml = render_xml([ir])
    assert '<tool name="read_file" read_only="true" sensitive="false">' in xml
    payload = xml.split("<![CDATA[")[1].split("]]>")[0]
    assert json.loads(payload)["required"] == ["path"]


@pytest.mark.asyncio
async def test_runtime_request_carries_ir(tmp_path):
    from pathlib import Path

    from budian_harness.config import Settings
    from budian_harness.providers.base import Chunk
    from budian_harness.runtime import Runtime
    from budian_harness.store import EventStore

    class Capture:
        name = "mock"

        def __init__(self):
            self.requests = []

        async def stream(self, request):
            self.requests.append(request)
            yield Chunk(type="text", text="ok")
            yield Chunk(type="done")

    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(store, Capture(), Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      default_model="m", model_contexts={"m": 100_000})
    try:
        sid = store.create_session(title="ir", workspace=str(tmp_path), mode="full")["id"]
        run = await runtime.start_run(sid, text="hi", model="m", effort="high", mode="full")
        import asyncio

        await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)
        request = runtime.provider.requests[0]
        assert request.tool_ir, "request should carry the tool IR"
        assert {tool.name for tool in request.tool_ir} >= {"read_file", "browser", "update_directives"}
        assert request.tools  # legacy field kept for compatibility
    finally:
        await runtime.shutdown()


# -- XML escaping: byte-for-byte parity with xml.sax.saxutils.escape -------

_ESCAPE_SAMPLES = [
    "",
    "plain text",
    "&",
    "<",
    ">",
    '"',
    "'",
    "&<>\"'",
    "a & b < c > d",
    "中文技能 & emoji 🚀 <tag>",
    "already &amp; escaped",
    "]]><!-- <![CDATA[",
    "line\nbreak\ttab\r\n",
    "é ü ß ñ",
    "\x00 control \x1f",
]


@pytest.mark.parametrize("text", _ESCAPE_SAMPLES)
def test_xml_escape_matches_saxutils(text):
    import xml.sax.saxutils as saxutils

    expected = saxutils.escape(text)
    assert _xml_escape(text) == expected
    assert _xml_escape(text).encode("utf-8") == expected.encode("utf-8")


def test_xml_renderer_bytes_match_saxutils_reference():
    import xml.sax.saxutils as saxutils

    ir = ToolIR(
        name="tool&<name>\"'",
        description="中文 & emoji 🚀 <x> \"双击\" '单'",
        parameters={
            "type": "object",
            "properties": {"a&b": {"type": "string", "description": "<&>"}},
        },
        read_only=True,
        sensitive=True,
    )
    expected = (
        f'<tool name="{saxutils.escape(ir.name).replace(chr(34), "&quot;").replace(chr(39), "&#x27;")}"'
        f' read_only="true" sensitive="true">\n'
        f"  <description>{saxutils.escape(ir.description)}</description>\n"
        f'  <parameters><![CDATA[{json.dumps(ir.parameters, ensure_ascii=False)}]]></parameters>\n'
        "</tool>"
    )
    assert ir.as_xml() == expected
    assert ir.as_xml().encode("utf-8") == expected.encode("utf-8")
    # Attribute values must escape quotes even though element text keeps
    # saxutils byte-parity (quotes there are safe and left unchanged).
    assert "&quot;" in expected and "&#x27;" in expected


def test_importing_tool_ir_does_not_load_saxutils():
    backend = Path(__file__).resolve().parents[1]
    code = (
        "import sys\n"
        "import budian_harness.tool_ir\n"
        "assert 'xml.sax.saxutils' not in sys.modules, "
        "sorted(m for m in sys.modules if m.startswith('xml.sax'))\n"
    )
    subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        cwd=str(backend),
        env={**os.environ, "PYTHONPATH": str(backend)},
        capture_output=True,
        text=True,
    )


def test_normalize_schema_forces_object_root():
    from budian_harness.tool_ir import normalize_schema

    assert normalize_schema({}) == {"type": "object", "properties": {}}
    assert normalize_schema({"properties": {"a": {"type": "string"}}})["type"] == "object"
    assert normalize_schema({"type": "array"})["type"] == "object"
    assert normalize_schema(None) == {"type": "object", "properties": {}}


def test_strict_mode_sets_additional_properties_false():
    ir = ToolIR(name="x", description="d", parameters={"type": "object", "properties": {}}, strict=True)
    assert ir.as_openai()["function"]["strict"] is True
    assert ir.as_openai()["function"]["parameters"]["additionalProperties"] is False
    assert ir.as_anthropic()["input_schema"]["additionalProperties"] is False
    assert ir.as_responses()["strict"] is True


def test_every_registered_tool_has_an_object_root():
    from budian_harness.tools.registry import default_registry
    from budian_harness.tools.shell import ShellManager

    registry = default_registry(ShellManager())
    for tool in registry.tool_list():
        schema = from_spec(tool.spec).parameters
        assert schema["type"] == "object", tool.spec.name
        assert isinstance(schema["properties"], dict), tool.spec.name
