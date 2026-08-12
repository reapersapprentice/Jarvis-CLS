"""Rerank retrieved snippets against the query.

Default: a dependency-free lexical reranker scoring query-term coverage plus a
term-frequency bonus, stable on ties (preserves upstream order). A real
cross-encoder can be installed at runtime with ``set_reranker(fn)`` where
``fn(query, docs) -> list[float]`` returns a score per doc.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable

from app.memory.keyword_index import tokenize

# Optional pluggable scorer: (query, docs) -> list[float]
_scorer: Callable[[str, list[str]], list[float]] | None = None


def set_reranker(fn: Callable[[str, list[str]], list[float]] | None) -> None:
    global _scorer
    _scorer = fn


def _lexical_scores(query: str, docs: list[str]) -> list[float]:
    q_terms = set(tokenize(query))
    if not q_terms:
        return [0.0] * len(docs)
    scores: list[float] = []
    for doc in docs:
        toks = tokenize(doc)
        if not toks:
            scores.append(0.0)
            continue
        counts = Counter(toks)
        present = sum(1 for t in q_terms if t in counts)
        coverage = present / len(q_terms)  # fraction of query terms found
        tf_bonus = sum(counts[t] for t in q_terms) / (len(toks) + 1)
        scores.append(coverage + 0.1 * tf_bonus)
    return scores


def rerank(query: str, docs: list[str], top_k: int | None = None) -> list[str]:
    """Return docs reordered by relevance to query (stable on ties)."""
    if not docs:
        return []
    scorer = _scorer or _lexical_scores
    try:
        scores = scorer(query, docs)
    except Exception:
        scores = _lexical_scores(query, docs)
    # A scorer that returns the wrong number of scores would IndexError the
    # sort below; fall back to lexical rather than crash.
    if len(scores) != len(docs):
        scores = _lexical_scores(query, docs)
    order = sorted(range(len(docs)), key=lambda i: scores[i], reverse=True)
    ranked = [docs[i] for i in order]
    return ranked[:top_k] if top_k else ranked
