"""Expert domain detection with embedding-based semantic matching and keyword fallback."""
import logging
from typing import Any

from app.expert.profiles import ALL_PROFILES, DomainProfile

logger = logging.getLogger(__name__)

# Cached profile embeddings (computed once at first use)
_profile_embeddings: list[list[float]] | None = None
_SEMANTIC_THRESHOLD = 0.35  # Minimum cosine similarity to consider a domain match


def _compute_profile_embeddings() -> list[list[float]] | None:
    """Pre-compute embeddings for all domain profiles. Returns None if unavailable."""
    global _profile_embeddings
    if _profile_embeddings is not None:
        return _profile_embeddings
    try:
        from app.memory.embeddings import embed_batch
        texts = [
            f"{p.description} {' '.join(p.keywords)}"
            for p in ALL_PROFILES
        ]
        _profile_embeddings = embed_batch(texts)
        logger.info("Computed embeddings for %d expert domain profiles", len(ALL_PROFILES))
        return _profile_embeddings
    except Exception as e:
        logger.debug("Embedding-based domain detection unavailable: %s", e)
        return None


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def detect_domains_semantic(utterance: str) -> list[DomainProfile]:
    """Detect domains using embedding cosine similarity.

    Returns up to 3 matching profiles sorted by similarity score.
    """
    profile_embs = _compute_profile_embeddings()
    if profile_embs is None:
        return []

    try:
        from app.memory.embeddings import embed_text
        query_emb = embed_text(utterance)
    except Exception:
        return []

    scored: list[tuple[float, DomainProfile]] = []
    # zip guards against embed_batch returning fewer embeddings than profiles.
    for profile, emb in zip(ALL_PROFILES, profile_embs):
        sim = _cosine_similarity(query_emb, emb)
        if sim > _SEMANTIC_THRESHOLD:
            scored.append((sim, profile))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [profile for _, profile in scored[:3]]


def detect_domains_keyword(utterance: str) -> list[DomainProfile]:
    """Detect domains using keyword matching (fallback method).

    Returns up to 3 matching profiles sorted by keyword match count.
    """
    utterance_lower = utterance.lower()
    scored: list[tuple[int, DomainProfile]] = []

    for profile in ALL_PROFILES:
        score = sum(1 for kw in profile.keywords if kw in utterance_lower)
        if score > 0:
            scored.append((score, profile))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [profile for _, profile in scored[:3]]


def detect_domains(utterance: str, context: dict[str, Any] | None = None) -> list[DomainProfile]:
    """Detect relevant expert domains — semantic first, keyword fallback.

    Returns up to 3 matching profiles sorted by relevance.
    """
    # Try semantic detection first
    results = detect_domains_semantic(utterance)
    if results:
        logger.debug("Semantic domain detection: %s",
                      [p.display_name for p in results])
        return results

    # Fallback to keyword matching
    results = detect_domains_keyword(utterance)
    if results:
        logger.debug("Keyword domain detection: %s",
                      [p.display_name for p in results])
    return results


def enhance_prompt(profiles: list[DomainProfile], base_system_prompt: str) -> str:
    """Inject domain-specific planning heuristics and output contracts into the system prompt."""
    if not profiles:
        return base_system_prompt

    domain_block = "\n\nActive expert domains for this query:\n"
    for p in profiles:
        domain_block += f"\n[{p.display_name}]\n"
        domain_block += f"Role: {p.description}\n"
        domain_block += f"Guidance: {p.planning_prompt}\n"
        domain_block += f"Output: {p.output_contract}\n"

    if len(profiles) > 1:
        domain_block += (
            "\nMultiple domains detected. Integrate insights across all active domains. "
            "Provide a unified response that addresses the intersection of these disciplines.\n"
        )

    return base_system_prompt + domain_block


def get_domain_tools(profiles: list[DomainProfile]) -> list[str]:
    """Get the union of tool affordances from active domains."""
    tools: set[str] = set()
    for p in profiles:
        tools.update(p.tool_affordances)
    return list(tools)
