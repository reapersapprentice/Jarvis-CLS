import subprocess
import sys

from app.constants import RiskTier
from app.skills.base import BaseSkill

ALLOWLIST_NAMES = {"Calculator", "Safari", "Finder"}


class ProcessControlSafeSkill(BaseSkill):
    name = "process_control_safe"
    description = "Terminate a process by name (allowlist: Calculator, Safari, Finder only)"
    examples = ["Quit Calculator"]
    risk_tier = RiskTier.SYSTEM_CONTROL
    args_schema = {"name": "process name"}
    category = "system"
    output_schema = {"required_keys": ["ok", "name"]}

    def execute(self, args: dict) -> dict:
        name = (args.get("name") or "").strip()
        if not name:
            return {"error": "name required"}
        if name not in ALLOWLIST_NAMES:
            return {"error": f"Process not in allowlist: {name}"}
        try:
            if sys.platform == "darwin" or sys.platform.startswith("linux"):
                subprocess.run(["pkill", "-x", name], capture_output=True, timeout=5)
            else:
                subprocess.run(["taskkill", "/IM", name + ".exe", "/F"], capture_output=True, timeout=5)
            return {"ok": True, "name": name}
        except Exception as e:
            return {"error": str(e)}
