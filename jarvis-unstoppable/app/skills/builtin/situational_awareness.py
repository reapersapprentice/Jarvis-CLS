"""Situational Awareness skill — synthesizes all available context into a coherent picture.

Movie JARVIS always knows: time, location, weather, system status, security state,
active tasks, recent interactions, device status, and upcoming obligations.
This skill provides that unified awareness in one call.
"""
import time
from datetime import datetime
from typing import Any

from app.constants import RiskTier
from app.persona import user_address
from app.skills.base import BaseSkill


class SituationalAwarenessSkill(BaseSkill):
    name = "situational_awareness"
    description = (
        "Full situational awareness: synthesize time, system, security, tasks, "
        "devices, weather, recent activity, and upcoming obligations into one report"
    )
    examples = [
        "What's the situation?",
        "Sitrep",
        "Status report",
        "What do I need to know right now?",
        "Full awareness report",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "scope": "full|quick|security|productivity",
    }
    category = "perception"
    output_schema = {"required_keys": ["timestamp", "awareness"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        scope = (args.get("scope") or "full").lower()
        now = datetime.now()
        awareness: dict[str, Any] = {}

        # --- Time & Environment ---
        awareness["time"] = {
            "datetime": now.isoformat(),
            "day": now.strftime("%A"),
            "time_of_day": self._time_of_day(now.hour),
            "greeting": self._greeting(now.hour),
        }

        # --- System Health ---
        if scope in ("full", "quick"):
            awareness["system"] = self._system_snapshot()

        # --- Security State ---
        if scope in ("full", "security"):
            awareness["security"] = self._security_state()

        # --- Active Tasks ---
        if scope in ("full", "productivity"):
            awareness["tasks"] = self._active_tasks()

        # --- Devices ---
        if scope in ("full", "security"):
            awareness["devices"] = self._device_status()

        # --- Upcoming Reminders ---
        if scope in ("full", "productivity"):
            awareness["upcoming"] = self._upcoming_reminders()

        # --- Recent Activity Summary ---
        if scope == "full":
            awareness["recent_activity"] = self._recent_activity()

        # --- Weather (if available) ---
        if scope == "full":
            awareness["weather"] = self._weather_snapshot()

        return {
            "timestamp": time.time(),
            "scope": scope,
            "awareness": awareness,
        }

    def _time_of_day(self, hour: int) -> str:
        if hour < 6:
            return "night"
        if hour < 12:
            return "morning"
        if hour < 17:
            return "afternoon"
        if hour < 21:
            return "evening"
        return "night"

    def _greeting(self, hour: int) -> str:
        tod = self._time_of_day(hour)
        return f"Good {tod}, {user_address()}."

    def _system_snapshot(self) -> dict:
        try:
            from app.world_state import get_world_state
            ws = get_world_state()
            result = {
                "cpu_pct": ws.cpu_pct,
                "ram_pct": ws.ram_pct,
                "disk_pct": ws.disk_pct,
                "app_state": ws.app_state,
            }
            if ws.battery_pct is not None:
                result["battery_pct"] = ws.battery_pct
            return result
        except Exception:
            return {"status": "unavailable"}

    def _security_state(self) -> dict:
        try:
            from app.devices.safety_monitor import get_safety_state
            state = get_safety_state()
            return {
                "level": state.level.value,
                "reason": state.reason,
                "vision_active": state.vision_active,
                "audio_active": state.audio_active,
                "night_mode": state.night_mode,
                "armed_devices": len(state.auto_armed_devices),
            }
        except Exception:
            return {"level": "unknown"}

    def _active_tasks(self) -> dict:
        try:
            from app.tasks.orchestrator import get_orchestrator
            orch = get_orchestrator()
            tasks = orch.list_tasks()
            active = [t for t in tasks if hasattr(t, "status") and str(t.status.value) in ("running", "pending")]
            return {
                "total": len(tasks),
                "active": len(active),
                "names": [t.name for t in active[:5]],
            }
        except Exception:
            return {"total": 0, "active": 0, "names": []}

    def _device_status(self) -> dict:
        try:
            from app.devices.bridge import list_devices
            devices = list_devices()
            return {
                "total": len(devices),
                "types": list({d.get("device_type", "unknown") for d in devices}),
            }
        except Exception:
            return {"total": 0, "types": []}

    def _upcoming_reminders(self) -> list:
        try:
            from app.memory.sqlite_store import _get_conn
            conn = _get_conn()
            now = time.time()
            rows = conn.execute(
                "SELECT text, remind_at FROM reminders WHERE remind_at > ? ORDER BY remind_at LIMIT 5",
                (now,),
            ).fetchall()
            # _get_conn() returns a pooled thread-local connection; do not close.
            return [{"text": r[0], "remind_at": r[1],
                      "in_minutes": round((r[1] - now) / 60)} for r in rows]
        except Exception:
            return []

    def _recent_activity(self) -> dict:
        try:
            from app.memory.sqlite_store import get_recent_utterances
            recent = get_recent_utterances(limit=5)
            return {
                "last_interactions": len(recent),
                "topics": [u.get("text", "")[:80] for u in recent if u.get("role") == "user"],
            }
        except Exception:
            return {"last_interactions": 0, "topics": []}

    def _weather_snapshot(self) -> dict:
        try:
            from app.skills.builtin.weather import WeatherSkill
            result = WeatherSkill().execute({"action": "current"})
            if "error" not in result:
                return result.get("weather", {})
        except Exception:
            pass
        return {"status": "unavailable"}
