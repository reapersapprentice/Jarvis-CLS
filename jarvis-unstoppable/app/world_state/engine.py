"""Thread-safe world-state singleton updated by collectors and subsystems."""
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from app.event_bus import emit


@dataclass
class WorldState:
    """Structured live context model for the entire system."""

    timestamp: float = 0.0
    current_time: str = ""

    # Machine health
    cpu_pct: float = 0.0
    ram_pct: float = 0.0
    disk_pct: float = 0.0
    battery_pct: float = -1.0  # -1 means no battery / unknown

    # Active context
    active_dev_servers: list[str] = field(default_factory=list)
    recent_files: list[str] = field(default_factory=list)
    browser_context: dict[str, Any] = field(default_factory=dict)
    recent_tool_results: list[dict[str, Any]] = field(default_factory=list)

    # Tasks and reminders
    background_tasks: list[dict[str, Any]] = field(default_factory=list)
    pending_reminders: list[dict[str, Any]] = field(default_factory=list)

    # Permissions and modes
    permissions: dict[str, bool] = field(default_factory=dict)
    user_focus_mode: bool = False
    quiet_until: float = 0.0  # Unix timestamp; 0 = not quiet

    # Devices
    connected_devices: list[dict[str, Any]] = field(default_factory=list)

    # Calendar & screen context (Phase 6)
    calendar_events: list[dict[str, Any]] = field(default_factory=list)
    screen_context: dict[str, Any] = field(default_factory=dict)

    # App state
    app_state: str = "idle"


_lock = threading.Lock()
_state = WorldState()


def get_world_state() -> WorldState:
    """Return current world-state snapshot (thread-safe copy)."""
    with _lock:
        import copy
        return copy.deepcopy(_state)


def update_field(key: str, value: Any) -> None:
    """Thread-safe update of a single field."""
    with _lock:
        if hasattr(_state, key):
            setattr(_state, key, value)
            _state.timestamp = time.time()


def update_fields(**kwargs: Any) -> None:
    """Thread-safe bulk update of multiple fields."""
    with _lock:
        for key, value in kwargs.items():
            if hasattr(_state, key):
                setattr(_state, key, value)
        _state.timestamp = time.time()
    emit("world_state_update", None)


def world_state_snapshot() -> dict[str, Any]:
    """Return world-state as a dict for prompt injection."""
    ws = get_world_state()
    # Keep it compact for the LLM prompt
    compact = {
        "time": ws.current_time,
        "cpu": f"{ws.cpu_pct:.0f}%",
        "ram": f"{ws.ram_pct:.0f}%",
        "disk": f"{ws.disk_pct:.0f}%",
        "battery": f"{ws.battery_pct:.0f}%" if ws.battery_pct >= 0 else "N/A",
        "focus_mode": ws.user_focus_mode,
        "app_state": ws.app_state,
        "browser": ws.browser_context.get("title", "N/A"),
        "pending_reminders": len(ws.pending_reminders),
        "background_tasks": len(ws.background_tasks),
        "connected_devices": len(ws.connected_devices),
    }
    return compact


def set_focus_mode(enabled: bool, duration_minutes: int = 0) -> None:
    """Enable/disable focus mode, optionally for a set duration."""
    with _lock:
        _state.user_focus_mode = enabled
        if enabled and duration_minutes > 0:
            _state.quiet_until = time.time() + duration_minutes * 60
        elif not enabled:
            _state.quiet_until = 0.0


def is_quiet() -> bool:
    """Check if system is in quiet mode (focus mode or quiet-until active)."""
    with _lock:
        if _state.user_focus_mode:
            return True
        if _state.quiet_until > 0 and time.time() < _state.quiet_until:
            return True
        if _state.quiet_until > 0 and time.time() >= _state.quiet_until:
            _state.quiet_until = 0.0
            _state.user_focus_mode = False
    return False
