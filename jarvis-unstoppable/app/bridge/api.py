"""FastAPI app; health; WebSocket; CORS localhost."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.bridge.ws import ws_handler

logger = logging.getLogger(__name__)


class BridgeState:
    running = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    BridgeState.running = True
    yield
    BridgeState.running = False


def create_app() -> FastAPI:
    app = FastAPI(lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1", "http://localhost"],
        allow_origin_regex=r"chrome-extension://.*",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Capture ingest for on-the-go devices (glasses/watch/phone).
    try:
        from app.bridge.ingest.router import router as ingest_router
        app.include_router(ingest_router)
    except Exception as e:  # pragma: no cover - ingest is optional (e.g. missing dep)
        logger.warning("Capture ingest not mounted: %s", e)

    # Remote control: drive the running assistant from a phone/other client.
    try:
        from app.bridge.remote import router as remote_router
        app.include_router(remote_router)
    except Exception as e:  # pragma: no cover - optional
        logger.warning("Remote control not mounted: %s", e)

    # Live control dashboard (loopback-gated control; open read-only status).
    try:
        from app.bridge.dashboard import install_activity_recorder
        from app.bridge.dashboard import router as dashboard_router
        app.include_router(dashboard_router)
        install_activity_recorder()
    except Exception as e:  # pragma: no cover - optional
        logger.warning("Dashboard not mounted: %s", e)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        await websocket.accept()
        try:
            await ws_handler(websocket)
        except WebSocketDisconnect:
            pass

    return app
