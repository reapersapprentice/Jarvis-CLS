"""GUI mode: bootstrap, supervisor, tray, window, PySide6 event loop.

Falls back to headless bridge mode if the Qt platform is unavailable.
"""
import logging
import signal
import subprocess
import sys
import threading

from app.bootstrap import bootstrap
from app.pipeline import process_utterance, set_duplex
from app.skills import register_all
from app.supervisor import (
    start_ambient_agent,
    start_bridge,
    start_conversation_indexer,
    start_duplex,
    start_health_monitor,
    start_health_narrator,
    start_resilience,
    start_safety_monitor,
    start_scheduler,
    start_screen_watcher,
    start_world_state,
)

logger = logging.getLogger(__name__)


def _qt_available() -> bool:
    """Quick subprocess test to detect a broken Qt platform before committing.

    The probe inherits the parent's architecture (the .app launcher runs the whole
    process as arm64 on Apple Silicon). Do NOT wrap it in `arch` — re-exec'ing via
    `arch` under LaunchServices loses PySide6's plugin-path setup and Qt then can't
    find the cocoa plugin, falsely reporting Qt unavailable."""
    cmd = [
        sys.executable, "-c",
        "from PySide6.QtWidgets import QApplication; import sys; "
        "app = QApplication(sys.argv); print('ok')",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=12)
        if result.returncode != 0 or b"ok" not in result.stdout:
            logger.warning("Qt probe failed (rc=%s): %s", result.returncode,
                           result.stderr.decode(errors="replace")[:400])
            return False
        return True
    except Exception as e:
        logger.warning("Qt probe exception: %s", e)
        return False


def _run_gui(duplex) -> int:
    from PySide6.QtWidgets import QApplication

    from app.ui.signal_bridge import get_signal_bridge
    from app.ui.tray import create_tray
    from app.ui.window import MainWindow

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # Dock/window icon for the running app (falls back gracefully if missing).
    from pathlib import Path

    from PySide6.QtGui import QIcon
    _icon = Path(__file__).resolve().parent.parent / "packaging" / "icon.png"
    if _icon.exists():
        app.setWindowIcon(QIcon(str(_icon)))

    # Initialize the thread-safe signal bridge BEFORE creating any widgets
    # that subscribe to event_bus events.  The bridge converts bus callbacks
    # from background threads into Qt signals delivered on the GUI thread.
    _bridge = get_signal_bridge()  # noqa: F841 — must stay alive

    tray = create_tray()
    window = MainWindow(duplex, process_utterance)
    tray.show()
    window.show()
    logger.info("JARVIS GUI started — %d skills registered", len(__import__("app.skills.registry", fromlist=["_skills"])._skills))
    return app.exec()


def _run_headless() -> None:
    """Block the main thread until SIGINT/SIGTERM, keeping daemon threads alive."""
    logger.info("Running in headless bridge mode (no GUI)")
    stop = threading.Event()

    def _on_signal(sig, frame):
        logger.info("Signal %s received — shutting down", sig)
        stop.set()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    stop.wait()


def _open_console() -> None:
    """Open the web console in the default browser — the reliable UI when the
    native Qt window can't start (PySide6/Qt is unstable on some Python builds).
    Gated by JARVIS_OPEN_UI so only the clickable .app pops a browser; a plain
    `python -m app.main` (headless server) never does."""
    import os
    if os.environ.get("JARVIS_OPEN_UI") != "1":
        return
    import time
    time.sleep(1.5)  # let the bridge finish binding to :8765
    url = "http://127.0.0.1:8765/dashboard"
    try:
        subprocess.Popen(["open", url])
    except Exception:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            pass


def main() -> None:
    bootstrap(verbose="--verbose" in sys.argv)
    register_all()
    duplex = start_duplex(on_final_transcript=lambda t, c: process_utterance(t, c, speak_callback=None))
    set_duplex(duplex)
    start_bridge()
    start_scheduler()
    start_health_monitor()

    # --- JARVIS platform subsystems ---
    start_world_state()
    start_health_narrator()
    start_resilience()
    start_ambient_agent()
    start_safety_monitor()
    start_screen_watcher()
    start_conversation_indexer()
    logger.info("JARVIS platform fully initialized — all subsystems active")

    if _qt_available():
        try:
            sys.exit(_run_gui(duplex))
        except Exception as exc:
            logger.warning("Qt GUI exited unexpectedly: %s — continuing in headless mode", exc)
    else:
        logger.warning("Qt platform unavailable — opening the web console instead")

    _open_console()  # no-op unless launched by the .app (JARVIS_OPEN_UI=1)
    _run_headless()


if __name__ == "__main__":
    main()
