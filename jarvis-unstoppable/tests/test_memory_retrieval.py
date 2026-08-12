


def test_retrieve_empty():
    from app.memory.retrieval import retrieve
    hits = retrieve("hello", top_k=2)
    assert isinstance(hits, list)
    assert len(hits) <= 2


def test_sqlite_store(tmp_path):
    import app.memory.sqlite_store as store
    store.DB_PATH = tmp_path / "test.db"
    store.ensure_schema()
    store.add_utterance("user", "test")
    rows = store.get_recent_utterances(limit=5)
    assert len(rows) >= 1
    assert rows[-1]["text"] == "test"
