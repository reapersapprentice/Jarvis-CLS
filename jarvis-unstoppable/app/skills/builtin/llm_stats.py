"""Report LLM call telemetry: latency, tokens, fallbacks, per-model breakdown."""
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill


class LLMStatsSkill(BaseSkill):
    name = "llm_stats"
    description = "Report LLM telemetry: call count, avg latency, tokens, fallbacks, per-model."
    examples = ["LLM stats", "How fast is the model", "Show model telemetry"]
    risk_tier = RiskTier.READ_ONLY
    args_schema: dict[str, Any] = {}
    category = "diagnostic"
    output_schema = {"required_keys": ["ok", "summary"]}
    cacheable = True
    cache_ttl = 5

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        from app.llm import telemetry

        return {"ok": True, "summary": telemetry.summary()}
