"""LLM call telemetry: per-call latency, model, success, fallback, tokens.

Append-only JSONL at ``~/.jarvis/logs/llm_telemetry.jsonl`` plus an in-process
rolling summary for a dashboard/settings panel. Enabled by default; disable
with ``JARVIS_LLM_TELEMETRY=false``.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from app.config import LOGS_DIR, Config

logger = logging.getLogger(__name__)

TELEMETRY_PATH = LOGS_DIR / "llm_telemetry.jsonl"

_lock = threading.Lock()
_summary: dict[str, Any] = {
    "calls": 0,
    "failures": 0,
    "fallbacks": 0,
    "total_ms": 0.0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "by_model": {},  # model -> {"calls": int, "ms": float}
}


def record(
    model: str,
    duration_ms: float,
    ok: bool,
    adapter: str,
    fallback: bool = False,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> None:
    if not Config.llm_telemetry_enabled():
        return
    event = {
        "ts": time.time(),
        "model": model,
        "adapter": adapter,
        "ms": round(duration_ms, 2),
        "ok": ok,
        "fallback": fallback,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
    }
    with _lock:
        _summary["calls"] += 1
        _summary["total_ms"] += duration_ms
        if not ok:
            _summary["failures"] += 1
        if fallback:
            _summary["fallbacks"] += 1
        _summary["prompt_tokens"] += prompt_tokens
        _summary["completion_tokens"] += completion_tokens
        m = _summary["by_model"].setdefault(model or "unknown", {"calls": 0, "ms": 0.0})
        m["calls"] += 1
        m["ms"] += duration_ms
        try:
            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            with open(TELEMETRY_PATH, "a") as f:
                f.write(json.dumps(event) + "\n")
        except OSError as e:
            logger.debug("Telemetry write failed: %s", e)


def summary() -> dict[str, Any]:
    with _lock:
        s = dict(_summary)
        s["by_model"] = {k: dict(v) for k, v in _summary["by_model"].items()}
        s["avg_ms"] = round(s["total_ms"] / s["calls"], 2) if s["calls"] else 0.0
        return s


def reset() -> None:
    with _lock:
        _summary.update(
            calls=0, failures=0, fallbacks=0, total_ms=0.0,
            prompt_tokens=0, completion_tokens=0, by_model={},
        )
