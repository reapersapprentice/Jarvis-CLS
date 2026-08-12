"""Switch or list the active TTS voice profile at runtime."""
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill


class VoiceSelectSkill(BaseSkill):
    name = "voice_select"
    description = (
        "List available voice profiles or switch the active voice. "
        "Args: action ('list' or 'set'), name (profile name when action=set)."
    )
    examples = [
        "List available voices",
        "Switch to the british voice",
        "Use the system voice",
        "What voices can you use",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"action": "list|set", "name": "profile name (for set)"}
    category = "system"
    output_schema = {"required_keys": ["ok"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        from app.audio.voices import registry

        action = str(args.get("action", "list")).lower()
        profiles = registry.list_profiles()
        active = registry.active_profile()
        active_name = active.name if active else None

        if action == "set":
            name = args.get("name")
            if not name:
                return {"ok": False, "error": "name required to set a voice"}
            profile = registry.get_profile(name)
            if profile is None:
                return {
                    "ok": False,
                    "error": f"Unknown voice '{name}'",
                    "available": [p.name for p in profiles],
                }
            if profile.cloned_identity and not profile.consented:
                return {
                    "ok": False,
                    "error": (
                        f"Voice '{name}' imitates '{profile.cloned_identity}' and has no "
                        "recorded consent; refusing to activate."
                    ),
                }
            registry.set_active(name)
            return {"ok": True, "active": name}

        # default: list
        return {
            "ok": True,
            "active": active_name,
            "profiles": [
                {
                    "name": p.name,
                    "backend": p.backend,
                    "cloned": bool(p.cloned_identity),
                    "usable": (not p.cloned_identity) or p.consented,
                }
                for p in profiles
            ],
        }
