"""Translate MCP tool descriptors into internal + Anthropic tool schemas.

An MCP tool's ``inputSchema`` is already JSON Schema, so conversion to the
Anthropic native-tool format is near-identity. These functions are pure and
dependency-free; connecting to a live MCP server is separate (needs ``mcp``).
"""
from __future__ import annotations

from typing import Any


def _normalize_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    if not schema:
        return {"type": "object", "properties": {}}
    out = dict(schema)
    out.setdefault("type", "object")
    out.setdefault("properties", {})
    return out


def mcp_tool_to_anthropic(tool: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Convert one MCP tool to the Anthropic native-tool schema."""
    name = tool.get("name", "")
    full = f"{prefix}{name}" if prefix else name
    schema = tool.get("inputSchema") or tool.get("input_schema")
    return {
        "name": full,
        "description": (tool.get("description", "") or "")[:1024],
        "input_schema": _normalize_schema(schema),
    }


def mcp_tools_to_anthropic(tools: list[dict[str, Any]], prefix: str = "") -> list[dict[str, Any]]:
    return [mcp_tool_to_anthropic(t, prefix=prefix) for t in tools]


def mcp_tool_to_spec(tool: dict[str, Any], server: str = "") -> dict[str, Any]:
    """Convert one MCP tool to the internal skill-spec shape."""
    schema = _normalize_schema(tool.get("inputSchema") or tool.get("input_schema"))
    props = schema.get("properties") or {}
    args_schema = {
        k: (v.get("description") or v.get("type", "")) if isinstance(v, dict) else ""
        for k, v in props.items()
    }
    return {
        "name": tool.get("name", ""),
        "description": tool.get("description", "") or "",
        "args_schema": args_schema,
        "category": "mcp",
        "server": server,
        "risk_tier": "network",
    }


def is_available() -> bool:
    """True if the optional ``mcp`` client package is importable."""
    try:
        import mcp  # noqa: F401
        return True
    except Exception:
        return False
