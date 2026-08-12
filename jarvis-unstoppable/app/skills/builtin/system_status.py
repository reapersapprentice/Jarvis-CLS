import platform

from app.constants import RiskTier
from app.skills.base import BaseSkill


class SystemStatusSkill(BaseSkill):
    name = "system_status"
    description = "Get system info: OS, machine, processor"
    examples = ["System status", "What machine is this?"]
    risk_tier = RiskTier.READ_ONLY
    category = "diagnostic"
    cacheable = True
    cache_ttl = 30
    args_schema = {}
    output_schema = {"required_keys": ["system", "machine"]}

    def execute(self, args: dict) -> dict:
        return {
            "system": platform.system(),
            "machine": platform.machine(),
            "processor": platform.processor() or "N/A",
            "release": platform.release(),
        }
