from pathlib import Path

from app.constants import RiskTier
from app.skills.base import BaseSkill


class FilesReadonlySkill(BaseSkill):
    name = "files_readonly"
    description = "Search or read files in a directory (read-only)"
    examples = ["Search for file X", "Read file Y"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"action": "search|read", "path": "directory or file path", "query": "search string"}
    category = "file"
    async_capable = True

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "search").lower()
        path_str = (args.get("path") or ".").strip()
        path = Path(path_str).expanduser().resolve()
        if not path.exists():
            return {"error": f"Path not found: {path}"}
        if action == "read":
            if path.is_dir():
                return {"error": "Path is a directory, use search or provide a file"}
            try:
                return {"path": str(path), "content": path.read_text(encoding="utf-8", errors="replace")[:50000]}
            except OSError as e:
                return {"error": str(e)}
        query = (args.get("query") or "").lower()
        if not query:
            return {"error": "query required for search"}
        matches = []
        try:
            for f in path.rglob("*"):
                if f.is_file() and query in f.name.lower():
                    matches.append(str(f))
                if len(matches) >= 50:
                    break
        except OSError as e:
            return {"error": str(e)}
        return {"query": query, "path": str(path), "matches": matches[:50]}
