"""Per-model tool-schema projection (ported from OpenCode's projection rules).

Most providers accept plain JSON Schema, but a few families reject shapes that
common tool schemas contain:

* **Gemini**: ``required`` may only name declared properties, draft-04 boolean
  ``exclusiveMinimum/Maximum`` are rejected, tuples must use ``prefixItems``,
  and unbounded recursive ``$ref`` loops are not allowed.
* **Moonshot / Kimi**: ``enum`` without a sibling ``type`` is rejected, ``$ref``
  must not carry siblings, and tuple arrays are flattened into ``anyOf``.

Everything else is passed through unchanged. The rules mirror
``sst/opencode`` ``packages/ai/src/protocols/utils/{tool-schema,gemini-json-schema}.ts``
so a schema that works there behaves the same here.
"""

from __future__ import annotations

import re
from typing import Any

SCHEMA_MAPS = frozenset({
    "properties", "patternProperties", "$defs", "definitions",
    "dependentSchemas", "dependencies",
})
VALUES = frozenset({"const", "default", "enum", "examples", "dependentRequired"})


def _is_record(value: Any) -> bool:
    return isinstance(value, dict)


def _is_number(value: Any) -> bool:
    # JSON numbers exclude booleans (``bool`` is a subclass of ``int``).
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _map_values(record: dict[str, Any], fn) -> dict[str, Any]:
    return {key: fn(value, key) for key, value in record.items()}


# -- Gemini ---------------------------------------------------------------


def _gemini_node(schema: Any) -> Any:
    if isinstance(schema, list):
        return [_gemini_node(item) for item in schema]
    if not _is_record(schema):
        return schema
    properties = schema.get("properties") if _is_record(schema.get("properties")) else None
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in VALUES:
            out[key] = value
        elif key in SCHEMA_MAPS and _is_record(value):
            out[key] = _map_values(value, lambda child, _name: _gemini_node(child))
        elif key == "required" and properties is not None and isinstance(value, list):
            out[key] = [name for name in value if isinstance(name, str) and name in properties]
        elif key == "exclusiveMinimum" and isinstance(value, bool):
            if value and _is_number(schema.get("minimum")):
                out[key] = schema["minimum"]
        elif key == "exclusiveMaximum" and isinstance(value, bool):
            if value and _is_number(schema.get("maximum")):
                out[key] = schema["maximum"]
        elif key == "minimum" and schema.get("exclusiveMinimum") is True:
            continue
        elif key == "maximum" and schema.get("exclusiveMaximum") is True:
            continue
        elif key == "items" and isinstance(value, list):
            out["prefixItems"] = [_gemini_node(item) for item in value]
        elif key == "additionalItems" and isinstance(schema.get("items"), list):
            out["items"] = _gemini_node(value)
        else:
            out[key] = _gemini_node(value)
    return out


def _cut_loops(schema: Any, target: str, safe: bool) -> Any:
    if isinstance(schema, list):
        return [_cut_loops(item, target, safe) for item in schema]
    if not _is_record(schema):
        return schema
    if schema.get("$ref") == target and not safe:
        return {}
    required = schema.get("required") if isinstance(schema.get("required"), list) else []

    def walk(value: Any, key: str) -> Any:
        if key in VALUES:
            return value
        if key == "items":
            return _cut_loops(value, target, safe or not (isinstance(schema.get("minItems"), (int, float)) and schema["minItems"] > 0))
        if key == "properties" and _is_record(value):
            return _map_values(value, lambda child, name: _cut_loops(child, target, safe or name not in required))
        if key in SCHEMA_MAPS and _is_record(value):
            return _map_values(value, lambda child, _name: _cut_loops(child, target, safe))
        return _cut_loops(value, target, safe)

    return _map_values(schema, walk)


def gemini(schema: dict[str, Any]) -> dict[str, Any]:
    normalized = _gemini_node(schema)
    if not _is_record(normalized):
        return {}
    prepared = _map_values(
        normalized,
        lambda value, key: _map_values(value, lambda definition, name: _cut_loops(definition, f"#/{key}/{name}", False))
        if key in {"$defs", "definitions"} and _is_record(value)
        else value,
    )
    result = _cut_loops(prepared, "#", False)
    return result if _is_record(result) else {}


# Conservative pre-scans: return False only when the projection is guaranteed to
# leave the schema structurally unchanged. They let :func:`for_model` skip the
# full deep copy/normalize passes for the common case (all built-in tool
# schemas), while a True result always takes the full projection path.
def _gemini_may_change(schema: Any) -> bool:
    if isinstance(schema, list):
        for item in schema:
            if isinstance(item, (dict, list)) and _gemini_may_change(item):
                return True
        return False
    if not isinstance(schema, dict):
        return False
    properties = schema.get("properties")
    if isinstance(properties, dict):
        required = schema.get("required")
        if isinstance(required, list):
            for name in required:
                if not isinstance(name, str) or name not in properties:
                    return True
    if isinstance(schema.get("exclusiveMinimum"), bool) or isinstance(
        schema.get("exclusiveMaximum"), bool
    ):
        return True
    if isinstance(schema.get("items"), list):
        return True
    if "$ref" in schema:
        return True
    for key, value in schema.items():
        if key in VALUES or not isinstance(value, (dict, list)):
            continue
        if _gemini_may_change(value):
            return True
    return False


