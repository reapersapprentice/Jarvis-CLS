"""Tests for the pure-Python BM25 keyword index."""
from app.memory.keyword_index import BM25, tokenize


def test_tokenize():
    assert tokenize("Hello, World! 123") == ["hello", "world", "123"]
    assert tokenize("") == []


def test_bm25_ranks_matching_doc_first():
    docs = ["the cat sat on the mat", "dogs are great pets", "quantum physics is hard"]
    bm = BM25(docs)
    top = bm.top_n("cat mat", n=3)
    assert top
    assert top[0][0] == 0  # the cat/mat doc ranks first


def test_bm25_no_match_returns_empty():
    bm = BM25(["alpha beta", "gamma delta"])
    assert bm.top_n("zzz", n=5) == []


def test_bm25_empty_corpus():
    bm = BM25([])
    assert bm.N == 0
    assert bm.top_n("anything") == []


def test_idf_non_negative():
    bm = BM25(["a a a", "a b", "a c"])  # 'a' in every doc
    assert all(v >= 0.0 for v in bm.idf.values())
