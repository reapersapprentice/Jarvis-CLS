"""Auto-embed substantive conversation exchanges into FAISS for cross-session recall.

Subscribes to event bus transcript and tool_call events. After each assistant response,
embeds the user_query + assistant_response pair so that future conversations can recall
past exchanges via semantic search ("last time I asked about X").
"""
import logging
import threading
import time
import uuid

from app.event_bus import subscribe

logger = logging.getLogger(__name__)

_session_id: str = uuid.uuid4().hex[:12]
_lock = threading.Lock()
_pending_user_query: str | None = None
_last_indexed_ts: float = 0.0
_MIN_INDEX_INTERVAL = 5.0  # seconds between indexing to avoid flooding


def start() -> None:
    """Subscribe to event bus events to capture conversation exchanges."""
    subscribe("transcript", _on_transcript)
    subscribe("tool_call", _on_tool_call)
    logger.info("Conversation indexer started (session: %s)", _session_id)


def _on_transcript(event: str, payload: dict) -> None:
    """Capture final user transcripts for pairing with assistant responses."""
    global _pending_user_query
    if not payload:
        return
    final = payload.get("final")
    if final and isinstance(final, str) and len(final.strip()) > 5:
        with _lock:
            _pending_user_query = final.strip()


def _on_tool_call(event: str, payload: dict) -> None:
    """When a tool call completes, index the user_query + tool result as an exchange."""
    global _pending_user_query, _last_indexed_ts
    if not payload:
        return

    tool = payload.get("tool", "")
    result = payload.get("result")

    with _lock:
        query = _pending_user_query
        now = time.time()
        if now - _last_indexed_ts < _MIN_INDEX_INTERVAL:
            return
        _pending_user_query = None
        _last_indexed_ts = now  # set inside the lock to close the check-then-act race

    if not query:
        return

    # Build the exchange text
    result_summary = _summarize_result(result)
    if not result_summary or len(result_summary) < 10:
        return

    exchange_text = f"User asked: {query[:200]} | JARVIS used {tool} and responded: {result_summary[:300]}"

    # Index in a background thread to avoid blocking the pipeline
    threading.Thread(
        target=_index_exchange,
        args=(exchange_text,),
        daemon=True,
        name="conv-indexer",
    ).start()


def index_exchange(user_query: str, assistant_response: str) -> None:
    """Manually index a user-assistant exchange (called from pipeline)."""
    if not user_query or not assistant_response:
        return
    if len(assistant_response.strip()) < 50:
        return

    exchange_text = f"User asked: {user_query[:200]} | JARVIS responded: {assistant_response[:300]}"
    threading.Thread(
        target=_index_exchange,
        args=(exchange_text,),
        daemon=True,
        name="conv-indexer",
    ).start()


def _index_exchange(exchange_text: str) -> None:
    """Embed and store an exchange in FAISS."""
    try:
        from app.memory.embeddings import embed_text
        from app.memory.faiss_index import add as faiss_add

        vec = embed_text(exchange_text)
        # Add timestamp metadata to the text for temporal retrieval
        ts_tag = f"[ts:{time.time():.0f}]"
        faiss_add(f"{ts_tag} {exchange_text}", vec)
        logger.debug("Indexed conversation exchange (%d chars)", len(exchange_text))
    except Exception as e:
        logger.debug("Failed to index exchange: %s", e)


def _summarize_result(result) -> str:
    """Extract a string summary from a tool result."""
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        # Try common result keys
        for key in ("summary", "result", "output", "text", "message", "data"):
            if key in result and isinstance(result[key], str):
                return result[key]
        # Fallback: format the dict
        return str(result)[:300]
    return str(result)[:300]
