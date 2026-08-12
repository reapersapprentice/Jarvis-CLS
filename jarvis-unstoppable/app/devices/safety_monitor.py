"""Safety monitor — autonomous device activation for your protection.

This module monitors safety-relevant conditions and automatically:
  1. Connects wireless cameras/microphones when safety is a concern
  2. Activates vision processing on connected cameras
  3. Enables audio monitoring on wireless microphones
  4. Emits alerts and triggers protective protocols

Safety triggers:
  - Explicit user instruction ("connect all devices", "security mode")
  - Anomalous sensor readings (motion, door/window, temperature, smoke)
  - Health alerts from connected medical/wearable devices
  - Time-of-day rules (e.g., auto-arm cameras after midnight)
  - System detects user hasn't been active for extended period
  - User says "I don't feel safe" or similar keywords

The monitor runs as a daemon thread and integrates with:
  - Device bridge (connect/status/command)
  - Event bus (alerts, device events)
  - World state (user context, time, activity)
  - Ambient agent (proactive triggers)
"""
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from app.devices.bridge import connect_device, execute_device_command, get_device, list_devices
from app.event_bus import (
    emit_ambient_trigger,
    emit_device_event,
    emit_health_alert,
)

logger = logging.getLogger(__name__)


class SafetyLevel(str, Enum):
    NORMAL = "normal"
    ELEVATED = "elevated"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class SafetyState:
    """Current safety assessment."""
    level: SafetyLevel = SafetyLevel.NORMAL
    reason: str = ""
    auto_armed_devices: list[str] = field(default_factory=list)
    last_activity_time: float = field(default_factory=time.time)
    vision_active: bool = False
    audio_active: bool = False
    night_mode: bool = False
    updated_at: float = field(default_factory=time.time)


# ── Safety keywords that trigger device activation ──────────────

SAFETY_KEYWORDS = frozenset({
    "not safe", "don't feel safe", "unsafe", "danger", "emergency",
    "help me", "intruder", "break in", "breaking in", "someone's here",
    "security mode", "arm security", "lock down", "lockdown",
    "connect all devices", "activate cameras", "activate security",
    "arm all", "surveillance mode",
})

# Device capabilities that are safety-relevant
SAFETY_CAPABILITIES = frozenset({
    "camera", "video", "microphone", "audio", "motion",
    "door_sensor", "window_sensor", "smoke_detector",
    "temperature", "lock", "alarm", "siren",
})


_state = SafetyState()
_lock = threading.Lock()
_running = False
_thread: threading.Thread | None = None


def get_safety_state() -> SafetyState:
    """Get current safety state (thread-safe copy)."""
    with _lock:
        return SafetyState(
            level=_state.level,
            reason=_state.reason,
            auto_armed_devices=list(_state.auto_armed_devices),
            last_activity_time=_state.last_activity_time,
            vision_active=_state.vision_active,
            audio_active=_state.audio_active,
            night_mode=_state.night_mode,
            updated_at=_state.updated_at,
        )


def set_safety_level(level: SafetyLevel, reason: str = "") -> None:
    """Manually set safety level (from user command or protocol)."""
    with _lock:
        old_level = _state.level
        _state.level = level
        _state.reason = reason
        _state.updated_at = time.time()

    if level != old_level:
        logger.info("Safety level changed: %s → %s (%s)", old_level.value, level.value, reason)
        emit_health_alert("safety", f"{old_level.value}→{level.value}", _severity_for(level), reason)

        # Auto-activate devices on elevated+ safety
        if level in (SafetyLevel.ELEVATED, SafetyLevel.HIGH, SafetyLevel.CRITICAL):
            _auto_arm_devices(level, reason)


def record_user_activity() -> None:
    """Call when user interacts — resets inactivity timer."""
    with _lock:
        _state.last_activity_time = time.time()


def check_utterance_for_safety(text: str) -> bool:
    """Check if user utterance contains safety keywords. Returns True if triggered."""
    lower = text.lower()
    for keyword in SAFETY_KEYWORDS:
        if keyword in lower:
            logger.info("Safety keyword detected: '%s'", keyword)
            if "connect all" in lower or "activate" in lower or "arm" in lower:
                set_safety_level(SafetyLevel.ELEVATED, f"User instruction: {keyword}")
            else:
                set_safety_level(SafetyLevel.HIGH, f"Safety concern: {keyword}")
            return True
    return False


def _severity_for(level: SafetyLevel) -> str:
    return {
        SafetyLevel.NORMAL: "info",
        SafetyLevel.ELEVATED: "warning",
        SafetyLevel.HIGH: "warning",
        SafetyLevel.CRITICAL: "critical",
    }.get(level, "info")


