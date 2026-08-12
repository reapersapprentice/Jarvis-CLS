"""Enriched memory retrieval: FAISS semantic search + SQLite facts + rolling summary.

Supports relevance scoring, recency weighting, deduplication, and contextual retrieval
that combines multiple memory sources for comprehensive cross-session recall.
"""
import logging
import time

from app.memory.embeddings import embed_text
from app.memory.faiss_index import search

logger = logging.getLogger(__name__)


def retrieve(query: str, top_k: int = 5) -> list[str]:
    """Basic retrieval — returns text snippets (backward compatible)."""
    try:
        vec = embed_text(query)
        hits = search(vec, top_k=top_k)
        return [h["text"] for h in hits]
    except Exception:
        return []


def retrieve_with_scores(query: str, top_k: int = 10) -> list[dict]:
    """Retrieve with L2 scores and recency weighting.

    Returns list of dicts with keys: text, raw_score, recency_bonus, final_score, age_days.
    Sorted by final_score (lower is better for L2, but we invert for ranking).
    """
    try:
        vec = embed_text(query)
        hits = search(vec, top_k=top_k)
    except Exception:
        return []

    now = time.time()
    scored = []
    for h in hits:
        text = h.get("text", "")
        raw_score = h.get("score", 999.0)
        ts = h.get("ts", 0)
        age_days = (now - ts) / 86400 if ts else 30.0
        recency_bonus = 0.1 * max(0.0, 1.0 - age_days / 30.0)
        # Invert L2 distance: lower distance = higher relevance
        # Normalize to 0-1 range approximately (L2 distances for MiniLM are typically 0-2)
        relevance = max(0.0, 1.0 - raw_score / 2.0)
        final_score = relevance + recency_bonus
        scored.append({
            "text": text,
            "raw_score": raw_score,
            "recency_bonus": recency_bonus,
            "final_score": final_score,
            "age_days": round(age_days, 1),
        })

    scored.sort(key=lambda x: x["final_score"], reverse=True)
    return _deduplicate(scored)


def _reciprocal_rank_fusion(ranked_lists: list[list[str]], k: int = 60) -> list[str]:
    """Fuse ranked result lists by reciprocal rank fusion (scale-free).

    RRF score for an item = sum over lists of 1 / (k + rank). Deduplicates by
    identical text. Returns items ordered by fused score, highest first.
    """
    scores: dict[str, float] = {}
    for lst in ranked_lists:
        for rank, key in enumerate(lst):
            if not key:
                continue
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=lambda kk: scores[kk], reverse=True)


def retrieve_hybrid(query: str, top_k: int = 5) -> list[str]:
    """Hybrid retrieval: fuse vector (semantic) and BM25 (keyword) rankings.

    Returns text snippets (drop-in compatible with ``retrieve``).
    """
    query = (query or "").strip()
    if not query:
        return []

    semantic: list[str] = []
    try:
        semantic = [h["text"] for h in retrieve_with_scores(query, top_k=top_k * 3)]
    except Exception:
        semantic = []

    keyword: list[str] = []
    try:
        from app.memory.faiss_index import _load_meta
        from app.memory.keyword_index import BM25

        texts = [m.get("text", "") for m in _load_meta() if m.get("text")]
        if texts:
            bm = BM25(texts)
            keyword = [texts[i] for i, _ in bm.top_n(query, n=top_k * 3)]
    except Exception:
        keyword = []

    if not semantic and not keyword:
        return []
    fused = _reciprocal_rank_fusion([semantic, keyword])

    try:
        from app.config import Config
        if Config.rerank_enabled():
            from app.memory.reranker import rerank
            return rerank(query, fused, top_k=top_k)
    except Exception as e:
        logger.debug("Rerank skipped: %s", e)
    return fused[:top_k]


def retrieve_contextual(query: str, top_k: int = 5) -> list[dict]:
    """Full contextual retrieval combining FAISS, SQLite facts, and rolling summary.

    Returns a unified list of memory items with temporal context, deduplicated
    and sorted by relevance. Each item has keys: text, age_days, source.
    """
    results: list[dict] = []

    # 1. FAISS semantic search
    faiss_hits = retrieve_with_scores(query, top_k=top_k * 2)
    for h in faiss_hits[:top_k]:
        results.append({
            "text": h["text"],
            "age_days": h["age_days"],
            "source": "semantic",
            "score": h["final_score"],
        })

    # 2. Recent facts from SQLite
    try:
        from app.memory.sqlite_store import get_recent_facts
        facts = get_recent_facts(limit=top_k)
        now = time.time()
        for f in facts:
            fact_text = f"{f['key']}: {f['value']}"
            age_days = round((now - f.get("ts", now)) / 86400, 1)
            # Skip if already in results (dedup)
            if not any(_text_overlap(fact_text, r["text"]) > 0.8 for r in results):
                results.append({
                    "text": fact_text,
                    "age_days": age_days,
                    "source": "fact",
                    "score": 0.5 + 0.1 * max(0.0, 1.0 - age_days / 30.0),
                })
    except Exception as e:
        logger.debug("Facts retrieval failed: %s", e)

    # 3. Rolling summary as context
    try:
        from app.memory.sqlite_store import get_latest_summary
        summary = get_latest_summary()
        if summary and len(summary) > 20:
            results.append({
                "text": f"[Session context] {summary[:500]}",
                "age_days": 0.0,
                "source": "summary",
                "score": 0.3,
            })
    except Exception as e:
        logger.debug("Summary retrieval failed: %s", e)

    # Sort by score descending, limit to top_k
    results.sort(key=lambda x: x.get("score", 0), reverse=True)
    return results[:top_k]


def format_memory_hits(hits: list[dict]) -> list[str]:
    """Format contextual retrieval results with temporal markers for prompt injection."""
    formatted = []
    for h in hits:
        age = h.get("age_days", 0)
        text = h.get("text", "")
        if age < 1:
            prefix = "[today]"
        elif age < 2:
            prefix = "[yesterday]"
        elif age < 7:
            prefix = f"[{int(age)}d ago]"
        elif age < 30:
            prefix = f"[{int(age // 7)}w ago]"
        else:
            prefix = f"[{int(age)}d ago]"
        formatted.append(f"{prefix} {text}")
    return formatted


def _deduplicate(items: list[dict], threshold: float = 0.8) -> list[dict]:
    """Remove items with high text overlap, keeping the higher-scored one."""
    if not items:
        return items
    kept: list[dict] = []
    for item in items:
        if not any(_text_overlap(item["text"], k["text"]) > threshold for k in kept):
            kept.append(item)
    return kept


def _text_overlap(a: str, b: str) -> float:
    """Compute token-level Jaccard similarity between two strings."""
    if not a or not b:
        return 0.0
    tokens_a = set(a.lower().split())
    tokens_b = set(b.lower().split())
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union)
