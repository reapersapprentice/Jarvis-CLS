"""Tests for Phase 1: Cross-session memory, LLM summarization, enriched retrieval, conversation indexer."""
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

# ---- Summarizer Tests ----

class TestLLMSummarizer:
    """Test LLM-powered summarization with fallback."""

    def test_llm_summary_generated(self):
        """LLM summarizer produces real summary when adapter available."""
        turns = [
            {"role": "user", "text": "What's the weather today?"},
            {"role": "assistant", "text": "It's 72F and sunny in New York."},
            {"role": "user", "text": "Set a reminder to check email at 3pm."},
            {"role": "assistant", "text": "Reminder set for 3pm."},
        ]
        mock_llm = MagicMock()
        mock_llm.generate.return_value = "User asked about weather (72F sunny NYC). Set email reminder for 3pm."

        with patch("app.llm.selector.get_llm_adapter", return_value=mock_llm):
            from app.memory.summarizer import _summarize_turns_llm
            result = _summarize_turns_llm(turns)

        assert "weather" in result.lower() or "72F" in result
        mock_llm.generate.assert_called_once()

    def test_fallback_on_llm_failure(self):
        """Summarizer falls back to concatenation when LLM fails."""
        turns = [
            {"role": "user", "text": "Hello"},
            {"role": "assistant", "text": "Hi there"},
        ]
        mock_llm = MagicMock()
        mock_llm.generate.side_effect = Exception("API error")

        with patch("app.llm.selector.get_llm_adapter", return_value=mock_llm):
            from app.memory.summarizer import _summarize_turns_llm
            result = _summarize_turns_llm(turns)

        # Fallback: pipe-separated concatenation
        assert "Hello" in result
        assert "Hi there" in result

    def test_empty_turns_returns_empty(self):
        from app.memory.summarizer import _summarize_turns_llm
        result = _summarize_turns_llm([])
        assert result == ""

    def test_format_turns_truncates(self):
        from app.memory.summarizer import _format_turns
        turns = [{"role": "user", "text": "x" * 500}]
        result = _format_turns(turns)
        assert len(result) < 500  # Should truncate to 300 chars


# ---- Retrieval Tests ----

class TestEnrichedRetrieval:
    """Test enriched retrieval with scoring, dedup, and contextual retrieval."""

    def test_text_overlap_identical(self):
        from app.memory.retrieval import _text_overlap
        assert _text_overlap("hello world foo", "hello world foo") == 1.0

    def test_text_overlap_partial(self):
        from app.memory.retrieval import _text_overlap
        score = _text_overlap("hello world foo", "hello world bar")
        assert 0.3 < score < 0.8

    def test_text_overlap_empty(self):
        from app.memory.retrieval import _text_overlap
        assert _text_overlap("", "hello") == 0.0
        assert _text_overlap("hello", "") == 0.0

    def test_deduplicate_removes_duplicates(self):
        from app.memory.retrieval import _deduplicate
        items = [
            {"text": "the weather today is sunny and warm", "final_score": 0.9},
            {"text": "the weather today is sunny and warm in NYC", "final_score": 0.7},
            {"text": "set a reminder for 3pm", "final_score": 0.6},
        ]
        result = _deduplicate(items, threshold=0.7)
        assert len(result) == 2  # First two overlap, keeps higher scored

    def test_deduplicate_keeps_unique(self):
        from app.memory.retrieval import _deduplicate
        items = [
            {"text": "weather report sunny", "final_score": 0.9},
            {"text": "email reminder three pm", "final_score": 0.7},
        ]
        result = _deduplicate(items, threshold=0.8)
        assert len(result) == 2  # No overlap

    def test_format_memory_hits_temporal_markers(self):
        from app.memory.retrieval import format_memory_hits
        hits = [
            {"text": "discussed project Alpha", "age_days": 0.5},
            {"text": "set up CI pipeline", "age_days": 1.5},
            {"text": "reviewed budget", "age_days": 5.0},
            {"text": "old meeting notes", "age_days": 45.0},
        ]
        formatted = format_memory_hits(hits)
        assert "[today]" in formatted[0]
        assert "[yesterday]" in formatted[1]
        assert "[5d ago]" in formatted[2]
        assert "[45d ago]" in formatted[3]

    def test_retrieve_backward_compatible(self):
        """Original retrieve() still works."""
        with patch("app.memory.retrieval.embed_text", side_effect=Exception("no model")):
            from app.memory.retrieval import retrieve
            result = retrieve("test query")
            assert result == []


# ---- Facts Deduplication Tests ----

class TestFactsDedup:
    """Test fact deduplication in SQLite store."""

    def test_fact_dedup_updates_existing(self):
        """Adding a fact with same key updates instead of duplicating."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            with patch("app.memory.sqlite_store.DB_PATH", db_path):
                # Reset thread-local connection
                import app.memory.sqlite_store as store
                from app.memory.sqlite_store import _get_conn, add_fact, ensure_schema
                store._local.conn = None

                ensure_schema()
                add_fact("favorite_color", "blue")
                add_fact("favorite_color", "green")  # Should update, not duplicate

                conn = _get_conn()
                rows = conn.execute("SELECT * FROM facts WHERE key = 'favorite_color'").fetchall()
                assert len(rows) == 1
                assert rows[0]["value"] == "green"

    def test_get_recent_facts(self):
        """get_recent_facts returns facts ordered by timestamp."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            with patch("app.memory.sqlite_store.DB_PATH", db_path):
                import app.memory.sqlite_store as store
                from app.memory.sqlite_store import add_fact, ensure_schema, get_recent_facts
                store._local.conn = None

                ensure_schema()
                add_fact("fact_a", "value_a")
                add_fact("fact_b", "value_b")
                add_fact("fact_c", "value_c")

                facts = get_recent_facts(limit=2)
                assert len(facts) == 2
                assert facts[0]["key"] == "fact_c"  # Most recent first


