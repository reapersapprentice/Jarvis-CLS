"""Tests for persona system."""
from app.persona import get_persona, get_persona_prompt


def test_get_persona_returns_defaults():
    p = get_persona()
    assert p["name"] == "JARVIS"
    assert p["user_address"] == "Sir"
    assert "professional" in p["tone"]


def test_get_persona_prompt_contains_identity():
    prompt = get_persona_prompt()
    assert "JARVIS" in prompt
    assert "Sir" in prompt
    assert "intelligence" in prompt.lower()


def test_persona_prompt_no_mcu_references():
    prompt = get_persona_prompt()
    for forbidden in ["Tony Stark", "Pepper", "Stark Industries", "Avengers", "Iron Man"]:
        assert forbidden not in prompt, f"Found forbidden reference: {forbidden}"
