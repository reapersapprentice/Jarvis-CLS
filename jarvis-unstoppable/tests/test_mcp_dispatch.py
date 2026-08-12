"""Tests for MCP tool exposure and dispatch routing (mocked; no live server)."""
import app.config as cfg
import app.mcp.client as client
import app.mcp.dispatch as md
import app.skills.registry as reg


class FakeRegistry:
    def all_specs(self):
        return [{
            "name": "echo", "description": "d", "args_schema": {"msg": "text"},
            "category": "mcp", "server": "srv", "risk_tier": "network",
        }]


def test_mcp_tool_specs_namespaced(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: FakeRegistry())
    specs = md.mcp_tool_specs()
    assert specs and specs[0]["name"] == "mcp__srv__echo"
    assert specs[0]["category"] == "mcp"


def test_mcp_tool_specs_empty_without_registry(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: None)
    assert md.mcp_tool_specs() == []


def test_is_mcp_tool():
    assert md.is_mcp_tool("mcp__srv__echo") is True
    assert md.is_mcp_tool("time_date") is False


def test_dispatch_mcp_routes_to_client(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: FakeRegistry())
    monkeypatch.setattr(cfg.Config, "mcp_servers", staticmethod(lambda: [{"name": "srv", "command": "x"}]))
    monkeypatch.setattr(client, "call_tool", lambda conf, tool, args: {"ok": True, "content": [tool]})
    out = md.dispatch_mcp("mcp__srv__echo", {"msg": "hi"})
    assert out == {"ok": True, "content": ["echo"]}


def test_dispatch_mcp_unknown_server(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: FakeRegistry())
    monkeypatch.setattr(cfg.Config, "mcp_servers", staticmethod(lambda: []))
    assert "error" in md.dispatch_mcp("mcp__srv__echo", {})


def test_dispatch_mcp_no_registry(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: None)
    assert "error" in md.dispatch_mcp("mcp__srv__echo", {})


def test_registry_get_tool_specs_includes_mcp(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: FakeRegistry())
    names = [s["name"] for s in reg.get_tool_specs()]
    assert "mcp__srv__echo" in names


def test_registry_dispatch_routes_mcp(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: FakeRegistry())
    monkeypatch.setattr(cfg.Config, "mcp_servers", staticmethod(lambda: [{"name": "srv", "command": "x"}]))
    monkeypatch.setattr(client, "call_tool", lambda conf, tool, args: {"ok": True, "content": [tool]})
    monkeypatch.setattr(reg, "tier_allowed", lambda t: True)
    out = reg.dispatch("mcp__srv__echo", {"msg": "hi"})
    assert out.get("ok") is True
    assert "error" in reg.dispatch("definitely_not_a_tool", {})


def test_registry_dispatch_mcp_network_gated(monkeypatch):
    monkeypatch.setattr(md, "_registry", lambda: FakeRegistry())
    monkeypatch.setattr(reg, "tier_allowed", lambda t: False)
    out = reg.dispatch("mcp__srv__echo", {})
    assert "not allowed" in out.get("error", "")
