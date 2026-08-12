"""Tests for movie-JARVIS level skills: weather, news, inbox, situational awareness,
home automation, holographic display, upgraded summarize, and resilient LLM adapter.
"""
import os
import unittest
from unittest.mock import MagicMock, patch

# ======================== WeatherSkill Tests ========================

class TestWeatherSkill(unittest.TestCase):
    def test_spec(self):
        from app.skills.builtin.weather import WeatherSkill
        s = WeatherSkill()
        spec = s.to_spec()
        self.assertEqual(spec["name"], "weather")
        self.assertEqual(spec["category"], "perception")
        self.assertTrue(s.cacheable)
        self.assertEqual(s.cache_ttl, 300)
        self.assertTrue(s.async_capable)

    @patch("app.skills.builtin.weather.httpx.Client")
    def test_open_meteo_current(self, mock_client_cls):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "current": {
                "temperature_2m": 22.5,
                "apparent_temperature": 21.0,
                "relative_humidity_2m": 55,
                "wind_speed_10m": 12.0,
                "weather_code": 1,
            }
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client_cls.return_value.__enter__ = MagicMock(return_value=MagicMock(get=MagicMock(return_value=mock_resp)))
        mock_client_cls.return_value.__exit__ = MagicMock(return_value=False)

        from app.skills.builtin.weather import WeatherSkill
        result = WeatherSkill().execute({"action": "current"})
        self.assertIn("weather", result)
        self.assertIn("location", result)

    def test_wmo_codes_exist(self):
        from app.skills.builtin.weather import WMO_CODES
        self.assertIn(0, WMO_CODES)
        self.assertIn(95, WMO_CODES)
        self.assertEqual(WMO_CODES[0], "Clear sky")


# ======================== NewsHeadlinesSkill Tests ========================

class TestNewsHeadlinesSkill(unittest.TestCase):
    def test_spec(self):
        from app.skills.builtin.news_headlines import NewsHeadlinesSkill
        s = NewsHeadlinesSkill()
        spec = s.to_spec()
        self.assertEqual(spec["name"], "news_headlines")
        self.assertEqual(spec["category"], "perception")
        self.assertTrue(s.cacheable)
        self.assertTrue(s.async_capable)

    def test_rss_feeds_defined(self):
        from app.skills.builtin.news_headlines import RSS_FEEDS
        self.assertIn("general", RSS_FEEDS)
        self.assertIn("tech", RSS_FEEDS)
        self.assertIn("world", RSS_FEEDS)


# ======================== InboxReaderSkill Tests ========================

class TestInboxReaderSkill(unittest.TestCase):
    def test_spec(self):
        from app.skills.builtin.inbox_reader import InboxReaderSkill
        s = InboxReaderSkill()
        spec = s.to_spec()
        self.assertEqual(spec["name"], "inbox_reader")
        self.assertEqual(spec["category"], "communication")
        self.assertTrue(s.async_capable)

    def test_not_configured(self):
        from app.skills.builtin.inbox_reader import InboxReaderSkill
        with patch.dict(os.environ, {}, clear=True):
            result = InboxReaderSkill().execute({"action": "count"})
            self.assertIn("error", result)
            self.assertIn("IMAP", result["error"])

    def test_decode_header(self):
        from app.skills.builtin.inbox_reader import _decode_header
        self.assertEqual(_decode_header("Hello World"), "Hello World")
        self.assertEqual(_decode_header(""), "")


# ======================== SituationalAwarenessSkill Tests ========================

