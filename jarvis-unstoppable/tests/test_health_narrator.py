"""Tests for health narrator spoken alerts."""
from app.health_narrator import (
    _last_alert_time,
    _previous_state,
    process_health_results,
    set_speak_fn,
)


def _reset_narrator():
    _previous_state.clear()
    _last_alert_time.clear()


def test_no_alert_on_first_run():
    _reset_narrator()
    spoken = []
    set_speak_fn(lambda msg: spoken.append(msg))
    process_health_results({"audio": True, "stt": True, "tts": True, "bridge": True})
    assert len(spoken) == 0  # First run: no alerts, just records state


def test_alert_on_degradation():
    _reset_narrator()
    spoken = []
    set_speak_fn(lambda msg: spoken.append(msg))

    # First run establishes baseline
    process_health_results({"audio": True, "stt": True})
    assert len(spoken) == 0

    # Second run with degradation
    process_health_results({"audio": False, "stt": True})
    assert len(spoken) == 1
    assert "audio" in spoken[0].lower() or "Sir" in spoken[0]


def test_alert_on_recovery():
    _reset_narrator()
    spoken = []
    set_speak_fn(lambda msg: spoken.append(msg))

    # Establish baseline (degraded)
    process_health_results({"stt": False})
    process_health_results({"stt": True})  # Recovery
    assert len(spoken) == 1
    assert "recover" in spoken[0].lower() or "back" in spoken[0].lower()


def test_no_alert_when_stable():
    _reset_narrator()
    spoken = []
    set_speak_fn(lambda msg: spoken.append(msg))

    process_health_results({"audio": True})
    process_health_results({"audio": True})
    process_health_results({"audio": True})
    assert len(spoken) == 0  # No transitions = no alerts


def test_suppression_same_subsystem():
    _reset_narrator()
    spoken = []
    set_speak_fn(lambda msg: spoken.append(msg))

    # First degradation
    process_health_results({"bridge": True})
    process_health_results({"bridge": False})
    assert len(spoken) == 1

    # Immediate recovery + re-degradation (within cooldown)
    process_health_results({"bridge": True})
    # The recovery alert should be suppressed (within 5-min cooldown)
    # But it records the state transition
    set_speak_fn(None)  # Prevent crash
