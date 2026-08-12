"""Global hotkeys via pynput (e.g. push-to-talk)."""
import logging
import threading

logger = logging.getLogger(__name__)
_listener = None
_callback = None


def register_push_to_talk(callback, key_combination: str = "<ctrl>+<alt>+space") -> None:
    global _listener, _callback
    _callback = callback
    try:
        from pynput import keyboard
        def on_activate():
            if _callback:
                _callback()

        with keyboard.GlobalHotKeys({key_combination: on_activate}) as h:
            h.join()
    except Exception as e:
        logger.warning("Hotkeys not available: %s", e)


def start_hotkey_thread(key_combination: str = "<ctrl>+<alt>+space", callback=None) -> None:
    def run():
        register_push_to_talk(callback, key_combination)
    t = threading.Thread(target=run, daemon=True)
    t.start()
