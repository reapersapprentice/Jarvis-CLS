"""Thread-safe bridge: event_bus → Qt signals.

The event bus emits from audio, LLM, and collector threads.  Qt widgets
must only be touched from the main GUI thread.  This module converts
event_bus callbacks into QObject signals with Qt.QueuedConnection so all
slot invocations are marshalled to the main thread automatically.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.event_bus import subscribe


class QtSignalBridge(QObject):
    """Singleton bridge.  Connect its signals to any QWidget slot."""

    # Transcript: (partial: str, final: str, confidence: float|None)
    transcript_received = Signal(str, str, object)

    # Assistant reply text: (text: str)
    response_received = Signal(str)

    # Tool call: (tool: str, args_str: str, result_str: str, duration_ms: float)
    tool_call_received = Signal(str, str, str, float)

    # State change: (state_value: str)
    state_changed = Signal(str)

    # Health alert: (subsystem: str, transition: str, severity: str, message: str)
    health_alert_received = Signal(str, str, str, str)

    # Task progress: (task_id: str, progress: float, message: str)
    task_progress_received = Signal(str, float, str)

    # Task complete: (task_id: str, success: bool, summary: str)
    task_complete_received = Signal(str, bool, str)

    # Ambient trigger: (trigger_type: str, message: str, priority: int)
    ambient_trigger_received = Signal(str, str, int)

    # Protocol step: (protocol_id: str, step_id: str, status: str)
    protocol_step_received = Signal(str, str, str)

    # Device event: (device_id: str, event_type: str)
    device_event_received = Signal(str, str)

    # Scheduler: (reminder_text: str)
    scheduler_received = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._connect_bus()

    def _connect_bus(self) -> None:
        subscribe("transcript", self._on_transcript)
        subscribe("response", self._on_response)
        subscribe("tool_call", self._on_tool_call)
        subscribe("state_change", self._on_state_change)
        subscribe("health_alert", self._on_health_alert)
        subscribe("task_progress", self._on_task_progress)
        subscribe("task_complete", self._on_task_complete)
        subscribe("ambient_trigger", self._on_ambient_trigger)
        subscribe("protocol_step", self._on_protocol_step)
        subscribe("device_event", self._on_device_event)
        subscribe("scheduler", self._on_scheduler)

    # --- Bus callbacks (called from ANY thread) ---

    def _on_transcript(self, event: str, payload: dict) -> None:
        if payload:
            self.transcript_received.emit(
                payload.get("partial") or "",
                payload.get("final") or "",
                payload.get("confidence"),
            )

    def _on_response(self, event: str, payload: dict) -> None:
        if payload and payload.get("text"):
            self.response_received.emit(payload.get("text", ""))

    def _on_tool_call(self, event: str, payload: dict) -> None:
        if payload:
            self.tool_call_received.emit(
                payload.get("tool", ""),
                str(payload.get("args", {})),
                str(payload.get("result", "")),
                payload.get("duration_ms", 0.0),
            )

    def _on_state_change(self, event: str, payload) -> None:
        value = payload.value if hasattr(payload, "value") else str(payload)
        self.state_changed.emit(value)

    def _on_health_alert(self, event: str, payload: dict) -> None:
        if payload:
            self.health_alert_received.emit(
                payload.get("subsystem", ""),
                payload.get("transition", ""),
                payload.get("severity", ""),
                payload.get("message", ""),
            )

    def _on_task_progress(self, event: str, payload: dict) -> None:
        if payload:
            self.task_progress_received.emit(
                payload.get("task_id", ""),
                payload.get("progress", 0.0),
                payload.get("message", ""),
            )

    def _on_task_complete(self, event: str, payload: dict) -> None:
        if payload:
            self.task_complete_received.emit(
                payload.get("task_id", ""),
                payload.get("success", False),
                payload.get("summary", ""),
            )

    def _on_ambient_trigger(self, event: str, payload: dict) -> None:
        if payload:
            self.ambient_trigger_received.emit(
                payload.get("trigger_type", ""),
                payload.get("message", ""),
                payload.get("priority", 5),
            )

    def _on_protocol_step(self, event: str, payload: dict) -> None:
        if payload:
            self.protocol_step_received.emit(
                payload.get("protocol_id", ""),
                payload.get("step_id", ""),
                payload.get("status", ""),
            )

    def _on_device_event(self, event: str, payload: dict) -> None:
        if payload:
            self.device_event_received.emit(
                payload.get("device_id", ""),
                payload.get("event_type", ""),
            )

    def _on_scheduler(self, event: str, payload: dict) -> None:
        if payload:
            self.scheduler_received.emit(payload.get("reminder", ""))


_bridge: QtSignalBridge | None = None


def get_signal_bridge() -> QtSignalBridge:
    """Get or create the singleton bridge.  Must be called from the GUI thread."""
    global _bridge
    if _bridge is None:
        _bridge = QtSignalBridge()
    return _bridge
