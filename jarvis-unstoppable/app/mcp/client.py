"""MCP tool registry and guarded live-connect layer.

Builds on the pure translators in :mod:`app.mcp.schema` to hold tool
descriptors from one or more MCP servers and expose them as internal skill
specs or Anthropic native-tool schemas. Live server connection is optional,
requires the ``mcp`` package, and is fully guarded: every failure path falls
back to an empty listing instead of raising.
"""

from __future__ import annotations

from typing import Any

from app.mcp.schema import is_available as _schema_is_available
from app.mcp.schema import mcp_tool_to_spec, mcp_tools_to_anthropic


def _namespace(server_name: str, prefix: str = "") -> str:
    """Build the Anthropic tool-name prefix for a server (``mcp__<server>__``)."""
    base = prefix or "mcp__"
    return f"{base}{server_name}__"


class MCPToolRegistry:
    """In-memory registry of MCP tool descriptors keyed by server name."""

    def __init__(self) -> None:
        self._by_server: dict[str, list[dict[str, Any]]] = {}

    def register_server_tools(self, server_name: str, tools: list[dict[str, Any]]) -> None:
        """Register (or replace) the tool descriptors for one server."""
        if not server_name or not isinstance(tools, list):
            return
        self._by_server[server_name] = [t for t in tools if isinstance(t, dict)]

    def server_names(self) -> list[str]:
        """Names of all registered servers, in insertion order."""
        return list(self._by_server.keys())

    def all_specs(self) -> list[dict[str, Any]]:
        """Internal skill specs for every registered tool, tagged with server."""
        specs: list[dict[str, Any]] = []
        for server, tools in self._by_server.items():
            for tool in tools:
                specs.append(mcp_tool_to_spec(tool, server=server))
        return specs

    def anthropic_tools(self, prefix: str = "") -> list[dict[str, Any]]:
        """Anthropic native-tool schemas, namespaced ``mcp__<server>__<name>``."""
        out: list[dict[str, Any]] = []
        for server, tools in self._by_server.items():
            out.extend(mcp_tools_to_anthropic(tools, prefix=_namespace(server, prefix)))
        return out

    def find(self, name: str) -> dict[str, Any] | None:
        """Find a tool by bare name or namespaced ``mcp__<server>__<name>``.

        Returns the raw descriptor augmented with a ``server`` key, or ``None``.
        """
        if not name:
            return None
        for server, tools in self._by_server.items():
            ns = _namespace(server)
            for tool in tools:
                bare = tool.get("name", "")
                if name in (bare, f"{ns}{bare}"):
                    result = dict(tool)
                    result.setdefault("server", server)
                    return result
        return None


def is_live_available() -> bool:
    """True if the optional ``mcp`` client package is importable."""
    return _schema_is_available()


def connect_and_list(server_conf: dict[str, Any]) -> list[dict[str, Any]]:
    """Attempt to list tools from a live MCP server; fail closed to ``[]``.

    Returns ``[]`` when the ``mcp`` package is unavailable, when ``server_conf``
    lacks a ``command`` (stdio) or ``url`` (SSE) entry, or on any connection or
    listing error. Never raises.
    """
    if not isinstance(server_conf, dict):
        return []
    if not is_live_available():
        return []
    command = server_conf.get("command")
    url = server_conf.get("url")
    if not command and not url:
        return []
    try:
        return _list_tools_live(server_conf, command=command, url=url)
    except Exception:
        return []


def _list_tools_live(
    server_conf: dict[str, Any],
    *,
    command: Any,
    url: Any,
) -> list[dict[str, Any]]:
    """Drive a short-lived MCP session to list tools. Imports ``mcp`` lazily."""
    import asyncio

    async def _run() -> list[dict[str, Any]]:
        from mcp import ClientSession

        if command:
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client

            params = StdioServerParameters(
                command=str(command),
                args=[str(a) for a in server_conf.get("args", [])],
                env=server_conf.get("env"),
            )
            client_cm = stdio_client(params)
        else:
            from mcp.client.sse import sse_client

            client_cm = sse_client(str(url))

        async with client_cm as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                return _tools_from_result(listed)

    return asyncio.run(_run())


def call_tool(server_conf: dict[str, Any], tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Call one tool on a live MCP server; fail closed to an error dict. Never raises."""
    if not isinstance(server_conf, dict):
        return {"error": "invalid server config"}
    if not is_live_available():
        return {"error": "mcp package not installed"}
    command = server_conf.get("command")
    url = server_conf.get("url")
    if not command and not url:
        return {"error": "server has no command or url"}
    try:
        return _call_tool_live(server_conf, tool_name, args or {}, command=command, url=url)
    except Exception as e:
        return {"error": str(e)}


def _call_tool_live(
    server_conf: dict[str, Any],
    tool_name: str,
    args: dict[str, Any],
    *,
    command: Any,
    url: Any,
) -> dict[str, Any]:
    import asyncio

    async def _run() -> dict[str, Any]:
        from mcp import ClientSession

        if command:
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client

            params = StdioServerParameters(
                command=str(command),
                args=[str(a) for a in server_conf.get("args", [])],
                env=server_conf.get("env"),
            )
            client_cm = stdio_client(params)
        else:
            from mcp.client.sse import sse_client

            client_cm = sse_client(str(url))

        async with client_cm as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments=args)
                return _result_from_call(res)

    return asyncio.run(_run())


def _result_from_call(res: Any) -> dict[str, Any]:
    """Normalize an ``mcp`` call_tool result into a plain dict."""
    is_error = bool(getattr(res, "isError", False))
    parts: list[str] = []
    for block in getattr(res, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(str(text))
        elif isinstance(block, dict) and "text" in block:
            parts.append(str(block["text"]))
    return {"ok": not is_error, "content": parts}


def _tools_from_result(listed: Any) -> list[dict[str, Any]]:
    """Normalize an ``mcp`` ``list_tools`` result into plain descriptor dicts."""
    tools = getattr(listed, "tools", listed) or []
    out: list[dict[str, Any]] = []
    for tool in tools:
        if isinstance(tool, dict):
            out.append(tool)
            continue
        name = getattr(tool, "name", "")
        description = getattr(tool, "description", "") or ""
        schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None)
        out.append({"name": name, "description": description, "inputSchema": schema})
    return out


__all__ = [
    "MCPToolRegistry",
    "connect_and_list",
    "is_live_available",
]
