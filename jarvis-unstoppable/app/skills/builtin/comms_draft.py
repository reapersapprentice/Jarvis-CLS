"""Communications drafting skill — draft memos, messages, updates."""
import json
import time
from typing import Any

from app.config import DRAFTS_DIR
from app.constants import RiskTier
from app.skills.base import BaseSkill


class CommsDraftSkill(BaseSkill):
    name = "comms_draft"
    description = "Draft professional communications: memos, messages, status updates"
    examples = [
        "Draft a project status update",
        "Write a memo about the policy change",
        "Compose a message to the team",
        "Draft a vendor communication",
    ]
    risk_tier = RiskTier.WRITES_FILES
    args_schema = {
        "type": "memo|message|update|announcement|brief",
        "to": "intended recipient(s)",
        "subject": "subject or topic",
        "body": "communication content",
        "priority": "optional: low|normal|high|urgent",
        "format": "optional: plain|markdown",
    }
    category = "communication"
    output_schema = {"required_keys": ["ok", "draft_id", "path"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        comm_type = (args.get("type") or "message").lower()
        to = (args.get("to") or "").strip()
        subject = (args.get("subject") or "").strip()
        body = (args.get("body") or "").strip()
        priority = (args.get("priority") or "normal").lower()
        fmt = (args.get("format") or "plain").lower()

        if not subject:
            return {"error": "Missing 'subject'"}
        if not body:
            return {"error": "Missing 'body'"}

        valid_types = ("memo", "message", "update", "announcement", "brief")
        if comm_type not in valid_types:
            return {"error": f"type must be one of: {', '.join(valid_types)}"}

        draft = {
            "type": comm_type,
            "to": to,
            "subject": subject,
            "body": body,
            "priority": priority,
            "format": fmt,
            "created_at": time.time(),
            "status": "draft",
        }

        DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
        ts = int(time.time() * 1000)
        slug = subject[:40].replace(" ", "_").replace("/", "-")
        filename = f"{comm_type}_{ts}_{slug}.json"
        path = DRAFTS_DIR / filename
        with open(path, "w") as f:
            json.dump(draft, f, indent=2)

        return {
            "ok": True,
            "draft_id": filename,
            "path": str(path),
            "type": comm_type,
            "subject": subject,
        }
