"""Optional cross-encoder reranker hook for :mod:`app.memory.reranker`.

Installs a real sentence-transformers ``CrossEncoder`` as the pluggable scorer
used by ``reranker.rerank``. All heavy work is lazy: nothing is imported or
downloaded at import time. Every entry point fails closed -- on a missing
dependency or a load/predict error it returns ``False``/``None`` and leaves the
default lexical reranker untouched.
"""
from __future__ import annotations

import os

from app.memory import reranker

DEFAULT_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


def available() -> bool:
    """Return True if ``sentence_transformers`` can be imported."""
    try:
        import sentence_transformers  # noqa: F401
    except Exception:
        return False
    return True


def _resolve_model_name(model_name: str | None) -> str:
    return model_name or os.environ.get("JARVIS_RERANK_MODEL") or DEFAULT_MODEL


def install_cross_encoder(model_name: str | None = None) -> bool:
    """Load a cross-encoder and register it as the active reranker scorer.

    Returns True on success; on any import/load failure returns False and leaves
    the default reranker in place.
    """
    try:
        from sentence_transformers import CrossEncoder
    except Exception:
        return False

    name = _resolve_model_name(model_name)
    try:
        model = CrossEncoder(name)
    except Exception:
        return False

    def _score(query: str, docs: list[str]) -> list[float]:
        preds = model.predict([[query, d] for d in docs])
        return [float(p) for p in preds]

    reranker.set_reranker(_score)
    return True


def uninstall() -> None:
    """Restore the default reranker by clearing the pluggable scorer."""
    reranker.set_reranker(None)