def _auto_arm_devices(level: SafetyLevel, reason: str) -> None:
    """Connect and activate all safety-relevant devices."""
    devices = list_devices()
    armed = []

    for dev in devices:
        dev_id = dev["device_id"]
        caps = dev.get("capabilities", [])

        # Check if device has safety-relevant capabilities
        has_safety_cap = any(c in SAFETY_CAPABILITIES for c in caps)
        if not has_safety_cap:
            continue

        adapter = get_device(dev_id)
        if adapter is None:
            continue

        # Connect if not already connected
        status = adapter.get_status()
        if not status.get("connected", False):
            success = connect_device(dev_id)
            if success:
                emit_device_event(dev_id, "auto_armed")
                armed.append(dev_id)
                logger.info("Auto-armed device: %s (%s)", dev_id, reason)

        # Activate monitoring capabilities
        if "camera" in caps or "video" in caps:
            _activate_vision(dev_id)
        if "microphone" in caps or "audio" in caps:
            _activate_audio(dev_id)
        if ("alarm" in caps or "siren" in caps) and level == SafetyLevel.CRITICAL:
            execute_device_command(dev_id, "activate_alarm", {"reason": reason})

    with _lock:
        _state.auto_armed_devices = armed
        _state.updated_at = time.time()

    if armed:
        emit_ambient_trigger(
            "safety",
            f"Auto-armed {len(armed)} device(s) for your safety: {', '.join(armed)}",
            priority=9,
        )


def _activate_vision(device_id: str) -> None:
    """Enable video monitoring on a camera device."""
    try:
        execute_device_command(device_id, "start_video", {
            "mode": "monitor",
            "motion_detection": True,
        })
        with _lock:
            _state.vision_active = True
        logger.info("Vision activated on %s", device_id)
    except Exception as exc:
        logger.warning("Failed to activate vision on %s: %s", device_id, exc)


def _activate_audio(device_id: str) -> None:
    """Enable audio monitoring on a microphone device."""
    try:
        execute_device_command(device_id, "start_audio", {
            "mode": "monitor",
            "noise_detection": True,
        })
        with _lock:
            _state.audio_active = True
        logger.info("Audio monitoring activated on %s", device_id)
    except Exception as exc:
        logger.warning("Failed to activate audio on %s: %s", device_id, exc)


def disarm_all() -> None:
    """Return to normal safety level and disconnect auto-armed devices."""
    with _lock:
        armed = list(_state.auto_armed_devices)
        _state.level = SafetyLevel.NORMAL
        _state.reason = "Manually disarmed"
        _state.auto_armed_devices = []
        _state.vision_active = False
        _state.audio_active = False
        _state.updated_at = time.time()

    for dev_id in armed:
        try:
            execute_device_command(dev_id, "stop_monitoring", {})
        except Exception:
            pass
        emit_device_event(dev_id, "disarmed")

    logger.info("Safety monitor disarmed — %d devices released", len(armed))


# ── Background monitoring loop ──────────────────────────────────

def _safety_loop() -> None:
    """Periodic safety assessment (runs every 30 seconds)."""
    global _running
    while _running:
        try:
            _evaluate_safety()
        except Exception as exc:
            logger.debug("Safety evaluation error: %s", exc)
        time.sleep(30)


def _evaluate_safety() -> None:
    """Assess safety conditions and auto-adjust level."""
    now = time.time()
    current_hour = datetime.now().hour

    with _lock:
        inactivity = now - _state.last_activity_time
        current_level = _state.level
        was_night = _state.night_mode

    # Night mode: 23:00–06:00 — elevate if not already
    is_night = current_hour >= 23 or current_hour < 6
    if is_night and not was_night and current_level == SafetyLevel.NORMAL:
        with _lock:
            _state.night_mode = True
        set_safety_level(SafetyLevel.ELEVATED, "Night mode activated")

    if not is_night and was_night:
        with _lock:
            _state.night_mode = False
        if current_level == SafetyLevel.ELEVATED:
            set_safety_level(SafetyLevel.NORMAL, "Night mode deactivated")

    # Extended inactivity: if user hasn't interacted in 4+ hours during
    # normally active hours (6am-11pm), emit a check-in trigger
    if not is_night and inactivity > 4 * 3600 and current_level == SafetyLevel.NORMAL:
        emit_ambient_trigger(
            "safety",
            "The user has been inactive for over 4 hours — consider a check-in",
            priority=6,
        )

    # Check connected device health (sensors reporting anomalies)
    _check_device_alerts()


def _check_device_alerts() -> None:
    """Poll safety devices for anomaly signals."""
    devices = list_devices()
    for dev in devices:
        caps = dev.get("capabilities", [])
        dev_id = dev["device_id"]

        # Motion detection alerts
        if "motion" in caps:
            adapter = get_device(dev_id)
            if adapter:
                try:
                    status = adapter.get_status()
                    if status.get("motion_detected", False):
                        with _lock:
                            current = _state.level
                        if current == SafetyLevel.NORMAL:
                            set_safety_level(SafetyLevel.ELEVATED, f"Motion detected by {dev_id}")
                except Exception:
                    pass

        # Smoke/temperature critical alerts
        if "smoke_detector" in caps:
            adapter = get_device(dev_id)
            if adapter:
                try:
                    status = adapter.get_status()
                    if status.get("smoke_detected", False):
                        set_safety_level(SafetyLevel.CRITICAL, f"Smoke detected by {dev_id}")
                except Exception:
                    pass


def start_safety_monitor() -> None:
    """Start background safety monitor daemon."""
    global _running, _thread
    if _running:
        return
    _running = True
    _thread = threading.Thread(target=_safety_loop, daemon=True, name="safety-monitor")
    _thread.start()
    logger.info("Safety monitor started")


def stop_safety_monitor() -> None:
    """Stop safety monitor."""
    global _running
    _running = False
