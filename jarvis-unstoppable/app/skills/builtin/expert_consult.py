"""Expert consultation skill — routes queries to domain-specific expert profiles."""
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill


class ExpertConsultSkill(BaseSkill):
    name = "expert_consult"
    description = "Consult a domain expert for specialized technical guidance"
    examples = [
        "I need cybersecurity advice",
        "Help me with this mechanical design",
        "Consult the electrical engineering expert",
        "Get an expert opinion on this architecture",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "action": "consult|list_domains|detect",
        "query": "the question or topic to consult on",
        "domain": "optional explicit domain override (e.g. 'cybersecurity')",
    }
    category = "reasoning"

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        action = (args.get("action") or "consult").lower()

        if action == "list_domains":
            return self._list_domains()
        elif action == "detect":
            return self._detect(args)
        elif action == "consult":
            return self._consult(args)
        return {"error": "action must be consult|list_domains|detect"}

    def _list_domains(self) -> dict[str, Any]:
        try:
            from app.expert.profiles import ALL_PROFILES
            domains = [
                {
                    "id": d.name,
                    "display_name": d.display_name,
                    "description": d.description,
                }
                for d in ALL_PROFILES
            ]
            return {"ok": True, "domains": domains, "count": len(domains)}
        except Exception as e:
            return {"error": f"Expert profiles unavailable: {e}"}

    def _detect(self, args: dict[str, Any]) -> dict[str, Any]:
        query = (args.get("query") or "").strip()
        if not query:
            return {"error": "Missing 'query'"}
        try:
            from app.expert.router import detect_domains
            profiles = detect_domains(query)
            return {
                "ok": True,
                "detected_domains": [
                    {"id": p.name, "display_name": p.display_name, "confidence_hint": "keyword match"}
                    for p in profiles
                ],
            }
        except Exception as e:
            return {"error": f"Domain detection failed: {e}"}

    def _consult(self, args: dict[str, Any]) -> dict[str, Any]:
        query = (args.get("query") or "").strip()
        if not query:
            return {"error": "Missing 'query'"}

        try:
            from app.expert.profiles import ALL_PROFILES
            from app.expert.router import detect_domains, enhance_prompt

            # Explicit domain override
            domain_override = (args.get("domain") or "").strip().lower()
            if domain_override:
                profiles = [d for d in ALL_PROFILES if d.name == domain_override]
                if not profiles:
                    return {"error": f"Unknown domain: {domain_override}. Use list_domains to see available domains."}
            else:
                profiles = detect_domains(query)

            if not profiles:
                return {
                    "ok": True,
                    "domains": [],
                    "guidance": "No specific domain detected. Using general knowledge.",
                    "enhanced_prompt": None,
                }

            # Build enhanced system guidance
            enhanced = enhance_prompt(profiles, "")
            domain_names = [p.display_name for p in profiles]

            return {
                "ok": True,
                "domains": domain_names,
                "guidance": enhanced,
                "query": query,
            }
        except Exception as e:
            return {"error": f"Expert consultation failed: {e}"}
