"""Round 24 schema/IR property tests.

Covers:
* Moonshot enum type inference for JSON object values (no Python ``"dict"``
  type leaking onto the wire) and safe handling of non-JSON values.
* Gemini draft-04 boolean bounds with non-numeric ``minimum``/``maximum``.
* ``object_root`` parity with OpenCode's empty-struct markers and
  ``normalize_schema`` delegation.
* ``from_spec`` strict/Responses-dict fidelity and renderer ``sanitizer``
  overrides.
* The projection pre-scan fast path: it must never hide a real projection
  change, and ``for_model`` must match full projection exactly.
* Renderer payload contracts, name/order preservation, strict mode, input
  immutability and determinism under randomized tool sets.
"""

from __future__ import annotations

import copy
import json
import random
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from budian_harness.tool_ir import (
    ToolIR,
    from_spec,
    normalize_schema,
    render_anthropic,
    render_openai,
    render_responses,
    render_xml,
)
from budian_harness.tool_schema import (
    _gemini_may_change,
    _moonshot_may_change,
    for_model,
    gemini,
    moonshot,
    object_root,
)
from budian_harness.tools.base import openai_tool_spec
from budian_harness.tools.registry import default_registry
from budian_harness.tools.shell import ShellManager


# -- deterministic findings ---------------------------------------------------


def test_moonshot_infers_object_type_for_object_enums():
    out = moonshot({
        "type": "object",
        "properties": {
            "obj": {"enum": [{"a": 1}]},
            "nullable": {"enum": [{"a": 1}, None]},
            "mixed": {"enum": [{"a": 1}, "a"]},
            "untyped": {"type": None, "enum": [{"b": 2}]},
            "list": {"enum": [[1], [2]]},
            "boolean": {"enum": [True, False]},
        },
    })
    props = out["properties"]
    assert props["obj"]["type"] == "object"
    assert props["nullable"]["type"] == ["object", "null"]
    assert "type" not in props["mixed"]
    assert props["untyped"]["type"] == "object"
    assert props["list"]["type"] == "array"
    assert props["boolean"]["type"] == "boolean"
    assert "dict" not in json.dumps(props, ensure_ascii=False)


def test_moonshot_enum_unknown_python_values_do_not_emit_python_type_names():
    out = moonshot({
        "type": "object",
        "properties": {
            "weird": {"enum": [{1, 2}]},
            "known": {"enum": [{"a": 1}]},
        },
    })
    assert "type" not in out["properties"]["weird"]
    assert out["properties"]["known"]["type"] == "object"


def test_gemini_boolean_exclusive_bounds_require_numeric_minimum_maximum():
    schema = {
        "type": "object",
        "properties": {
            "ok_min": {"type": "integer", "minimum": 3, "exclusiveMinimum": True},
            "ok_max": {"type": "number", "maximum": 9.5, "exclusiveMaximum": True},
            "bool_min": {"minimum": True, "exclusiveMinimum": True},
            "bool_max": {"maximum": False, "exclusiveMaximum": True},
            "off": {"minimum": 1, "exclusiveMinimum": False},
        },
    }
    props = gemini(schema)["properties"]
    assert props["ok_min"] == {"type": "integer", "exclusiveMinimum": 3}
    assert props["ok_max"] == {"type": "number", "exclusiveMaximum": 9.5}
    assert props["bool_min"] == {}
    assert props["bool_max"] == {}
    assert props["off"] == {"minimum": 1}
    for prop in props.values():
        if "exclusiveMinimum" in prop:
            assert not isinstance(prop["exclusiveMinimum"], bool)
        if "exclusiveMaximum" in prop:
            assert not isinstance(prop["exclusiveMaximum"], bool)


def test_object_root_drops_effect_empty_struct_markers():
    assert object_root({"not": {"type": "null"}}) == {"type": "object", "properties": {}}
    assert object_root({
        "description": "keep",
        "anyOf": [{"type": "object"}, {"type": "null"}],
    }) == {"type": "object", "description": "keep", "properties": {}}
    assert object_root({
        "type": "object",
        "not": {"type": "null"},
        "properties": {"a": {"type": "string"}},
    }) == {"type": "object", "properties": {"a": {"type": "string"}}}

    # Non-marker shapes must be preserved.
    non_marker = object_root({"anyOf": [{"type": "object", "properties": {}}]})
    assert non_marker["type"] == "object"
    assert non_marker["anyOf"] == [{"type": "object", "properties": {}}]
    extra_not = object_root({"not": {"type": "null", "description": "x"}})
    assert extra_not["not"] == {"type": "null", "description": "x"}

    # IR normalization delegates to the same rules.
    assert normalize_schema({"not": {"type": "null"}}) == object_root({
        "not": {"type": "null"}
    })


