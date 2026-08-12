"""Anticipation engine: scores predictions and feeds the ambient agent.

Evaluates all registered patterns (heuristic + learned) against current
world-state and returns ranked predictive suggestions.  The engine inspects
each pattern's ``evaluate`` signature so patterns can declare whichever
subset of (world_state, recent_tools, preferences) they need.
"""
import inspect
import logging
from typing import Any

from app.anticipation.patterns import DEFAULT_PATTERNS, Suggestion

logger = logging.getLogger(__name__)

# Minimum confidence to include a suggestion
_MIN_CONFIDENCE = 0.3

# Maximum suggestions to return per evaluation cycle
_MAX_SUGGESTIONS = 10


def _call_evaluate(pattern, world_state, recent_tools, preferences):
    """Dispatch pattern.evaluate with the arguments its signature accepts."""
    sig = inspect.signature(pattern.evaluate)
    params = list(sig.parameters.keys())

    # Build kwargs based on what the evaluate method accepts
    kwargs: dict[str, Any] = {}
    if len(params) >= 1:
        kwargs[params[0]] = world_state
    if len(params) >= 2:
        name2 = params[1]
        # Heuristic: if param name contains "tool" pass recent_tools, else prefs
        if "tool" in name2.lower():
            kwargs[name2] = recent_tools
        elif "pref" in name2.lower():
            kwargs[name2] = preferences
        else:
            kwargs[name2] = recent_tools
    if len(params) >= 3:
        name3 = params[2]
        kwargs[name3] = preferences

    return pattern.evaluate(**kwargs)


def generate_suggestions(
    world_state: Any,
    recent_tools: list[dict] | None = None,
    preferences: list[dict] | None = None,
) -> list[Suggestion]:
    """Evaluate all patterns and return sorted suggestions above threshold.

    Parameters
    ----------
    world_state:
        Current ``WorldState`` snapshot from the world-state engine.
    recent_tools:
        List of recently dispatched tool result dicts ``[{"tool": ..., "result": ...}]``.
    preferences:
        Learned behavioral preferences from ``BehaviorTracker.get_preferences()``.
    """
    suggestions: list[Suggestion] = []
    recent_tools = recent_tools or []
    preferences = preferences or []

    for pattern in DEFAULT_PATTERNS:
        try:
            if not hasattr(pattern, "evaluate"):
                continue
            result = _call_evaluate(pattern, world_state, recent_tools, preferences)
            if result and result.confidence > _MIN_CONFIDENCE:
                suggestions.append(result)
        except Exception as e:
            logger.debug("Pattern %s error: %s", type(pattern).__name__, e)

    # Sort by priority (descending) then confidence (descending)
    suggestions.sort(key=lambda s: (s.priority, s.confidence), reverse=True)
    return suggestions[:_MAX_SUGGESTIONS]


def get_top_suggestion(
    world_state: Any,
    recent_tools: list[dict] | None = None,
    preferences: list[dict] | None = None,
) -> Suggestion | None:
    """Return the highest-priority suggestion, or None."""
    sug = generate_suggestions(world_state, recent_tools, preferences)
    return sug[0] if sug else None


def get_suggestions_by_category(
    world_state: Any,
    category: str,
    recent_tools: list[dict] | None = None,
    preferences: list[dict] | None = None,
) -> list[Suggestion]:
    """Return suggestions filtered by category (e.g. 'calendar', 'learned_workflow')."""
    all_sug = generate_suggestions(world_state, recent_tools, preferences)
    return [s for s in all_sug if s.category == category]
