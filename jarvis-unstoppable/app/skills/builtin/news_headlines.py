"""News headlines skill — fetches top headlines from free news APIs.

Uses NewsAPI.org (if NEWSAPI_KEY set) or falls back to RSS feeds.
"""
import logging
import os
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)

# Free public RSS feeds as fallback
RSS_FEEDS = {
    "general": "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml",
    "tech": "https://feeds.arstechnica.com/arstechnica/index",
    "science": "https://rss.nytimes.com/services/xml/rss/nyt/Science.xml",
    "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
}


class NewsHeadlinesSkill(BaseSkill):
    name = "news_headlines"
    description = "Fetch top news headlines for your morning briefing"
    examples = [
        "What's in the news?",
        "Top headlines",
        "Any tech news today?",
        "Give me the morning news",
        "World news update",
    ]
    risk_tier = RiskTier.NETWORK
    args_schema = {
        "category": "general|tech|science|business|world",
        "count": "number of headlines (default 5, max 10)",
    }
    category = "perception"
    output_schema = {"required_keys": ["headlines"]}
    cacheable = True
    cache_ttl = 600  # 10 minutes
    async_capable = True

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        category = (args.get("category") or "general").lower()
        count = min(int(args.get("count") or 5), 10)

        # Try NewsAPI first if key is available
        api_key = os.environ.get("NEWSAPI_KEY", "")
        if api_key:
            try:
                return self._fetch_newsapi(api_key, category, count)
            except Exception as e:
                logger.warning("NewsAPI failed: %s — falling back to RSS", e)

        # RSS fallback (always available, no key needed)
        try:
            return self._fetch_rss(category, count)
        except Exception as e:
            return {"error": f"News unavailable: {e}"}

    def _fetch_newsapi(self, api_key: str, category: str, count: int) -> dict:
        cat_map = {"general": "general", "tech": "technology", "science": "science",
                   "business": "business", "world": "general"}
        with httpx.Client(timeout=10.0) as client:
            r = client.get(
                "https://newsapi.org/v2/top-headlines",
                params={"country": "us", "category": cat_map.get(category, "general"),
                        "pageSize": count, "apiKey": api_key},
            )
            r.raise_for_status()
            data = r.json()

        articles = data.get("articles", [])[:count]
        headlines = [
            {
                "title": a.get("title", ""),
                "source": a.get("source", {}).get("name", ""),
                "description": (a.get("description") or "")[:200],
                "url": a.get("url", ""),
            }
            for a in articles
        ]
        return {"headlines": headlines, "category": category, "source": "newsapi", "count": len(headlines)}

    def _fetch_rss(self, category: str, count: int) -> dict:
        feed_url = RSS_FEEDS.get(category, RSS_FEEDS["general"])
        with httpx.Client(timeout=10.0) as client:
            r = client.get(feed_url)
            r.raise_for_status()

        root = ET.fromstring(r.text)
        items = root.findall(".//item")[:count]
        headlines = []
        for item in items:
            title_el = item.find("title")
            desc_el = item.find("description")
            link_el = item.find("link")
            headlines.append({
                "title": title_el.text if title_el is not None else "",
                "source": "RSS",
                "description": (desc_el.text or "")[:200] if desc_el is not None else "",
                "url": link_el.text if link_el is not None else "",
            })
        return {"headlines": headlines, "category": category, "source": "rss", "count": len(headlines)}
