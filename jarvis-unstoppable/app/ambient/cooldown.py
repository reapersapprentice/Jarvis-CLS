"""Cooldown windows, quiet hours, and suppression rules for the ambient agent."""
import logging
import time
from datetime import datetime

from app.config import Config

logger = logging.getLogger(__name__)

# Per-category cooldowns: category -> last_fire_timestamp
_cooldowns: dict[str, float] = {}

# Default cooldown per category (seconds)
DEFAULT_COOLDOWN_SEC = 300  # 5 minutes


def can_fire(category: str, cooldown_sec: int = DEFAULT_COOLDOWN_SEC) -> bool:
    """Check if a trigger category is allowed to fire (not in cooldown)."""
    last = _cooldowns.get(category, 0)
    return (time.time() - last) >= cooldown_sec


def record_fire(category: str) -> None:
    """Record that a trigger category has fired."""
    _cooldowns[category] = time.time()


def is_quiet_hours() -> bool:
    """Check if current time falls within configured quiet hours."""
    try:
        now = datetime.now().hour
        start = Config.quiet_hours_start()
        end = Config.quiet_hours_end()

        if start <= end:
            return start <= now < end
        else:
            # Wraps around midnight (e.g., 22-7)
            return now >= start or now < end
    except Exception:
        return False


def is_system_quiet() -> bool:
    """Check if system is in any quiet state (quiet hours, focus mode, quiet-until)."""
    try:
        from app.world_state.engine import is_quiet as ws_quiet
        if ws_quiet():
            return True
    except Exception:
        pass
    return is_quiet_hours()
