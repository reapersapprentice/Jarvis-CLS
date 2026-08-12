"""Context Fusion Engine: cross-signal tactical reasoning.

MCU parallel: JARVIS correlated multiple data streams — calendar timing,
flight paths, weather, and system health — to produce actionable insights
that no single signal could provide alone.

Each fusion rule examines the combined world-state and produces an
``Insight`` if its conditions are met.  The ambient agent collects these
insights and speaks the highest-priority ones.
"""
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.persona import user_address

logger = logging.getLogger(__name__)


@dataclass
class Insight:
    """A cross-signal insight produced by the fusion engine."""
    message: str
    priority: int       # 1-10
    confidence: float   # 0.0-1.0
    category: str       # For cooldown tracking


# ---------------------------------------------------------------------------
# Fusion rules
# ---------------------------------------------------------------------------

def _meeting_prep_rule(ws, calendar_events: list[dict]) -> Insight | None:
    """Calendar event within 60min + recent file activity → suggest preparation."""
    if not calendar_events:
        return None
    now = time.time()
    for event in calendar_events:
        start_ts = event.get("start_ts", 0)
        if not start_ts:
            continue
        minutes_until = (start_ts - now) / 60
        title = event.get("summary", "an event")

        if 5 <= minutes_until <= 60:
            # Check for recent file activity
            recent_files = getattr(ws, "recent_files", [])
            if recent_files:
                return Insight(
                    message=f"'{title}' is in {int(minutes_until)} minutes and you've been working on files, {user_address()}. Shall I prepare relevant notes?",
                    priority=7,
                    confidence=0.8,
                    category="fusion_meeting_prep",
                )
    return None


def _error_correlation_rule(ws, recent_tools: list[dict]) -> Insight | None:
    """3+ tool errors in recent history + high CPU → correlated system issue."""
    error_count = 0
    for t in (recent_tools or [])[-10:]:
        result = t.get("result", {})
        if isinstance(result, dict) and result.get("error"):
            error_count += 1

    cpu = getattr(ws, "cpu_pct", 0)

    if error_count >= 3 and cpu > 80:
        return Insight(
            message=f"I'm detecting elevated system load at {cpu:.0f}% CPU and {error_count} recent tool errors, {user_address()}. The errors may be load-related.",
            priority=8,
            confidence=0.85,
            category="fusion_error_correlation",
        )
    elif error_count >= 3:
        return Insight(
            message=f"I've observed {error_count} tool errors recently, {user_address()}. Would you like me to investigate?",
            priority=6,
            confidence=0.7,
            category="fusion_error_cluster",
        )
    return None


def _focus_protection_rule(ws, recent_tools: list[dict]) -> Insight | None:
    """Rapid tool use (5+ calls recently) → user is deep in flow, suppress interruptions.

    Returns an insight with a special ``fusion_focus_protection`` category
    that the ambient agent uses to suppress non-critical triggers.
    """
    if len(recent_tools or []) >= 5:
        # Check if tools were recent (within last 2 minutes)
        now = time.time()
        recent_ts = [t.get("ts", 0) for t in (recent_tools or [])[-5:]]
        if recent_ts and all(ts > 0 for ts in recent_ts):
            if (now - min(recent_ts)) < 120:
                return Insight(
                    message="",  # Silent — just suppresses triggers
                    priority=0,
                    confidence=0.9,
                    category="fusion_focus_protection",
                )
    return None


def _end_of_day_rule(ws) -> Insight | None:
    """After 5pm + incomplete background tasks → suggest wrap-up."""
    hour = datetime.now().hour
    if hour < 17:
        return None

    bg_tasks = getattr(ws, "background_tasks", [])
    pending_tasks = [t for t in bg_tasks if t.get("status") in ("running", "pending")]

    if pending_tasks:
        count = len(pending_tasks)
        plural = "s" if count > 1 else ""
        return Insight(
            message=f"It's past 5 PM and you have {count} pending task{plural}, {user_address()}. Shall I prepare an end-of-day summary?",
            priority=4,
            confidence=0.6,
            category="fusion_end_of_day",
        )
    return None


def _deadline_alert_rule(ws) -> Insight | None:
    """Browser/context mentions deadline + active project → warn."""
    browser = getattr(ws, "browser_context", {})
    if not browser:
        return None

    title = browser.get("title", "").lower() if isinstance(browser, dict) else ""
    url = browser.get("url", "").lower() if isinstance(browser, dict) else ""

    deadline_keywords = ("deadline", "due date", "due today", "overdue", "past due", "expires")
    for kw in deadline_keywords:
        if kw in title or kw in url:
            return Insight(
                message=f"I notice deadline-related content in your browser, {user_address()}. Would you like me to help prioritize?",
                priority=6,
                confidence=0.65,
                category="fusion_deadline",
            )
    return None


def _health_escalation_rule(ws) -> Insight | None:
    """Battery <20% → escalated health warning with recommendation."""
    battery = getattr(ws, "battery_pct", -1)
    if battery < 0:
        return None

    if battery <= 15:
        return Insight(
            message=f"Battery is at {battery:.0f}%, {user_address()}. I'd recommend connecting to power and saving any open work.",
            priority=9,
            confidence=0.95,
            category="fusion_battery_critical",
        )
    elif battery <= 30:
        disk = getattr(ws, "disk_pct", 0)
        if disk > 85:
            return Insight(
                message=f"Battery is at {battery:.0f}% and disk usage is at {disk:.0f}%, {user_address()}. I'd recommend addressing both before they become critical.",
                priority=7,
                confidence=0.8,
                category="fusion_multi_health",
            )
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_ALL_RULES: list[Callable[..., Any]] = [
    _meeting_prep_rule,
    _error_correlation_rule,
    _focus_protection_rule,
    _end_of_day_rule,
    _deadline_alert_rule,
    _health_escalation_rule,
]


def fuse_context(
    world_state: Any,
    recent_tools: list[dict] | None = None,
    preferences: list[dict] | None = None,
    calendar_events: list[dict] | None = None,
) -> list[Insight]:
    """Run all fusion rules and return insights sorted by priority.

    Parameters
    ----------
    world_state:
        Current ``WorldState`` snapshot.
    recent_tools:
        List of recently dispatched tool result dicts.
    preferences:
        Learned behavioral preferences.
    calendar_events:
        Upcoming calendar events (from CalendarIcsSkill or world-state).
    """
    recent_tools = recent_tools or []
    calendar_events = calendar_events or []
    insights: list[Insight] = []

    for rule in _ALL_RULES:
        try:
            import inspect
            sig = inspect.signature(rule)
            params = list(sig.parameters.keys())

            if len(params) == 1:
                result = rule(world_state)
            elif len(params) == 2:
                # Determine which second param to pass
                name = params[1]
                if "calendar" in name:
                    result = rule(world_state, calendar_events)
                elif "tool" in name:
                    result = rule(world_state, recent_tools)
                else:
                    result = rule(world_state, recent_tools)
            else:
                result = rule(world_state)

            if result is not None:
                insights.append(result)
        except Exception as e:
            logger.debug("Fusion rule %s error: %s", rule.__name__, e)

    insights.sort(key=lambda i: (i.priority, i.confidence), reverse=True)
    return insights


def is_focus_mode_detected(insights: list[Insight]) -> bool:
    """Check if focus protection was triggered in the fusion results."""
    return any(i.category == "fusion_focus_protection" for i in insights)
