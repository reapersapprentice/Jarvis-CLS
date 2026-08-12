"""Tests for behavioral preference learning."""

from app.memory.behavior_tracker import BehaviorTracker


def _make_tracker(tmp_path):
    """Create a tracker with a temp database."""
    import app.config as cfg
    original = cfg.DB_PATH
    cfg.DB_PATH = tmp_path / "test_jarvis.db"
    from app.memory.sqlite_store import ensure_schema
    ensure_schema()
    tracker = BehaviorTracker()
    yield tracker
    cfg.DB_PATH = original


def test_record_and_retrieve(tmp_path, monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "test.db")
    from app.memory.sqlite_store import ensure_schema
    ensure_schema()

    tracker = BehaviorTracker()
    tracker.record_interaction("response_style", "verbosity", "concise")
    prefs = tracker.get_preferences(category="response_style")
    assert len(prefs) >= 1
    assert prefs[0]["key"] == "verbosity"
    assert prefs[0]["value"] == "concise"
    assert prefs[0]["confidence"] == 0.5


def test_confidence_increases(tmp_path, monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "test.db")
    from app.memory.sqlite_store import ensure_schema
    ensure_schema()

    tracker = BehaviorTracker()
    tracker.record_interaction("tool_pref", "editor", "vim")
    tracker.record_interaction("tool_pref", "editor", "vim")
    tracker.record_interaction("tool_pref", "editor", "vim")

    prefs = tracker.get_preferences(category="tool_pref")
    assert len(prefs) >= 1
    assert prefs[0]["confidence"] > 0.5
    assert prefs[0]["sample_count"] >= 3


def test_delete_pattern(tmp_path, monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "test.db")
    from app.memory.sqlite_store import ensure_schema
    ensure_schema()

    tracker = BehaviorTracker()
    tracker.record_interaction("test_cat", "test_key", "test_val")
    prefs = tracker.get_preferences(category="test_cat")
    assert len(prefs) == 1

    tracker.delete_pattern(prefs[0]["id"])
    prefs = tracker.get_preferences(category="test_cat")
    assert len(prefs) == 0


def test_clear_all(tmp_path, monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "test.db")
    from app.memory.sqlite_store import ensure_schema
    ensure_schema()

    tracker = BehaviorTracker()
    tracker.record_interaction("a", "b", "c")
    tracker.record_interaction("d", "e", "f")
    tracker.clear_all()
    prefs = tracker.get_preferences()
    assert len(prefs) == 0
