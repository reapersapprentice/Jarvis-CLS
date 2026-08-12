"""WebSocket endpoint; token handshake; receive browser context."""
import json
import logging

from app.bridge.auth import validate_token
from app.skills.builtin.browser_context import set_browser_context

logger = logging.getLogger(__name__)


async def ws_handler(websocket):
    try:
        raw = await websocket.receive_text()
        msg = json.loads(raw)
        if msg.get("type") == "auth":
            token = msg.get("token", "")
            if not validate_token(token):
                await websocket.send_text(json.dumps({"type": "auth", "ok": False}))
                return  # closed by the finally block
            await websocket.send_text(json.dumps({"type": "auth", "ok": True}))
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            if msg.get("type") == "context":
                set_browser_context(
                    url=msg.get("url", ""),
                    title=msg.get("title", ""),
                    selected_text=msg.get("selected_text", ""),
                    visible_text=msg.get("visible_text", ""),
                )
            await websocket.send_text(json.dumps({"type": "ack"}))
    except Exception as e:
        logger.warning("WS handler: %s", e)
    finally:
        # Ensure the connection is closed on every exit path (auth denial,
        # malformed input, or client disconnect).
        try:
            await websocket.close()
        except Exception:
            pass
