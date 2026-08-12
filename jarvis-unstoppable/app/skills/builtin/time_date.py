from datetime import datetime

from app.constants import RiskTier
from app.skills.base import BaseSkill


class TimeDateSkill(BaseSkill):
    name = "time_date"
    description = "Get current date and time"
    examples = ["What time is it?", "What's the date?"]
    risk_tier = RiskTier.READ_ONLY
    category = "perception"
    cacheable = True
    cache_ttl = 5
    args_schema = {}
    output_schema = {"required_keys": ["datetime", "time", "date", "weekday"]}

    def execute(self, args: dict) -> dict:
        now = datetime.now()
        return {
            "datetime": now.isoformat(),
            "time": now.strftime("%H:%M"),
            "date": now.strftime("%Y-%m-%d"),
            "weekday": now.strftime("%A"),
        }
