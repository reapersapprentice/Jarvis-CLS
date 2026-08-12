"""One router call per utterance; strict JSON schema; repair once; safe fallback."""
import json
import logging
from typing import Any

from app.constants import ROUTER_LAST_N_TURNS
from app.llm.base import LLMAdapter
from app.llm.json_repair import repair_json_once
from app.llm.prompt_templates import router_system_prompt, router_user_prompt
from app.memory.sqlite_store import get_recent_tool_results, get_recent_utterances
from app.schema import MemoryUpdate, ToolCall, ToolCallPlan

logger = logging.getLogger(__name__)


def get_rolling_summary() -> str | None:
    from app.memory.sqlite_store import get_latest_summary
    return get_latest_summary()


def get_memory_hits(query: str, top_k: int = 5) -> list[str] | list[dict]:
    """Retrieve contextual memories with temporal markers.

    Returns enriched dicts when available, falls back to plain strings.
    """
    try:
        from app.memory.retrieval import retrieve_contextual
        return retrieve_contextual(query, top_k=top_k)
    except Exception:
        try:
            from app.memory.retrieval import retrieve
            return retrieve(query, top_k=top_k)
        except Exception:
            return []


def route(
    user_utterance: str,
    llm: LLMAdapter,
    tool_specs: list[dict],
    context: dict[str, Any],
    memory_top_k: int = 5,
) -> ToolCallPlan:
    last_turns = get_recent_utterances(limit=ROUTER_LAST_N_TURNS * 2)
    last_turns.append({"role": "user", "text": user_utterance, "ts": None, "meta": {}})
    rolling = get_rolling_summary()
    memory_hits = get_memory_hits(user_utterance, top_k=memory_top_k)
    recent_tools = get_recent_tool_results(limit=5)
    # --- Fix #8: Filter tool specs by detected domain to reduce context window ---
    filtered_specs = tool_specs
    try:
        from app.expert.router import detect_domains, enhance_prompt, get_domain_tools
        domains = detect_domains(user_utterance, context)
        if domains:
            domain_tools = get_domain_tools(domains)
            if domain_tools:
                from app.skills.registry import get_tool_specs_for_domains
                filtered_specs = get_tool_specs_for_domains(set(domain_tools))
                # Ensure we have at least as many specs as domain tools suggest
                if len(filtered_specs) < 8:
                    filtered_specs = tool_specs  # fallback to full set
    except Exception:
        domains = None

    system = router_system_prompt(filtered_specs)

    # Expert domain enhancement — augment system prompt with domain guidance
    try:
        if domains:
            system = enhance_prompt(domains, system)
    except Exception:
        pass

    user_msg = router_user_prompt(last_turns, rolling, memory_hits, recent_tools, context)

    # --- Native tool-use path (opt-in via JARVIS_NATIVE_TOOLS) ---
    if _should_use_native_tools(llm):
        try:
            from app.llm.tool_schema import skill_specs_to_anthropic
            tools = skill_specs_to_anthropic(filtered_specs)
            result = llm.generate_with_tools(user_msg, tools, system=system)
            _record_router_side_effects(user_utterance, json.dumps(result, default=str))
            return _tool_result_to_plan(result)
        except Exception as e:
            logger.warning("Native tool routing failed; JSON fallback: %s", e)

    # --- Legacy JSON-plan path ---
    raw = llm.generate(user_msg, json_mode=True, system=system)
    _record_router_side_effects(user_utterance, raw)
    return _parse_plan(raw)


def _should_use_native_tools(llm: LLMAdapter) -> bool:
    try:
        from app.config import Config
        if not Config.native_tool_use_enabled():
            return False
        supports = getattr(llm, "supports_tools", None)
        if callable(supports):
            return bool(supports())
        return hasattr(llm, "generate_with_tools")
    except Exception:
        return False


def _record_router_side_effects(user_utterance: str, raw: str) -> None:
    try:
        from app.memory.behavior_tracker import get_tracker
        get_tracker().record_interaction("router", user_utterance, raw)
    except Exception:
        pass
    try:
        from app.privacy.audit import log_audit_event
        log_audit_event("router_call", action="route", detail=user_utterance[:200])
    except Exception:
        pass


def _tool_result_to_plan(result: dict) -> ToolCallPlan:
    """Map a native tool-use result into the router's ToolCallPlan schema."""
    tool_calls = [
        ToolCall(name=tc.get("name", ""), args=tc.get("args", {}) or {})
        for tc in result.get("tool_calls", [])
        if tc.get("name")
    ]
    text = (result.get("text") or "").strip()
    spoken = text or ("Done." if tool_calls else "")
    return ToolCallPlan(
        intent="tool_use" if tool_calls else "chat",
        should_speak=bool(spoken),
        spoken_response=spoken,
        tool_calls=tool_calls,
        memory_updates=[],
    )


def _parse_plan(raw: str) -> ToolCallPlan:
    raw = raw.strip()
    if raw.startswith("```"):
        lines = raw.split("\n")
        raw = "\n".join(ln for ln in lines if ln.strip() and not ln.strip().startswith("```"))
    try:
        data = json.loads(raw)
        return _dict_to_plan(data)
    except (json.JSONDecodeError, KeyError, TypeError):
        repaired = repair_json_once(raw)
        try:
            data = json.loads(repaired)
            return _dict_to_plan(data)
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.warning("Router JSON invalid after repair: %s", e)
            return ToolCallPlan(
                intent="error",
                should_speak=True,
                spoken_response="I couldn't process that. Please try again.",
                tool_calls=[],
                memory_updates=[],
            )


def _dict_to_plan(data: dict) -> ToolCallPlan:
    return ToolCallPlan(
        intent=data.get("intent", ""),
        should_speak=data.get("should_speak", True),
        spoken_response=data.get("spoken_response", ""),
        tool_calls=[ToolCall(name=tc["name"], args=tc.get("args", {})) for tc in data.get("tool_calls", [])],
        memory_updates=[
            MemoryUpdate(key=m["key"], value=m["value"], kind=m.get("kind", "fact"))
            for m in data.get("memory_updates", [])
        ],
    )
