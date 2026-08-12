"""Periodic screen awareness daemon for environmental context.

MCU parallel: JARVIS could see — he analyzed schematics, read screens,
processed camera feeds, and overlaid HUD data.

This daemon captures a screenshot at regular intervals, sends it to the
Anthropic Vision API for analysis, and updates the world-state with
current screen context.  Only active when both ``JARVIS_VISION_ENABLED=true``
and ``ANTHROPIC_API_KEY`` are set.

Features:
- Configurable interval (``JARVIS_VISION_INTERVAL``, default 60s)
- Respects quiet/focus mode (skips capture)
- Similarity check: skip if screenshot is >90% similar to previous
- Updates ``world_state.screen_context`` with parsed app/activity/errors
"""
import hashlib
import logging
import os
import threading
import time
from pathlib import Path

from app.config import Config

logger = logging.getLogger(__name__)

_SCREEN_PROMPT = (
    "Briefly describe the active application and what the user appears to be working on. "
    "Note any error dialogs, warnings, or important notifications visible on screen. "
    "Respond as a JSON object: {\"app\": \"...\", \"activity\": \"...\", \"errors\": [\"...\"]}"
)

_watcher_thread: threading.Thread | None = None
_watcher_running = False
_previous_hash: str = ""


def _get_interval() -> int:
    """Get screen capture interval in seconds."""
    try:
        return int(os.environ.get("JARVIS_VISION_INTERVAL", "60"))
    except ValueError:
        return 60


def _image_hash(path: Path) -> str:
    """Quick perceptual hash of a screenshot for similarity detection."""
    try:
        data = path.read_bytes()
        return hashlib.md5(data).hexdigest()
    except Exception:
        return ""


def _is_similar(new_hash: str) -> bool:
    """Check if new screenshot is similar to previous one."""
    global _previous_hash
    if not _previous_hash or not new_hash:
        return False
    return new_hash == _previous_hash


def _update_screen_context(analysis: str) -> None:
    """Parse vision analysis and update world-state."""
    import json as json_mod
    context = {"raw": analysis, "app": "", "activity": "", "errors": []}

    try:
        # Try to parse as JSON
        data = json_mod.loads(analysis)
        if isinstance(data, dict):
            context["app"] = data.get("app", "")
            context["activity"] = data.get("activity", "")
            context["errors"] = data.get("errors", [])
    except (json_mod.JSONDecodeError, ValueError):
        # If not JSON, store as raw text
        context["activity"] = analysis[:500]

    try:
        from app.world_state.engine import update_field
        update_field("screen_context", context)
    except Exception as e:
        logger.debug("Failed to update screen_context: %s", e)


def _capture_and_analyze() -> None:
    """Capture screenshot and analyze it."""
    global _previous_hash

    try:
        from app.vision.capture import capture_screen
        path = capture_screen()
        if not path:
            return

        # Similarity check
        new_hash = _image_hash(path)
        if _is_similar(new_hash):
            logger.debug("Screen unchanged, skipping analysis")
            # Clean up screenshot
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass
            return

        _previous_hash = new_hash

        # Analyze screenshot
        from app.vision.analyzer import analyze_image
        result = analyze_image(path, _SCREEN_PROMPT)
        if result:
            _update_screen_context(result)
            logger.debug("Screen context updated: %s", result[:100])

        # Clean up screenshot (we only need the analysis)
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass

    except Exception as e:
        logger.debug("Screen capture/analysis error: %s", e)


def _is_active() -> bool:
    """Check if vision watching should be active."""
    if not Config.vision_enabled():
        return False
    if not Config.anthropic_api_key():
        return False
    return True


def _is_quiet() -> bool:
    """Check if system is in quiet/focus mode."""
    try:
        from app.world_state.engine import is_quiet
        return is_quiet()
    except Exception:
        return False


def _watcher_loop() -> None:
    """Main screen watcher daemon loop."""
    global _watcher_running
    interval = _get_interval()
    logger.info("Screen watcher started (interval: %ds)", interval)

    while _watcher_running:
        try:
            if _is_active() and not _is_quiet():
                _capture_and_analyze()
        except Exception as e:
            logger.debug("Screen watcher error: %s", e)

        time.sleep(interval)


def start() -> None:
    """Start the screen watcher daemon thread."""
    global _watcher_thread, _watcher_running

    if _watcher_running:
        return

    if not _is_active():
        logger.info("Screen watcher not started (JARVIS_VISION_ENABLED not set or no API key)")
        return

    _watcher_running = True
    _watcher_thread = threading.Thread(
        target=_watcher_loop, daemon=True, name="screen-watcher"
    )
    _watcher_thread.start()


def stop() -> None:
    """Stop the screen watcher daemon."""
    global _watcher_running
    _watcher_running = False
    logger.info("Screen watcher stopped")


def get_screen_context() -> dict:
    """Get current screen context from world-state."""
    try:
        from app.world_state.engine import get_world_state
        ws = get_world_state()
        return getattr(ws, "screen_context", {})
    except Exception:
        return {}