# ---- Conversation Indexer Tests ----

class TestConversationIndexer:
    """Test the conversation indexer that auto-embeds exchanges."""

    def test_index_exchange_embeds(self):
        """index_exchange calls embed_text and faiss_add."""
        with patch("app.memory.embeddings.embed_text") as mock_embed, \
             patch("app.memory.faiss_index.add") as mock_add:
            mock_embed.return_value = [0.1] * 384

            from app.memory.conversation_indexer import _index_exchange
            _index_exchange("User asked: what time | JARVIS responded: It is 3pm")

            mock_embed.assert_called_once()
            mock_add.assert_called_once()
            # Verify timestamp tag in indexed text
            call_args = mock_add.call_args[0][0]
            assert "[ts:" in call_args

    def test_summarize_result_handles_types(self):
        from app.memory.conversation_indexer import _summarize_result
        assert _summarize_result(None) == ""
        assert _summarize_result("hello") == "hello"
        assert _summarize_result({"summary": "test"}) == "test"
        assert _summarize_result({"result": "data"}) == "data"
        assert len(_summarize_result({"x": "y" * 500})) <= 300

    def test_short_response_not_indexed(self):
        """Short responses are skipped."""
        from app.memory.conversation_indexer import index_exchange
        with patch("app.memory.conversation_indexer._index_exchange") as mock_idx:
            index_exchange("hello", "hi")  # Too short (< 50 chars)
            mock_idx.assert_not_called()

    def test_substantive_response_indexed(self):
        """Substantive responses are indexed."""
        from app.memory.conversation_indexer import index_exchange
        with patch("app.memory.conversation_indexer.threading") as mock_threading:
            long_response = "Here is a detailed analysis of the system performance metrics and recommendations for improvement."
            index_exchange("analyze system", long_response)
            mock_threading.Thread.assert_called_once()


# ---- FAISS Metadata Timestamp Tests ----

class TestFAISSTimestamps:
    """Test that FAISS metadata includes timestamps."""

    def test_append_meta_includes_timestamp(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            meta_path = Path(tmpdir) / "meta.jsonl"
            with patch("app.memory.faiss_index._meta_path", meta_path), \
                 patch("app.memory.faiss_index.FAISS_DIR", Path(tmpdir)):
                from app.memory.faiss_index import _append_meta
                _append_meta("test text", 0, ts=1234567890.0)

                with open(meta_path) as f:
                    entry = json.loads(f.readline())
                assert entry["text"] == "test text"
                assert entry["idx"] == 0
                assert entry["ts"] == 1234567890.0

    def test_append_meta_auto_timestamp(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            meta_path = Path(tmpdir) / "meta.jsonl"
            with patch("app.memory.faiss_index._meta_path", meta_path), \
                 patch("app.memory.faiss_index.FAISS_DIR", Path(tmpdir)):
                from app.memory.faiss_index import _append_meta
                before = time.time()
                _append_meta("auto ts", 1)
                after = time.time()

                with open(meta_path) as f:
                    entry = json.loads(f.readline())
                assert before <= entry["ts"] <= after


# ---- Prompt Templates Tests ----

class TestPromptTemplatesMemory:
    """Test memory-aware prompt formatting."""

    def test_system_prompt_includes_memory_instructions(self):
        from app.llm.prompt_templates import router_system_prompt
        prompt = router_system_prompt([{"name": "test", "description": "test tool", "args_schema": {}}])
        assert "cross-session" in prompt.lower() or "Cross-session" in prompt

    def test_user_prompt_formats_enriched_hits(self):
        from app.llm.prompt_templates import router_user_prompt
        memory_hits = [
            {"text": "discussed project Alpha", "age_days": 2.5},
            {"text": "set up CI pipeline", "age_days": 0.3},
        ]
        prompt = router_user_prompt(
            last_turns=[{"role": "user", "text": "hello"}],
            rolling_summary=None,
            memory_hits=memory_hits,
            recent_tool_results=[],
            context={"time": "2025-03-09", "network": "online", "browser": ""},
        )
        assert "[2d ago]" in prompt
        assert "[today]" in prompt
        assert "Cross-session memories" in prompt

    def test_user_prompt_plain_string_hits(self):
        """Backward compatible with plain string memory hits."""
        from app.llm.prompt_templates import router_user_prompt
        memory_hits = ["fact one", "fact two"]
        prompt = router_user_prompt(
            last_turns=[{"role": "user", "text": "hello"}],
            rolling_summary=None,
            memory_hits=memory_hits,
            recent_tool_results=[],
            context={"time": "2025-03-09", "network": "online", "browser": ""},
        )
        assert "fact one" in prompt
        assert "fact two" in prompt
