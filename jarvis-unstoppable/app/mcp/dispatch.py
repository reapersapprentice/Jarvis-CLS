"""Expose MCP registry tools to the skill/tool layer.

MCP tools discovered at startup (``runtime_init.get_mcp_registry``) are made
visible to the router (``mcp_tool_specs``) under namespaced names
(``mcp__<server>__<tool>``) and dispatchable (``dispatch_mcp``). Everything is
guarded: with no registry / no ``mcp`` package / no configured server these are
no-ops, so the local skill path is unaffected.
"""
from __future__ import annotations

from typing import Any

MCP_PREFIX = "mcp__"


def _registry() -> Any:
    try:
        from app.runtime_init import get_mcp_registry
        return get_mcp_registry()
    except Exception:
        return None


def _namespaced(server: str, tool: str) -> str:
    return f"{MCP_PREFIX}{server}__{tool}" if server else f"{MCP_PREFIX}{tool}"


def mcp_tool_specs() -> list[dict[str, Any]]:
    """Registry tool specs with namespaced names, for the router's tool list."""
    reg = _registry()
    if reg is None:
        return []
    try:
        specs = reg.all_specs()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for s in specs:
        d = dict(s)
        d["name"] = _namespaced(str(d.get("server", "")), str(d.get("name", "")))
        out.append(d)
    return out


def is_mcp_tool(name: str) -> bool:
    return isinstance(name, str) and name.startswith(MCP_PREFIX)


def dispatch_mcp(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Route a namespaced MCP tool call to its server via the live client."""
    if not is_mcp_tool(name):
        return {"error": f"not an MCP tool: {name}"}
    if _registry() is None:
        return {"error": "no MCP tools available"}
    server, sep, tool = name[len(MCP_PREFIX):].partition("__")
    if not sep:
        server, tool = "", server

    from app.config import Config
    conf = None
    for c in Config.mcp_servers():
        if not isinstance(c, dict):
            continue
        cname = str(c.get("name") or c.get("command") or c.get("url") or "")
        if cname == server:
            conf = c
            break
    if conf is None:
        return {"error": f"unknown MCP server: {server}"}

    from app.mcp.client import call_tool
    return call_tool(conf, tool, args or {})
