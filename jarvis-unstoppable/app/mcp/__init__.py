"""MCP (Model Context Protocol) integration.

Pure, testable foundation for an MCP host: translate MCP tool descriptors into
the internal skill-spec and Anthropic native-tool schemas. Live server
connection is separate and requires the optional ``mcp`` package.
"""
from app.mcp.schema import (
    is_available,
    mcp_tool_to_anthropic,
    mcp_tool_to_spec,
    mcp_tools_to_anthropic,
)

__all__ = [
    "is_available",
    "mcp_tool_to_anthropic",
    "mcp_tool_to_spec",
    "mcp_tools_to_anthropic",
]
