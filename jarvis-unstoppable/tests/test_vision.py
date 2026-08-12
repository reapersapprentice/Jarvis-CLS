"""Tests for vision subsystem."""

from app.vision.ocr import _tesseract_available


def test_tesseract_check():
    """Test that tesseract availability check runs without crash."""
    result = _tesseract_available()
    assert isinstance(result, bool)


def test_screen_capture_skill_disabled(monkeypatch):
    """Screen capture should error when vision is disabled."""
    monkeypatch.setenv("JARVIS_VISION_ENABLED", "false")
    from app.skills.builtin.screen_capture import ScreenCaptureSkill
    skill = ScreenCaptureSkill()
    result = skill.execute({"action": "capture"})
    assert "error" in result
    assert "disabled" in result["error"].lower() or "vision" in result["error"].lower()


def test_screen_capture_skill_spec():
    from app.skills.builtin.screen_capture import ScreenCaptureSkill
    skill = ScreenCaptureSkill()
    spec = skill.to_spec()
    assert spec["name"] == "screen_capture"
    assert "capture" in spec["description"].lower() or "screen" in spec["description"].lower()


def test_vision_cache_dir():
    from app.config import VISION_CACHE_DIR
    assert "vision" in str(VISION_CACHE_DIR)