def _moonshot_may_change(schema: Any) -> bool:
    if isinstance(schema, list):
        for item in schema:
            if isinstance(item, (dict, list)) and _moonshot_may_change(item):
                return True
        return False
    if not isinstance(schema, dict):
        return False
    if isinstance(schema.get("$ref"), str):
        return True
    if "type" in schema and schema["type"] is None:
        return True
    if isinstance(schema.get("enum"), list) and schema.get("type") is None:
        return True
    if (
        isinstance(schema.get("items"), list)
        or "prefixItems" in schema
        or "unevaluatedItems" in schema
    ):
        return True
    for key, value in schema.items():
        if key in VALUES or not isinstance(value, (dict, list)):
            continue
        if _moonshot_may_change(value):
            return True
    return False


# -- Moonshot / Kimi ------------------------------------------------------


def _enum_type(values: list[Any]) -> Any:
    types: list[str] = []
    for value in values:
        if value is None:
            kind = "null"
        elif isinstance(value, bool):
            kind = "boolean"
        elif isinstance(value, str):
            kind = "string"
        elif isinstance(value, (int, float)):
            # JSON numbers are one type (mirrors JS typeof in OpenCode).
            kind = "number"
        elif isinstance(value, list):
            kind = "array"
        elif isinstance(value, dict):
            # ``typeof {}`` is "object" in JS; Python must not leak "dict".
            kind = "object"
        else:
            # Non-JSON values cannot name a valid JSON Schema type.
            continue
        if kind not in types:
            types.append(kind)
    if len(types) == 1:
        return types[0]
    if len(types) == 2 and "null" in types:
        return [[t for t in types if t != "null"][0], "null"]  # type: ignore[return-value]
    return None


def _tuple_items(items: list[Any]) -> Any:
    projected = [_moonshot_node(item) for item in items]
    if not projected:
        return {}
    if len(projected) == 1:
        return projected[0]
    return {"anyOf": projected}


def _moonshot_node(schema: Any) -> Any:
    if isinstance(schema, list):
        return [_moonshot_node(item) for item in schema]
    if not _is_record(schema):
        return schema
    if isinstance(schema.get("$ref"), str):
        return {"$ref": schema["$ref"]}
    derived = None
    if schema.get("type") is None and isinstance(schema.get("enum"), list):
        derived = _enum_type(schema["enum"])
    out: dict[str, Any] = {}
    if derived is not None:
        out["type"] = derived
    for key, value in schema.items():
        if key == "type" and value is None:
            # 显式 "type": null 不能覆盖上面由 enum 推断出的类型，也不能把
            # 非法 null 写回输出；缺失时保持与未声明 type 一致。
            continue
        if key in VALUES:
            out[key] = value
        elif key in SCHEMA_MAPS and _is_record(value):
            out[key] = _map_values(value, lambda child, _name: _moonshot_node(child))
        elif key == "items":
            if isinstance(schema.get("prefixItems"), list):
                continue
            if isinstance(value, list):
                out[key] = _tuple_items(value)
                continue
            out[key] = _moonshot_node(value)
        elif key == "prefixItems":
            if not isinstance(value, list):
                if "items" not in schema:
                    out["items"] = {}
                continue
            rest: list[Any] = []
            if _is_record(schema.get("items")):
                rest = [schema["items"]]
            elif isinstance(schema.get("items"), list):
                rest = list(schema["items"])
            out["items"] = _tuple_items([*value, *rest])
        elif key == "unevaluatedItems":
            continue
        else:
            out[key] = _moonshot_node(value)
    return out


def moonshot(schema: dict[str, Any]) -> dict[str, Any]:
    projected = _moonshot_node(schema)
    return projected if _is_record(projected) else {}


# -- dispatch -------------------------------------------------------------


def object_root(schema: Any) -> dict[str, Any]:
    """Force a JSON object root (every provider requires one for tool args)."""
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    result = dict(schema)
    # OpenCode's objectRoot drops Effect-style empty-struct markers:
    # ``not: {type: "null"}`` and ``anyOf`` over a bare object schema.
    has_type = "type" in result
    if (not has_type or result.get("type") == "object") and result.get("not") == {"type": "null"}:
        result.pop("not")
    elif not has_type and isinstance(result.get("anyOf"), list):
        if any(_is_record(branch) and branch == {"type": "object"} for branch in result["anyOf"]):
            result.pop("anyOf")
    if "type" not in result:
        result = {"type": "object", **result}
    elif result.get("type") != "object":
        result["type"] = "object"
    if not isinstance(result.get("properties"), dict):
        result["properties"] = {}
    return result


_FAMILY_PATTERNS = (
    (re.compile(r"gemini", re.I), "gemini"),
    (re.compile(r"kimi|moonshot", re.I), "moonshot"),
)


def projection_family(model: str | None, sanitizer: str | None = None) -> str | None:
    """Resolve which projection family applies (``"gemini"``/``"moonshot"``/None)."""
    if sanitizer == "none":
        return None
    if sanitizer in {"gemini", "moonshot"}:
        return sanitizer
    if model:
        for pattern, family in _FAMILY_PATTERNS:
            if pattern.search(model):
                return family
    return None


def for_model(schema: Any, model: str | None, *, sanitizer: str | None = None) -> dict[str, Any]:
    """Project a tool schema for ``model``.

    ``sanitizer`` overrides detection (``"gemini"`` / ``"moonshot"`` / ``"none"``).
    """
    root = object_root(schema)
    family = projection_family(model, sanitizer)
    if family == "gemini":
        return gemini(root) if _gemini_may_change(root) else root
    if family == "moonshot":
        return moonshot(root) if _moonshot_may_change(root) else root
    return root
