
from app.config import JARVIS_HOME
from app.constants import RiskTier
from app.memory.sqlite_store import get_recent_utterances
from app.skills.base import BaseSkill

EXPORT_DIR = JARVIS_HOME / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


class ExportConversationSkill(BaseSkill):
    name = "export_conversation"
    description = "Export recent conversation to a markdown file"
    examples = ["Export our conversation", "Save chat to file"]
    risk_tier = RiskTier.WRITES_FILES
    args_schema = {"filename": "optional filename"}
    category = "file"
    output_schema = {"required_keys": ["ok", "path"]}

    def execute(self, args: dict) -> dict:
        import time
        filename = (args.get("filename") or f"conversation_{int(time.time())}.md").strip()
        if not filename.endswith(".md"):
            filename += ".md"
        path = EXPORT_DIR / filename
        utterances = get_recent_utterances(limit=100)
        lines = ["# Conversation export\n"]
        for u in utterances:
            role = u.get("role", "user")
            text = u.get("text", "")
            lines.append(f"## {role}\n\n{text}\n\n")
        path.write_text("\n".join(lines), encoding="utf-8")
        return {"ok": True, "path": str(path)}
