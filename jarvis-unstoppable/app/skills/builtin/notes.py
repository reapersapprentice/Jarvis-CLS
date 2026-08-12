
from pathlib import Path

from app.config import JARVIS_HOME
from app.constants import RiskTier
from app.skills.base import BaseSkill

NOTES_DIR = JARVIS_HOME / "notes"
NOTES_DIR.mkdir(parents=True, exist_ok=True)


def _safe_title(title: str) -> str | None:
    """Reject titles that could escape NOTES_DIR (path traversal)."""
    t = (title or "").strip()
    if not t or t.startswith(".") or "/" in t or "\\" in t or ".." in t:
        return None
    return t


def _within_notes(p: Path) -> bool:
    """True only if p (symlinks resolved) stays inside NOTES_DIR."""
    try:
        return p.resolve().is_relative_to(NOTES_DIR.resolve())
    except OSError:
        return False


class NotesReadSkill(BaseSkill):
    name = "notes_read"
    description = "List or read notes"
    examples = ["List my notes", "Read note X"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"action": "list|read", "title": "optional note title"}
    category = "memory"
    output_schema = {"required_keys": ["notes"]}
    cacheable = True
    cache_ttl = 5

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "list").lower()
        if action == "list":
            files = list(NOTES_DIR.glob("*.md")) + list(NOTES_DIR.glob("*.txt"))
            return {"notes": [f.stem for f in sorted(files, key=lambda x: x.stat().st_mtime, reverse=True)]}
        title = _safe_title(args.get("title", ""))
        if not title:
            return {"error": "valid title required for read"}
        for ext in (".md", ".txt"):
            p = NOTES_DIR / f"{title}{ext}"
            if p.exists():
                if not _within_notes(p):
                    return {"error": "invalid note path"}
                return {"title": title, "content": p.read_text(encoding="utf-8")}
        return {"error": f"Note '{title}' not found"}


class NotesWriteSkill(BaseSkill):
    name = "notes_write"
    description = "Write or append to a note"
    examples = ["Save a note", "Add to note X"]
    risk_tier = RiskTier.WRITES_FILES
    args_schema = {"title": "note title", "content": "text", "append": "true to append"}
    category = "memory"
    output_schema = {"required_keys": ["ok", "message"]}

    def execute(self, args: dict) -> dict:
        title = _safe_title(args.get("title") or "")
        content = (args.get("content") or "").strip()
        if not title:
            return {"error": "valid title required"}
        append = args.get("append") in (True, "true", "1")
        p = NOTES_DIR / f"{title}.md"
        if not _within_notes(p):
            return {"error": "invalid note path"}
        if append and p.exists():
            with open(p, "a", encoding="utf-8") as f:
                f.write("\n" + content)
            return {"ok": True, "message": f"Appended to {title}"}
        p.write_text(content, encoding="utf-8")
        return {"ok": True, "message": f"Saved note {title}"}
