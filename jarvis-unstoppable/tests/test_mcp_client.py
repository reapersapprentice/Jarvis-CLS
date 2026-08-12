"""Tests for the MCP tool registry and guarded live-connect layer."""

from app.mcp.client import MCPToolRegistry, connect_and_list, is_live_available

WEATHER = {
    "name": "get_weather",
    "description": "Get weather",
    "inputSchema": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
}
ECHO = {"name": "echo", "description": "Echo back"}


def _registry() -> MCPToolRegistry:
    reg = MCPToolRegistry()
    reg.register_server_tools("weathersrv", [WEATHER])
    reg.register_server_tools("utilsrv", [ECHO])
    return reg


def test_server_names_insertion_order():
    reg = _registry()
    assert reg.server_names() == ["weathersrv", "utilsrv"]


def test_all_specs_tagged_with_server():
    specs = _registry().all_specs()
    by_name = {s["name"]: s for s in specs}
    assert by_name["get_weather"]["server"] == "weathersrv"
    assert by_name["get_weather"]["category"] == "mcp"
    assert by_name["get_weather"]["risk_tier"] == "network"
    assert by_name["get_weather"]["args_schema"]["city"] == "City name"
    assert by_name["echo"]["server"] == "utilsrv"


def test_anthropic_tools_default_namespacing():
    tools = _registry().anthropic_tools()
    names = {t["name"] for t in tools}
    assert names == {"mcp__weathersrv__get_weather", "mcp__utilsrv__echo"}
    weather = next(t for t in tools if t["name"].endswith("get_weather"))
    assert weather["input_schema"]["required"] == ["city"]


def test_anthropic_tools_custom_prefix():
    tools = _registry().anthropic_tools(prefix="x_")
    names = {t["name"] for t in tools}
    assert names == {"x_weathersrv__get_weather", "x_utilsrv__echo"}


def test_find_by_bare_name():
    tool = _registry().find("get_weather")
    assert tool is not None
    assert tool["server"] == "weathersrv"


def test_find_by_namespaced_name():
    tool = _registry().find("mcp__utilsrv__echo")
    assert tool is not None
    assert tool["name"] == "echo"
    assert tool["server"] == "utilsrv"


def test_find_missing_returns_none():
    assert _registry().find("nope") is None
    assert _registry().find("") is None


def test_register_ignores_bad_input():
    reg = MCPToolRegistry()
    reg.register_server_tools("", [WEATHER])
    reg.register_server_tools("s", "not-a-list")  # type: ignore[arg-type]
    assert reg.server_names() == []


def test_register_filters_non_dict_tools():
    reg = MCPToolRegistry()
    reg.register_server_tools("s", [WEATHER, "bad", 42])  # type: ignore[list-item]
    assert len(reg.all_specs()) == 1


def test_register_replaces_existing_server():
    reg = MCPToolRegistry()
    reg.register_server_tools("s", [WEATHER])
    reg.register_server_tools("s", [ECHO])
    assert [s["name"] for s in reg.all_specs()] == ["echo"]


def test_is_live_available_returns_bool():
    assert isinstance(is_live_available(), bool)


def test_connect_and_list_empty_conf():
    assert connect_and_list({}) == []


def test_connect_and_list_non_dict():
    assert connect_and_list("nope") == []  # type: ignore[arg-type]


def test_connect_and_list_missing_command_and_url(monkeypatch):
    import app.mcp.client as client

    monkeypatch.setattr(client, "is_live_available", lambda: True)
    assert client.connect_and_list({"name": "srv"}) == []


def test_connect_and_list_unavailable(monkeypatch):
    import app.mcp.client as client

    monkeypatch.setattr(client, "is_live_available", lambda: False)
    assert client.connect_and_list({"command": "srv-bin"}) == []


def test_connect_and_list_fails_closed_on_error(monkeypatch):
    import app.mcp.client as client

    monkeypatch.setattr(client, "is_live_available", lambda: True)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("no server")

    monkeypatch.setattr(client, "_list_tools_live", _boom)
    assert client.connect_and_list({"command": "srv-bin"}) == []


def test_connect_and_list_returns_live_tools(monkeypatch):
    import app.mcp.client as client

    monkeypatch.setattr(client, "is_live_available", lambda: True)
    monkeypatch.setattr(client, "_list_tools_live", lambda *a, **k: [ECHO])
    assert client.connect_and_list({"url": "http://localhost/sse"}) == [ECHO]


def test_tools_from_result_normalizes_objects():
    from app.mcp.client import _tools_from_result

    class _T:
        name = "obj_tool"
        description = "desc"
        inputSchema = {"type": "object", "properties": {}}  # noqa: N815

    class _Result:
        tools = [_T(), {"name": "dict_tool", "description": "d"}]

    out = _tools_from_result(_Result())
    assert out[0] == {
        "name": "obj_tool",
        "description": "desc",
        "inputSchema": {"type": "object", "properties": {}},
    }
    assert out[1] == {"name": "dict_tool", "description": "d"}
