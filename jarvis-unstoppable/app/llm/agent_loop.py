"""Bounded agentic loop over native tool use.

call model -> if it emits tool_use, run the tools and feed results back ->
repeat until the model stops calling tools or ``max_steps`` is reached.

The adapter must implement ``generate_messages_with_tools(messages, tools,
system=...) -> {text, tool_calls[{id,name,args}], raw_content, stop_reason}``
(AnthropicAdapter does). ``execute(name, args) -> Any`` runs one tool; its
return value is stringified into a tool_result block per the Anthropic format.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        return str(value)


def run_agent(
    prompt: str,
    tools: list[dict[str, Any]],
    adapter: Any,
    execute: Callable[[str, dict[str, Any]], Any],
    system: str | None = None,
    max_steps: int = 5,
) -> dict[str, Any]:
    """Run the loop. Returns {text, tool_calls (all executed), steps}."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    executed: list[dict[str, Any]] = []
    final_text = ""
    steps = 0

    while steps < max_steps:
        steps += 1
        result = adapter.generate_messages_with_tools(messages, tools, system=system)
        if result.get("text"):
            final_text = result["text"]
        tool_calls = result.get("tool_calls", []) or []

        if not tool_calls or result.get("stop_reason") != "tool_use":
            break

        # Replay the assistant turn, then answer each tool_use with a tool_result.
        messages.append({"role": "assistant", "content": result.get("raw_content", [])})
        tool_results: list[dict[str, Any]] = []
        for tc in tool_calls:
            executed.append({"name": tc.get("name", ""), "args": tc.get("args", {})})
            try:
                output = execute(tc.get("name", ""), tc.get("args", {}) or {})
                content = _stringify(output)
                is_error = False
            except Exception as e:
                content = f"error: {e}"
                is_error = True
                logger.warning("Agent tool '%s' failed: %s", tc.get("name"), e)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tc.get("id", ""),
                "content": content,
                "is_error": is_error,
            })
        messages.append({"role": "user", "content": tool_results})

    return {"text": final_text, "tool_calls": executed, "steps": steps}
