"""Trigger definitions for the ambient agent: time, health, tasks, system, patterns."""
import logging
import time
from dataclasses import dataclass
from typing import Any

from app.persona import user_address

logger = logging.getLogger(__name__)


@dataclass
class TriggerResult:
    """Result of evaluating a trigger against world-state."""
    confidence: float     # 0.0 - 1.0
    message: str          # What to speak
    priority: int         # Higher = more important (1-10)
    category: str         # For cooldown tracking


class BaseTrigger:
    """Base class for ambient triggers."""
    category: str = "generic"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        """Evaluate this trigger against current world-state. Return result or None."""
        return None


class HealthTrigger(BaseTrigger):
    """Fire when a subsystem degrades (handled by health narrator, but ambient can augment)."""
    category = "health"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        # Health narrator handles most spoken alerts.
        # This trigger only fires for critical resource exhaustion.
        try:
            if world_state.disk_pct > 95:
                return TriggerResult(
                    confidence=0.95,
                    message=f"{user_address()}, disk usage is critically high at {world_state.disk_pct:.0f}%. Consider freeing space.",
                    priority=9,
                    category="health_disk",
                )
            if world_state.ram_pct > 95:
                return TriggerResult(
                    confidence=0.85,
                    message=f"{user_address()}, memory usage is at {world_state.ram_pct:.0f}%. System performance may be affected.",
                    priority=8,
                    category="health_ram",
                )
            if 0 <= world_state.battery_pct <= 10:
                return TriggerResult(
                    confidence=0.95,
                    message=f"{user_address()}, battery is critically low at {world_state.battery_pct:.0f}%. Please connect power.",
                    priority=10,
                    category="health_battery",
                )
        except Exception:
            pass
        return None


class ReminderTrigger(BaseTrigger):
    """Fire when reminders are approaching."""
    category = "reminder"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        try:
            now = time.time()
            for r in world_state.pending_reminders:
                remind_at = r.get("remind_at", 0)
                text = r.get("text", "")
                # Fire if reminder is within 60 seconds
                if 0 < (remind_at - now) <= 60:
                    return TriggerResult(
                        confidence=0.9,
                        message=f"{user_address()}, reminder: {text}",
                        priority=7,
                        category=f"reminder_{r.get('id', '')}",
                    )
        except Exception:
            pass
        return None


class TaskCompleteTrigger(BaseTrigger):
    """Fire when a background task completes."""
    category = "task"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        # This is primarily handled via task_complete events.
        # The trigger here is a backup scan.
        return None


class SystemTrigger(BaseTrigger):
    """Fire on significant system state changes."""
    category = "system"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        try:
            if world_state.cpu_pct > 90:
                return TriggerResult(
                    confidence=0.7,
                    message=f"{user_address()}, CPU usage is elevated at {world_state.cpu_pct:.0f}%.",
                    priority=5,
                    category="system_cpu",
                )
        except Exception:
            pass
        return None


class CalendarTrigger(BaseTrigger):
    """Fire when calendar events are imminent.

    Scans the CalendarIcsSkill for events within the next 30 minutes and
    proactively alerts the user with preparation suggestions.
    """
    category = "calendar"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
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

                if 1 <= minutes_until <= 15:
                    return TriggerResult(
                        confidence=0.9,
                        message=f"{user_address()}, '{title}' begins in {int(minutes_until)} minutes.",
                        priority=8,
                        category=f"calendar_{title[:20]}",
                    )
                elif 15 < minutes_until <= 30:
                    return TriggerResult(
                        confidence=0.7,
                        message=f"{user_address()}, '{title}' is coming up in about {int(minutes_until)} minutes. Shall I prepare notes?",
                        priority=6,
                        category=f"calendar_{title[:20]}",
                    )
        except Exception as e:
            logger.debug("CalendarTrigger error: %s", e)
        return None


class WorkflowTrigger(BaseTrigger):
    """Fire when learned workflow patterns suggest a next step.

    Queries the behavior tracker for workflow predictions based on
    recent tool usage and proactively suggests the next tool in the
    user's typical sequence.
    """
    category = "workflow"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        try:
            recent_results = getattr(world_state, "recent_tool_results", [])
            if len(recent_results) < 2:
                return None

            recent_names = [
                r.get("tool", "") for r in recent_results[-5:]
                if r.get("tool")
            ]
            if len(recent_names) < 2:
                return None

            from app.memory.behavior_tracker import get_tracker
            predictions = get_tracker().get_workflow_predictions(recent_names)
            if predictions:
                best = predictions[0]
                return TriggerResult(
                    confidence=best["confidence"],
                    message=f"{user_address()}, based on your workflow pattern, shall I run {best['tool']}?",
                    priority=5,
                    category="workflow_prediction",
                )
        except Exception as e:
            logger.debug("WorkflowTrigger error: %s", e)
        return None


class InboxTrigger(BaseTrigger):
    """Fire when there are unread communications.

    Checks for pending notifications, unread emails (via IMAP skill if
    configured), or queued messages that need attention.
    """
    category = "inbox"

    def evaluate(self, world_state: Any) -> TriggerResult | None:
        try:
            # Check for email via IMAP skill if available
            try:
                from app.skills.builtin.email_imap import EmailImapSkill
                skill = EmailImapSkill()
                result = skill.execute({"action": "count_unread"})
                if result.get("ok"):
                    unread = result.get("unread", 0)
                    if unread > 0:
                        plural = "s" if unread > 1 else ""
                        return TriggerResult(
                            confidence=0.75,
                            message=f"{user_address()}, you have {unread} unread email{plural}.",
                            priority=4,
                            category="inbox_email",
                        )
            except ImportError:
                pass

            # Check for pending notification-style background tasks
            bg_tasks = getattr(world_state, "background_tasks", [])
            completed = [t for t in bg_tasks if t.get("status") == "completed" and not t.get("notified")]
            if completed:
                count = len(completed)
                plural = "s" if count > 1 else ""
                return TriggerResult(
                    confidence=0.7,
                    message=f"{user_address()}, {count} background task{plural} completed.",
                    priority=5,
                    category="inbox_tasks",
                )
        except Exception as e:
            logger.debug("InboxTrigger error: %s", e)
        return None


# Registry of all default triggers
DEFAULT_TRIGGERS: list[BaseTrigger] = [
    HealthTrigger(),
    ReminderTrigger(),
    TaskCompleteTrigger(),
    SystemTrigger(),
    CalendarTrigger(),
    WorkflowTrigger(),
    InboxTrigger(),
]
