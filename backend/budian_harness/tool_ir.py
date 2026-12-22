"""Vendor-neutral tool IR and per-provider renderers.

Tools are *defined* once as :class:`ToolIR` (name, description, JSON Schema,
permission flags). Each provider adapter renders that IR into its own wire
format, so adding a provider means adding a renderer instead of rewriting
every tool definition:

* ``render_openai``    — Chat Completions ``{"type": "function", ...}``
* ``render_responses`` — Responses API flat function object
* ``render_anthropic`` — Messages ``{"name", "description", "input_schema"}``
* ``render_xml``       — model-native XML block, for endpoints that turn a
  tool IR into their own native tool syntax (the endpoint, not the harness,
  decides how the XML is interpreted)

The IR is deliberately a plain dataclass with no provider imports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

from .tool_schema import for_model, object_root, projection_family

# ``xml.sax.saxutils`` pulls in ``urllib.request`` (~300 ms cold) just for
# escape(); this table is byte-identical to its default (only ``&``, ``<`` and
# ``>`` are escaped, never quotes).
_XML_ESCAPE_TABLE = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})
# XML 属性值还需要转义引号（双引号包属性值；单引号一并转义以保持稳定）。
_XML_ATTR_ESCAPE_TABLE = str.maketrans({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;",
})


def _xml_escape(text: str) -> str:
    return text.translate(_XML_ESCAPE_TABLE)


def _xml_attr_escape(text: str) -> str:
    return text.translate(_XML_ATTR_ESCAPE_TABLE)


def _xml_cdata(text: str) -> str:
    # CDATA 内不能出现 "]]>"；拆成相邻的两个 CDATA 段，解析后的文本不变。
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def normalize_schema(schema: Any) -> dict[str, Any]:
    """Guarantee an object root.

    Almost every provider rejects a tool schema whose root is ``{}`` or a bare
    ``properties`` map (OpenCode calls this "object root"). Normalizing once in
    the IR keeps every renderer and every provider happy.
    """
    return object_root(schema)


@dataclass(slots=True)
class ToolIR:
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    read_only: bool = False
    sensitive: bool = False
    # Strict mode (OpenAI/Anthropic): the model must match the schema exactly.
    strict: bool = False

    def __post_init__(self) -> None:
        self.parameters = normalize_schema(self.parameters)

    def projected(self, model: str | None = None, *, sanitizer: str | None = None) -> "ToolIR":
        """Return a copy whose schema is projected for ``model`` (Gemini/Moonshot)."""
        if not model and sanitizer is None:
            return self
        family = projection_family(model, sanitizer)
        if family is None:
            return ToolIR(
                name=self.name,
                description=self.description,
                parameters=self.parameters,
                read_only=self.read_only,
                sensitive=self.sensitive,
                strict=self.strict,
            )
        parameters = for_model(self.parameters, model, sanitizer=sanitizer)
        if family == "moonshot":
            # Moonshot requires ``$ref`` to carry no siblings. Re-running
            # normalize_schema on the projected schema would add
            # ``type``/``properties`` back next to a root ``$ref``.
            projected = object.__new__(ToolIR)
            projected.name = self.name
            projected.description = self.description
            projected.parameters = parameters
            projected.read_only = self.read_only
            projected.sensitive = self.sensitive
            projected.strict = self.strict
            return projected
        return ToolIR(
            name=self.name,
            description=self.description,
            parameters=parameters,
            read_only=self.read_only,
            sensitive=self.sensitive,
            strict=self.strict,
        )

    def as_openai(self) -> dict[str, Any]:
        function: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }
        if self.strict:
            function["strict"] = True
            function["parameters"] = {**self.parameters, "additionalProperties": False}
        return {"type": "function", "function": function}

    def as_responses(self) -> dict[str, Any]:
        payload = {"type": "function", "name": self.name,
                   "description": self.description, "parameters": self.parameters}
        if self.strict:
            payload["strict"] = True
            payload["parameters"] = {**self.parameters, "additionalProperties": False}
        return payload

    def as_anthropic(self) -> dict[str, Any]:
        payload = {"name": self.name, "description": self.description,
                   "input_schema": self.parameters}
        if self.strict:
            payload["strict"] = True
            payload["input_schema"] = {**self.parameters, "additionalProperties": False}
        return payload

    def as_xml(self) -> str:
        return (
            f'<tool name="{_xml_attr_escape(self.name)}"'
            f' read_only="{str(self.read_only).lower()}"'
            f' sensitive="{str(self.sensitive).lower()}">\n'
            f"  <description>{_xml_escape(self.description)}</description>\n"
            f"  <parameters>{_xml_cdata(json.dumps(self.parameters, ensure_ascii=False))}</parameters>\n"
            "</tool>"
        )


def from_spec(spec: Any) -> ToolIR:
    """Build IR from a tool spec object (``ToolSpec``) or an OpenAI dict."""
    if isinstance(spec, dict):
        function = spec.get("function")
        if not isinstance(function, dict):
            # Accept both Chat Completions (``{"function": {...}}``) and
            # Responses flat function objects.
            function = spec
        return ToolIR(
            name=str(function.get("name") or ""),
            description=str(function.get("description") or ""),
            parameters=function.get("parameters") or {"type": "object", "properties": {}},
            strict=bool(function.get("strict", False)),
        )
    return ToolIR(
        name=str(spec.name),
        description=str(spec.description),
        parameters=dict(spec.parameters or {"type": "object", "properties": {}}),
        read_only=bool(getattr(spec, "read_only", False)),
        sensitive=bool(getattr(spec, "sensitive", False)),
        strict=bool(getattr(spec, "strict", False)),
    )


def render_openai(
    tools: Iterable[ToolIR],
    model: str | None = None,
    *,
    sanitizer: str | None = None,
) -> list[dict[str, Any]]:
    return [tool.projected(model, sanitizer=sanitizer).as_openai() for tool in tools]


def render_responses(
    tools: Iterable[ToolIR],
    model: str | None = None,
    *,
    sanitizer: str | None = None,
) -> list[dict[str, Any]]:
    return [tool.projected(model, sanitizer=sanitizer).as_responses() for tool in tools]


def render_anthropic(
    tools: Iterable[ToolIR],
    model: str | None = None,
    *,
    sanitizer: str | None = None,
) -> list[dict[str, Any]]:
    return [tool.projected(model, sanitizer=sanitizer).as_anthropic() for tool in tools]


def render_xml(
    tools: Iterable[ToolIR],
    model: str | None = None,
    *,
    sanitizer: str | None = None,
) -> str:
    return (
        "<tools>\n"
        + "\n".join(tool.projected(model, sanitizer=sanitizer).as_xml() for tool in tools)
        + "\n</tools>"
    )
