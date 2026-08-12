"""Spoken health and status alerts with severity ranking and suppression."""
import logging
import time
from collections.abc import Callable
from typing import Any

from app.event_bus import emit
from app.persona import user_address

logger = logging.getLogger(__name__)

# Severity levels
INFO = "info"
WARNING = "warning"
CRITICAL = "critical"

# Suppression: max 1 alert per subsystem per this many seconds
_COOLDOWN_SEC = 300  # 5 minutes

_previous_state: dict[str, bool] = {}
_last_alert_time: dict[str, float] = {}
_speak_fn: Callable[[str], Any] | None = None


def set_speak_fn(fn: Callable[[str], Any] | None) -> None:
    """Set the function used to speak alerts (typically duplex.speak)."""
    global _speak_fn
    _speak_fn = fn


def _should_suppress(subsystem: str) -> bool:
    """Check if an alert for this subsystem is within the cooldown window."""
    last = _last_alert_time.get(subsystem, 0)
    return (time.time() - last) < _COOLDOWN_SEC


def _is_user_busy() -> bool:
    """Check if user is in a state where we should not interrupt."""
    try:
        from app.constants import AppState
        from app.state_machine import get_state
        state = get_state()
        return state in (AppState.LISTENING, AppState.SPEAKING)
    except Exception:
        return False


def _is_quiet() -> bool:
    """Check if system is in quiet/focus mode."""
    try:
        from app.world_state.engine import is_quiet
        return is_quiet()
    except Exception:
        return False


def _speak_alert(message: str, severity: str) -> None:
    """Speak the alert if conditions allow."""
    if _speak_fn is None:
        logger.info("Health alert (no speaker): [%s] %s", severity, message)
        return
    if _is_user_busy():
        logger.debug("Suppressed health alert (user busy): %s", message)
        return
    if _is_quiet() and severity != CRITICAL:
        logger.debug("Suppressed health alert (quiet mode): %s", message)
        return
    try:
        _speak_fn(message)
    except Exception as e:
        logger.warning("Failed to speak health alert: %s", e)


def process_health_results(checks: dict[str, bool]) -> None:
    """Compare health check results to previous state and narrate transitions.

    Called from supervisor.health_loop() after each health check cycle.
    """
    global _previous_state

    for subsystem, healthy in checks.items():
        prev = _previous_state.get(subsystem)

        if prev is None:
            # First run — record state, no alert
            _previous_state[subsystem] = healthy
            continue

        if prev and not healthy:
            # Transition: healthy → degraded
            if not _should_suppress(subsystem):
                severity = CRITICAL if subsystem in ("audio", "bridge") else WARNING
                message = _degradation_message(subsystem)
                _speak_alert(message, severity)
                _last_alert_time[subsystem] = time.time()
                emit("health_alert", {
                    "subsystem": subsystem,
                    "transition": "degraded",
                    "severity": severity,
                    "message": message,
                })
                logger.warning("Health degradation: %s", subsystem)

        elif not prev and healthy:
            # Transition: degraded → healthy
            if not _should_suppress(subsystem):
                message = _recovery_message(subsystem)
                _speak_alert(message, INFO)
                _last_alert_time[subsystem] = time.time()
                emit("health_alert", {
                    "subsystem": subsystem,
                    "transition": "recovered",
                    "severity": INFO,
                    "message": message,
                })
                logger.info("Health recovery: %s", subsystem)

        _previous_state[subsystem] = healthy


def _degradation_message(subsystem: str) -> str:
    """Generate a spoken alert for subsystem degradation."""
    messages = {
        "audio": f"{user_address()}, the audio pipeline has gone offline. Voice input may be unavailable.",
        "stt": f"{user_address()}, speech recognition is experiencing issues. I may not hear you clearly.",
        "tts": f"{user_address()}, the text-to-speech system has encountered a problem.",
        "bridge": f"{user_address()}, the browser extension bridge has disconnected.",
    }
    return messages.get(subsystem, f"{user_address()}, the {subsystem} subsystem has degraded.")


def _recovery_message(subsystem: str) -> str:
    """Generate a spoken alert for subsystem recovery."""
    messages = {
        "audio": f"Audio pipeline restored, {user_address()}.",
        "stt": "Speech recognition is back online.",
        "tts": "Text-to-speech has recovered.",
        "bridge": "Browser extension bridge reconnected.",
    }
    return messages.get(subsystem, f"The {subsystem} subsystem has recovered.")