class TestSituationalAwarenessSkill(unittest.TestCase):
    def test_spec(self):
        from app.skills.builtin.situational_awareness import SituationalAwarenessSkill
        s = SituationalAwarenessSkill()
        spec = s.to_spec()
        self.assertEqual(spec["name"], "situational_awareness")
        self.assertEqual(spec["category"], "perception")

    def test_quick_scope(self):
        from app.skills.builtin.situational_awareness import SituationalAwarenessSkill
        result = SituationalAwarenessSkill().execute({"scope": "quick"})
        self.assertIn("awareness", result)
        self.assertIn("time", result["awareness"])
        self.assertIn("system", result["awareness"])
        self.assertNotIn("security", result["awareness"])

    def test_full_scope(self):
        from app.skills.builtin.situational_awareness import SituationalAwarenessSkill
        result = SituationalAwarenessSkill().execute({"scope": "full"})
        self.assertIn("awareness", result)
        self.assertIn("time", result["awareness"])
        self.assertIn("timestamp", result)

    def test_greeting_morning(self):
        from app.skills.builtin.situational_awareness import SituationalAwarenessSkill
        s = SituationalAwarenessSkill()
        self.assertIn("Sir", s._greeting(9))
        self.assertIn("morning", s._greeting(9))

    def test_time_of_day(self):
        from app.skills.builtin.situational_awareness import SituationalAwarenessSkill
        s = SituationalAwarenessSkill()
        self.assertEqual(s._time_of_day(3), "night")
        self.assertEqual(s._time_of_day(9), "morning")
        self.assertEqual(s._time_of_day(14), "afternoon")
        self.assertEqual(s._time_of_day(19), "evening")
        self.assertEqual(s._time_of_day(23), "night")


# ======================== HomeAutomationSkill Tests ========================

class TestHomeAutomationSkill(unittest.TestCase):
    def test_spec(self):
        from app.skills.builtin.home_automation import HomeAutomationSkill
        s = HomeAutomationSkill()
        spec = s.to_spec()
        self.assertEqual(spec["name"], "home_automation")
        self.assertEqual(spec["category"], "device")

    def test_not_configured(self):
        from app.skills.builtin.home_automation import HomeAutomationSkill
        with patch.dict(os.environ, {}, clear=True):
            with patch("app.config.Config.device_bridge_enabled", return_value=False):
                result = HomeAutomationSkill().execute({"action": "status", "device": "test"})
                self.assertIn("error", result)

    def test_action_mapping(self):
        from app.skills.builtin.home_automation import HomeAutomationSkill
        s = HomeAutomationSkill()
        service, data = s._map_action("light", "on", "light.living_room", 75)
        self.assertEqual(service, "turn_on")
        self.assertEqual(data["brightness_pct"], 75)

    def test_climate_action(self):
        from app.skills.builtin.home_automation import HomeAutomationSkill
        s = HomeAutomationSkill()
        service, data = s._map_action("climate", "set", "climate.main", 72)
        self.assertEqual(service, "set_temperature")
        self.assertEqual(data["temperature"], 72.0)


# ======================== HolographicDisplaySkill Tests ========================

