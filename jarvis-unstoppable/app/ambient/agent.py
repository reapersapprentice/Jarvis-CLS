"""Proactive ambient agent: background daemon that evaluates triggers and speaks first.

Combines two signal sources:
1. **Triggers** — reactive alerts based on world-state thresholds (health, reminders,
   calendar, workflows, inbox).
2. **Anticipation engine** — predictive suggestions from learned patterns (time-of-day
   habits, workflow sequences, project context, calendar awareness).

The highest-priority signal fires first.  Cooldowns prevent the same category
from firing repeatedly.
"""
import logging
import time

from app.ambient.cooldown import can_fire, is_system_quiet, record_fire
from app.ambient.triggers import DEFAULT_TRIGGERS, TriggerResult

logger = logging.getLogger(__name__)

# Minimum confidence to fire a trigger
CONFIDENCE_THRESHOLD = 0.7

# Minimum confidence for anticipation-engine suggestions (lower bar — advisory)
ANTICIPATION_THRESHOLD = 0.5

# Interval between evaluation cycles (seconds)
EVAL_INTERVAL = 30

_speak_fn = None


def set_ambient_speak_fn(fn) -> None:
    """Set the function used to speak proactive messages."""
    global _speak_fn
    _speak_fn = fn


def _get_speak_fn():
    """Get the speak function, falling back to duplex if not explicitly set."""
    global _speak_fn
    if _speak_fn is not None:
        return _speak_fn
    try:
        from app.supervisor import _duplex
        if _duplex:
            return _duplex.speak
    except Exception:
        pass
    return None


def _is_user_interacting() -> bool:
    """Check if user is actively interacting (don't interrupt)."""
    try:
        from app.constants import AppState
        from app.state_machine import get_state
        state = get_state()
        return state in (AppState.LISTENING, AppState.SPEAKING, AppState.THINKING)
    except Exception:
        return False


def evaluate_triggers() -> TriggerResult | None:
    """Evaluate all triggers against current world-state.
    Returns the highest-priority result that passes all filters, or None.
    """
    try:
        from app.world_state.engine import get_world_state
        ws = get_world_state()
    except Exception:
        return None

    candidates: list[TriggerResult] = []

    for trigger in DEFAULT_TRIGGERS:
        try:
            result = trigger.evaluate(ws)
            if result and result.confidence >= CONFIDENCE_THRESHOLD:
                if can_fire(result.category):
                    candidates.append(result)
        except Exception as e:
            logger.debug("Trigger %s error: %s", type(trigger).__name__, e)

    if not candidates:
        return None

    # Sort by priority (highest first), then confidence
    candidates.sort(key=lambda r: (r.priority, r.confidence), reverse=True)
    return candidates[0]


def evaluate_anticipation() -> TriggerResult | None:
    """Evaluate anticipation engine patterns for proactive suggestions.

    Converts the highest-priority ``Suggestion`` from the anticipation
    engine into a ``TriggerResult`` so the ambient loop can speak it.
    """
    try:
        from app.anticipation.engine import get_top_suggestion
        from app.world_state.engine import get_world_state

        ws = get_world_state()

        # Gather recent tool names for workflow prediction
        recent_tools = [
            {"tool": r.get("tool", ""), "result": r}
            for r in (ws.recent_tool_results or [])
        ]

        # Get behavioral preferences
        preferences = []
        try:
            from app.memory.behavior_tracker import get_tracker
            preferences = get_tracker().get_preferences(min_confidence=0.5)
        except Exception:
            pass

        suggestion = get_top_suggestion(ws, recent_tools, preferences)
        if suggestion and suggestion.confidence >= ANTICIPATION_THRESHOLD:
            category = f"anticipation_{suggestion.category}"
            if can_fire(category):
                return TriggerResult(
                    confidence=suggestion.confidence,
                    message=suggestion.text,
                    priority=suggestion.priority,
                    category=category,
                )
    except Exception as e:
        logger.debug("Anticipation evaluation error: %s", e)
    return None


def evaluate_fusion() -> list[TriggerResult]:
    """Run the context fusion engine and convert insights to TriggerResults.

    Returns a list of TriggerResults from fusion insights that pass
    cooldown and confidence checks.
    """
    results: list[TriggerResult] = []
    try:
        from app.world_state.engine import get_world_state
        from app.world_state.fusion import fuse_context, is_focus_mode_detected

        ws = get_world_state()
        recent_tools = [
            {"tool": r.get("tool", ""), "result": r}
            for r in (ws.recent_tool_results or [])
        ]
        calendar_events = getattr(ws, "calendar_events", [])

        insights = fuse_context(ws, recent_tools, calendar_events=calendar_events)

        for insight in insights:
            if insight.confidence >= ANTICIPATION_THRESHOLD and insight.message:
                if can_fire(insight.category):
                    results.append(TriggerResult(
                        confidence=insight.confidence,
                        message=insight.message,
                        priority=insight.priority,
                        category=insight.category,
                    ))

        # Focus protection: if detected, suppress non-critical results
        if is_focus_mode_detected(insights):
            results = [r for r in results if r.priority >= 7]
    except Exception as e:
        logger.debug("Fusion evaluation error: %s", e)
    return results


def start_ambient_loop() -> None:
    """Main ambient agent loop — runs as a daemon thread.

    Each cycle evaluates three signal sources:
    1. Reactive triggers (health, calendar, workflow, inbox)
    2. Anticipation engine (learned patterns, time-of-day, project context)
    3. Context fusion (cross-signal tactical reasoning)

    The highest-priority result fires.
    """
    logger.info("Ambient agent loop started (triggers + anticipation + fusion)")

    while True:
        try:
            # Don't fire triggers if system is quiet or user is busy
            if not is_system_quiet() and not _is_user_interacting():
                # Evaluate all three signal sources
                trigger_result = evaluate_triggers()
                anticipation_result = evaluate_anticipation()
                fusion_results = evaluate_fusion()

                # Collect all candidates
                candidates: list[TriggerResult] = []
                if trigger_result:
                    candidates.append(trigger_result)
                if anticipation_result:
                    candidates.append(anticipation_result)
                candidates.extend(fusion_results)

                if candidates:
                    # Pick the highest-priority result
                    result = max(candidates, key=lambda r: (r.priority, r.confidence))

                    speak = _get_speak_fn()
                    if speak and result.message:
                        logger.info("Ambient fired: [%s] %s", result.category, result.message)
                        try:
                            speak(result.message)
                            record_fire(result.category)
                        except Exception as e:
                            logger.warning("Ambient speak failed: %s", e)
                    else:
                        logger.debug("Ambient fired but no speaker or empty message")
        except Exception as e:
            logger.debug("Ambient agent error: %s", e)

        time.sleep(EVAL_INTERVAL)
