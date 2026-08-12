"""Calendar event creation skill — generates ICS files or writes via CalDAV."""
import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from app.config import DRAFTS_DIR
from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)


class CalendarWriteSkill(BaseSkill):
    name = "calendar_write"
    description = "Create calendar events as ICS files or via CalDAV"
    examples = [
        "Schedule a meeting tomorrow at 2pm",
        "Create a calendar event for the review",
        "Add an event for Friday afternoon",
    ]
    risk_tier = RiskTier.WRITES_FILES
    args_schema = {
        "title": "event title/summary",
        "start": "start datetime (ISO 8601 or natural)",
        "end": "optional end datetime",
        "duration_minutes": "optional duration in minutes (default 60)",
        "location": "optional event location",
        "description": "optional event description",
        "attendees": "optional comma-separated email list",
    }
    category = "business"
    output_schema = {"required_keys": ["ok", "path", "uid", "title"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        title = (args.get("title") or "").strip()
        start_str = (args.get("start") or "").strip()
        if not title:
            return {"error": "Missing 'title'"}
        if not start_str:
            return {"error": "Missing 'start' datetime"}

        # Parse start time
        start = self._parse_datetime(start_str)
        if start is None:
            return {"error": f"Could not parse start datetime: {start_str}"}

        # Parse end time or use duration
        end_str = (args.get("end") or "").strip()
        if end_str:
            end = self._parse_datetime(end_str)
            if end is None:
                return {"error": f"Could not parse end datetime: {end_str}"}
        else:
            duration = int(args.get("duration_minutes", 60) or 60)
            end = start + timedelta(minutes=duration)

        location = (args.get("location") or "").strip()
        description = (args.get("description") or "").strip()
        attendees = (args.get("attendees") or "").strip()

        # Generate ICS content
        uid = str(uuid.uuid4())
        ics = self._build_ics(uid, title, start, end, location, description, attendees)

        # Save to drafts
        DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
        slug = title[:40].replace(" ", "_").replace("/", "-")
        filename = f"event_{int(time.time())}_{slug}.ics"
        path = DRAFTS_DIR / filename
        with open(path, "w") as f:
            f.write(ics)

        return {
            "ok": True,
            "path": str(path),
            "uid": uid,
            "title": title,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }

    def _parse_datetime(self, s: str) -> datetime | None:
        formats = [
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        return None

    def _build_ics(self, uid: str, title: str, start: datetime,
                   end: datetime, location: str, description: str,
                   attendees: str) -> str:
        def fmt_dt(dt: datetime) -> str:
            return dt.strftime("%Y%m%dT%H%M%S")

        def esc(s: str) -> str:
            # RFC 5545 TEXT escaping. Critically, collapse CR/LF so a value cannot
            # inject additional iCalendar lines/properties into the .ics file.
            return ((s or "").replace("\\", "\\\\").replace(";", "\\;")
                    .replace(",", "\\,").replace("\r\n", "\\n")
                    .replace("\r", "\\n").replace("\n", "\\n"))

        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//JARVIS//Calendar//EN",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTART:{fmt_dt(start)}",
            f"DTEND:{fmt_dt(end)}",
            f"SUMMARY:{esc(title)}",
        ]
        if location:
            lines.append(f"LOCATION:{esc(location)}")
        if description:
            lines.append(f"DESCRIPTION:{esc(description)}")
        if attendees:
            for email in attendees.split(","):
                email = esc(email.strip())
                if email:
                    lines.append(f"ATTENDEE;RSVP=TRUE:mailto:{email}")
        lines.extend([
            f"DTSTAMP:{fmt_dt(datetime.now())}",
            "END:VEVENT",
            "END:VCALENDAR",
        ])
        return "\r\n".join(lines) + "\r\n"