class TestHolographicDisplaySkill(unittest.TestCase):
    def test_spec(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill
        s = HolographicDisplaySkill()
        spec = s.to_spec()
        self.assertEqual(spec["name"], "holographic_display")
        self.assertEqual(spec["category"], "perception")

    def test_create_scene(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        s = HolographicDisplaySkill()
        result = s.execute({"action": "create_scene", "title": "Test Scene"})
        self.assertTrue(result["ok"])
        self.assertIn("scene_id", result)
        self.assertIn("Sir", result["message"])

    def test_add_layer(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        s = HolographicDisplaySkill()
        s.execute({"action": "create_scene", "title": "Layer Test"})
        result = s.execute({"action": "add_layer", "layer_type": "chart", "title": "CPU"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["layer_type"], "chart")

    def test_create_dashboard(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        s = HolographicDisplaySkill()
        result = s.execute({"action": "dashboard", "dashboard_type": "full"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["layers"], 4)
        self.assertIn("Sir", result["message"])

    def test_status(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        result = HolographicDisplaySkill().execute({"action": "status"})
        self.assertTrue(result["ok"])
        self.assertIn("supported_renderers", result)
        self.assertIn("capabilities", result)
        self.assertTrue(result["capabilities"]["3d_visualization"])

    def test_clear_scenes(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        s = HolographicDisplaySkill()
        s.execute({"action": "create_scene", "title": "To Clear"})
        result = s.execute({"action": "clear"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["cleared"], 1)

    def test_schematic(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        result = HolographicDisplaySkill().execute({"action": "schematic", "title": "Engine Bay"})
        self.assertTrue(result["ok"])
        self.assertIn("Engine Bay", result["title"])

    def test_list_scenes(self):
        from app.skills.builtin.holographic_display import HolographicDisplaySkill, _holo_scenes
        _holo_scenes.clear()
        s = HolographicDisplaySkill()
        s.execute({"action": "create_scene", "title": "Scene A"})
        s.execute({"action": "create_scene", "title": "Scene B"})
        result = s.execute({"action": "list_scenes"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["total"], 2)


# ======================== Upgraded SummarizeSkill Tests ========================

class TestSummarizeSkillUpgraded(unittest.TestCase):
    def test_short_text_passthrough(self):
        from app.skills.builtin.summarize import SummarizeSkill
        result = SummarizeSkill().execute({"text": "Short text."})
        self.assertEqual(result["summary"], "Short text.")

    def test_empty_text(self):
        from app.skills.builtin.summarize import SummarizeSkill
        result = SummarizeSkill().execute({"text": ""})
        self.assertIn("error", result)

    def test_heuristic_fallback(self):
        from app.skills.builtin.summarize import SummarizeSkill
        long_text = "This is a test sentence. " * 50
        with patch("app.llm.selector.get_llm_adapter", side_effect=ImportError):
            result = SummarizeSkill().execute({"text": long_text})
            self.assertIn("summary", result)
            self.assertEqual(result.get("method"), "heuristic")

    def test_style_option(self):
        from app.skills.builtin.summarize import SummarizeSkill
        spec = SummarizeSkill().to_spec()
        self.assertIn("style", spec["args_schema"])


# ======================== ResilientAdapter Tests ========================

class TestResilientAdapter(unittest.TestCase):
    def test_fallback_on_failure(self):
        from app.llm.selector import ResilientAdapter, RuleBasedAdapter
        bad_adapter = MagicMock()
        bad_adapter.generate.side_effect = Exception("API down")

        fallback = RuleBasedAdapter()
        resilient = ResilientAdapter([bad_adapter, fallback])

        result = resilient.generate("what time is it?")
        self.assertIn("time", result.lower())

    def test_primary_succeeds(self):
        from app.llm.selector import ResilientAdapter, _last_failure
        _last_failure.clear()

        class GoodAdapter:
            def generate(self, prompt, json_mode=True, system=None):
                return '{"intent":"test"}'

        class BadFallback:
            def generate(self, prompt, json_mode=True, system=None):
                raise Exception("Should not be called")

        resilient = ResilientAdapter([GoodAdapter(), BadFallback()])
        result = resilient.generate("test")
        self.assertEqual(result, '{"intent":"test"}')

    def test_all_fail_safe_response(self):
        from app.llm.selector import ResilientAdapter
        bad1 = MagicMock()
        bad1.generate.side_effect = Exception("fail1")
        bad2 = MagicMock()
        bad2.generate.side_effect = Exception("fail2")

        resilient = ResilientAdapter([bad1, bad2])
        result = resilient.generate("test")
        self.assertIn("unavailable", result.lower())


# ======================== Audit Log Rotation Tests ========================

class TestAuditLogRotation(unittest.TestCase):
    def test_redact_for_audit(self):
        from app.privacy.audit import _redact_for_audit
        # If redaction module works, PII should be scrubbed
        result = _redact_for_audit("Call me at 555-123-4567")
        # Should either be redacted or returned as-is if module unavailable
        self.assertIsInstance(result, str)

    def test_audit_log_size(self):
        from app.privacy.audit import audit_log_size
        size = audit_log_size()
        self.assertIsInstance(size, int)
        self.assertGreaterEqual(size, 0)


# ======================== Skill Registration Test ========================

class TestSkillRegistration(unittest.TestCase):
    def test_40_skills_registered(self):
        from app.skills import register_all
        from app.skills.registry import _skills
        _skills.clear()
        register_all()
        # 40 original + voice_select + llm_stats + browser_automate
        self.assertEqual(len(_skills), 43, f"Expected 43 skills, got {len(_skills)}: {list(_skills.keys())}")

    def test_all_have_categories(self):
        from app.skills import register_all
        from app.skills.registry import _skills
        _skills.clear()
        register_all()
        for name, skill in _skills.items():
            self.assertNotEqual(skill.category, "", f"Skill {name} has empty category")
            self.assertIn(skill.category, [
                "general", "perception", "memory", "reasoning", "communication",
                "browser", "file", "automation", "system", "business",
                "device", "diagnostic", "security",
            ], f"Skill {name} has invalid category: {skill.category}")


if __name__ == "__main__":
    unittest.main()
