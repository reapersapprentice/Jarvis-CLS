from app.constants import RiskTier
from app.skills.base import BaseSkill

_browser_context: dict = {}


def set_browser_context(url: str = "", title: str = "", selected_text: str = "", visible_text: str = "") -> None:
    global _browser_context
    _browser_context = {
        "url": url,
        "title": title,
        "selected_text": selected_text,
        "visible_text": (visible_text or "")[:5000],
    }


def get_browser_context() -> dict:
    return dict(_browser_context)


class BrowserContextSkill(BaseSkill):
    name = "browser_context"
    description = "Get latest browser context: url, title, selection, visible text from extension"
    examples = ["What page am I on?", "What's in the browser?"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {}
    category = "browser"
    cacheable = True
    cache_ttl = 3

    def execute(self, args: dict) -> dict:
        return get_browser_context()
