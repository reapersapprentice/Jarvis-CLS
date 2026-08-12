"""HTTP token dependency for capture endpoints (reuses the bridge token)."""
from __future__ import annotations

from fastapi import Header, HTTPException

from app.bridge.auth import validate_token


async def require_token(
    authorization: str = Header(default=""),
    x_jarvis_token: str = Header(default=""),
) -> str:
    """Accept 'Authorization: Bearer <token>', a bare Authorization value, or
    the 'X-Jarvis-Token' header. 401 on missing/invalid token."""
    if authorization.startswith("Bearer "):
        token = authorization[7:]
    else:
        token = authorization or x_jarvis_token
    if not token or not validate_token(token):
        raise HTTPException(status_code=401, detail="invalid_token")
    return token
