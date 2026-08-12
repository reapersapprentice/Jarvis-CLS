"""Apply memory_updates from router (facts/preferences); store and re-embed with dedup."""
import logging

from app.memory.embeddings import embed_text
from app.memory.faiss_index import add as faiss_add
from app.memory.sqlite_store import add_fact, get_recent_facts

logger = logging.getLogger(__name__)


def apply_memory_updates(updates: list[dict]) -> None:
    """Apply a list of memory updates from the router.

    Each update has key, value, and optional kind. Facts are stored in SQLite
    (with dedup — existing keys are updated) and embedded into FAISS for
    semantic retrieval.
    """
    for u in updates:
        key = u.get("key", "")
        value = u.get("value", "")
        if not key:
            continue
        # SQLite storage with automatic deduplication
        add_fact(key, value)
        # Embed into FAISS for semantic search
        try:
            text = f"{key}: {value}"
            vec = embed_text(text)
            faiss_add(text, vec)
        except Exception as e:
            logger.debug("Failed to embed fact '%s': %s", key, e)


def get_facts(limit: int = 20) -> list[dict]:
    """Return recent facts as list of dicts with key, value, ts."""
    try:
        return get_recent_facts(limit=limit)
    except Exception:
        return []