def test_object_root_preserves_required_properties_and_additional_properties():
    schema = {
        "properties": {"a": {"type": "string"}},
        "required": ["a"],
        "additionalProperties": False,
    }
    for root in (
        object_root(schema),
        normalize_schema(schema),
        for_model(schema, "gpt-6"),
    ):
        assert root["type"] == "object"
        assert root["properties"] == {"a": {"type": "string"}}
        assert root["required"] == ["a"]
        assert root["additionalProperties"] is False
    assert object_root({"additionalProperties": {"type": "string"}})[
        "additionalProperties"
    ] == {"type": "string"}


def test_from_spec_openai_dict_preserves_strict_and_chat_shape():
    spec = {
        "type": "function",
        "function": {
            "name": "strict_tool",
            "description": "desc",
            "parameters": {
                "type": "object",
                "properties": {"x": {"type": "string"}},
                "required": ["x"],
            },
            "strict": True,
        },
    }
    ir = from_spec(spec)
    assert ir.name == "strict_tool"
    assert ir.description == "desc"
    assert ir.strict is True
    rendered = render_openai([ir])[0]["function"]
    assert rendered["strict"] is True
    assert rendered["parameters"]["additionalProperties"] is False
    assert rendered["parameters"]["required"] == ["x"]


def test_from_spec_accepts_flat_responses_function_dict():
    spec = {
        "type": "function",
        "name": "flat_tool",
        "description": "flat desc",
        "parameters": {
            "type": "object",
            "properties": {"n": {"type": "integer"}},
            "required": ["n"],
        },
        "strict": True,
    }
    ir = from_spec(spec)
    assert (ir.name, ir.description, ir.strict) == ("flat_tool", "flat desc", True)
    rendered = render_responses([ir])[0]
    assert rendered["name"] == "flat_tool"
    assert rendered["parameters"]["properties"] == {"n": {"type": "integer"}}
    assert rendered["parameters"]["additionalProperties"] is False


def test_from_spec_spec_object_preserves_strict_flag():
    spec = SimpleNamespace(
        name="ns_tool",
        description="ns desc",
        parameters={"type": "object", "properties": {}},
        read_only=True,
        sensitive=True,
        strict=True,
    )
    ir = from_spec(spec)
    assert (ir.read_only, ir.sensitive, ir.strict) == (True, True, True)
    assert ir.as_anthropic()["strict"] is True


def test_renderers_honor_sanitizer_override():
    tool = ToolIR(
        name="x",
        description="d",
        parameters={"type": "object", "properties": {"k": {"enum": ["a"]}}},
    )

    for renderer, extract in (
        (render_openai, lambda r: r[0]["function"]["parameters"]),
        (render_responses, lambda r: r[0]["parameters"]),
        (render_anthropic, lambda r: r[0]["input_schema"]),
    ):
        # sanitizer="none" opts out even for a Gemini model name.
        plain = extract(renderer([tool], "gemini-3.8-pro", sanitizer="none"))
        assert "type" not in plain["properties"]["k"]
        # Explicit sanitizer wins over a non-matching model name.
        moon = extract(renderer([tool], "gpt-6", sanitizer="moonshot"))
        assert moon["properties"]["k"]["type"] == "string"
        gem = extract(renderer([tool], "gpt-6", sanitizer="gemini"))
        assert "type" not in gem["properties"]["k"]

    xml_moon = render_xml([tool], "gpt-6", sanitizer="moonshot")
    assert '"type": "string"' in xml_moon
    xml_none = render_xml([tool], "gemini-3.8-pro", sanitizer="none")
    assert '"type": "string"' not in xml_none


def test_projected_copies_ir_and_preserves_metadata():
    original = {
        "type": "object",
        "properties": {"k": {"enum": ["a"]}},
        "required": ["k"],
    }
    ir = ToolIR(
        name="n", description="d", parameters=original,
        read_only=True, sensitive=True, strict=True,
    )
    for model, sanitizer in (
        ("gpt-6", None),
        ("gemini-3.8-pro", None),
        ("moonshotai/kimi-k3", None),
        (None, "none"),
        ("gpt-6", "moonshot"),
    ):
        projected = ir.projected(model, sanitizer=sanitizer)
        assert projected is not ir
        assert (
            projected.name, projected.description, projected.read_only,
            projected.sensitive, projected.strict,
        ) == ("n", "d", True, True, True)
        assert projected.parameters is not ir.parameters
        assert ir.parameters == original
    assert ir.projected() is ir


