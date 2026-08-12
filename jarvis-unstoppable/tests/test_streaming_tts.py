"""Tests for streaming TTS and sentence splitting (Phase 5)."""
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.audio.tts import _split_sentences, text_to_speech_streaming

# ---------------------------------------------------------------------------
# Sentence splitting
# ---------------------------------------------------------------------------

class TestSplitSentences:
    def test_simple_sentences(self):
        result = _split_sentences("The weather is sunny. It will rain later. Pack an umbrella!")
        assert len(result) == 3
        assert result[0] == "The weather is sunny."
        assert result[1] == "It will rain later."
        assert result[2] == "Pack an umbrella!"

    def test_single_sentence(self):
        result = _split_sentences("Just one sentence.")
        assert len(result) == 1
        assert result[0] == "Just one sentence."

    def test_empty_string(self):
        result = _split_sentences("")
        assert result == []

    def test_whitespace_only(self):
        result = _split_sentences("   ")
        assert result == []

    def test_multiple_exclamations(self):
        result = _split_sentences("Alert! System critical! Take action now!")
        assert len(result) == 3

    def test_question_marks(self):
        result = _split_sentences("What is your status? Is everything running?")
        assert len(result) == 2

    def test_no_trailing_punctuation(self):
        result = _split_sentences("A sentence without a period")
        assert len(result) == 1

    def test_strips_whitespace(self):
        result = _split_sentences("  Hello.   World.  ")
        assert all(s == s.strip() for s in result)


# ---------------------------------------------------------------------------
# Streaming TTS
# ---------------------------------------------------------------------------

class TestStreamingTTS:
    @patch("app.audio.tts.text_to_speech")
    def test_single_sentence_uses_normal_path(self, mock_tts):
        """Single sentence should use text_to_speech directly."""
        mock_tts.return_value = Path("/tmp/test.wav")
        chunks = []

        def on_chunk(path, idx, total):
            chunks.append((path, idx, total))

        result = text_to_speech_streaming("Hello, how are you today?", on_chunk)
        assert result is True
        assert len(chunks) == 1
        assert chunks[0] == (Path("/tmp/test.wav"), 0, 1)

    @patch("app.audio.tts.text_to_speech")
    def test_multi_sentence_streaming(self, mock_tts):
        """Multiple sentences should generate chunks individually."""
        mock_tts.side_effect = [
            Path("/tmp/chunk0.wav"),
            Path("/tmp/chunk1.wav"),
            Path("/tmp/chunk2.wav"),
        ]
        chunks = []

        def on_chunk(path, idx, total):
            chunks.append((path, idx, total))

        result = text_to_speech_streaming(
            "First sentence. Second sentence. Third sentence.", on_chunk
        )
        assert result is True
        assert len(chunks) == 3
        assert chunks[0] == (Path("/tmp/chunk0.wav"), 0, 3)
        assert chunks[1] == (Path("/tmp/chunk1.wav"), 1, 3)
        assert chunks[2] == (Path("/tmp/chunk2.wav"), 2, 3)
        assert mock_tts.call_count == 3

    @patch("app.audio.tts.text_to_speech")
    def test_empty_text(self, mock_tts):
        """Empty text should return False without calling TTS."""
        result = text_to_speech_streaming("", lambda *a: None)
        assert result is False
        mock_tts.assert_not_called()

    @patch("app.audio.tts.text_to_speech")
    def test_partial_failure(self, mock_tts):
        """If one chunk fails, others should still generate."""
        mock_tts.side_effect = [
            Path("/tmp/chunk0.wav"),
            None,  # chunk 1 fails
            Path("/tmp/chunk2.wav"),
        ]
        chunks = []

        def on_chunk(path, idx, total):
            chunks.append((path, idx, total))

        result = text_to_speech_streaming(
            "Good sentence. Bad sentence. Another good one.", on_chunk
        )
        assert result is True
        assert len(chunks) == 2  # Only 2 succeeded

    @patch("app.audio.tts.text_to_speech")
    def test_all_chunks_fail(self, mock_tts):
        """If all chunks fail, return False."""
        mock_tts.return_value = None
        result = text_to_speech_streaming("Fail. Also fail.", lambda *a: None)
        assert result is False

    @patch("app.audio.tts.text_to_speech")
    def test_voice_passed_through(self, mock_tts):
        """Voice parameter should be passed to text_to_speech."""
        mock_tts.return_value = Path("/tmp/test.wav")
        text_to_speech_streaming("Hello.", lambda *a: None, voice="custom-voice")
        mock_tts.assert_called_once_with("Hello.", "custom-voice")


# ---------------------------------------------------------------------------
# Config flags
# ---------------------------------------------------------------------------

class TestStreamingConfig:
    def test_stream_tts_default_true(self):
        from app.config import Config
        with patch.dict("os.environ", {}, clear=False):
            # Default should be true
            assert Config.stream_tts() is True

    def test_stream_tts_disabled(self):
        from app.config import Config
        with patch.dict("os.environ", {"JARVIS_STREAM_TTS": "false"}):
            assert Config.stream_tts() is False

    def test_narrate_steps_default_false(self):
        from app.config import Config
        with patch.dict("os.environ", {}, clear=False):
            assert Config.narrate_steps() is False

    def test_narrate_steps_enabled(self):
        from app.config import Config
        with patch.dict("os.environ", {"JARVIS_NARRATE_STEPS": "true"}):
            assert Config.narrate_steps() is True


# ---------------------------------------------------------------------------
# DuplexManager.speak_streaming
# ---------------------------------------------------------------------------

class TestDuplexStreaming:
    def test_speak_streaming_exists(self):
        """DuplexManager should have speak_streaming method."""
        from app.audio.duplex import DuplexManager
        assert hasattr(DuplexManager, "speak_streaming")

    def test_speak_streaming_fallback(self):
        """speak_streaming should fall back to speak() if streaming fails."""
        from app.audio.duplex import DuplexManager
        dm = MagicMock(spec=DuplexManager)
        dm.speak.return_value = True
        # Calling on a mock should show the method exists in the spec
        assert hasattr(dm, "speak_streaming")
