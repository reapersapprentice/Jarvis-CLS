"""Sentence-transformers local embedding model."""
import logging
from typing import Any

logger = logging.getLogger(__name__)
_model: Any = None


def _get_model() -> Any:
    global _model
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer

            from app.config import Config
            name = Config.embeddings_model()
            logger.info("Loading embeddings model '%s'", name)
            _model = SentenceTransformer(name)
        except Exception as e:
            logger.warning("SentenceTransformer load failed: %s", e)
            raise
    return _model


def embed_text(text: str) -> list[float]:
    model = _get_model()
    emb = model.encode(text, convert_to_numpy=True)
    return emb.tolist()


def embed_batch(texts: list[str]) -> list[list[float]]:
    model = _get_model()
    embs = model.encode(texts, convert_to_numpy=True)
    return [e.tolist() for e in embs]
