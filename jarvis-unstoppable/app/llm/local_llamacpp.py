"""llama-cpp-python adapter when LLAMA_CPP_MODEL_PATH set."""
import logging
from typing import Any

from app.config import Config
from app.llm.base import LLMAdapter

logger = logging.getLogger(__name__)


class LlamaCppAdapter(LLMAdapter):
    def __init__(self, model_path: str | None = None) -> None:
        self.model_path = model_path or Config.llama_cpp_model_path()
        self._llm: Any = None

    def _get_llm(self) -> Any:
        if self._llm is None:
            try:
                from llama_cpp import Llama
                self._llm = Llama(model_path=self.model_path, verbose=False)
            except Exception as e:
                logger.warning("LlamaCpp load failed: %s", e)
                raise
        return self._llm

    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        llm = self._get_llm()
        parts = []
        if system:
            parts.append(system)
        parts.append(prompt)
        if json_mode:
            parts.append("\n\nRespond with valid JSON only.")
        full = "\n\n".join(parts)
        out = llm(full, max_tokens=1024, stop=["</s>"], echo=False)
        text = out.get("choices", [{}])[0].get("text", "")
        return text.strip()
