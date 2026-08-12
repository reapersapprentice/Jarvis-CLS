from app.constants import RiskTier
from app.skills.base import BaseSkill


class ClipboardReadSkill(BaseSkill):
    name = "clipboard_read"
    description = "Read current clipboard text"
    examples = ["What's in the clipboard?", "Paste clipboard"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {}
    category = "system"
    output_schema = {"required_keys": ["text"]}
    cacheable = True
    cache_ttl = 3

    def execute(self, args: dict) -> dict:
        try:
            import pyperclip
            return {"text": pyperclip.paste() or ""}
        except ImportError:
            return {"text": "", "note": "pyperclip not installed"}
