"""Tests for skill-spec -> Anthropic native tool schema conversion."""
from app.llm.tool_schema import skill_spec_to_tool, skill_specs_to_anthropic


def test_convert_single():
    spec = {"name": "set_volume", "description": "Set volume", "args_schema": {"level": "0-100"}}
    t = skill_spec_to_tool(spec)
    assert t["name"] == "set_volume"
    assert t["input_schema"]["type"] == "object"
    prop = t["input_schema"]["properties"]["level"]
    assert prop["type"] == "string"
    assert prop["description"] == "0-100"


def test_convert_empty_args():
    tools = skill_specs_to_anthropic([{"name": "time_date", "description": "time", "args_schema": {}}])
    assert len(tools) == 1
    assert tools[0]["input_schema"]["properties"] == {}


def test_real_specs_convert():
    from app.skills import get_tool_specs, register_all
    from app.skills.registry import _skills
    _skills.clear()
    register_all()
    tools = skill_specs_to_anthropic(get_tool_specs())
    assert len(tools) >= 42
    for t in tools:
        assert "name" in t and "description" in t
        assert t["input_schema"]["type"] == "object"
        assert isinstance(t["input_schema"]["properties"], dict)
