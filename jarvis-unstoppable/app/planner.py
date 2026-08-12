"""Hierarchical multi-step planner for complex requests.

MCU parallel: JARVIS decomposed complex requests — "I'll cross-reference the files,
analyze the trajectory, and prepare the flight plan" — executing steps sequentially
with synthesis of all results.

Flow:
1. Classify: Is this single-step or multi-step?
2. If single → bypass entirely, return normal ToolCallPlan (zero overhead).
3. If multi-step → decompose into sub-plans, execute sequentially, inject
   previous results into each subsequent step, then synthesize a final response.
"""
import json
import logging
import os
from typing import Any

from app.llm.base import LLMAdapter
from app.llm.json_repair import repair_json_once
from app.persona import user_address
from app.schema import MemoryUpdate, ToolCall, ToolCallPlan

logger = logging.getLogger(__name__)

# Maximum sub-steps to prevent infinite decomposition
MAX_STEPS = 5

# Config: set JARVIS_NARRATE_STEPS=true to get interim narration
NARRATE_STEPS = os.environ.get("JARVIS_NARRATE_STEPS", "false").lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_CLASSIFY_PROMPT = """\
You are JARVIS, an operational intelligence system for the user.

Analyze the user's request and determine if it requires multiple distinct steps
or can be handled in a single action.

A request is "multi_step" ONLY when:
- It explicitly asks for MULTIPLE DIFFERENT actions (e.g., "search for X, then email me the results")
- It requires sequential tool calls where output from one feeds into another
- It involves gathering information from multiple sources and synthesizing

A request is "single" when:
- It asks one question or performs one action
- A single tool call can fulfill it
- It's conversational (greetings, questions, preferences)

Respond with ONLY a JSON object:
{{"plan_type": "single"}} or
{{"plan_type": "multi_step", "steps": ["Step 1 description", "Step 2 description", ...]}}

Maximum {max_steps} steps. Be conservative — prefer "single" unless clearly multi-step.
"""

_STEP_SYSTEM_PROMPT = """\
You are JARVIS, executing step {step_num} of {total_steps} for the user.
Current step: {step_desc}

Available tools:
{tools_blob}

Previous step results:
{prev_results}

Respond with exactly one JSON object:
{{"intent": "...", "should_speak": true/false, "spoken_response": "...", "tool_calls": [{{"name": "...", "args": {{...}}}}], "memory_updates": []}}

Focus ONLY on this step. Keep spoken_response brief.
"""

