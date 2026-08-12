import socket

from app.constants import RiskTier
from app.skills.base import BaseSkill


class NetworkStatusSkill(BaseSkill):
    name = "network_status"
    description = "Check if network is reachable"
    examples = ["Are we online?", "Network status"]
    risk_tier = RiskTier.READ_ONLY
    category = "diagnostic"
    cacheable = True
    cache_ttl = 10
    args_schema = {}
    output_schema = {"required_keys": ["online", "message"]}

    def execute(self, args: dict) -> dict:
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=2)
            return {"online": True, "message": "Network reachable"}
        except OSError:
            return {"online": False, "message": "No network"}
