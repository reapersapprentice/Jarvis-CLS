"""Base skill: name, description, examples, risk_tier, args_schema, category,
output_schema, cacheable, async_capable; execute(args).
"""
from abc import ABC, abstractmethod
from typing import Any

from app.constants import RiskTier


class BaseSkill(ABC):
    name: str = ""
    description: str = ""
    examples: list[str] = []
    risk_tier: RiskTier = RiskTier.READ_ONLY
    args_schema: dict[str, Any] = {}

    # --- Fix #7: Skill taxonomy category ---
    category: str = "general"
    # Valid categories: perception, memory, reasoning, communication,
    #   browser, file, automation, system, business, device, diagnostic, security

    # --- Fix #2: Output schema for contract enforcement ---
    output_schema: dict[str, Any] = {}
    # Minimal schema: {"required_keys": ["key1", "key2"]}

    # --- Fix #4 / #9: Execution hints ---
    cacheable: bool = False     # True = idempotent, safe to TTL-cache
    cache_ttl: int = 10         # seconds (only used when cacheable=True)
    async_capable: bool = False # True = can run in ThreadPoolExecutor

    @abstractmethod
    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        pass

    def to_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "examples": self.examples,
            "risk_tier": self.risk_tier.value,
            "args_schema": self.args_schema,
            "category": self.category,
        }
