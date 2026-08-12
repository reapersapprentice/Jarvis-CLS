from app.skills import get_tool_specs, register_all
from app.skills.builtin.knowledge_search import KnowledgeSearchSkill
from app.skills.builtin.math_eval_safe import MathEvalSafeSkill
from app.skills.builtin.network_status import NetworkStatusSkill
from app.skills.builtin.notes import NotesReadSkill
from app.skills.builtin.settings import SettingsSkill
from app.skills.builtin.summarize import SummarizeSkill
from app.skills.builtin.system_status import SystemStatusSkill
from app.skills.builtin.time_date import TimeDateSkill
from app.skills.builtin.timers import TimersSkill
from app.skills.builtin.unit_convert import UnitConvertSkill


def test_register_all():
    register_all()
    specs = get_tool_specs()
    assert len(specs) >= 20
    names = [s["name"] for s in specs]
    assert "time_date" in names
    assert "notes_read" in names


def test_time_date():
    r = TimeDateSkill().execute({})
    assert "datetime" in r or "time" in r


def test_notes_read_list():
    r = NotesReadSkill().execute({"action": "list"})
    assert "notes" in r


def test_math_eval_safe():
    r = MathEvalSafeSkill().execute({"expression": "2 + 3"})
    assert r.get("result") == 5.0


def test_unit_convert():
    r = UnitConvertSkill().execute({"value": 1, "from_unit": "km", "to_unit": "mi"})
    assert "result" in r
    assert 0.5 < r["result"] < 1.0


def test_system_status():
    r = SystemStatusSkill().execute({})
    assert "system" in r or "machine" in r


def test_network_status():
    r = NetworkStatusSkill().execute({})
    assert "online" in r


def test_summarize():
    r = SummarizeSkill().execute({"text": "Hello world. Short text."})
    assert "summary" in r


def test_timers_list():
    r = TimersSkill().execute({"action": "list"})
    assert "timers" in r


def test_settings_get():
    r = SettingsSkill().execute({"action": "get"})
    assert "network_tools" in r


def test_knowledge_search():
    r = KnowledgeSearchSkill().execute({"query": "test"})
    assert "hits" in r
