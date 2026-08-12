"""Observable state for transcript, tool_calls, memory_hits."""
from typing import Any

from PySide6.QtCore import QObject, Signal


class AppModel(QObject):
    transcript_updated = Signal(str, str, float)
    tool_call_updated = Signal(str, dict, Any, float)
    memory_hits_updated = Signal(list)
    state_updated = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._transcript = ""
        self._partial = ""
        self._confidence = 0.0
        self._tool_calls: list[dict] = []
        self._memory_hits: list[str] = []
        self._state = "idle"

    def set_transcript(self, partial: str | None, final: str | None, confidence: float | None) -> None:
        if partial is not None:
            self._partial = partial
        if final is not None:
            self._transcript = final
            self._partial = ""
        if confidence is not None:
            self._confidence = confidence
        self.transcript_updated.emit(self._partial or self._transcript, self._transcript, self._confidence)

    def add_tool_call(self, tool: str, args: dict, result: Any, duration_ms: float) -> None:
        self._tool_calls.append({"tool": tool, "args": args, "result": result, "duration_ms": duration_ms})
        self._tool_calls = self._tool_calls[-50:]
        self.tool_call_updated.emit(tool, args, result, duration_ms)

    def set_memory_hits(self, hits: list[str]) -> None:
        self._memory_hits = hits
        self.memory_hits_updated.emit(hits)

    def set_state(self, state: str) -> None:
        self._state = state
        self.state_updated.emit(state)
