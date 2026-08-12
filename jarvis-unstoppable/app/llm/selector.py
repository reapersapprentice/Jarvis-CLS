"""Adapter selection with automatic fallback and health-aware retry.

Priority: anthropic > openai-compat > ollama > llama-cpp > rule-based.
If the cached primary adapter fails, automatically falls back to next adapter.
"""
import logging
import threading
import time
from collections.abc import Callable

from app.config import Config
from app.llm.anthropic_adapter import AnthropicAdapter, anthropic_configured
from app.llm.base import LLMAdapter
from app.llm.local_llamacpp import LlamaCppAdapter
from app.llm.local_ollama import OllamaAdapter, ollama_reachable
from app.llm.remote_openai_compat import OpenAICompatAdapter, openai_configured

logger = logging.getLogger(__name__)
_cached: LLMAdapter | None = None
_adapter_chain: list[LLMAdapter] = []
_chain_lock = threading.Lock()
_last_failure: dict[str, float] = {}  # adapter class name → last failure epoch
_FAILURE_COOLDOWN = 120  # seconds before retrying a failed adapter


def _adapter_supports_tools(a: object) -> bool:
    """True only if the adapter genuinely implements native tool use."""
    fn = getattr(a, "supports_tools", None)
    if not callable(fn):
        return False
    try:
        return bool(fn())
    except Exception:
        return False


def _record_telemetry(adapter: LLMAdapter, name: str, dur_ms: float, ok: bool, fallback: bool) -> None:
    """Best-effort LLM telemetry; never affects generation."""
    try:
        from app.llm import telemetry

        try:
            model = adapter.model_name()
        except Exception:
            model = "unknown"
        prompt_toks, completion_toks = getattr(adapter, "last_usage", (0, 0)) or (0, 0)
        telemetry.record(
            model, dur_ms, ok, name, fallback=fallback,
            prompt_tokens=prompt_toks if ok else 0,
            completion_tokens=completion_toks if ok else 0,
        )
    except Exception:
        pass


class RuleBasedAdapter(LLMAdapter):
    """Fallback when no local LLM: return minimal JSON for core skills only."""

    def model_name(self) -> str:
        return "rule-based"

    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        lower = prompt.lower()
        if "time" in lower or "date" in lower:
            return '{"intent":"time","should_speak":true,"spoken_response":"I will tell you the time.","tool_calls":[{"name":"time_date","args":{}}],"memory_updates":[]}'
        if "note" in lower and ("read" in lower or "list" in lower):
            return '{"intent":"notes","should_speak":true,"spoken_response":"Listing notes.","tool_calls":[{"name":"notes_read","args":{}}],"memory_updates":[]}'
        return '{"intent":"unknown","should_speak":true,"spoken_response":"I need a local model for that. Try installing Ollama.","tool_calls":[],"memory_updates":[]}'


class ResilientAdapter(LLMAdapter):
    """Wraps the adapter chain; auto-falls back on failure with cooldown tracking."""

    def __init__(self, chain: list[LLMAdapter]) -> None:
        self._chain = chain
        self._primary_index = 0

    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        return self._dispatch("generate", prompt, json_mode, system)

    def generate_fast(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        """Cheaper/faster tier (e.g. Haiku) for routing/classification."""
        return self._dispatch("generate_fast", prompt, json_mode, system)

    def _dispatch(self, method: str, prompt: str, json_mode: bool, system: str | None) -> str:
        for i, adapter in enumerate(self._chain):
            name = type(adapter).__name__
            # Skip adapters still in cooldown (except last resort)
            if i < len(self._chain) - 1:
                fail_ts = _last_failure.get(name, 0)
                if fail_ts and time.time() - fail_ts < _FAILURE_COOLDOWN:
                    continue
            start = time.perf_counter()
            try:
                fn = getattr(adapter, method, adapter.generate)
                result = fn(prompt, json_mode=json_mode, system=system)
                dur_ms = (time.perf_counter() - start) * 1000
                # Clear failure if successful
                _last_failure.pop(name, None)
                fell_back = i != self._primary_index
                if fell_back:
                    logger.info("LLM fallback to %s succeeded", name)
                _record_telemetry(adapter, name, dur_ms, ok=True, fallback=fell_back)
                return result
            except Exception as e:
                dur_ms = (time.perf_counter() - start) * 1000
                _record_telemetry(adapter, name, dur_ms, ok=False, fallback=(i != self._primary_index))
                _last_failure[name] = time.time()
                logger.warning("LLM adapter %s failed: %s — trying next", name, e)
                continue
        # All adapters failed; return safe JSON
        logger.error("All LLM adapters failed")
        return '{"intent":"error","should_speak":true,"spoken_response":"All AI models are currently unavailable. Please check your configuration.","tool_calls":[],"memory_updates":[]}'

    def stream(self, prompt: str, on_token: Callable[[str], None]) -> str:
        for adapter in self._chain:
            name = type(adapter).__name__
            try:
                return adapter.stream(prompt, on_token)
            except Exception as e:
                logger.warning("LLM stream adapter %s failed: %s", name, e)
                continue
        return ""

    def supports_tools(self) -> bool:
        """True if any adapter in the chain actually implements native tool use.

        Uses supports_tools() (not hasattr) because generate_with_tools is
        defined on the base class for every adapter and would always pass hasattr.
        """
        return any(_adapter_supports_tools(a) for a in self._chain)

    def generate_with_tools(self, prompt, tools, system=None):
        """Delegate native tool use to the first genuinely tool-capable adapter."""
        last_err: Exception | None = None
        for a in self._chain:
            if not _adapter_supports_tools(a):
                continue
            try:
                return a.generate_with_tools(prompt, tools, system=system)
            except Exception as e:
                last_err = e
                logger.warning("Tool adapter %s failed: %s", type(a).__name__, e)
                continue
        raise RuntimeError(f"No tool-capable adapter succeeded: {last_err}")


def _build_chain() -> list[LLMAdapter]:
    """Build the ordered adapter chain based on available configuration."""
    chain: list[LLMAdapter] = []
    if anthropic_configured():
        try:
            chain.append(AnthropicAdapter())
            logger.info("Adapter chain: + Anthropic (model: %s)", Config.anthropic_model())
        except Exception:
            pass
    if openai_configured():
        try:
            chain.append(OpenAICompatAdapter())
            logger.info("Adapter chain: + OpenAI-compatible")
        except Exception:
            pass
    if ollama_reachable():
        try:
            chain.append(OllamaAdapter())
            logger.info("Adapter chain: + Ollama")
        except Exception:
            pass
    if Config.llama_cpp_model_path():
        try:
            chain.append(LlamaCppAdapter())
            logger.info("Adapter chain: + llama-cpp")
        except Exception:
            pass
    chain.append(RuleBasedAdapter())
    logger.info("LLM adapter chain built with %d adapters", len(chain))
    return chain


def get_llm_adapter() -> LLMAdapter:
    """Return a resilient adapter that automatically falls back on failure."""
    global _cached
    if _cached is not None:
        return _cached
    with _chain_lock:
        if _cached is not None:
            return _cached
        chain = _build_chain()
        _cached = ResilientAdapter(chain)
    return _cached


def reset_adapter() -> None:
    """Force re-selection of LLM adapter (useful after config changes)."""
    global _cached
    with _chain_lock:
        _cached = None
        _last_failure.clear()
