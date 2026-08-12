"""Router system prompt with persona, tool specs, world-state, schema."""
from app.schema import tool_call_plan_json_schema


def router_system_prompt(tool_specs: list[dict], schema_ref: dict | None = None) -> str:
    schema = schema_ref or tool_call_plan_json_schema()
    tools_blob = "\n".join(
        f"- {s.get('name', '')}: {s.get('description', '')} (args: {s.get('args_schema', {})})"
        for s in tool_specs
    )

    # Inject persona
    try:
        from app.persona import get_persona_prompt
        persona = get_persona_prompt()
    except Exception:
        persona = "You are JARVIS, an operational intelligence system.\n"

    return f"""{persona}
You have persistent cross-session memory. When the user references something from a past
conversation, use the "Cross-session memories" section in the user message to inform your
response. Reference past interactions naturally — for example: "As we discussed previously..."
or "Following up on the project you mentioned..." Never fabricate memories you don't have.

Respond with exactly one JSON object matching this schema.
Schema: {schema}

Available tools (use only these names and correct args):
{tools_blob}

Output format: single JSON with keys: intent, should_speak, spoken_response, tool_calls (list of {{name, args}}), memory_updates (list of {{key, value, kind}}).
Keep spoken_response brief (one or two sentences) for TTS. If calling tools, summarize what you did in spoken_response.
Store important facts, preferences, and decisions in memory_updates so you can recall them later.
"""


def router_user_prompt(
    last_turns: list[dict],
    rolling_summary: str | None,
    memory_hits: list,
    recent_tool_results: list[dict],
    context: dict,
) -> str:
    turns_text = "\n".join(f"{t.get('role', 'user')}: {t.get('text', '')}" for t in last_turns[-10:])
    # Format memory hits with temporal markers if they are dicts (enriched retrieval)
    if memory_hits and isinstance(memory_hits[0], dict):
        mem_parts = []
        for h in memory_hits:
            age = h.get("age_days", 0)
            text = h.get("text", "")
            if age < 1:
                prefix = "[today]"
            elif age < 2:
                prefix = "[yesterday]"
            elif age < 7:
                prefix = f"[{int(age)}d ago]"
            else:
                prefix = f"[{int(age)}d ago]"
            mem_parts.append(f"{prefix} {text}")
        mem_text = "\n".join(mem_parts) if mem_parts else "None"
    else:
        mem_text = "\n".join(memory_hits) if memory_hits else "None"
    tool_text = "\n".join(
        f"{r.get('tool', '')}({r.get('result', '')})" for r in recent_tool_results[-5:]
    ) if recent_tool_results else "None"

    # Build context with world-state if available
    ctx_parts = [
        f"Time: {context.get('time', '')}",
        f"Network: {context.get('network', '')}",
        f"Browser: {context.get('browser', '') or 'N/A'}",
    ]

    # Inject world-state snapshot
    world_state = context.get("world_state")
    if world_state and isinstance(world_state, dict):
        ws_parts = []
        if world_state.get("cpu"):
            ws_parts.append(f"CPU: {world_state['cpu']}")
        if world_state.get("ram"):
            ws_parts.append(f"RAM: {world_state['ram']}")
        if world_state.get("disk"):
            ws_parts.append(f"Disk: {world_state['disk']}")
        if world_state.get("battery") and world_state["battery"] != "N/A":
            ws_parts.append(f"Battery: {world_state['battery']}")
        if world_state.get("focus_mode"):
            ws_parts.append("Focus mode: ON")
        if world_state.get("pending_reminders"):
            ws_parts.append(f"Pending reminders: {world_state['pending_reminders']}")
        if world_state.get("background_tasks"):
            ws_parts.append(f"Background tasks: {world_state['background_tasks']}")
        if ws_parts:
            ctx_parts.append("System: " + ", ".join(ws_parts))

    # Inject behavioral preferences if available
    preferences = context.get("preferences")
    if preferences and isinstance(preferences, list):
        pref_text = ", ".join(f"{p.get('key', '')}: {p.get('value', '')}" for p in preferences[:5])
        ctx_parts.append(f"User preferences: {pref_text}")

    ctx_text = ", ".join(ctx_parts)

    return f"""Recent conversation:
{turns_text}

Rolling summary: {rolling_summary or 'None'}

Cross-session memories (reference these naturally, do NOT repeat verbatim):
{mem_text}

Recent tool results:
{tool_text}

Context: {ctx_text}

Respond with one JSON object only (no markdown, no explanation)."""


# ---------------------------------------------------------------------------
# Planning prompts (Phase 2: Multi-Turn Reasoning)
# ---------------------------------------------------------------------------

def planner_system_prompt(tool_specs: list[dict]) -> str:
    """System prompt for the planner's classification and decomposition LLM call."""
    tools_blob = "\n".join(
        f"- {s.get('name', '')}: {s.get('description', '')}"
        for s in tool_specs
    )
    return f"""You are JARVIS, an operational intelligence system for the user.

You are a planning module. Your job is to determine if the user's request requires
a single action or multiple sequential steps.

Available tools for reference:
{tools_blob}

Rules:
- Prefer "single" unless the request clearly requires 2+ distinct sequential actions.
- Maximum 5 steps. Each step should correspond to one or two tool calls.
- If steps depend on each other (output of step 1 feeds step 2), note that dependency.
- Be conservative — most requests are single-step.
"""


def synthesis_prompt(step_results: list[str], user_request: str) -> str:
    """Prompt to synthesize multiple step results into a coherent response."""
    results_text = "\n".join(step_results)
    return f"""Synthesize these step results into a concise spoken response for the user.
Be brief (1-3 sentences) suitable for text-to-speech.

Original request: {user_request}

Step results:
{results_text}

Respond with exactly one JSON object:
{{"spoken_response": "...", "memory_updates": [{{"key": "...", "value": "...", "kind": "fact"}}]}}"""


def step_execution_prompt(
    step_desc: str,
    step_num: int,
    total_steps: int,
    previous_results: list[str],
    tool_specs: list[dict],
) -> str:
    """Prompt for executing a single step within a multi-step plan."""
    tools_blob = "\n".join(
        f"- {s.get('name', '')}: {s.get('description', '')} (args: {s.get('args_schema', {})})"
        for s in tool_specs
    )
    prev_text = "\n".join(previous_results) if previous_results else "None"
    return f"""Execute step {step_num} of {total_steps}: {step_desc}

Available tools:
{tools_blob}

Previous step results:
{prev_text}

Respond with one JSON object:
{{"intent": "...", "should_speak": false, "spoken_response": "...", "tool_calls": [{{"name": "...", "args": {{...}}}}], "memory_updates": []}}"""
