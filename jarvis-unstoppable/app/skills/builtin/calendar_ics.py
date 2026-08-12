"""Calendar ICS reader — reads .ics files and provides upcoming event queries.

Phase 9 enhancements:
- ``get_upcoming_events()`` for ambient/fusion trigger use
- Support for multiple .ics files in a calendar directory
- Timestamp parsing for proper chronological sorting
- ``filter: upcoming`` action for retrieving events within a time window
"""
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)


def _parse_ics_datetime(dt_str: str) -> float:
    """Parse ICS datetime string to Unix timestamp.

    Handles formats: 20260309T140000Z, 20260309T140000, 20260309
    """
    dt_str = dt_str.strip().rstrip("Z")
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(dt_str, fmt)
            return dt.timestamp()
        except ValueError:
            continue
    return 0.0


def _parse_ics_file(path: Path) -> list[dict[str, Any]]:
    """Parse a single .ics file and return event dicts with parsed timestamps."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    events: list[dict[str, Any]] = []
    in_event = False
    current: dict[str, Any] = {}

    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "BEGIN:VEVENT":
            in_event = True
            current = {}
        elif stripped == "END:VEVENT":
            if current:
                # Parse timestamps
                dtstart = current.get("DTSTART", "")
                dtend = current.get("DTEND", "")
                current["start_ts"] = _parse_ics_datetime(dtstart) if dtstart else 0.0
                current["end_ts"] = _parse_ics_datetime(dtend) if dtend else 0.0
                current["summary"] = current.get("SUMMARY", "Untitled Event")
                events.append(current)
            in_event = False
        elif in_event and ":" in line:
            key, _, val = line.partition(":")
            key = key.split(";")[0]
            current[key] = val.strip()

    return events


def _get_calendar_dir() -> Path:
    """Get configured calendar directory."""
    cal_dir = os.environ.get("JARVIS_CALENDAR_DIR", "")
    if cal_dir:
        return Path(cal_dir).expanduser().resolve()
    # Default to ~/.jarvis/calendars/
    return Path.home() / ".jarvis" / "calendars"


class CalendarIcsSkill(BaseSkill):
    name = "calendar_ics"
    description = "Read events from ICS files — list events, filter upcoming, read from path or calendar directory"
    examples = [
        "What's on my calendar?",
        "Read calendar from file",
        "What events do I have today?",
        "Show upcoming meetings",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "action": "list|upcoming (default: list)",
        "path": "path to .ics file (optional — scans calendar dir if omitted)",
        "filter": "upcoming to filter future events only",
        "hours_ahead": "hours to look ahead for upcoming filter (default 24)",
    }
    category = "business"
    output_schema = {"required_keys": ["events"]}

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "list").lower()
        filter_mode = (args.get("filter") or "").lower()
        hours_ahead = int(args.get("hours_ahead") or 24)

        # Gather events from path or calendar directory
        events: list[dict[str, Any]] = []

        path_str = (args.get("path") or "").strip()
        if path_str:
            p = Path(path_str).expanduser().resolve()
            cal_dir = _get_calendar_dir().resolve()
            if not (p == cal_dir or p.is_relative_to(cal_dir)):
                return {"error": "path outside calendar directory", "ok": False}
            if not p.exists():
                return {"error": f"File not found: {p}", "ok": False}
            events = _parse_ics_file(p)
        else:
            # Scan calendar directory for all .ics files
            cal_dir = _get_calendar_dir()
            if cal_dir.exists():
                for ics_file in cal_dir.glob("*.ics"):
                    events.extend(_parse_ics_file(ics_file))

        # Apply upcoming filter
        if filter_mode == "upcoming" or action == "upcoming":
            now = time.time()
            cutoff = now + hours_ahead * 3600
            events = [e for e in events if e.get("start_ts", 0) >= now and e.get("start_ts", 0) <= cutoff]

        # Sort by start time
        events.sort(key=lambda e: e.get("start_ts", 0))

        return {
            "ok": True,
            "events": events[:50],
            "count": len(events),
        }


def get_upcoming_events(hours_ahead: int = 24) -> list[dict[str, Any]]:
    """Get upcoming events for ambient/fusion trigger use.

    Scans all .ics files in the configured calendar directory and
    returns events within the next ``hours_ahead`` hours, sorted chronologically.
    """
    skill = CalendarIcsSkill()
    result = skill.execute({"action": "upcoming", "hours_ahead": str(hours_ahead)})
    if result.get("ok"):
        return result.get("events", [])
    return []
