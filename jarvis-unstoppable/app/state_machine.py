"""Single current state; transitions on VAD, router, TTS, errors; emit events."""
from app.constants import AppState
from app.event_bus import emit_state_change

_current: AppState = AppState.IDLE


def get_state() -> AppState:
    return _current


def set_state(state: AppState) -> None:
    global _current
    if _current != state:
        _current = state
        emit_state_change(state)


def _idle_or_wake() -> AppState:
    """Return the correct idle state depending on wake word config."""
    try:
        from app.config import Config, get_config
        cfg = get_config()
        if not cfg.push_to_talk and Config.wake_word_enabled():
            return AppState.WAKE_LISTENING
    except Exception:
        pass
    return AppState.IDLE


def on_vad_start() -> None:
    set_state(AppState.LISTENING)


def on_vad_end() -> None:
    if _current == AppState.LISTENING:
        set_state(_idle_or_wake())


def on_router_start() -> None:
    set_state(AppState.THINKING)


def on_router_end() -> None:
    set_state(AppState.ACTING)


def on_tts_start() -> None:
    set_state(AppState.SPEAKING)


def on_tts_end() -> None:
    set_state(_idle_or_wake())


def on_error() -> None:
    set_state(AppState.ERROR)


def on_barge_in() -> None:
    set_state(AppState.LISTENING)


def on_wake_listen() -> None:
    """Transition to wake word listening mode."""
    set_state(AppState.WAKE_LISTENING)


def on_wake_detected() -> None:
    """Wake word heard — transition to active listening."""
    set_state(AppState.LISTENING)
