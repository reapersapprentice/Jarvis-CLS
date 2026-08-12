"""Pattern definitions for predictive assistance.

Includes both hardcoded heuristic patterns and learned patterns that adapt
to user behavior over time.
"""
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.persona import user_address

logger = logging.getLogger(__name__)


@dataclass
class Suggestion:
    """A predictive suggestion from the anticipation engine."""
    text: str
    confidence: float   # 0.0 - 1.0
    category: str        # time_of_day, workflow, error_recovery, project, calendar, learned
    priority: int = 5    # 1-10

    def __str__(self) -> str:
        return f"[{self.category}:{self.confidence:.1f}] {self.text}"


class TimeOfDayPattern:
    """Detect time-of-day patterns (morning briefing, end-of-day summary)."""

    def evaluate(self, world_state: Any, preferences: list[dict]) -> Suggestion | None:
        try:
            hour = datetime.now().hour

            # Check if user has learned time preferences
            try:
                from app.memory.behavior_tracker import get_tracker
                time_preds = get_tracker().get_time_predictions(hour)
                if time_preds:
                    best = time_preds[0]
                    return Suggestion(
                        text=f"Based on your usual routine, shall I run {best['action']}, {user_address()}?",
                        confidence=best["confidence"],
                        category="learned_time",
                        priority=4,
                    )
            except Exception:
                pass

            # Fallback to static time patterns
            if 7 <= hour <= 9:
                return Suggestion(
                    text=f"Good morning, {user_address()}. Shall I prepare a briefing?",
                    confidence=0.6,
                    category="time_of_day",
                    priority=4,
                )

            if 17 <= hour <= 19:
                return Suggestion(
                    text=f"{user_address()}, shall I summarize today's activity?",
                    confidence=0.5,
                    category="time_of_day",
                    priority=3,
                )
        except Exception:
            pass
        return None


class WorkflowPattern:
    """Detect repeated command sequences."""

    def evaluate(self, world_state: Any, recent_tools: list[dict]) -> Suggestion | None:
        if len(recent_tools) < 2:
            return None
        try:
            recent_names = [t.get("tool", "") for t in recent_tools[-5:]]
            if "files_readonly" in recent_names:
                return Suggestion(
                    text="I notice you're reviewing files. Need me to search for related code?",
                    confidence=0.4,
                    category="workflow",
                    priority=2,
                )
        except Exception:
            pass
        return None


class ErrorRecoveryPattern:
    """Suggest fixes when recent errors are detected."""

    def evaluate(self, world_state: Any, recent_tools: list[dict]) -> Suggestion | None:
        try:
            for t in recent_tools[-3:]:
                result = t.get("result", {})
                if isinstance(result, dict) and result.get("error"):
                    return Suggestion(
                        text="I see a recent tool error. Would you like me to investigate?",
                        confidence=0.7,
                        category="error_recovery",
                        priority=6,
                    )
        except Exception:
            pass
        return None


class LearnedWorkflowPattern:
    """Predict next tools based on learned workflow sequences from behavior_tracker.

    Queries stored tool sequences with confidence > 0.6. If the user's last 2-3
    tools match a stored sequence prefix, suggests the next tool in the sequence.
    """

    def evaluate(self, world_state: Any, recent_tools: list[dict]) -> Suggestion | None:
        if len(recent_tools) < 2:
            return None
        try:
            from app.memory.behavior_tracker import get_tracker
            recent_names = [t.get("tool", "") for t in recent_tools[-3:] if t.get("tool")]
            if not recent_names:
                return None

            predictions = get_tracker().get_workflow_predictions(recent_names)
            if predictions:
                best = predictions[0]
                return Suggestion(
                    text=f"Based on your workflow pattern, shall I run {best['tool']}, {user_address()}?",
                    confidence=best["confidence"],
                    category="learned_workflow",
                    priority=5,
                )
        except Exception as e:
            logger.debug("LearnedWorkflowPattern error: %s", e)
        return None


class CalendarAwarePattern:
    """Check upcoming calendar events and suggest preparation.

    Scans for events within the next 60 minutes and offers to prepare
    notes, gather context, or set up for meetings.
    """

    def evaluate(self, world_state: Any, preferences: list[dict] | None = None) -> Suggestion | None:
        try:
            from app.skills.builtin.calendar_ics import CalendarIcsSkill
            skill = CalendarIcsSkill()
            result = skill.execute({"action": "list", "filter": "upcoming"})
            if not result.get("ok"):
                return None

            events = result.get("events", [])
            now = time.time()
            for event in events:
                start_ts = event.get("start_ts", 0)
                if not start_ts:
                    continue
                minutes_until = (start_ts - now) / 60
                title = event.get("summary", "an event")

                if 5 <= minutes_until <= 30:
                    return Suggestion(
                        text=f"You have '{title}' in {int(minutes_until)} minutes, {user_address()}. Shall I prepare notes?",
                        confidence=0.8,
                        category="calendar",
                        priority=7,
                    )
                elif 30 < minutes_until <= 60:
                    return Suggestion(
                        text=f"'{title}' is coming up in about {int(minutes_until)} minutes.",
                        confidence=0.5,
                        category="calendar",
                        priority=4,
                    )
        except Exception as e:
            logger.debug("CalendarAwarePattern error: %s", e)
        return None


class ProjectContextPattern:
    """Detect active project context from browser URLs and recent file paths.

    Suggests project-related actions based on what the user is currently working on.
    """

    def evaluate(self, world_state: Any) -> Suggestion | None:
        try:
            browser = getattr(world_state, "browser_context", None)
            if not browser:
                return None

            url = ""
            if isinstance(browser, dict):
                url = browser.get("url", "")

            # Detect active project indicators
            project_indicators = {
                "github.com": "code repository",
                "gitlab.com": "code repository",
                "stackoverflow.com": "debugging",
                "docs.": "documentation",
                "jira": "project management",
                "confluence": "documentation",
                "figma.com": "design work",
                "notion.so": "project planning",
            }

            for indicator, activity in project_indicators.items():
                if indicator in url.lower():
                    return Suggestion(
                        text=f"I see you're working on {activity}. Need any assistance, {user_address()}?",
                        confidence=0.4,
                        category="project_context",
                        priority=2,
                    )
        except Exception as e:
            logger.debug("ProjectContextPattern error: %s", e)
        return None


# Registry of all patterns — heuristic + learned
DEFAULT_PATTERNS = [
    TimeOfDayPattern(),
    WorkflowPattern(),
    ErrorRecoveryPattern(),
    LearnedWorkflowPattern(),
    CalendarAwarePattern(),
    ProjectContextPattern(),
]