def test_moonshot_projection_preserves_unrelated_schema_fields_and_order():
    schema = {
        "type": "object",
        "properties": {
            "a": {"type": "string", "enum": ["x", "y"]},
            "b": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["a", "b"],
        "additionalProperties": False,
        "description": "top",
    }
    snapshot = copy.deepcopy(schema)
    for model in ("gpt-6", "gemini-3.8-pro", "moonshotai/kimi-k3"):
        out = for_model(schema, model)
        assert out["properties"] == snapshot["properties"]
        assert list(out["properties"]) == ["a", "b"]
        assert out["required"] == ["a", "b"]
        assert out["additionalProperties"] is False
        assert out["description"] == "top"
    assert schema == snapshot


def test_xml_roundtrip_with_projection_and_cdata_split():
    tool = ToolIR(
        name='n"<&',
        description="d & <x>",
        parameters={
            "type": "object",
            "properties": {
                "s": {
                    "type": "string",
                    "default": "a]]>b",
                    "enum": ["p]]>q"],
                }
            },
        },
        read_only=True,
        sensitive=True,
    )
    root = ET.fromstring(render_xml([tool], model="moonshotai/kimi-k3"))
    node = root.find("tool")
    assert node is not None
    assert node.get("name") == 'n"<&'
    assert node.get("read_only") == "true"
    assert node.get("sensitive") == "true"
    assert node.find("description").text == "d & <x>"
    params = json.loads(node.find("parameters").text)
    assert params["properties"]["s"]["default"] == "a]]>b"
    assert params["properties"]["s"]["enum"] == ["p]]>q"]


# -- randomized / property tests ---------------------------------------------


def _random_schema(rng: random.Random, depth: int = 2) -> object:
    if depth <= 0:
        return rng.choice([
            {"type": "string"},
            {"type": "integer", "minimum": 0},
            {"type": "number", "minimum": 0, "exclusiveMinimum": True},
            {"enum": ["a", "b"]},
            {"enum": [{"a": 1}]},
            {"enum": [{"a": 1}, None]},
            {"type": "boolean"},
            {"$ref": "#/$defs/Node"},
        ])
    kind = rng.choice(["object", "array", "tuple", "enum", "nullable", "anyof", "refobj"])
    if kind == "object":
        props = {f"p{i}": _random_schema(rng, depth - 1) for i in range(rng.randint(1, 3))}
        schema: dict[str, object] = {"type": "object", "properties": props}
        if rng.random() < 0.6:
            required = [p for p in props if rng.random() < 0.6]
            if rng.random() < 0.2:
                required.append("missing")
            if required:
                schema["required"] = required
        if rng.random() < 0.3:
            schema["additionalProperties"] = rng.choice([False, True, {"type": "string"}])
        return schema
    if kind == "array":
        return {
            "type": "array",
            "items": _random_schema(rng, depth - 1),
            "minItems": rng.choice([0, 1]),
        }
    if kind == "tuple":
        return {
            "type": "array",
            "items": [_random_schema(rng, depth - 1) for _ in range(rng.randint(0, 2))],
        }
    if kind == "enum":
        return {"enum": rng.choice([
            ["a", "b"], [1, 2], [{"a": 1}], [{"a": 1}, None],
            [None, "x"], ["a", 1], [True, False],
        ])}
    if kind == "nullable":
        return {
            "type": None,
            "enum": rng.choice([["a"], [None, "a"], [{"a": 1}, None]]),
        }
    if kind == "anyof":
        return {"anyOf": [_random_schema(rng, depth - 1) for _ in range(rng.randint(1, 3))]}
    return {"$ref": "#/$defs/Node", "description": "sibling"}


def _random_document(rng: random.Random) -> dict[str, object]:
    schema = _random_schema(rng, 3)
    if rng.random() < 0.5 and isinstance(schema, dict):
        schema = {
            "type": "object",
            "properties": {"value": schema},
            "$defs": {
                "Node": {
                    "type": "object",
                    "properties": {"next": {"$ref": "#/$defs/Node"}},
                    "required": ["next"],
                }
            },
        }
    return schema if isinstance(schema, dict) else {"type": "object", "properties": {}}


def _random_tool_ir(rng: random.Random, index: int) -> ToolIR:
    return ToolIR(
        name=f"tool_{index}",
        description=f"desc {index} & <x>",
        parameters=_random_document(rng),
        read_only=rng.random() < 0.5,
        sensitive=rng.random() < 0.5,
        strict=rng.random() < 0.3,
    )


def test_for_model_matches_full_projection_randomized():
    rng = random.Random(20261224)
    models = [
        ("gemini-3.8-pro", "gemini"),
        ("google/gemini-3.8-flash", "gemini"),
        ("moonshotai/kimi-k3", "moonshot"),
        ("kimi-k2", "moonshot"),
        ("gpt-6", None),
        (None, None),
    ]
    for _ in range(220):
        schema = _random_document(rng)
        snapshot = copy.deepcopy(schema)
        root = object_root(schema)
        for model, family in models:
            out = for_model(schema, model)
            expected = (
                gemini(root) if family == "gemini"
                else moonshot(root) if family == "moonshot"
                else root
            )
            assert out == expected, (model, schema)
            json.dumps(out)
        assert for_model(schema, "gemini-3.8-pro", sanitizer="none") == root
        assert for_model(schema, "gpt-6", sanitizer="moonshot") == moonshot(root)
        assert for_model(schema, "gpt-6", sanitizer="gemini") == gemini(root)
        assert schema == snapshot


def test_projection_prescan_never_hides_a_real_change_randomized():
    rng = random.Random(2401)
    gemini_changed = 0
    moonshot_changed = 0
    for _ in range(320):
        root = object_root(_random_document(rng))
        if _gemini_may_change(root):
            gemini_changed += 1
        else:
            assert gemini(root) == root
        if _moonshot_may_change(root):
            moonshot_changed += 1
        else:
            assert moonshot(root) == root
    # The generator must exercise both paths, not only the fast path.
    assert 0 < gemini_changed < 320
    assert 0 < moonshot_changed < 320


@pytest.mark.parametrize(
    ("model", "seed"),
    [
        (None, 101),
        ("gpt-6", 102),
        ("gemini-3.8-pro", 103),
        ("moonshotai/kimi-k3", 104),
    ],
)
def test_renderer_contracts_and_determinism_randomized(model, seed):
    rng = random.Random(seed)
    for _ in range(35):
        tools = [_random_tool_ir(rng, i) for i in range(rng.randint(1, 4))]
        snapshots = [copy.deepcopy(tool.parameters) for tool in tools]
        names = [tool.name for tool in tools]

        openai = render_openai(tools, model)
        responses = render_responses(tools, model)
        anthropic = render_anthropic(tools, model)
        xml = render_xml(tools, model)
        assert openai == render_openai(tools, model)
        assert responses == render_responses(tools, model)
        assert anthropic == render_anthropic(tools, model)
        assert xml == render_xml(tools, model)

        assert [item["function"]["name"] for item in openai] == names
        assert [item["name"] for item in responses] == names
        assert [item["name"] for item in anthropic] == names
        xml_root = ET.fromstring(xml)
        assert [node.get("name") for node in xml_root.findall("tool")] == names

        for index, tool in enumerate(tools):
            root = object_root(tool.parameters)
            if model and "gemini" in model:
                expected = gemini(root)
            elif model and ("kimi" in model or "moonshot" in model):
                expected = moonshot(root)
            else:
                expected = root
            if tool.strict:
                expected = {**expected, "additionalProperties": False}
            description = tool.description

            chat = openai[index]
            assert set(chat) == {"type", "function"}
            assert chat["type"] == "function"
            fn = chat["function"]
            assert set(fn) == ({"name", "description", "parameters", "strict"} if tool.strict else {
                "name", "description", "parameters",
            })
            assert (fn["name"], fn["description"]) == (tool.name, description)
            assert fn["parameters"] == expected
            if tool.strict:
                assert fn["strict"] is True

            flat = responses[index]
            assert set(flat) == ({"type", "name", "description", "parameters", "strict"}
                                 if tool.strict else {"type", "name", "description", "parameters"})
            assert (flat["type"], flat["name"], flat["description"]) == (
                "function", tool.name, description,
            )
            assert flat["parameters"] == expected

            anth = anthropic[index]
            assert set(anth) == ({"name", "description", "input_schema", "strict"}
                                 if tool.strict else {"name", "description", "input_schema"})
            assert (anth["name"], anth["description"]) == (tool.name, description)
            assert anth["input_schema"] == expected

            assert tool.parameters == snapshots[index]
            assert json.dumps(expected, ensure_ascii=False)


def test_registry_renderers_preserve_names_and_shapes_across_models():
    registry = default_registry(ShellManager())
    specs = [tool.spec for tool in registry.tool_list()]
    tools = [from_spec(spec) for spec in specs]
    names = [spec.name for spec in specs]
    assert render_openai(tools) == [openai_tool_spec(spec) for spec in specs]
    for model in (None, "gpt-6", "gemini-3.8-pro", "moonshotai/kimi-k3"):
        assert [t["function"]["name"] for t in render_openai(tools, model)] == names
        assert [t["name"] for t in render_responses(tools, model)] == names
        assert [t["name"] for t in render_anthropic(tools, model)] == names
        xml_root = ET.fromstring(render_xml(tools, model))
        assert [node.get("name") for node in xml_root.findall("tool")] == names
    # Rendering twice with the same model produces identical compact bytes.
    for model in ("gpt-6", "gemini-3.8-pro", "moonshotai/kimi-k3"):
        first = json.dumps(render_openai(tools, model), ensure_ascii=False, separators=(",", ":"))
        second = json.dumps(render_openai(tools, model), ensure_ascii=False, separators=(",", ":"))
        assert first == second
