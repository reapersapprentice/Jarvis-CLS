"""Tests for the screen watcher daemon (Phase 8)."""
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.vision.screen_watcher import (
    _get_interval,
    _image_hash,
    _is_active,
    _is_similar,
    _update_screen_context,
    get_screen_context,
)


class TestScreenWatcherConfig:
    def test_default_interval(self):
        with patch.dict("os.environ", {}, clear=False):
            assert _get_interval() == 60

    def test_custom_interval(self):
        with patch.dict("os.environ", {"JARVIS_VISION_INTERVAL": "120"}):
            assert _get_interval() == 120

    def test_invalid_interval(self):
        with patch.dict("os.environ", {"JARVIS_VISION_INTERVAL": "invalid"}):
            assert _get_interval() == 60

    def test_vision_interval_config(self):
        from app.config import Config
        with patch.dict("os.environ", {"JARVIS_VISION_INTERVAL": "90"}):
            assert Config.vision_interval() == 90


class TestImageHash:
    def test_hash_nonexistent_file(self):
        result = _image_hash(Path("/nonexistent/file.png"))
        assert result == ""

    def test_hash_produces_string(self, tmp_path):
        img_file = tmp_path / "test.png"
        img_file.write_bytes(b"fake image data")
        result = _image_hash(img_file)
        assert isinstance(result, str)
        assert len(result) > 0


class TestIsSimilar:
    def test_similar_hashes(self):
        import app.vision.screen_watcher as sw
        sw._previous_hash = "abc123"
        assert _is_similar("abc123") is True

    def test_different_hashes(self):
        import app.vision.screen_watcher as sw
        sw._previous_hash = "abc123"
        assert _is_similar("xyz789") is False

    def test_empty_previous(self):
        import app.vision.screen_watcher as sw
        sw._previous_hash = ""
        assert _is_similar("abc123") is False


class TestIsActive:
    @patch("app.vision.screen_watcher.Config")
    def test_active_when_enabled(self, mock_config):
        mock_config.vision_enabled.return_value = True
        mock_config.anthropic_api_key.return_value = "test-key"
        assert _is_active() is True

    @patch("app.vision.screen_watcher.Config")
    def test_inactive_without_vision(self, mock_config):
        mock_config.vision_enabled.return_value = False
        mock_config.anthropic_api_key.return_value = "test-key"
        assert _is_active() is False

    @patch("app.vision.screen_watcher.Config")
    def test_inactive_without_api_key(self, mock_config):
        mock_config.vision_enabled.return_value = True
        mock_config.anthropic_api_key.return_value = None
        assert _is_active() is False


class TestUpdateScreenContext:
    @patch("app.world_state.engine.update_field")
    def test_json_response(self, mock_update):
        analysis = json.dumps({
            "app": "VS Code",
            "activity": "Editing Python file",
            "errors": ["Syntax error on line 42"],
        })
        _update_screen_context(analysis)
        mock_update.assert_called_once()
        args = mock_update.call_args[0]
        assert args[0] == "screen_context"
        ctx = args[1]
        assert ctx["app"] == "VS Code"
        assert ctx["activity"] == "Editing Python file"
        assert "Syntax error" in ctx["errors"][0]

    @patch("app.world_state.engine.update_field")
    def test_plain_text_response(self, mock_update):
        _update_screen_context("The user is browsing a webpage about Python.")
        mock_update.assert_called_once()
        ctx = mock_update.call_args[0][1]
        assert "browsing" in ctx["activity"]
        assert ctx["app"] == ""

    @patch("app.world_state.engine.update_field")
    def test_empty_response(self, mock_update):
        _update_screen_context("")
        mock_update.assert_called_once()


class TestGetScreenContext:
    @patch("app.world_state.engine.get_world_state")
    def test_returns_context(self, mock_ws):
        mock_ws.return_value = MagicMock(screen_context={"app": "Terminal"})
        result = get_screen_context()
        assert result == {"app": "Terminal"}

    @patch("app.world_state.engine.get_world_state", side_effect=Exception)
    def test_returns_empty_on_error(self, mock_ws):
        result = get_screen_context()
        assert result == {}


class TestScreenWatcherModule:
    def test_start_stop_functions_exist(self):
        from app.vision.screen_watcher import start, stop
        assert callable(start)
        assert callable(stop)

    @patch("app.vision.screen_watcher._is_active", return_value=False)
    def test_start_skipped_when_inactive(self, mock_active):
        from app.vision.screen_watcher import start
        start()
        # Should not crash, just skip
