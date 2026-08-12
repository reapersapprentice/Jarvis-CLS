"""Briefing skill — generates briefings from world-state and context."""
import time
from datetime import datetime
from typing import Any

from app.constants import RiskTier
from app.persona import user_address
from app.skills.base import BaseSkill


class BriefingSkill(BaseSkill):
    name = "briefing"
    description = "Generate contextual briefings from current system and world state"
    examples = [
        "Give me a morning briefing",
        "What's my status overview?",
        "Brief me on the current situation",
        "System briefing please",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "type": "morning|evening|system|project|full",
        "focus": "optional specific focus area",
    }
    category = "business"
    output_schema = {"required_keys": ["ok", "type", "briefing"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        briefing_type = (args.get("type") or "full").lower()
        focus = (args.get("focus") or "").strip()

        sections = []
        now = datetime.now()
        sections.append(f"**Briefing — {now.strftime('%A, %B %d, %Y at %H:%M')}**")

        if briefing_type in ("morning", "full"):
            sections.append(self._time_section(now))

        if briefing_type in ("system", "full", "morning"):
            sections.append(self._system_section())

        if briefing_type in ("project", "full"):
            sections.append(self._tasks_section())

        if briefing_type in ("morning", "evening", "full"):
            sections.append(self._reminders_section())

        if briefing_type in ("system", "full"):
            sections.append(self._devices_section())

        if focus:
            sections.append(f"\n**Focus area**: {focus}")

        briefing_text = "\n\n".join(s for s in sections if s)
        return {
            "ok": True,
            "type": briefing_type,
            "briefing": briefing_text,
            "generated_at": time.time(),
        }

    def _time_section(self, now: datetime) -> str:
        hour = now.hour
        if hour < 12:
            greeting = f"Good morning, {user_address()}."
        elif hour < 17:
            greeting = f"Good afternoon, {user_address()}."
        else:
            greeting = f"Good evening, {user_address()}."
        return greeting

    def _system_section(self) -> str:
        try:
            from app.world_state import get_world_state
            ws = get_world_state()
            lines = ["**System Status:**"]
            lines.append(f"  CPU: {ws.cpu_pct:.0f}%  |  RAM: {ws.ram_pct:.0f}%  |  Disk: {ws.disk_pct:.0f}%")
            if ws.battery_pct is not None:
                lines.append(f"  Battery: {ws.battery_pct:.0f}%")
            if ws.app_state:
                lines.append(f"  App state: {ws.app_state}")
            if ws.connected_devices:
                lines.append(f"  Connected devices: {len(ws.connected_devices)}")
            return "\n".join(lines)
        except Exception:
            return "**System Status:** unavailable"

    def _tasks_section(self) -> str:
        try:
            from app.tasks.orchestrator import get_orchestrator
            orch = get_orchestrator()
            tasks = orch.list_tasks()
            if not tasks:
                return "**Background Tasks:** none active"
            lines = ["**Background Tasks:**"]
            for t in tasks[:10]:
                status = t.status.value if hasattr(t.status, "value") else str(t.status)
                lines.append(f"  [{status}] {t.name} — {t.progress:.0%}")
            return "\n".join(lines)
        except Exception:
            return "**Background Tasks:** unavailable"

    def _reminders_section(self) -> str:
        try:
            from app.memory.sqlite_store import _get_conn
            db = _get_conn()
            now = time.time()
            rows = db.execute(
                "SELECT reminder_text, due_epoch FROM reminders WHERE due_epoch > ? ORDER BY due_epoch LIMIT 5",
                (now,),
            ).fetchall()
            if not rows:
                return "**Upcoming Reminders:** none"
            lines = ["**Upcoming Reminders:**"]
            for text, due in rows:
                dt = datetime.fromtimestamp(due)
                lines.append(f"  • {text} — {dt.strftime('%b %d at %H:%M')}")
            return "\n".join(lines)
        except Exception:
            return "**Upcoming Reminders:** unavailable"

    def _devices_section(self) -> str:
        try:
            from app.devices.bridge import list_devices
            devices = list_devices()
            if not devices:
                return "**Devices:** none registered"
            lines = [f"**Devices:** {len(devices)} registered"]
            for d in devices[:5]:
                lines.append(f"  • {d.get('device_id', '?')} ({d.get('device_type', '?')})")
            return "\n".join(lines)
        except Exception:
            return "**Devices:** unavailable"
