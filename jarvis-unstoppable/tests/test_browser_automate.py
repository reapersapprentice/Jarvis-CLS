"""Tests for the browser_automate skill (no real browser, no network)."""
import builtins

from app.skills.builtin.browser_automate import BrowserAutomateSkill


def test_url_required():
    skill = BrowserAutomateSkill()
    result = skill.execute({"action": "get_text"})
    assert "error" in result
    assert result["error"] == "url required"
    assert "ok" not in result


def test_invalid_url():
    skill = BrowserAutomateSkill()
    result = skill.execute({"action": "get_text", "url": "ftp://example.com"})
    assert "error" in result
    assert result["error"] == "invalid url"
    assert "ok" not in result


def test_invalid_action():
    skill = BrowserAutomateSkill()
    result = skill.execute({"action": "click", "url": "https://example.com"})
    assert "error" in result
    assert "invalid action" in result["error"]
    assert "ok" not in result


def test_playwright_not_installed(monkeypatch):
    """When playwright import fails, fail closed without launching anything."""
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "playwright.sync_api" or name.startswith("playwright"):
            raise ImportError("No module named 'playwright'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    skill = BrowserAutomateSkill()
    result = skill.execute({"action": "get_text", "url": "https://example.com"})
    assert result == {"error": "playwright not installed", "available": False}
    assert "ok" not in result


def test_metadata():
    skill = BrowserAutomateSkill()
    assert skill.name == "browser_automate"
    assert skill.category == "browser"
    assert skill.risk_tier.value == "network"
    spec = skill.to_spec()
    assert spec["name"] == "browser_automate"
    assert spec["risk_tier"] == "network"


def test_get_title_success_mocked(monkeypatch):
    """Success path with a fake Playwright — proves the happy path and cleanup."""
    import sys
    import types

    closed = {"browser": False}

    class _Page:
        def goto(self, *a, **k):
            return None

        def title(self):
            return "Example"

    class _Browser:
        def new_page(self):
            return _Page()

        def close(self):
            closed["browser"] = True

    class _Chromium:
        def launch(self, **k):
            return _Browser()

    class _P:
        chromium = _Chromium()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake = types.ModuleType("playwright.sync_api")
    fake.sync_playwright = lambda: _P()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)

    result = BrowserAutomateSkill().execute({"action": "get_title", "url": "https://example.com"})
    assert result["ok"] is True
    assert result["title"] == "Example"
    assert closed["browser"] is True  # finally: browser.close() ran
