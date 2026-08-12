"""Tests for MCP tool-descriptor translation and config."""
import app.config as cfg
from app.mcp.schema import (
    is_available,
    mcp_tool_to_anthropic,
    mcp_tool_to_spec,
    mcp_tools_to_anthropic,
)

TOOL = {
    "name": "get_weather",
    "description": "Get weather",
    "inputSchema": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
}


def test_to_anthropic_preserves_schema():
    t = mcp_tool_to_anthropic(TOOL)
    assert t["name"] == "get_weather"
    assert t["input_schema"]["properties"]["city"]["type"] == "string"
    assert t["input_schema"]["required"] == ["city"]


def test_prefix_namespacing():
    t = mcp_tool_to_anthropic(TOOL, prefix="mcp__srv__")
    assert t["name"] == "mcp__srv__get_weather"


def test_missing_schema_defaults_to_object():
    t = mcp_tool_to_anthropic({"name": "x", "description": "d"})
    assert t["input_schema"] == {"type": "object", "properties": {}}


def test_to_spec_extracts_args():
    s = mcp_tool_to_spec(TOOL, server="srv")
    assert s["category"] == "mcp"
    assert s["server"] == "srv"
    assert s["risk_tier"] == "network"
    assert s["args_schema"]["city"] == "City name"


def test_tools_to_anthropic_list():
    out = mcp_tools_to_anthropic([TOOL, {"name": "y", "description": ""}], prefix="p_")
    assert [t["name"] for t in out] == ["p_get_weather", "p_y"]


def test_is_available_returns_bool():
    assert isinstance(is_available(), bool)


def test_mcp_servers_default_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(cfg, "CONFIG_PATH", tmp_path / "config.json")
    assert cfg.Config.mcp_servers() == []


def test_non_dict_property_becomes_empty_string():
    tool = {"name": "t", "inputSchema": {"type": "object", "properties": {"x": ["string"], "y": None}}}
    s = mcp_tool_to_spec(tool)
    assert s["args_schema"]["x"] == ""
    assert s["args_schema"]["y"] == ""
