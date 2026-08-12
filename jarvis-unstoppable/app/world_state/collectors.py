"""Background data collectors that feed the world-state engine."""
import logging
import time
from datetime import datetime

from app.world_state.engine import update_fields

logger = logging.getLogger(__name__)


def collect_system() -> None:
    """Collect CPU, RAM, disk, battery via psutil."""
    try:
        import psutil

        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory().percent
        disk = psutil.disk_usage("/").percent
        battery = -1.0
        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                battery = batt.percent
        except Exception:
            pass

        update_fields(
            cpu_pct=cpu,
            ram_pct=ram,
            disk_pct=disk,
            battery_pct=battery,
            current_time=datetime.now().isoformat(timespec="seconds"),
        )
    except ImportError:
        logger.debug("psutil not available; system metrics unavailable")
    except Exception as e:
        logger.debug("System collector error: %s", e)


def collect_browser() -> None:
    """Read browser context from the extension bridge."""
    try:
        from app.skills.builtin.browser_context import get_browser_context
        ctx = get_browser_context()
        if ctx:
            update_fields(browser_context=ctx)
    except Exception:
        pass


def collect_reminders() -> None:
    """Read pending reminders from SQLite."""
    try:
        from app.memory.sqlite_store import _get_conn
        conn = _get_conn()
        try:
            now = time.time()
            rows = conn.execute(
                "SELECT id, text, remind_at FROM reminders WHERE remind_at > ? ORDER BY remind_at LIMIT 20",
                (now,),
            ).fetchall()
            reminders = [{"id": r[0], "text": r[1], "remind_at": r[2]} for r in rows]
            update_fields(pending_reminders=reminders)
        finally:
            conn.close()
    except Exception:
        pass


def collect_permissions() -> None:
    """Read current permission toggle states."""
    try:
        from app.config import get_config
        cfg = get_config()
        update_fields(permissions={
            "network_tools": cfg.network_tools,
            "system_tools": cfg.system_tools,
            "file_write_tools": cfg.file_write_tools,
        })
    except Exception:
        pass


def collect_app_state() -> None:
    """Read current app state from state machine."""
    try:
        from app.state_machine import get_state
        update_fields(app_state=get_state().value)
    except Exception:
        pass


def decay_behavior_patterns() -> None:
    """Decay unused behavioral patterns (runs once per cycle ~30s, but
    decay_unused only affects patterns not updated in 30+ days)."""
    try:
        from app.memory.behavior_tracker import get_tracker
        decayed = get_tracker().decay_unused(days=30)
        if decayed:
            logger.debug("Decayed %d behavior patterns", decayed)
    except Exception:
        pass


def run_collectors_loop() -> None:
    """Main collector loop — runs all collectors periodically."""
    logger.info("World-state collectors started")
    cycle = 0
    while True:
        try:
            collect_system()
            collect_browser()
            collect_reminders()
            collect_permissions()
            collect_app_state()

            # --- Fix #10: Decay behavior patterns every ~20 cycles (10 min) ---
            cycle += 1
            if cycle % 20 == 0:
                decay_behavior_patterns()
        except Exception as e:
            logger.debug("Collector loop error: %s", e)
        time.sleep(30)
