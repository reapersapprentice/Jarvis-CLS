"""Tests for hybrid retrieval (RRF fusion of vector + BM25)."""
from app.memory import retrieval


def test_rrf_orders_and_dedupes():
    a = ["x", "y", "z"]
    b = ["y", "w", "x"]
    fused = retrieval._reciprocal_rank_fusion([a, b])
    assert set(fused) == {"x", "y", "z", "w"}
    assert "y" in fused[:2]  # high in both lists


def test_rrf_empty():
    assert retrieval._reciprocal_rank_fusion([[], []]) == []


def test_retrieve_hybrid_fuses(monkeypatch):
    monkeypatch.setattr(
        retrieval, "retrieve_with_scores",
        lambda q, top_k=10: [{"text": "alpha doc"}, {"text": "beta doc"}],
    )
    import app.memory.faiss_index as fi
    monkeypatch.setattr(
        fi, "_load_meta",
        lambda: [{"text": "beta doc"}, {"text": "gamma keyword doc"}],
    )
    out = retrieval.retrieve_hybrid("beta", top_k=5)
    assert isinstance(out, list) and all(isinstance(x, str) for x in out)
    assert "beta doc" in out


def test_retrieve_hybrid_empty_query():
    assert retrieval.retrieve_hybrid("  ") == []


def test_retrieve_hybrid_all_sources_empty(monkeypatch):
    monkeypatch.setattr(retrieval, "retrieve_with_scores", lambda q, top_k=10: [])
    import app.memory.faiss_index as fi
    monkeypatch.setattr(fi, "_load_meta", lambda: [])
    assert retrieval.retrieve_hybrid("anything") == []
