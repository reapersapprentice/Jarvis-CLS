"""Tests for the pluggable reranker."""
from app.config import Config
from app.memory.reranker import rerank, set_reranker


def test_lexical_rerank_prefers_coverage():
    docs = ["the mat is blue", "the cat sat on the mat", "weather report"]
    out = rerank("cat mat", docs)
    assert out[0] == "the cat sat on the mat"


def test_rerank_empty():
    assert rerank("q", []) == []


def test_rerank_top_k():
    docs = ["a b c", "a", "x y z"]
    assert len(rerank("a", docs, top_k=1)) == 1


def test_rerank_no_query_terms_is_stable():
    docs = ["one", "two", "three"]
    assert rerank("!!!", docs) == docs


def test_pluggable_scorer():
    set_reranker(lambda q, docs: list(range(len(docs))))  # last doc scores highest
    try:
        assert rerank("q", ["a", "b", "c"]) == ["c", "b", "a"]
    finally:
        set_reranker(None)


def test_scorer_exception_falls_back():
    def bad(q, docs):
        raise RuntimeError("boom")

    set_reranker(bad)
    try:
        out = rerank("cat", ["cat", "dog"])
        assert out[0] == "cat"
    finally:
        set_reranker(None)


def test_rerank_default_off(monkeypatch):
    monkeypatch.delenv("JARVIS_RERANK", raising=False)
    assert Config.rerank_enabled() is False


def test_rerank_wrong_score_count_falls_back():
    # A scorer returning too few scores must fall back to lexical, not IndexError.
    set_reranker(lambda q, docs: [1.0])
    try:
        out = rerank("cat", ["cat", "dog", "bird"])
        assert set(out) == {"cat", "dog", "bird"}
        assert out[0] == "cat"
    finally:
        set_reranker(None)
