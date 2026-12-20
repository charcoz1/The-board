"""FastAPI dashboard server with WebSocket live telemetry and REST endpoints."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from config import Settings
from core.event_bus import EventBus
from core.live_desks import LiveDesksService
from core.market_screen import MarketScreenService, build_desk_telemetry
from core.orchestrator import TradingOrchestrator

logger = logging.getLogger("trading_desk.dashboard")
STATIC_DIR = Path(__file__).parent / "static"
NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, must-revalidate",
    "Pragma": "no-cache",
}
REFRESH_SECONDS = 20.0
LIVE_DESKS_REFRESH_SECONDS = 15.0


class NoCacheDashboardMiddleware(BaseHTTPMiddleware):
    """Prevent browsers from serving stale dashboard CSS/JS after a Railway deploy."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith("/static"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response


def _settings_from(orchestrator: TradingOrchestrator | None) -> Settings:
    if orchestrator is not None:
        return orchestrator.settings
    return Settings()


def _decorate_snapshot(service: MarketScreenService, event_bus: EventBus) -> dict[str, Any]:
    snapshot = service.get_snapshot()
    bus_state = event_bus.get_full_state()
    snapshot["desks"] = build_desk_telemetry(snapshot, bus_state)
    snapshot["market_session"] = event_bus.account.market_session
    snapshot["market_open"] = event_bus.account.market_open
    return snapshot


def create_app(event_bus: EventBus, orchestrator: TradingOrchestrator | None = None) -> FastAPI:
    settings = _settings_from(orchestrator)
    market_screen = MarketScreenService(settings)
    live_desks = LiveDesksService(settings)
    event_bus.set_market_screen(_decorate_snapshot(market_screen, event_bus))
    event_bus.set_live_desks(live_desks.get_snapshot())

    async def refresh_market_screen() -> None:
        preferred = None
        pipeline_symbol = (event_bus.active_pipeline or {}).get("symbol")
        if pipeline_symbol:
            market_screen.maybe_follow_pipeline(str(pipeline_symbol))
            preferred = str(pipeline_symbol)
        elif event_bus.tape_symbol:
            preferred = event_bus.tape_symbol
        try:
            await market_screen.refresh(preferred_symbol=preferred)
        except Exception as exc:
            logger.warning("Market screen refresh failed; keeping last snapshot: %s", exc)
        decorated = _decorate_snapshot(market_screen, event_bus)
        event_bus.set_market_screen(decorated)
        try:
            await event_bus.push_market_screen(decorated)
        except Exception:
            pass

    async def refresh_live_desks() -> None:
        try:
            snapshot = await live_desks.refresh(
                bus_state=event_bus.get_full_state(),
                market_snapshot=_decorate_snapshot(market_screen, event_bus),
            )
        except Exception as exc:
            logger.warning("Live desks refresh failed; keeping last snapshot: %s", exc)
            snapshot = live_desks.get_snapshot()
        event_bus.set_live_desks(snapshot)
        try:
            await event_bus.push_live_desks(snapshot)
        except Exception:
            pass

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = asyncio.Event()

        async def loop() -> None:
            # First refresh shortly after boot so screens pick up real quotes quickly.
            try:
                await refresh_market_screen()
            except Exception as exc:
                logger.warning("Initial market screen refresh failed: %s", exc)
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=REFRESH_SECONDS)
                except asyncio.TimeoutError:
                    try:
                        await refresh_market_screen()
                    except Exception as exc:
                        logger.warning("Background market screen refresh failed: %s", exc)

        async def live_loop() -> None:
            try:
                await refresh_live_desks()
            except Exception as exc:
                logger.warning("Initial live desks refresh failed: %s", exc)
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=LIVE_DESKS_REFRESH_SECONDS)
                except asyncio.TimeoutError:
                    try:
                        await refresh_live_desks()
                    except Exception as exc:
                        logger.warning("Background live desks refresh failed: %s", exc)

        task = asyncio.create_task(loop(), name="market_screen_refresher")
        live_task = asyncio.create_task(live_loop(), name="live_desks_refresher")
        app.state.market_screen_task = task
        app.state.live_desks_task = live_task
        try:
            yield
        finally:
            stop.set()
            task.cancel()
            live_task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
            try:
                await live_task
            except (asyncio.CancelledError, Exception):
                pass

    app = FastAPI(
        title="Autonomous 4-Agent Trading Desk",
        version="1.0.0",
        docs_url="/api/docs",
        lifespan=lifespan,
    )
    app.add_middleware(NoCacheDashboardMiddleware)
    app.state.market_screen = market_screen
    app.state.live_desks = live_desks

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
        payload = event_bus.get_full_state()
        payload["market_screen"] = _decorate_snapshot(market_screen, event_bus)
        payload["live_desks"] = live_desks.get_snapshot()
        return JSONResponse(content=payload)

    @app.get("/api/live-desks")
    async def get_live_desks() -> JSONResponse:
        snapshot = live_desks.get_snapshot()
        flags = snapshot.get("source_flags") or {}
        if flags.get("news") in {None, "pending"} or flags.get("chart") in {None, "pending"}:
            try:
                await refresh_live_desks()
            except Exception as exc:
                logger.warning("/api/live-desks refresh error: %s", exc)
            snapshot = live_desks.get_snapshot()
        event_bus.set_live_desks(snapshot)
        return JSONResponse(content=snapshot)

    @app.get("/api/market-screen")
    async def get_market_screen(symbol: str | None = None) -> JSONResponse:
        try:
            if symbol:
                await market_screen.ensure_symbol_bars(symbol)
            elif not market_screen.get_snapshot().get("real_data"):
                await refresh_market_screen()
        except Exception as exc:
            logger.warning("/api/market-screen refresh error: %s", exc)
        decorated = _decorate_snapshot(market_screen, event_bus)
        event_bus.set_market_screen(decorated)
        return JSONResponse(content=decorated)

    @app.post("/api/market-screen/focus")
    async def focus_market_screen(payload: dict[str, Any] | None = None) -> JSONResponse:
        symbol = str((payload or {}).get("symbol") or market_screen.active_symbol)
        try:
            await market_screen.ensure_symbol_bars(symbol)
        except Exception as exc:
            logger.warning("Focus symbol refresh failed for %s: %s", symbol, exc)
            market_screen.set_active_symbol(symbol, lock=True)
        decorated = _decorate_snapshot(market_screen, event_bus)
        event_bus.set_market_screen(decorated)
        await event_bus.push_market_screen(decorated)
        return JSONResponse(content=decorated)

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
            snapshot = event_bus.get_full_state()
            snapshot["market_screen"] = _decorate_snapshot(market_screen, event_bus)
            snapshot["live_desks"] = live_desks.get_snapshot()
            await ws.send_json({"type": "snapshot", "data": snapshot})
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
