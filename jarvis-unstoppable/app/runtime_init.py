"""Runtime initialization: activate opt-in subsystems at startup.

Called once from :func:`app.bootstrap.bootstrap`. Every step is guarded and
best-effort, so a missing optional dependency or a misconfiguration never
blocks startup. Returns a summary dict describing what was activated.

This wires the parallel-authored subsystems into the app lifecycle:
- the cross-encoder reranker (when ``JARVIS_RERANK`` is on and installable),
- the MCP tool registry (from configured servers; a no-op without the ``mcp``
  package or any configured server),
- selection of the VAD backend (recorded here; the capture pipeline reads it).
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import Config

logger = logging.getLogger(__name__)

_mcp_registry: Any = None


def get_mcp_registry() -> Any:
    """The MCPToolRegistry populated at startup, or None if MCP is inactive."""
    return _mcp_registry


def initialize_runtime() -> dict[str, Any]:
    global _mcp_registry
    summary: dict[str, Any] = {
        "cross_encoder": False,
        "mcp_servers": 0,
        "mcp_tools": 0,
        "vad_backend": None,
    }

    # 1. Cross-encoder reranker — only when reranking is enabled and installable.
    try:
        if Config.rerank_enabled():
            from app.memory import cross_encoder
            if cross_encoder.available():
                summary["cross_encoder"] = bool(cross_encoder.install_cross_encoder())
    except Exception as e:
        logger.debug("Cross-encoder init skipped: %s", e)

    # 2. MCP tool registry — no-op without the mcp package or configured servers.
    try:
        servers = Config.mcp_servers()
        if servers:
            from app.mcp.client import MCPToolRegistry, connect_and_list
            reg = MCPToolRegistry()
            for conf in servers:
                if not isinstance(conf, dict):
                    continue
                name = str(conf.get("name") or conf.get("command") or conf.get("url") or "server")
                tools = connect_and_list(conf)
                if tools:
                    reg.register_server_tools(name, tools)
            _mcp_registry = reg
            summary["mcp_servers"] = len(servers)
            summary["mcp_tools"] = len(reg.all_specs())
    except Exception as e:
        logger.debug("MCP init skipped: %s", e)

    # 3. Record the selected VAD backend (capture-pipeline integration is separate).
    try:
        from app.audio.vad_backends import get_vad_backend
        summary["vad_backend"] = type(get_vad_backend()).__name__
    except Exception as e:
        logger.debug("VAD backend selection skipped: %s", e)

    logger.info("Runtime init: %s", summary)
    return summary
