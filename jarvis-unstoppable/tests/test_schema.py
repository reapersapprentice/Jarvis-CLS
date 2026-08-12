from app.schema import MemoryUpdate, ToolCall, ToolCallPlan


def test_tool_call_plan_valid():
    p = ToolCallPlan(
        intent="time",
        should_speak=True,
        spoken_response="It is 3 PM.",
        tool_calls=[ToolCall(name="time_date", args={})],
        memory_updates=[],
    )
    assert p.intent == "time"
    assert len(p.tool_calls) == 1
    assert p.tool_calls[0].name == "time_date"


def test_tool_call_plan_defaults():
    p = ToolCallPlan()
    assert p.intent == ""
    assert p.should_speak is True
    assert p.tool_calls == []
    assert p.memory_updates == []


def test_memory_update():
    m = MemoryUpdate(key="name", value="JARVIS", kind="fact")
    assert m.key == "name"
    assert m.value == "JARVIS"
