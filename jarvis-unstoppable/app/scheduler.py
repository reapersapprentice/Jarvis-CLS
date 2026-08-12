"""Cron-like and one-shot jobs in SQLite; reminders with spoken + toast."""
import logging
import time

from app.config import Config
from app.event_bus import emit_scheduler
from app.memory.sqlite_store import _get_conn

logger = logging.getLogger(__name__)

_last_capture_prune = 0.0
_CAPTURE_PRUNE_INTERVAL = 3600.0  # run retention at most hourly


def maybe_prune_captures(now: float | None = None) -> dict[str, int] | None:
    """Apply capture retention (age/size) if configured and the min interval has
    elapsed. No-op and returns None when retention is disabled or too soon.
    Interval-gated so the 30s scheduler tick does not prune every cycle."""
    global _last_capture_prune
    days = Config.capture_retention_days()
    max_bytes = Config.capture_max_total_bytes()
    if days <= 0 and max_bytes <= 0:
        return None
    now = time.time() if now is None else now
    if now - _last_capture_prune < _CAPTURE_PRUNE_INTERVAL:
        return None
    _last_capture_prune = now
    from app.bridge.ingest import store as capture_store
    return capture_store.prune_captures(
        max_age_seconds=days * 86400 if days > 0 else None,
        max_total_bytes=max_bytes if max_bytes > 0 else None,
    )


def run_scheduler_loop() -> None:
    while True:
        try:
            conn = _get_conn()
            now = time.time()
            rows = conn.execute(
                "SELECT id, text, remind_at FROM reminders WHERE remind_at <= ? AND remind_at > 0",
                (now + 60,),
            ).fetchall()
            conn.close()
            for row in rows:
                rid, text, remind_at = row[0], row[1], row[2]
                if remind_at <= now:
                    emit_scheduler(text, toast=True)
                    conn = _get_conn()
                    try:
                        conn.execute("DELETE FROM reminders WHERE id = ?", (rid,))
                        conn.commit()
                    finally:
                        conn.close()
            try:
                res = maybe_prune_captures(now)
                if res and res["removed"]:
                    logger.info(
                        "Capture retention: pruned %d (freed %d bytes)",
                        res["removed"], res["freed_bytes"],
                    )
            except Exception as e:
                logger.warning("Capture retention: %s", e)
        except Exception as e:
            logger.warning("Scheduler: %s", e)
        time.sleep(30)
