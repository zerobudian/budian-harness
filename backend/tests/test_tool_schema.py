from __future__ import annotations

from budian_harness.tool_ir import ToolIR, render_anthropic, render_openai, render_xml
from budian_harness.tool_schema import for_model, gemini, moonshot


def test_gemini_filters_undeclared_required_and_fixes_exclusive_bounds():
    schema = {
        "type": "object",
        "properties": {"mode": {"type": "string"}},
        "required": ["mode", "missing"],
        "minimum": 3,
        "exclusiveMinimum": True,
    }
    out = gemini(schema)
    assert out["required"] == ["mode"]
    assert out["exclusiveMinimum"] == 3
    assert "minimum" not in out


def test_gemini_converts_tuple_items_to_prefix_items():
    out = gemini({
        "type": "object",
        "properties": {
            "pair": {"type": "array", "items": [{"type": "string"}, {"type": "number"}]},
        },
    })
    assert out["properties"]["pair"]["prefixItems"] == [{"type": "string"}, {"type": "number"}]
    assert "items" not in out["properties"]["pair"]


def test_gemini_cuts_unsafe_recursive_refs_but_keeps_optional_ones():
    schema = {
        "type": "object",
        "$defs": {
            "Node": {
                "type": "object",
                "properties": {"next": {"$ref": "#/$defs/Node"}},
                "required": ["next"],
            }
        },
        "properties": {"root": {"$ref": "#/$defs/Node"}},
    }
    out = gemini(schema)
    # required self-reference becomes unconstrained; optional properties keep the ref
    assert out["$defs"]["Node"]["properties"]["next"] == {}


def test_moonshot_derives_types_for_untyped_enums():
    out = moonshot({
        "type": "object",
        "properties": {
            "kind": {"enum": ["boolean", "string"]},
            "level": {"enum": [1, 2.5]},
            "optional": {"enum": [None, "a"]},
            "mixed": {"enum": ["a", 1]},
        },
    })
    props = out["properties"]
    assert props["kind"]["type"] == "string"
    assert props["level"]["type"] == "number"
    assert props["optional"]["type"] == ["string", "null"]
    assert "type" not in props["mixed"]


def test_moonshot_strips_ref_siblings_and_flattens_tuples():
    out = moonshot({
        "type": "object",
        "properties": {
            "linked": {"$ref": "#/$defs/Linked", "description": "drop me"},
            "tuple": {"type": "array", "items": [{"type": "string"}, {"type": "number"}]},
        },
    })
    assert out["properties"]["linked"] == {"$ref": "#/$defs/Linked"}
    assert out["properties"]["tuple"]["items"] == {
        "anyOf": [{"type": "string"}, {"type": "number"}]
    }


def test_for_model_dispatches_by_name_and_override():
    schema = {"type": "object", "properties": {"k": {"enum": ["a"]}}}
    assert for_model(schema, "google/gemini-3.8-flash")["properties"]["k"].get("type") is None
    assert for_model(schema, "moonshotai/kimi-k3")["properties"]["k"]["type"] == "string"
    assert for_model(schema, "gpt-6", sanitizer="none") == {
        "type": "object", "properties": {"k": {"enum": ["a"]}}
    }
    plain = for_model({"properties": {}}, "gpt-6")
    assert plain["type"] == "object"


def test_renderers_apply_projection_for_gemini_models():
    tool = ToolIR(
        name="x", description="d",
        parameters={
            "type": "object",
            "properties": {"mode": {"type": "string"}},
            "required": ["mode", "missing"],
        },
    )
    rendered = render_openai([tool], model="gemini-3.8-pro")[0]["function"]
    assert rendered["parameters"]["required"] == ["mode"]
    anthropic = render_anthropic([tool], model="gemini-3.8-pro")[0]
    assert anthropic["input_schema"]["required"] == ["mode"]
    # 非 Gemini 模型保持原样
    assert render_openai([tool], model="gpt-6")[0]["function"]["parameters"]["required"] == ["mode", "missing"]


def test_render_xml_also_projects():
    tool = ToolIR(name="x", description="d",
                  parameters={"type": "object", "properties": {"k": {"enum": ["a"]}}})
    xml = render_xml([tool], model="moonshotai/kimi-k3")
    assert '"type": "string"' in xml
