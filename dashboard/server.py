"""FastAPI dashboard server with WebSocket live telemetry and REST endpoints."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from core.event_bus import EventBus
from core.orchestrator import TradingOrchestrator

logger = logging.getLogger("trading_desk.dashboard")
STATIC_DIR = Path(__file__).parent / "static"
NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, must-revalidate",
    "Pragma": "no-cache",
}


class NoCacheDashboardMiddleware(BaseHTTPMiddleware):
    """Prevent browsers from serving stale City HQ CSS/JS after a Railway deploy."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith("/static"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response


def create_app(event_bus: EventBus, orchestrator: TradingOrchestrator | None = None) -> FastAPI:
    app = FastAPI(
        title="Autonomous 4-Agent Trading Desk",
        version="1.0.0",
        docs_url="/api/docs",
    )
    app.add_middleware(NoCacheDashboardMiddleware)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers=NO_CACHE_HEADERS)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": event_bus.mode,
            "kill_switch": event_bus.kill_switch,
            "market_session": event_bus.account.market_session,
        }

    @app.get("/api/state")
    async def get_state() -> JSONResponse:
        return JSONResponse(content=event_bus.get_full_state())

    @app.get("/api/learning")
    async def learning_state() -> JSONResponse:
        return JSONResponse(content=event_bus.get_learning_summary())

    @app.get("/api/departments")
    async def departments() -> JSONResponse:
        return JSONResponse(
            content={
                "earnings": event_bus.get_earnings(),
                "department_health": event_bus.get_department_health(),
                "runtime": dict(event_bus.runtime),
                "learning_summary": event_bus.get_learning_summary(),
            }
        )

    @app.post("/api/kill-switch")
    async def toggle_kill_switch(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        desired = not event_bus.kill_switch
        if payload and "active" in payload:
            desired = bool(payload["active"])
        if orchestrator:
            orchestrator.set_kill_switch(desired)
        else:
            event_bus.kill_switch = desired
        await event_bus.publish("kill_switch", {"active": desired})
        return {"kill_switch": desired}

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        queue = event_bus.subscribe()
        try:
            # Push full initial state snapshot immediately on connect
            await ws.send_json({"type": "snapshot", "data": event_bus.get_full_state()})
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    await ws.send_json(msg)
                except asyncio.TimeoutError:
                    await ws.send_json({"type": "ping"})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            event_bus.unsubscribe(queue)

    return app
