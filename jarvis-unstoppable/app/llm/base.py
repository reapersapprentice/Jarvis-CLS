"""Abstract LLM interface."""
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any


class LLMAdapter(ABC):
    @abstractmethod
    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        pass

    def model_name(self) -> str:
        """Identifier used for telemetry. Override where a model id is known."""
        return getattr(self, "_model", "unknown") or "unknown"

    def generate_fast(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        """Cheaper/faster tier. Defaults to generate(); override for a fast model."""
        return self.generate(prompt, json_mode=json_mode, system=system)

    def supports_tools(self) -> bool:
        """Whether this adapter implements native tool use."""
        return False

    def generate_with_tools(
        self, prompt: str, tools: list[dict[str, Any]], system: str | None = None
    ) -> dict[str, Any]:
        """Native tool use. Overridden by tool-capable adapters."""
        raise NotImplementedError("This adapter does not support native tool use")

    def stream(self, prompt: str, on_token: Callable[[str], None]) -> str:
        full = self.generate(prompt, json_mode=False)
        for c in full:
            on_token(c)
        return full
