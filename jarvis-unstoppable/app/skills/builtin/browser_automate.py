"""Browser automation skill (Playwright, network gated, fails closed).

Uses Playwright's synchronous API only when it is installed. Never launches a
browser at import time and never raises on missing dependencies or bad input;
callers receive an error dict instead.
"""
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill

_VALID_ACTIONS = ("get_text", "get_title", "screenshot")


class BrowserAutomateSkill(BaseSkill):
    name = "browser_automate"
    description = "Open a URL headlessly with Playwright and read text/title or screenshot"
    examples = [
        "Get the text of https://example.com",
        "Get the title of a web page",
        "Take a screenshot of a URL",
    ]
    risk_tier = RiskTier.NETWORK
    args_schema = {
        "action": "One of: get_text, get_title, screenshot",
        "url": "URL to open (http/https)",
    }
    category = "browser"
    output_schema = {"required_keys": ["ok"]}
    async_capable = True

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        url = (args.get("url") or "").strip()
        if not url:
            return {"error": "url required"}
        if not url.startswith(("http://", "https://")):
            return {"error": "invalid url"}

        action = (args.get("action") or "get_text").strip()
        if action not in _VALID_ACTIONS:
            return {"error": f"invalid action: {action}"}

        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            return {"error": "playwright not installed", "available": False}

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    if action == "get_title":
                        return {"ok": True, "url": url, "action": action, "title": page.title()}
                    if action == "screenshot":
                        data = page.screenshot()
                        return {
                            "ok": True,
                            "url": url,
                            "action": action,
                            "bytes": len(data),
                        }
                    text = page.inner_text("body")
                    return {
                        "ok": True,
                        "url": url,
                        "action": action,
                        "text": (text or "")[:15000],
                    }
                finally:
                    browser.close()
        except Exception as e:
            return {"error": str(e)}
