from app.config import get_config
from app.constants import RiskTier
from app.skills.base import BaseSkill


class SettingsSkill(BaseSkill):
    name = "settings"
    description = "Read or write app settings (network_tools, system_tools, file_write_tools, push_to_talk)"
    examples = ["Enable network tools", "What are my settings?"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"action": "get|set", "key": "setting key", "value": "true|false for set"}
    category = "system"

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "get").lower()
        cfg = get_config()
        if action == "get":
            return {
                "network_tools": cfg.network_tools,
                "system_tools": cfg.system_tools,
                "file_write_tools": cfg.file_write_tools,
                "push_to_talk": cfg.push_to_talk,
            }
        if action == "set":
            key = (args.get("key") or "").strip()
            val = args.get("value")
            if key not in ("network_tools", "system_tools", "file_write_tools", "push_to_talk"):
                return {"error": "invalid key"}
            bool_val = val in (True, "true", "1", "yes")
            cfg.set_toggle(key, bool_val)
            return {"ok": True, key: bool_val}
        return {"error": "action must be get or set"}
