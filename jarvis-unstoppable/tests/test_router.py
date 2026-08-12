from app.router import _dict_to_plan, _parse_plan


def test_parse_valid_json():
    raw = '{"intent":"time","should_speak":true,"spoken_response":"It is noon.","tool_calls":[{"name":"time_date","args":{}}],"memory_updates":[]}'
    plan = _parse_plan(raw)
    assert plan.intent == "time"
    assert plan.spoken_response == "It is noon."
    assert len(plan.tool_calls) == 1
    assert plan.tool_calls[0].name == "time_date"


def test_parse_invalid_fallback():
    raw = "not json at all"
    plan = _parse_plan(raw)
    assert plan.intent == "error"
    assert "couldn't" in plan.spoken_response.lower() or "try again" in plan.spoken_response.lower()
    assert plan.tool_calls == []


def test_dict_to_plan():
    data = {
        "intent": "notes",
        "should_speak": True,
        "spoken_response": "Here are your notes.",
        "tool_calls": [{"name": "notes_read", "args": {}}],
        "memory_updates": [{"key": "x", "value": "y", "kind": "fact"}],
    }
    plan = _dict_to_plan(data)
    assert plan.intent == "notes"
    assert len(plan.memory_updates) == 1
    assert plan.memory_updates[0].key == "x"
