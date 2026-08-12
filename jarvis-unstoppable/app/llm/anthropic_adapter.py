"""Anthropic Claude adapter: timeout protection, prompt caching, multi-turn.

- ``generate`` keeps the legacy single-prompt contract used by the router.
- ``generate_messages`` accepts a full message array for multi-turn use.
- When ``ANTHROPIC_PROMPT_CACHE`` is enabled and a system prompt is provided,
  the system block is marked ``cache_control: ephemeral`` so repeated turns
  reuse it (lower latency + cost).
- ``last_usage`` exposes (input_tokens, output_tokens) from the last call so
  the selector can record token telemetry without a second API round-trip.
"""
import logging
from collections.abc import Callable
from typing import Any

import anthropic

from app.config import Config
from app.llm.base import LLMAdapter

logger = logging.getLogger(__name__)

# Default max_tokens — complex tool plans need more room
DEFAULT_MAX_TOKENS = 4096
# Per-call timeout to prevent hung pipeline
LLM_TIMEOUT_SEC = 45


def _system_param(system: str | None, cache: bool) -> Any:
    """Build the Anthropic ``system`` parameter, optionally cache-marked."""
    if not system:
        return None
    if not cache:
        return system
    return [
        {
            "type": "text",
            "text": system,
            "cache_control": {"type": "ephemeral"},
        }
    ]


class AnthropicAdapter(LLMAdapter):
    def __init__(self) -> None:
        self._client = anthropic.Anthropic(
            api_key=Config.anthropic_api_key(),
            timeout=LLM_TIMEOUT_SEC,
            max_retries=2,
        )
        self._model = Config.anthropic_model()
        self.last_usage: tuple[int, int] = (0, 0)

    def model_name(self) -> str:
        return self._model

    def supports_tools(self) -> bool:
        return True

    def _record_usage(self, response: Any) -> None:
        try:
            usage = getattr(response, "usage", None)
            if usage is not None:
                self.last_usage = (
                    int(getattr(usage, "input_tokens", 0) or 0),
                    int(getattr(usage, "output_tokens", 0) or 0),
                )
        except Exception:
            self.last_usage = (0, 0)

    def generate(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        user_content = prompt
        if json_mode:
            user_content = prompt + "\n\nRespond with valid JSON only."
        return self.generate_messages(
            [{"role": "user", "content": user_content}], system=system
        )

    def generate_fast(self, prompt: str, json_mode: bool = True, system: str | None = None) -> str:
        """Route to the fast model tier (ANTHROPIC_MODEL_FAST) for routing/classification."""
        user_content = prompt
        if json_mode:
            user_content = prompt + "\n\nRespond with valid JSON only."
        return self.generate_messages(
            [{"role": "user", "content": user_content}],
            system=system,
            model=Config.anthropic_model_fast(),
        )

    def generate_messages(
        self,
        messages: list[dict[str, Any]],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> str:
        kwargs: dict = {
            "model": model or self._model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        system_param = _system_param(system, Config.prompt_cache_enabled())
        if system_param is not None:
            kwargs["system"] = system_param
        try:
            response = self._client.messages.create(**kwargs)
            self._record_usage(response)
            content = getattr(response, "content", []) or []
            for block in content:
                if getattr(block, "type", None) == "text":
                    return getattr(block, "text", "") or ""
            # No explicit text block (or blocks lack a type): fall back to the
            # first block's text; empty content yields "" instead of IndexError.
            return getattr(content[0], "text", "") or "" if content else ""
        except anthropic.APITimeoutError:
            logger.warning("Anthropic API call timed out after %ds", LLM_TIMEOUT_SEC)
            raise
        except anthropic.RateLimitError as e:
            logger.warning("Anthropic rate limit hit: %s", e)
            raise
        except Exception as e:
            logger.warning("Anthropic generate failed: %s", e)
            raise

    @staticmethod
    def _extract_tool_response(response: Any) -> dict[str, Any]:
        """Split a response into text, tool_calls (with ids), and re-serialized
        assistant content blocks (needed to continue an agentic tool loop)."""
        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        raw_content: list[dict[str, Any]] = []
        for block in getattr(response, "content", []) or []:
            btype = getattr(block, "type", None)
            if btype == "text":
                t = getattr(block, "text", "") or ""
                text_parts.append(t)
                raw_content.append({"type": "text", "text": t})
            elif btype == "tool_use":
                tid = getattr(block, "id", "") or ""
                name = getattr(block, "name", "") or ""
                inp = getattr(block, "input", {}) or {}
                tool_calls.append({"id": tid, "name": name, "args": inp})
                raw_content.append({"type": "tool_use", "id": tid, "name": name, "input": inp})
        return {
            "text": "".join(text_parts),
            "tool_calls": tool_calls,
            "raw_content": raw_content,
            "stop_reason": getattr(response, "stop_reason", None),
        }

    def generate_messages_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> dict[str, Any]:
        """Multi-turn native tool use. Returns {text, tool_calls[{id,name,args}],
        raw_content, stop_reason} — raw_content lets a loop replay the turn."""
        kwargs: dict = {
            "model": model or self._model,
            "max_tokens": max_tokens,
            "messages": messages,
            "tools": tools,
        }
        system_param = _system_param(system, Config.prompt_cache_enabled())
        if system_param is not None:
            kwargs["system"] = system_param
        response = self._client.messages.create(**kwargs)
        self._record_usage(response)
        return self._extract_tool_response(response)

    def generate_with_tools(
        self,
        prompt: str,
        tools: list[dict[str, Any]],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> dict[str, Any]:
        """Single-shot native tool use. Returns {text, tool_calls[{name,args}], stop_reason}."""
        full = self.generate_messages_with_tools(
            [{"role": "user", "content": prompt}], tools,
            system=system, model=model, max_tokens=max_tokens,
        )
        return {
            "text": full["text"],
            "tool_calls": [{"name": c["name"], "args": c["args"]} for c in full["tool_calls"]],
            "stop_reason": full["stop_reason"],
        }

    def stream(self, prompt: str, on_token: Callable[[str], None]) -> str:
        kwargs: dict = {
            "model": self._model,
            "max_tokens": DEFAULT_MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
        }
        full = ""
        try:
            with self._client.messages.stream(**kwargs) as stream:
                for text in stream.text_stream:
                    on_token(text)
                    full += text
        except Exception as e:
            logger.warning("Anthropic stream failed: %s", e)
            raise
        return full


def anthropic_configured() -> bool:
    return bool(Config.anthropic_api_key())
