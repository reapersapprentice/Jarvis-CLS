"""Remote-control endpoints: drive the already-running desktop assistant from a
phone (or any client) on the same token.

`POST /v1/remote/ask` runs a text command through the full brain — planner,
tools, memory — exactly as a spoken utterance would, and returns the reply. The
desktop does not speak; the answer comes back over HTTP. Every side effect
(memory writes, tool dispatch) lands on the computer, so it "picks everything
up". Pair with the capture API (audio/photo/note/location ingest) for the full
phone -> computer loop.

Bound to 127.0.0.1 by default; set JARVIS_BRIDGE_HOST=0.0.0.0 to expose on the
LAN (token still required) or reach it through a tunnel.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.bridge.ingest.auth import require_token

router = APIRouter(prefix="/v1/remote", tags=["remote"])


class AskRequest(BaseModel):
    text: str = Field(max_length=8000)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class AskResponse(BaseModel):
    reply: str


@router.post("/ask", response_model=AskResponse)
def remote_ask(body: AskRequest, _t: str = Depends(require_token)) -> AskResponse:
    from app.pipeline import respond_sync
    return AskResponse(reply=respond_sync(body.text, body.confidence))


@router.get("/state")
def remote_state(_t: str = Depends(require_token)) -> dict[str, Any]:
    """Lightweight status for a remote client: assistant up + best-effort
    world-state snapshot. Never raises on a missing subsystem."""
    out: dict[str, Any] = {"ok": True}
    try:
        from app.world_state import world_state_snapshot
        out["world_state"] = world_state_snapshot()
    except Exception:
        out["world_state"] = {}
    return out
