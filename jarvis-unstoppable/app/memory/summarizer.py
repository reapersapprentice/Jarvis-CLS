"""Rolling summary updated every N interactions; LLM-powered with fallback."""
import logging

from app.constants import SUMMARY_UPDATE_EVERY_N
from app.memory.sqlite_store import (
    count_utterances_since_last_summary,
    get_recent_utterances,
    save_summary,
)

logger = logging.getLogger(__name__)

_SUMMARIZE_PROMPT = (
    "Distill the following conversation exchanges into a concise summary of key facts, "
    "decisions, open threads, and commitments. Preserve all names, numbers, dates, "
    "technical specifics, and action items. Write in third person. Be brief but complete.\n\n"
    "Exchanges:\n{turns_text}\n\n"
    "Summary (one paragraph, no JSON):"
)


def maybe_update_summary() -> str | None:
    n = count_utterances_since_last_summary()
    if n < SUMMARY_UPDATE_EVERY_N:
        return None
    utterances = get_recent_utterances(limit=SUMMARY_UPDATE_EVERY_N * 2)
    if not utterances:
        return None
    summary = _summarize_turns_llm(utterances)
    if summary:
        save_summary(summary)
        return summary
    return None


def _summarize_turns_llm(turns: list[dict]) -> str:
    """Use LLM to produce a real summary; fall back to concatenation on failure."""
    turns_text = _format_turns(turns)
    if not turns_text:
        return ""
    try:
        from app.llm.selector import get_llm_adapter
        llm = get_llm_adapter()
        prompt = _SUMMARIZE_PROMPT.format(turns_text=turns_text)
        result = llm.generate(prompt, json_mode=False, system="You are a concise summarizer.")
        result = result.strip()
        if result and len(result) > 10:
            logger.debug("LLM summary generated (%d chars)", len(result))
            return result
    except Exception as e:
        logger.warning("LLM summarization failed, using fallback: %s", e)
    return _summarize_turns_fallback(turns)


def _format_turns(turns: list[dict]) -> str:
    """Format turns into readable text for the LLM."""
    parts = []
    for t in turns[-20:]:
        role = t.get("role", "user")
        text = (t.get("text") or "").strip()
        if text:
            parts.append(f"{role}: {text[:300]}")
    return "\n".join(parts)


def _summarize_turns_fallback(turns: list[dict]) -> str:
    """Fallback: concatenate turns when LLM is unavailable."""
    parts = []
    for t in turns[-20:]:
        role = t.get("role", "user")
        text = (t.get("text") or "").strip()
        if text:
            parts.append(f"{role}: {text[:200]}")
    return " | ".join(parts) if parts else ""
