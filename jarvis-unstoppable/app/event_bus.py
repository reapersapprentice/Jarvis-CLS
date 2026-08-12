"""Sync pub/sub for transcript, tool_call, state_change, barge_in, scheduler.

Thread-safe with proper error logging. Subscribers that raise exceptions
are logged but do not block other subscribers from receiving the event.
"""
import logging
import threading
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from app.constants import AppState

logger = logging.getLogger(__name__)

Subscriber = Callable[[str, Any], None]

_subscribers: dict[str, list[Subscriber]] = defaultdict(list)
_lock = threading.Lock()


def subscribe(event: str, callback: Subscriber) -> Callable[[], None]:
    """Register a callback for an event.  Returns an unsubscribe function."""
    with _lock:
        _subscribers[event].append(callback)

    def _unsub() -> None:
        unsubscribe(event, callback)

    return _unsub


def unsubscribe(event: str, callback: Subscriber) -> None:
    """Remove a specific callback from an event."""
    with _lock:
        if event in _subscribers:
            _subscribers[event] = [c for c in _subscribers[event] if c is not callback]


def clear_event(event: str) -> None:
    """Remove all subscribers for a specific event."""
    with _lock:
        _subscribers.pop(event, None)


def clear_all() -> None:
    """Remove all subscribers for all events (useful for testing)."""
    with _lock:
        _subscribers.clear()


def subscriber_count(event: str | None = None) -> int:
    """Return number of subscribers for a given event, or total if event is None."""
    with _lock:
        if event:
            return len(_subscribers.get(event, []))
        return sum(len(cbs) for cbs in _subscribers.values())


def emit(event: str, payload: Any = None) -> None:
    """Emit an event to all subscribers.  Errors are logged, never swallowed."""
    with _lock:
        callbacks = list(_subscribers.get(event, []))
    for cb in callbacks:
        try:
            cb(event, payload)
        except Exception as e:
            logger.error("Event bus subscriber %s raised on '%s': %s",
                         getattr(cb, "__name__", cb), event, e, exc_info=True)


def emit_transcript(partial: str | None, final: str | None, confidence: float | None) -> None:
    emit("transcript", {"partial": partial, "final": final, "confidence": confidence})


def emit_response(text: str) -> None:
    """JARVIS's spoken/typed reply, for display in the UI (independent of TTS)."""
    emit("response", {"text": text})


def emit_tool_call(tool: str, args: dict, result: Any, duration_ms: float) -> None:
    emit("tool_call", {"tool": tool, "args": args, "result": result, "duration_ms": duration_ms})


def emit_state_change(state: AppState) -> None:
    emit("state_change", state)


def emit_barge_in() -> None:
    emit("barge_in", None)


def emit_scheduler(reminder_text: str, toast: bool = True) -> None:
    emit("scheduler", {"reminder": reminder_text, "toast": toast})


def emit_health_alert(subsystem: str, transition: str, severity: str, message: str) -> None:
    emit("health_alert", {"subsystem": subsystem, "transition": transition,
                          "severity": severity, "message": message})


def emit_task_progress(task_id: str, progress: float, message: str = "") -> None:
    emit("task_progress", {"task_id": task_id, "progress": progress, "message": message})


def emit_task_complete(task_id: str, success: bool, summary: str = "") -> None:
    emit("task_complete", {"task_id": task_id, "success": success, "summary": summary})


def emit_protocol_step(protocol_id: str, step_id: str, status: str) -> None:
    emit("protocol_step", {"protocol_id": protocol_id, "step_id": step_id, "status": status})


def emit_wake_word(detected: bool) -> None:
    emit("wake_word", {"detected": detected})


def emit_device_event(device_id: str, event_type: str, data: dict | None = None) -> None:
    emit("device_event", {"device_id": device_id, "event_type": event_type,
                          "data": data or {}})


def emit_ambient_trigger(trigger_type: str, message: str, priority: int = 5) -> None:
    emit("ambient_trigger", {"trigger_type": trigger_type, "message": message,
                             "priority": priority})
