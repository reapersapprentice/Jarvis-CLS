"""Timers skill — persisted to SQLite so they survive restarts."""
import logging
import time

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)


def _get_conn():
    from app.memory.sqlite_store import _get_conn as get_conn
    conn = get_conn()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS timers "
        "(id TEXT PRIMARY KEY, end_ts REAL NOT NULL, label TEXT DEFAULT '')"
    )
    return conn


class TimersSkill(BaseSkill):
    name = "timers"
    description = "Set, list, or cancel timers (persisted across restarts)"
    examples = ["Set a 5 minute timer", "List timers", "Cancel timer"]
    risk_tier = RiskTier.READ_ONLY
    category = "automation"
    cacheable = False
    args_schema = {"action": "set|list|cancel", "seconds": "for set", "id": "for cancel", "label": "optional name"}
    output_schema = {"required_keys": ["timers"]}

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "list").lower()
        if action == "list":
            return self._list_timers()
        if action == "set":
            return self._set_timer(args)
        if action == "cancel":
            return self._cancel_timer(args.get("id", ""))
        return {"error": "action must be set, list, or cancel"}

    def _list_timers(self) -> dict:
        conn = _get_conn()
        try:
            now = time.time()
            # Purge expired timers
            conn.execute("DELETE FROM timers WHERE end_ts <= ?", (now,))
            conn.commit()
            rows = conn.execute(
                "SELECT id, end_ts, label FROM timers ORDER BY end_ts"
            ).fetchall()
            timers = [
                {"id": r[0], "remaining_seconds": max(0, int(r[1] - now)), "label": r[2]}
                for r in rows
            ]
            return {"timers": timers}
        finally:
            conn.close()

    def _set_timer(self, args: dict) -> dict:
        try:
            sec = int(args.get("seconds", 0))
        except (TypeError, ValueError):
            return {"error": "seconds required", "timers": []}
        if sec <= 0:
            return {"error": "seconds must be positive", "timers": []}
        tid = f"t-{int(time.time() * 1000)}"
        end_ts = time.time() + sec
        label = args.get("label", "")
        conn = _get_conn()
        try:
            conn.execute(
                "INSERT INTO timers (id, end_ts, label) VALUES (?, ?, ?)",
                (tid, end_ts, label),
            )
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "id": tid, "seconds": sec, "label": label, "timers": [{"id": tid, "remaining_seconds": sec, "label": label}]}

    def _cancel_timer(self, timer_id: str) -> dict:
        if not timer_id:
            return {"error": "id required", "timers": []}
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM timers WHERE id = ?", (timer_id,))
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "cancelled": timer_id, "timers": []}
