"""Optional OpenAI-compatible remote adapter; never required for core."""
import logging
from typing import Any

import httpx

from app.config import Config
from app.llm.base import LLMAdapter

logger = logging.getLogger(__name__)


class OpenAICompatAdapter(LLMAdapter):
    def __init__(self) -> None:
        self.base_url = (Config.openai_compat_base_url() or "").rstrip("/")
        self.api_key = Config.openai_compat_api_key() or ""
        self.model = Config.openai_compat_model()

    def model_name(self) -> str:
        return self.model

    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            with httpx.Client(timeout=60.0) as client:
                r = client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                r.raise_for_status()
                data = r.json()
                return data["choices"][0]["message"]["content"]
        except Exception as e:
            logger.warning("OpenAI compat generate failed: %s", e)
            raise


def openai_configured() -> bool:
    return bool(Config.openai_compat_base_url() and Config.openai_compat_api_key())
