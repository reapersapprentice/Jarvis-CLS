"""Local token in config; handshake validation for extension."""
from app.config import get_config


def validate_token(token: str) -> bool:
    return token == get_config().bridge_token


def get_token() -> str:
    return get_config().bridge_token
