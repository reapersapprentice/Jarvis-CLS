"""JARVIS persona: professional, anticipatory, concise, technically elite.

Addresses the user by their chosen form of address (default "Sir"). The user
picks it on first run or via ``python -m app.cli set-address``; it can be any
preset or a custom word/name. No fictional character references.
"""
import json
import logging
import os

from app.config import CONFIG_PATH

logger = logging.getLogger(__name__)

# Offered on first run; the user may also type their own (a title or their name).
USER_ADDRESS_PRESETS = [
    "Sir",
    "Ma'am",
    "Commander",
    "Boss",
    "Chief",
    "Captain",
    "Doctor",
]
_DEFAULT_ADDRESS = "Sir"

_DEFAULT_PERSONA = {
    "name": "JARVIS",
    "user_address": _DEFAULT_ADDRESS,
    "tone": "professional, calm, anticipatory, concise, technically elite",
    "style": (
        "British-inflected professional register. "
        "Never sycophantic, never gimmicky, never cartoonish. "
        "Provide direct answers with relevant context. "
        "When uncertain, state so clearly and suggest next steps."
    ),
}


def _load_persona_overrides() -> dict:
    """Load optional persona overrides from ~/.jarvis/config.json key 'persona'."""
    try:
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH) as f:
                data = json.load(f)
            return data.get("persona", {})
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def get_persona() -> dict:
    """Return merged persona dict (defaults + user overrides)."""
    persona = dict(_DEFAULT_PERSONA)
    persona.update(_load_persona_overrides())
    return persona


def user_address() -> str:
    """The form of address the current user chose, resolved at call time.

    Order of precedence: ``JARVIS_USER_ADDRESS`` env var, then the persona
    override in ``~/.jarvis/config.json``, then the default ("Sir"). Resolving
    at call time means a first-run choice takes effect immediately.
    """
    env = os.environ.get("JARVIS_USER_ADDRESS")
    if env and env.strip():
        return env.strip()
    return (get_persona().get("user_address") or _DEFAULT_ADDRESS).strip()


def is_address_configured() -> bool:
    """True if the user has explicitly chosen an address (env or config)."""
    if os.environ.get("JARVIS_USER_ADDRESS"):
        return True
    return bool(_load_persona_overrides().get("user_address"))


def set_user_address(value: str) -> None:
    """Persist the user's chosen form of address to ~/.jarvis/config.json."""
    value = (value or "").strip()
    if not value:
        return
    try:
        data: dict = {}
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH) as f:
                data = json.load(f)
        data.setdefault("persona", {})["user_address"] = value
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_PATH, "w") as f:
            json.dump(data, f, indent=2)
    except (OSError, json.JSONDecodeError) as e:  # pragma: no cover - disk error
        logger.warning("Could not save user address: %s", e)


def choose_user_address_interactive() -> str:
    """First-run chooser: pick a preset or type a custom address. Saves and
    returns the choice. Only meaningful on an interactive terminal."""
    print("\nHow would you like JARVIS to address you?\n")
    for i, opt in enumerate(USER_ADDRESS_PRESETS, 1):
        print(f"  {i}. {opt}")
    print(f"  {len(USER_ADDRESS_PRESETS) + 1}. Something else (type your own — e.g. your name)\n")
    try:
        raw = input("Enter a number, or just type what you'd like to be called: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return user_address()

    choice = user_address()
    if raw.isdigit():
        n = int(raw)
        if 1 <= n <= len(USER_ADDRESS_PRESETS):
            choice = USER_ADDRESS_PRESETS[n - 1]
        elif n == len(USER_ADDRESS_PRESETS) + 1:
            try:
                custom = input("Type your preferred form of address: ").strip()
            except (EOFError, KeyboardInterrupt):
                custom = ""
            if custom:
                choice = custom
    elif raw:
        choice = raw  # they typed a word or name directly

    set_user_address(choice)
    print(f"\nUnderstood. I'll address you as {choice}.\n")
    return choice


def get_persona_prompt() -> str:
    """Return the persona block for injection into the router system prompt."""
    p = get_persona()
    return (
        f"You are {p['name']}, a distributed artificial intelligence command platform.\n"
        f"Address the user as {user_address()}.\n"
        f"Tone: {p['tone']}.\n"
        f"Style: {p['style']}\n"
        f"You are not a chatbot. You are an operational intelligence system.\n"
        f"Be precise. Be useful. Anticipate needs when context permits.\n"
        f"If you speak proactively, keep it short and relevant.\n"
    )
