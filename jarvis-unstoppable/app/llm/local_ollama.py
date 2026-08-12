"""Ollama adapter: POST to OLLAMA_BASE_URL, JSON mode."""
import logging

import httpx

from app.config import Config
from app.llm.base import LLMAdapter

logger = logging.getLogger(__name__)


class OllamaAdapter(LLMAdapter):
    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or Config.ollama_base_url()).rstrip("/")
        self.model = model or Config.ollama_model()

    def model_name(self) -> str:
        return self.model

    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
        }
        if system:
            payload["system"] = system
        try:
            with httpx.Client(timeout=60.0) as client:
                r = client.post(f"{self.base_url}/api/generate", json=payload)
                r.raise_for_status()
                data = r.json()
                return data.get("response", "")
        except Exception as e:
            logger.warning("Ollama generate failed: %s", e)
            raise


def ollama_reachable() -> bool:
    try:
        with httpx.Client(timeout=2.0) as client:
            r = client.get(f"{Config.ollama_base_url().rstrip('/')}/api/tags")
            return r.status_code == 200
    except Exception:
        return False
