"""Email drafting skill — writes drafts to ~/.jarvis/drafts/."""
import json
import time
from typing import Any

from app.config import DRAFTS_DIR
from app.constants import RiskTier
from app.skills.base import BaseSkill


class EmailDraftSkill(BaseSkill):
    name = "email_draft"
    description = "Draft an email and save it for review before sending"
    examples = [
        "Draft an email to the team about the deadline",
        "Write an email to supplier about the order",
        "Compose a follow-up email",
    ]
    risk_tier = RiskTier.WRITES_FILES
    args_schema = {
        "action": "draft|list|read|delete",
        "to": "recipient email(s), comma-separated",
        "cc": "optional CC recipients",
        "subject": "email subject line",
        "body": "email body text",
        "draft_id": "optional draft filename for read/delete",
    }
    category = "communication"
    output_schema = {"required_keys": ["ok"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        action = (args.get("action") or "draft").lower()
        if action == "draft":
            return self._draft(args)
        elif action == "list":
            return self._list_drafts()
        elif action == "read":
            return self._read_draft(args)
        elif action == "delete":
            return self._delete_draft(args)
        return {"error": "action must be draft|list|read|delete"}

    def _draft(self, args: dict[str, Any]) -> dict[str, Any]:
        to = (args.get("to") or "").strip()
        subject = (args.get("subject") or "").strip()
        body = (args.get("body") or "").strip()
        if not to:
            return {"error": "Missing 'to' field"}
        if not subject:
            return {"error": "Missing 'subject' field"}
        if not body:
            return {"error": "Missing 'body' field"}

        draft = {
            "to": to,
            "cc": (args.get("cc") or "").strip(),
            "subject": subject,
            "body": body,
            "created_at": time.time(),
            "status": "draft",
        }
        DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
        ts = int(time.time() * 1000)
        slug = subject[:40].replace(" ", "_").replace("/", "-")
        filename = f"{ts}_{slug}.json"
        path = DRAFTS_DIR / filename
        with open(path, "w") as f:
            json.dump(draft, f, indent=2)
        return {"ok": True, "draft_id": filename, "path": str(path)}

    def _list_drafts(self) -> dict[str, Any]:
        DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
        drafts = []
        for p in sorted(DRAFTS_DIR.glob("*.json"), reverse=True):
            try:
                with open(p) as f:
                    d = json.load(f)
                drafts.append({
                    "draft_id": p.name,
                    "to": d.get("to", ""),
                    "subject": d.get("subject", ""),
                    "status": d.get("status", "draft"),
                })
            except (json.JSONDecodeError, OSError):
                continue
        return {"ok": True, "drafts": drafts, "count": len(drafts)}

    def _read_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        draft_id = (args.get("draft_id") or "").strip()
        if not draft_id:
            return {"error": "Missing 'draft_id'"}
        path = DRAFTS_DIR / draft_id
        if not path.exists():
            return {"error": f"Draft not found: {draft_id}"}
        try:
            with open(path) as f:
                draft = json.load(f)
            return {"ok": True, "draft": draft}
        except (json.JSONDecodeError, OSError) as e:
            return {"error": f"Failed to read draft: {e}"}

    def _delete_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        draft_id = (args.get("draft_id") or "").strip()
        if not draft_id:
            return {"error": "Missing 'draft_id'"}
        path = DRAFTS_DIR / draft_id
        if not path.exists():
            return {"error": f"Draft not found: {draft_id}"}
        path.unlink()
        return {"ok": True, "deleted": draft_id}
