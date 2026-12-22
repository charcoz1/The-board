"""FastAPI dashboard server with WebSocket live telemetry and REST endpoints."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from config import Settings
from core.candles import CandleService, normalize_timeframe
from core.desk_cognition import DeskCognition
from core.event_bus import EventBus
from core.guardrails import PromotionGateError, RiskGuardrailViolation
from core.learning_engine import LearningEngine
from core.live_desks import LiveDesksService
from core.market_screen import MarketScreenService, build_desk_telemetry
from core.meeting_notes import MeetingNoteLog, build_meeting_note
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
    if snapshot["market_session"] == "CLOSED" and bus_state.get("mode") != "DEMO":
        # Outside regular hours these stock prices are the last close, not live quotes: say so.
        snapshot["tickers"] = [
            {**t, "source_badge": "LAST CLOSE", "price_timestamp": "at the close"} if t.get("live") else t
            for t in snapshot.get("tickers") or []
        ]
    snapshot["market_open"] = event_bus.account.market_open
    return snapshot


def create_app(event_bus: EventBus, orchestrator: TradingOrchestrator | None = None) -> FastAPI:
    settings = _settings_from(orchestrator)
    market_screen = MarketScreenService(settings)
    live_desks = LiveDesksService(settings)
    candles = CandleService(settings)
    meeting_notes = MeetingNoteLog()
    learning = orchestrator.learning if orchestrator is not None else LearningEngine(settings)
    cognition = orchestrator.cognition if orchestrator is not None else DeskCognition(settings, db_path=learning.db_path)
    if orchestrator is None and settings.demo_mode:
        try:
            cognition.seed_demo_similar_trades()
        except Exception as exc:
            logger.warning("Demo similar-trade seed skipped: %s", exc)
    event_bus.set_learning_summary(learning.summary())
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
        try:
            cycle = cognition.evaluate_snapshot(
                snapshot,
                ticker=str((snapshot.get("size") or {}).get("symbol") or market_screen.active_symbol or "NVDA"),
                market_snapshot=_decorate_snapshot(market_screen, event_bus),
                allow_llm=False if not (settings.llm_configured or settings.openai_api_key) else None,
            )
            snapshot = cognition.attach_to_snapshot(snapshot, cycle)
        except Exception as exc:
            logger.warning("Desk cognition refresh failed; keeping live desks: %s", exc)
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
    app.state.candles = candles
    app.state.learning = learning
    app.state.cognition = cognition
    app.state.meeting_notes = meeting_notes

    def _sync_learning() -> dict[str, Any]:
        summary = learning.summary()
        event_bus.set_learning_summary(summary)
        return summary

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
        desks = live_desks.get_snapshot()
        if "cognition" not in desks:
            try:
                cycle = cognition.evaluate_snapshot(desks, market_snapshot=payload.get("market_screen") or {}, allow_llm=False)
                desks = cognition.attach_to_snapshot(desks, cycle)
            except Exception as exc:
                logger.warning("/api/state cognition attach failed: %s", exc)
        payload["live_desks"] = desks
        payload["cognition"] = desks.get("cognition") or cognition.last_cycle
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
        if "cognition" not in snapshot:
            try:
                cycle = cognition.evaluate_snapshot(
                    snapshot,
                    market_snapshot=_decorate_snapshot(market_screen, event_bus),
                    allow_llm=False,
                )
                snapshot = cognition.attach_to_snapshot(snapshot, cycle)
            except Exception as exc:
                logger.warning("/api/live-desks cognition attach failed: %s", exc)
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

    @app.get("/api/playbook")
    async def playbook_state() -> JSONResponse:
        """Read-only: social-strategy playbook with this desk's own shadow record."""
        if orchestrator is not None:
            snapshot = orchestrator.playbook.snapshot(live_context=settings.playbook_live_context)
            event_bus.playbook = snapshot
            return JSONResponse(content=snapshot)
        return JSONResponse(content=dict(event_bus.playbook or {}))

    @app.get("/api/quant")
    async def quant_report() -> JSONResponse:
        """Read-only research report: trend, risk parity, formula signals, sizing, volatility, positioning."""
        from core.quant import survivor_sizing

        data = dict(orchestrator.quant_report) if orchestrator is not None else {"status": "not_run", "symbols": []}
        if orchestrator is not None:
            data["sizing"] = survivor_sizing(orchestrator.playbook.mutations())
        return JSONResponse(content=data)

    @app.get("/api/activity")
    async def activity_feed(after: int = 0) -> JSONResponse:
        """Read-only: plain-language lines for everything the bots and desks have done since `after`."""
        from core.activity import ACTIVITY

        ACTIVITY.observe(event_bus, getattr(cognition, "last_cycle", None))
        return JSONResponse(content=ACTIVITY.since(after))

    @app.get("/api/dip")
    async def dip_state() -> JSONResponse:
        """Read-only: the dip desk's rule, today's readings and open positions."""
        dip = getattr(orchestrator, "dip_desk", None) if orchestrator is not None else None
        data = dip.snapshot() if dip is not None else {"enabled": False}
        data["momentum"] = getattr(orchestrator, "momentum_study", None) if orchestrator is not None else None
        desk = getattr(orchestrator, "momentum_desk", None) if orchestrator is not None else None
        data["momentum_desk"] = desk.snapshot() if desk is not None else {"enabled": False}
        return JSONResponse(content=data)

    @app.get("/api/qqq")
    async def qqq_feed() -> JSONResponse:
        """Read-only: real QQQ 5-minute bars and the latest trade, for the separate chart screen."""
        desk = getattr(orchestrator, "momentum_desk", None) if orchestrator is not None else None
        if desk is None or getattr(desk, "data_client", None) is None:
            return JSONResponse(content={"error": "no market data client"}, status_code=503)
        try:
            return JSONResponse(content=await asyncio.to_thread(desk.chart_feed))
        except Exception as exc:
            logger.warning("QQQ chart feed failed: %s", exc)
            return JSONResponse(content={"error": "market data unavailable"}, status_code=503)

    @app.get("/api/night")
    async def night_state() -> JSONResponse:
        """Read-only: night desk status plus live crypto and night-session stock prices."""
        night = getattr(orchestrator, "night_desk", None) if orchestrator is not None else None
        if night is None:
            return JSONResponse(content={"enabled": False, "prices": []})
        def _live() -> dict[str, Any]:
            prices = night.live_prices()
            return {**night.snapshot(), "prices": prices, "charts": night.chart_data(live=True), "corr": night.correlations(), "book": night.order_book(),
                    "max_daily_loss_pct": settings.max_daily_loss_pct}

        return JSONResponse(content=await asyncio.to_thread(_live))

    @app.get("/api/playbook/mutations")
    async def playbook_mutations() -> JSONResponse:
        """Read-only: every tested rule variation with its kept / killed verdict."""
        tracker = orchestrator.playbook if orchestrator is not None else None
        data = (tracker.mutations() if tracker else None) or {"status": "not_run", "candidates": [], "tested": 0}
        hist = (tracker.history() if tracker else None) or {}
        data["engine_trading"] = bool(settings.engine_trading)
        night = getattr(orchestrator, "night_desk", None) if orchestrator is not None else None
        data["night"] = night.snapshot() if night is not None else {"enabled": False}
        data["orders"] = tracker.engine_orders() if tracker else []
        data["study"] = {k: hist.get(k) for k in ("status", "symbols", "symbols_total", "from", "to", "signals")}
        return JSONResponse(content=data)

    @app.post("/api/playbook/history/run")
    async def playbook_history_run() -> JSONResponse:
        """Owner action: re-run the history study now (research only; changes no rule)."""
        if orchestrator is None or settings.demo_mode:
            return JSONResponse(status_code=409, content={"started": False, "reason": "needs the live paper desk"})
        asyncio.create_task(orchestrator.run_history_study(force=True))
        return JSONResponse(content={"started": True})

    @app.get("/api/learning")
    async def learning_state() -> JSONResponse:
        return JSONResponse(content=_sync_learning())

    @app.get("/api/learning/stats")
    async def learning_stats() -> JSONResponse:
        return JSONResponse(content=learning.stats())

    @app.get("/api/learning/journal")
    async def learning_journal(
        setup_name: str | None = None,
        market: str | None = None,
        session: str | None = None,
    ) -> JSONResponse:
        rows = learning.journal_rows(setup_name=setup_name, market=market, session=session)
        return JSONResponse(content={"trades": rows, "count": len(rows)})

    @app.get("/api/learning/journal.csv")
    async def learning_journal_csv() -> Response:
        csv_text = learning.journal.csv_text()
        return Response(
            content=csv_text,
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="trade_journal.csv"',
                "Cache-Control": "no-cache, must-revalidate",
            },
        )

    @app.get("/api/learning/weekly-report")
    async def learning_weekly_report() -> JSONResponse:
        report = learning.latest_weekly_report()
        if report is None:
            report = {
                "ranking_status": "NOT ENOUGH DATA (need 50+ trades)",
                "top_best": [],
                "top_worst": [],
                "proposals": [],
                "pending_proposals": learning.list_proposals("pending_approval"),
                "auto_applied": False,
            }
        return JSONResponse(content=report)

    @app.post("/api/learning/weekly-report/generate")
    async def learning_weekly_generate() -> JSONResponse:
        report = learning.generate_weekly_report()
        _sync_learning()
        await event_bus.push_learning_summary(learning.summary())
        return JSONResponse(content=report)

    @app.get("/api/learning/proposals")
    async def learning_proposals() -> JSONResponse:
        return JSONResponse(content={"proposals": learning.list_proposals()})

    @app.post("/api/learning/proposals/{proposal_id}/approve")
    async def learning_approve(proposal_id: str) -> JSONResponse:
        try:
            result = learning.approve_proposal(proposal_id)
        except RiskGuardrailViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _sync_learning()
        await event_bus.push_learning_summary(learning.summary())
        return JSONResponse(content=result)

    @app.post("/api/learning/proposals/{proposal_id}/reject")
    async def learning_reject(proposal_id: str) -> JSONResponse:
        try:
            result = learning.reject_proposal(proposal_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        _sync_learning()
        return JSONResponse(content=result)

    @app.get("/api/learning/versions")
    async def learning_versions() -> JSONResponse:
        return JSONResponse(
            content={
                "active_version": learning.active_version(),
                "versions": learning.list_versions(),
                "changelog": learning.changelog(),
                "shadow": learning.shadow_progress(),
            }
        )

    @app.post("/api/learning/versions/{version}/promote")
    async def learning_promote(version: str) -> JSONResponse:
        try:
            result = learning.promote_version(version)
        except PromotionGateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if orchestrator:
            learning.apply_active_rules(orchestrator.settings)
        _sync_learning()
        return JSONResponse(content=result)

    @app.post("/api/learning/versions/{version}/rollback")
    async def learning_rollback(version: str) -> JSONResponse:
        try:
            result = learning.rollback_version(version)
        except (PromotionGateError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if orchestrator:
            learning.apply_active_rules(orchestrator.settings)
        _sync_learning()
        return JSONResponse(content=result)

    @app.get("/api/learning/guardrails")
    async def learning_guardrails() -> JSONResponse:
        return JSONResponse(
            content={
                "hard_limits": learning.hard_limits_snapshot(),
                "min_sample_size": 50,
                "drift": learning.evaluate_drift(),
                "locked_rules": learning.active_rules(),
            }
        )

    @app.post("/api/learning/drift/resume")
    async def learning_drift_resume() -> JSONResponse:
        result = learning.resume_from_drift()
        _sync_learning()
        await event_bus.push_learning_summary(learning.summary())
        return JSONResponse(content=result)

    @app.post("/api/learning/owner/risk-limits")
    async def owner_risk_limits(payload: dict[str, Any] | None = None) -> JSONResponse:
        body = payload or {}
        try:
            result = learning.owner_update_risk_limits(
                owner=str(body.get("owner") or ""),
                max_risk_per_trade_pct=body.get("max_risk_per_trade_pct"),
                max_daily_loss_pct=body.get("max_daily_loss_pct"),
                kill_switch=body.get("kill_switch"),
            )
        except RiskGuardrailViolation as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return JSONResponse(content=result)

    @app.post("/api/learning/rules/attempt")
    async def bot_rule_attempt(payload: dict[str, Any] | None = None) -> JSONResponse:
        try:
            learning.attempt_rule_or_risk_change(payload or {}, source="bot")
        except RiskGuardrailViolation as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        raise HTTPException(status_code=403, detail="Bots never change their own rules")

    @app.get("/api/candles")
    async def get_candles(symbol: str | None = None, timeframe: str = "5m") -> JSONResponse:
        try:
            tf = normalize_timeframe(timeframe)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        screen = market_screen.get_snapshot()
        sym = str(symbol or screen.get("active_symbol") or market_screen.active_symbol or "NVDA").strip().upper()
        last_price = None
        for row in screen.get("tickers") or []:
            if str(row.get("symbol") or "").upper() == sym:
                last_price = row.get("price")
                break
        seed = ((screen.get("bars") or {}).get(sym) or [])
        if not seed and str(screen.get("active_symbol") or "").upper() == sym:
            seed = screen.get("active_bars") or []
        try:
            payload = await candles.get_candles(sym, tf, last_price=last_price, seed_bars=seed)
        except Exception as exc:
            logger.warning("/api/candles failed for %s %s: %s", sym, tf, exc)
            payload = await candles.get_candles(sym, tf, last_price=last_price, seed_bars=None)
        return JSONResponse(content=payload)

    @app.get("/api/chart")
    async def get_chart(symbol: str | None = None, timeframe: str = "5m") -> JSONResponse:
        return await get_candles(symbol=symbol, timeframe=timeframe)

    @app.get("/api/charts/{ticker}/{timeframe}.png")
    async def chart_png(ticker: str, timeframe: str) -> Response:
        try:
            tf = normalize_timeframe(timeframe.lower().replace(".png", ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="timeframe must be 1m, 5m, 15m, or 1h") from exc
        bars: list[Any] = []
        try:
            payload = await candles.get_candles(ticker.upper(), tf)
            bars = payload.get("bars") or []
        except Exception as exc:
            logger.warning("Chart candle lookup failed for %s %s: %s", ticker, tf, exc)
        if not bars:
            try:
                await market_screen.ensure_symbol_bars(ticker.upper())
            except Exception as exc:
                logger.warning("Chart symbol refresh failed for %s: %s", ticker, exc)
            try:
                desks = live_desks.get_snapshot()
                screen = market_screen.get_snapshot()
                bars = cognition._bars_for(desks, ticker.upper(), tf, screen)
                if not bars:
                    bars = ((screen.get("bars") or {}).get(ticker.upper()) or [])
                    if not bars and str(screen.get("active_symbol") or "").upper() == ticker.upper():
                        bars = screen.get("active_bars") or []
            except Exception as exc:
                logger.warning("Chart bar lookup failed for %s %s: %s", ticker, tf, exc)
        png = cognition.render_chart(ticker.upper(), tf, bars)
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-cache, must-revalidate"})

    @app.get("/api/learning/lab")
    async def learning_lab() -> JSONResponse:
        payload = learning.dashboard_payload()
        payload.update(cognition.learning_payload())
        return JSONResponse(content=payload)

    @app.get("/api/learning/reflections")
    async def learning_reflections() -> JSONResponse:
        return JSONResponse(
            content={
                "short_term": cognition.reflections.list_short(limit=50),
                "mid_term": cognition.reflections.list_deep(limit=20),
                "latest_deep": cognition.reflections.latest_deep(),
            }
        )

    @app.post("/api/learning/reflections/deep")
    async def learning_reflections_deep() -> JSONResponse:
        stored = cognition.run_deep_reflection()
        return JSONResponse(content=stored)

    @app.get("/api/learning/prompt-optimization")
    async def prompt_optimization_state() -> JSONResponse:
        return JSONResponse(content=cognition.optimizer.comparison())

    @app.post("/api/learning/prompt-optimization/run")
    async def prompt_optimization_run() -> JSONResponse:
        result = cognition.optimizer.generate_candidates()
        result["comparison"] = cognition.optimizer.comparison()
        result["auto_promoted"] = False
        return JSONResponse(content=result)

    @app.post("/api/learning/prompt-optimization/{candidate_id}/promote")
    async def prompt_optimization_promote(candidate_id: str) -> JSONResponse:
        try:
            result = cognition.optimizer.promote(candidate_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return JSONResponse(content=result)

    @app.get("/api/learning/models")
    async def learning_models() -> JSONResponse:
        return JSONResponse(content=cognition.models.dashboard_payload())

    @app.post("/api/learning/models/{seat}")
    async def learning_models_set(seat: str, payload: dict[str, Any] | None = None) -> JSONResponse:
        body = payload or {}
        if seat not in {"cray", "alex", "aj", "aiden", "tim", "elijah"}:
            raise HTTPException(status_code=404, detail="unknown seat")
        result = cognition.models.set_seat(
            seat,
            live_model=body.get("live_model"),
            shadow_model=body.get("shadow_model") if "shadow_model" in body else None,
        )
        return JSONResponse(content=result)

    @app.post("/api/learning/models/{seat}/promote-shadow")
    async def learning_models_promote_shadow(seat: str) -> JSONResponse:
        try:
            result = cognition.models.promote_shadow(seat)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(content=result)

    @app.get("/api/meetings/notes")
    async def get_meeting_notes() -> JSONResponse:
        return JSONResponse(
            content={
                "notes": meeting_notes.list_notes(),
                "auto_applied": False,
                "requires_eli_approval": True,
            }
        )

    @app.post("/api/meetings/notes")
    async def post_meeting_note(payload: dict[str, Any] | None = None) -> JSONResponse:
        body = payload or {}
        weekly = learning.latest_weekly_report() or {}
        note = build_meeting_note(
            live_desks=live_desks.get_snapshot(),
            learning_stats=learning.stats(),
            weekly_report=weekly,
            recent_trades=learning.journal_rows()[:8],
            pending_proposals=learning.list_proposals("pending_approval"),
            shared=body.get("shared") or body.get("speeches"),
            trigger=str(body.get("trigger") or "manual"),
        )
        stored = meeting_notes.append(note)
        return JSONResponse(content=stored)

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
