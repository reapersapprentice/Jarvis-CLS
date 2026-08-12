"""Register all builtins; expose tool specs; dispatch with permission check,
TTL cache, output validation, async dispatch, and audit.
"""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.constants import RiskTier
from app.event_bus import emit_tool_call
from app.permissions import audit_log, requires_confirmation, tier_allowed
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)
_skills: dict[str, BaseSkill] = {}

# --- Fix #4: TTL cache for idempotent skills ---
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()

# --- Fix #9: ThreadPoolExecutor for async-capable skills ---
_async_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="skill-async")


def register(skill: BaseSkill) -> None:
    _skills[skill.name] = skill


def get_tool_specs(category: str | None = None) -> list[dict]:
    """Get tool specs, optionally filtered by category. Includes MCP tools
    (from configured servers) in the unfiltered list."""
    if category:
        return [s.to_spec() for s in _skills.values() if s.category == category]
    specs = [s.to_spec() for s in _skills.values()]
    try:
        from app.mcp.dispatch import mcp_tool_specs
        specs.extend(mcp_tool_specs())
    except Exception:
        pass
    return specs


def get_tool_specs_for_domains(domain_tool_names: set[str]) -> list[dict]:
    """Filter tool specs to only those relevant to detected domains + core skills."""
    core = {"time_date", "knowledge_search", "reminders", "settings",
            "briefing", "background_task", "protocol_run"}
    relevant = domain_tool_names | core
    return [s.to_spec() for s in _skills.values() if s.name in relevant]


def dispatch(tool_name: str, args: dict[str, Any], approved_by_user: bool = False) -> dict[str, Any]:
    if tool_name not in _skills:
        # Route namespaced MCP tools through the MCP client (network-gated).
        try:
            from app.mcp.dispatch import dispatch_mcp, is_mcp_tool
        except Exception:
            is_mcp_tool = None  # type: ignore[assignment]
        if is_mcp_tool is not None and is_mcp_tool(tool_name):
            if not tier_allowed(RiskTier.NETWORK):
                return {"error": f"Tool {tool_name} not allowed by current permissions"}
            start = time.perf_counter()
            result = dispatch_mcp(tool_name, args)
            duration_ms = (time.perf_counter() - start) * 1000
            audit_log(tool_name, args, result, duration_ms, approved_by_user)
            emit_tool_call(tool_name, args, result, duration_ms)
            return result
        return {"error": f"Unknown tool: {tool_name}"}
    skill = _skills[tool_name]
    if not tier_allowed(skill.risk_tier):
        return {"error": f"Tool {tool_name} not allowed by current permissions"}
    if requires_confirmation(skill.risk_tier) and not approved_by_user:
        return {"error": "Confirmation required"}

    # --- Fix #4: Check TTL cache for cacheable skills ---
    if skill.cacheable:
        cache_key = f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"
        with _cache_lock:
            if cache_key in _cache:
                cached_ts, cached_result = _cache[cache_key]
                if time.time() - cached_ts < skill.cache_ttl:
                    emit_tool_call(tool_name, args, cached_result, 0.0)
                    return cached_result

    start = time.perf_counter()
    try:
        result = skill.execute(args)
        duration_ms = (time.perf_counter() - start) * 1000

        # --- Fix #2: Validate output against output_schema ---
        _validate_output(skill, result)

        # Update cache for cacheable skills
        if skill.cacheable:
            with _cache_lock:
                _cache[cache_key] = (time.time(), result)

        audit_log(tool_name, args, result, duration_ms, approved_by_user)
        emit_tool_call(tool_name, args, result, duration_ms)
        return result
    except Exception as e:
        duration_ms = (time.perf_counter() - start) * 1000
        result = {"error": str(e)}
        audit_log(tool_name, args, result, duration_ms, approved_by_user)
        logger.exception("Skill %s failed", tool_name)
        return result


def dispatch_async(tool_name: str, args: dict[str, Any], approved_by_user: bool = False):
    """Submit skill execution to the async pool.  Returns a Future.
    Only works for skills with async_capable=True; otherwise falls back to sync.
    """
    if tool_name in _skills and _skills[tool_name].async_capable:
        return _async_pool.submit(dispatch, tool_name, args, approved_by_user)
    # Fallback: run synchronously and wrap result
    from concurrent.futures import Future
    future: Future = Future()
    future.set_result(dispatch(tool_name, args, approved_by_user))
    return future


def _validate_output(skill: BaseSkill, result: dict[str, Any]) -> None:
    """Validate skill output against its output_schema (if defined)."""
    schema = skill.output_schema
    if not schema:
        return
    required_keys = schema.get("required_keys", [])
    if required_keys and "error" not in result:
        missing = [k for k in required_keys if k not in result]
        if missing:
            logger.warning(
                "Skill %s output missing required keys: %s",
                skill.name, missing,
            )
