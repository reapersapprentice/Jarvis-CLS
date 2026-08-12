import time

from app.constants import RiskTier
from app.memory import sqlite_store
from app.skills.base import BaseSkill


class RemindersSkill(BaseSkill):
    name = "reminders"
    description = "Add or list reminders (remind_at is Unix timestamp)"
    examples = ["Remind me in 1 hour to X", "List reminders"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"action": "add|list", "text": "reminder text", "remind_at": "Unix timestamp"}
    category = "automation"
    output_schema = {"required_keys": ["reminders"]}

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "list").lower()
        conn = sqlite_store._get_conn()
        try:
            if action == "list":
                rows = conn.execute(
                    "SELECT id, text, remind_at FROM reminders WHERE remind_at > ? ORDER BY remind_at",
                    (time.time(),),
                ).fetchall()
                return {"reminders": [{"id": r[0], "text": r[1], "remind_at": r[2]} for r in rows]}
            if action == "add":
                text = (args.get("text") or "").strip()
                try:
                    remind_at = float(args.get("remind_at", 0))
                except (TypeError, ValueError):
                    return {"error": "remind_at required"}
                if not text:
                    return {"error": "text required"}
                conn.execute(
                    "INSERT INTO reminders (text, remind_at, created) VALUES (?, ?, ?)",
                    (text, remind_at, time.time()),
                )
                conn.commit()
                return {"ok": True, "text": text, "remind_at": remind_at}
            return {"error": "action must be add or list"}
        finally:
            conn.close()
