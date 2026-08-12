import ipaddress
import re
import socket
from urllib.parse import urlparse

import httpx

from app.constants import RiskTier
from app.skills.base import BaseSkill


def _host_is_public(host: str) -> bool:
    """True only if every address `host` resolves to is a public, routable IP.

    Blocks SSRF to loopback (127.0.0.1, the bridge itself / Ollama), private LAN
    ranges, link-local (169.254.x — cloud metadata), reserved, multicast, and the
    unspecified address. A bare IP literal is checked directly."""
    try:
        addr = ipaddress.ip_address(host)
        candidates = [addr]
    except ValueError:
        try:
            candidates = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)]
        except (OSError, ValueError):
            return False
    if not candidates:
        return False
    for a in candidates:
        if (a.is_private or a.is_loopback or a.is_link_local or a.is_reserved
                or a.is_multicast or a.is_unspecified):
            return False
    return True


def _safe_url(url: str) -> bool:
    p = urlparse(url)
    host = p.hostname
    return p.scheme in ("http", "https") and host is not None and _host_is_public(host)


class WebReadonlySkill(BaseSkill):
    name = "web_readonly"
    description = "Fetch URL and extract text (read-only, network gated)"
    examples = ["Fetch URL X", "Get content from link"]
    risk_tier = RiskTier.NETWORK
    args_schema = {"url": "URL to fetch"}
    category = "browser"
    output_schema = {"required_keys": ["url", "text", "status"]}
    async_capable = True

    def execute(self, args: dict) -> dict:
        url = (args.get("url") or "").strip()
        if not url:
            return {"error": "url required"}
        if not url.startswith(("http://", "https://")):
            return {"error": "invalid url"}
        if not _safe_url(url):
            return {"error": "url not allowed (private/loopback/internal address)"}
        try:
            # Redirects are followed manually so each hop is re-validated — a public
            # URL that 30x-redirects to an internal address is refused.
            with httpx.Client(timeout=10.0, follow_redirects=False) as client:
                current = url
                for _ in range(5):
                    r = client.get(current)
                    if r.is_redirect and r.headers.get("location"):
                        nxt = str(httpx.URL(current).join(r.headers["location"]))
                        if not _safe_url(nxt):
                            return {"error": "redirect to disallowed address"}
                        current = nxt
                        continue
                    r.raise_for_status()
                    text = r.text
                    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.DOTALL | re.I)
                    text = re.sub(r"<[^>]+>", " ", text)
                    text = re.sub(r"\s+", " ", text).strip()
                    return {"url": current, "text": text[:15000], "status": r.status_code}
                return {"error": "too many redirects"}
        except Exception as e:
            return {"error": str(e)}