_SYNTHESIS_PROMPT = """\
You are JARVIS, synthesizing the results of a multi-step plan for the user.

The user's original request: {user_request}

Step results:
{step_results}

Create a concise, natural spoken response summarizing ALL results. Address the user
by their preferred form of address where appropriate. Be brief (1-3 sentences) for TTS.

Respond with exactly one JSON object:
{{"spoken_response": "...", "memory_updates": [{{"key": "...", "value": "...", "kind": "fact"}}]}}
"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def decompose(
    user_utterance: str,
    llm: LLMAdapter,
    tool_specs: list[dict],
    context: dict[str, Any],
) -> ToolCallPlan | None:
    """Classify and optionally decompose a user request into a multi-step plan.

    Returns:
        - ``None`` if the request is single-step (caller should use normal router).
        - A ``ToolCallPlan`` with ``plan_type="multi_step"`` and populated ``sub_plans``
          if the request is multi-step.
    """
    classification = _classify_request(user_utterance, llm)
    if classification is None or classification.get("plan_type") == "single":
        return None

    steps = classification.get("steps", [])
    if not steps or len(steps) < 2:
        return None

    # Cap at MAX_STEPS
    steps = steps[:MAX_STEPS]

    tools_blob = "\n".join(
        f"- {s.get('name', '')}: {s.get('description', '')} (args: {s.get('args_schema', {})})"
        for s in tool_specs
    )

    # Optional native tool-use per step (JARVIS_NATIVE_TOOLS + tool-capable adapter).
    anthropic_tools: list[dict] | None = None
    if _native_tools_active(llm):
        try:
            from app.llm.tool_schema import skill_specs_to_anthropic
            anthropic_tools = skill_specs_to_anthropic(tool_specs)
        except Exception:
            anthropic_tools = None

    sub_plans: list[ToolCallPlan] = []
    accumulated_results: list[str] = []

    for i, step_desc in enumerate(steps, 1):
        step_plan = _execute_step(
            step_num=i,
            total_steps=len(steps),
            step_desc=step_desc,
            user_utterance=user_utterance,
            llm=llm,
            tools_blob=tools_blob,
            previous_results=accumulated_results,
            tools=anthropic_tools,
        )
        sub_plans.append(step_plan)
        # Accumulate results for next step
        result_summary = f"Step {i} ({step_desc}): {step_plan.spoken_response}"
        accumulated_results.append(result_summary)

    # Synthesize final response
    final = _synthesize_results(user_utterance, accumulated_results, llm)

    # Merge all memory updates from sub-plans
    all_memory = []
    for sp in sub_plans:
        all_memory.extend(sp.memory_updates)
    all_memory.extend(final.get("memory_updates", []))

    return ToolCallPlan(
        intent="multi_step_plan",
        plan_type="multi_step",
        should_speak=True,
        spoken_response=final.get("spoken_response", f"Plan completed, {user_address()}."),
        tool_calls=[],  # Tool calls live in sub_plans
        sub_plans=sub_plans,
        memory_updates=[
            MemoryUpdate(key=m["key"], value=m["value"], kind=m.get("kind", "fact"))
            if isinstance(m, dict) else m
            for m in all_memory
        ],
    )


# ---------------------------------------------------------------------------
# Internal
# ---------------------------------------------------------------------------

def _classify_request(utterance: str, llm: LLMAdapter) -> dict | None:
    """Ask the LLM if this request is single-step or multi-step."""
    try:
        system = _CLASSIFY_PROMPT.format(max_steps=MAX_STEPS)
        user_msg = f"User request: {utterance}"
        # Classification is frequent and simple -> use the fast model tier.
        classify = getattr(llm, "generate_fast", llm.generate)
        raw = classify(user_msg, json_mode=True, system=system)
        return _safe_parse(raw)
    except Exception as e:
        logger.debug("Planner classification failed: %s", e)
        return None


def _native_tools_active(llm: LLMAdapter) -> bool:
    """True when native tool use is enabled and the adapter supports it."""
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


def _execute_step(
    step_num: int,
    total_steps: int,
    step_desc: str,
    user_utterance: str,
    llm: LLMAdapter,
    tools_blob: str,
    previous_results: list[str],
    tools: list[dict] | None = None,
) -> ToolCallPlan:
    """Execute one step of the multi-step plan."""
    prev_text = "\n".join(previous_results) if previous_results else "None (this is the first step)"

    system = _STEP_SYSTEM_PROMPT.format(
        step_num=step_num,
        total_steps=total_steps,
        step_desc=step_desc,
        tools_blob=tools_blob,
        prev_results=prev_text,
    )
    user_msg = f"Original request: {user_utterance}\nCurrent step: {step_desc}"

    # Native tool-use path for this step (falls through to JSON on any failure).
    if tools is not None and hasattr(llm, "generate_with_tools"):
        try:
            result = llm.generate_with_tools(user_msg, tools, system=system)
            return ToolCallPlan(
                intent="tool_use",
                step_summary=step_desc,
                should_speak=bool(result.get("text")),
                spoken_response=result.get("text", "") or "",
                tool_calls=[
                    ToolCall(name=tc.get("name", ""), args=tc.get("args", {}) or {})
                    for tc in result.get("tool_calls", [])
                    if tc.get("name")
                ],
                memory_updates=[],
            )
        except Exception as e:
            logger.warning("Native step %d failed; JSON fallback: %s", step_num, e)

    try:
        raw = llm.generate(user_msg, json_mode=True, system=system)
        data = _safe_parse(raw)
        if data is None:
            return ToolCallPlan(
                intent="step_error",
                step_summary=step_desc,
                should_speak=False,
                spoken_response=f"Step {step_num} could not be processed.",
            )

        return ToolCallPlan(
            intent=data.get("intent", f"step_{step_num}"),
            step_summary=step_desc,
            should_speak=bool(data.get("should_speak", False)),
            spoken_response=data.get("spoken_response", ""),
            tool_calls=[
                ToolCall(name=tc["name"], args=tc.get("args", {}))
                for tc in data.get("tool_calls", [])
                if isinstance(tc, dict) and "name" in tc
            ],
            memory_updates=[
                MemoryUpdate(key=m["key"], value=m["value"], kind=m.get("kind", "fact"))
                for m in data.get("memory_updates", [])
                if isinstance(m, dict) and "key" in m and "value" in m
            ],
        )
    except Exception as e:
        logger.warning("Step %d execution failed: %s", step_num, e)
        return ToolCallPlan(
            intent="step_error",
            step_summary=step_desc,
            should_speak=False,
            spoken_response=f"Step {step_num} encountered an error.",
        )


def _synthesize_results(
    user_request: str,
    step_results: list[str],
    llm: LLMAdapter,
) -> dict:
    """Combine all step results into a final spoken response."""
    try:
        prompt = _SYNTHESIS_PROMPT.format(
            user_request=user_request,
            step_results="\n".join(step_results),
        )
        raw = llm.generate(prompt, json_mode=True, system="You are JARVIS.")
        data = _safe_parse(raw)
        if data:
            return {
                "spoken_response": data.get("spoken_response", ""),
                "memory_updates": data.get("memory_updates", []),
            }
    except Exception as e:
        logger.debug("Synthesis failed: %s", e)

    # Fallback: concatenate step summaries
    summary = " ".join(r.split(": ", 1)[-1] for r in step_results if r)
    return {"spoken_response": summary or f"Done, {user_address()}.", "memory_updates": []}


def _safe_parse(raw: str) -> dict | None:
    """Parse JSON with repair fallback."""
    raw = raw.strip()
    if raw.startswith("```"):
        lines = raw.split("\n")
        raw = "\n".join(ln for ln in lines if ln.strip() and not ln.strip().startswith("```"))
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        repaired = repair_json_once(raw)
        try:
            return json.loads(repaired)
        except (json.JSONDecodeError, ValueError):
            return None
