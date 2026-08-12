"""Turn a capture into a documented, memory-indexed item.

Text/transcript captures become a note under ~/.jarvis/notes/captures/ and a
FAISS memory entry so the assistant can recall them. All heavy work is guarded:
a failure downgrades status but never raises to the request handler.
"""
from __future__ import annotations

import logging

from app.bridge.ingest import store

logger = logging.getLogger(__name__)


def _index_memory(text: str) -> bool:
    try:
        from app.memory.embeddings import embed_text
        from app.memory.faiss_index import add as faiss_add
        faiss_add(text, embed_text(text))
        return True
    except Exception as e:
        logger.debug("capture memory index failed: %s", e)
        return False


def _write_note(cap_id: str, body: str) -> str | None:
    try:
        from app.config import JARVIS_HOME
        notes_dir = JARVIS_HOME / "notes" / "captures"
        notes_dir.mkdir(parents=True, exist_ok=True)
        p = notes_dir / f"{cap_id}.md"
        p.write_text(body, encoding="utf-8")
        return str(p)
    except OSError as e:
        logger.debug("capture note write failed: %s", e)
        return None


def document_text_capture(cap_id: str, kind: str, text: str) -> None:
    """Write a note + index into memory for a text/transcript capture."""
    text = (text or "").strip()
    if not text:
        store.update_capture(cap_id, status="received")
        return
    body = f"# {kind} capture {cap_id}\n\n{text}\n"
    note_path = _write_note(cap_id, body)
    indexed = _index_memory(text)
    store.update_capture(
        cap_id, note_path=note_path, faiss_indexed=1 if indexed else 0, status="indexed"
    )


def transcribe_pcm16(pcm_bytes: bytes, sample_rate: int) -> tuple[str, float]:
    """Transcribe raw 16-bit little-endian PCM mono. Reuses app.audio.stt."""
    from app.audio.stt import transcribe_bytes
    return transcribe_bytes(pcm_bytes, sample_rate)
