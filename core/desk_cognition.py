"""Six-desk cognition loop: features, charts, strict JSON, reflections, memory, shadow tests.

This layer interprets markets for Cray/Alex/AJ/Aiden/Tim/Elijah. It never changes
paper-mode trade frequency, 1%/3% rails, closed-market gating, or the kill switch.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from config import Settings
from core.agent_schemas import DESK_TO_SEAT, SEATS, validate_or_retry_agent_output
from core.chart_renderer import png_data_url, render_chart_png
from core.features import bars_from_any, compute_features, format_feature_block
from core.llm_runtime import call_chat_model
from core.model_router import ModelRouter
from core.prompt_optimizer import PromptOptimizer
from core.prompt_registry import PromptRegistry
from core.reflections import ReflectionStore, deep_reflect_day, quick_reflect_trade
from core.similarity import find_similar_trades
from core.sqlite_store import journal_db_path
from core.trade_journal import TradeJournal, map_setup_name

logger = logging.getLogger("trading_desk.cognition")


def _f(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class DeskCognition:
    def __init__(self, settings: Settings, db_path: str | None = None) -> None:
        self.settings = settings
        self.db_path = str(journal_db_path(settings, db_path))
        self.prompts = PromptRegistry(self.db_path)
        self.reflections = ReflectionStore(self.db_path)
        self.models = ModelRouter(settings, self.db_path)
        self.optimizer = PromptOptimizer(settings, self.db_path, self.prompts)
        self.journal = TradeJournal(self.db_path)
        self.agent_states: dict[str, dict[str, Any]] = {
            seat: {"status": "IDLE", "error": None, "output": None} for seat in SEATS
        }
        self.last_cycle: dict[str, Any] = {}
        self.chart_cache: dict[tuple[str, str], bytes] = {}
        self.last_outputs: dict[str, Any] = {}
        self._last_eod_date: str | None = None
        self._activity: list[str] = []

    def prompt_versions(self) -> dict[str, str]:
        return self.prompts.active_versions()

    def render_chart(self, ticker: str, timeframe: str, bars: list[dict[str, Any]] | None = None) -> bytes:
        key = (ticker.upper(), timeframe)
        if bars is None:
            cached = self.chart_cache.get(key)
            if cached:
                return cached
            bars = []
        png = render_chart_png(bars or [], ticker=ticker, timeframe=timeframe)
        self.chart_cache[key] = png
        return png

    def _bars_for(
        self,
        snapshot: dict[str, Any],
        ticker: str,
        timeframe: str,
        market_snapshot: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        chart = snapshot.get("chart") or {}
        monitors = list(chart.get("monitors") or []) + list(chart.get("cycle") or [])
        if chart.get("candidate"):
            monitors = [chart.get("candidate")] + monitors
        want = ticker.upper()
        aliases = {want}
        if want in {"NQ", "QQQ"}:
            aliases.update({"NQ", "NQ=F", "QQQ"})
        if want in {"BTC", "BTC-USD"}:
            aliases.update({"BTC", "BTC-USD"})
        for mon in monitors:
            symbol = str(mon.get("symbol") or "").upper()
            if symbol in aliases and str(mon.get("interval") or "") == timeframe and mon.get("bars"):
                return bars_from_any(mon.get("bars"))
        for mon in monitors:
            symbol = str(mon.get("symbol") or "").upper()
            if symbol in aliases and mon.get("bars"):
                return bars_from_any(mon.get("bars"))
        market_snapshot = market_snapshot or {}
        bars_map = market_snapshot.get("bars") or snapshot.get("market_bars") or {}
        if bars_map.get(want):
            return bars_from_any(bars_map.get(want))
        if str(market_snapshot.get("active_symbol") or "").upper() == want and market_snapshot.get("active_bars"):
            return bars_from_any(market_snapshot.get("active_bars"))
        return []

    def _minutes_to_news(self, news: dict[str, Any]) -> int | None:
        headlines = news.get("headlines") or []
        if not headlines:
            return None
        published = headlines[0].get("published") or headlines[0].get("age_minutes")
        if isinstance(published, (int, float)):
            return int(published)
        return None

    def fallback_output(self, seat: str, ctx: dict[str, Any]) -> dict[str, Any]:
        ticker = str(ctx.get("ticker") or "NVDA")
        features = ctx.get("features") or {}
        news = ctx.get("news") or {}
        social = ctx.get("social") or {}
        size = ctx.get("size") or {}
        vet = ctx.get("vet") or {}
        headline = ((news.get("headlines") or [{}])[0] or {}).get("title") or f"{ticker} tape quiet"
        sent_rows = news.get("sentiment") or []
        news_sent = 0
        for row in sent_rows:
            if str(row.get("symbol") or "").upper() == ticker.upper():
                news_sent = int(row.get("score") or 0)
                break
        mention = 1.0
        social_sent = 0
        for row in social.get("mentions") or []:
            if str(row.get("symbol") or "").upper() == ticker.upper():
                mention = float(row.get("spike") or 1.0)
                social_sent = int(max(-100, min(100, (mention - 1.0) * 40)))
                break
        trend = str(features.get("trend_5m") or "CHOP")
        last = _f(features.get("last") or size.get("entry") or 0.0)
        atr = _f(features.get("atr_14") or size.get("atr") or 1.0)
        support = _f(features.get("support") or last - atr)
        resistance = _f(features.get("resistance") or last + atr)
        direction = "long" if trend == "UP" else ("short" if trend == "DOWN" else "neutral")
        if seat == "cray":
            impact = "high" if abs(news_sent) >= 40 else ("med" if abs(news_sent) >= 15 else "low")
            return {
                "ticker": ticker,
                "headline": str(headline)[:400],
                "sentiment": int(max(-100, min(100, news_sent))),
                "impact": impact,
                "time_sensitive": bool(features.get("minutes_to_next_news") is not None and int(features.get("minutes_to_next_news") or 999) <= 60),
                "reason": f"Headline read against features: {features.get('feature_block')}",
            }
        if seat == "alex":
            bias = "bullish" if social_sent > 10 else ("bearish" if social_sent < -10 else "neutral")
            return {
                "ticker": ticker,
                "sentiment": int(max(-100, min(100, social_sent))),
                "mention_spike": round(mention, 2),
                "crowd_bias": bias,
                "reason": f"Mention spike {mention:.2f}x with {bias} crowd bias.",
            }
        if seat == "aj":
            entry = last or 1.0
            stop = support if direction != "short" else resistance
            target = resistance if direction != "short" else support
            if direction == "short":
                stop = max(stop, entry + max(atr, 0.01))
                target = min(target, entry - max(atr, 0.01))
            elif direction == "long":
                stop = min(stop, entry - max(atr * 0.5, 0.01))
                target = max(target, entry + max(atr, 0.01))
            what = (
                f"{ticker} {trend} on 5m, price vs VWAP {features.get('price_vs_vwap_pct')}%, "
                f"support {support:.2f} resistance {resistance:.2f}, RSI {features.get('rsi_14')}"
            )
            return {
                "ticker": ticker,
                "timeframe": "5m",
                "setup": "VWAP_RECLAIM" if abs(_f(features.get("price_vs_vwap_pct"))) <= 0.5 else "VOLUME_SURGE_BREAKOUT",
                "direction": direction,
                "entry": round(entry, 4),
                "stop": round(stop if stop > 0 else entry * 0.98, 4),
                "target": round(target if target > 0 else entry * 1.02, 4),
                "confidence": 62 if direction != "neutral" else 40,
                "what_i_see": what[:280],
            }
        if seat == "aiden":
            risk_pct = min(1.0, _f(size.get("risk_dollars"), 1000.0) / max(_f(size.get("balance"), 100000.0), 1.0) * 100.0)
            meter = ((size.get("risk_meter") or {}).get("color")) or "green"
            return {
                "ticker": ticker,
                "size": _f(size.get("size") or size.get("shares") or 0.0),
                "risk_dollars": _f(size.get("risk_dollars"), 0.0),
                "risk_pct": round(risk_pct, 3),
                "stop_distance": _f(size.get("stop_dist") or atr, 0.0),
                "rr_ratio": _f(size.get("risk_reward"), 0.0),
                "risk_status": meter if meter in {"green", "yellow", "red"} else "green",
                "reason": "Deterministic 1% risk sizing from ATR; LLM does not size shares.",
            }
        if seat == "tim":
            passed = int(vet.get("pass_count") or 0)
            total = int(vet.get("total") or 6)
            verdict = "approve" if str(vet.get("verdict") or "").upper() == "APPROVE" else "reject"
            return {
                "ticker": ticker,
                "verdict": verdict,
                "vet_score": int(round(passed / max(total, 1) * 100)),
                "checks_passed": passed,
                "checks_total": max(total, 1),
                "reason": str(vet.get("summary") or "Checklist review with similar-trade context."),
            }
        decision = "hold"
        chief = ctx.get("chief") or {}
        ticket = chief.get("ticket") or {}
        if str(ticket.get("status") or "").startswith("CLOSED"):
            decision = "hold"
        elif str(ticket.get("side") or "").upper() == "BUY":
            decision = "buy"
        elif str(ticket.get("side") or "").upper() == "SELL":
            decision = "sell"
        return {
            "decision": decision,
            "ticker": ticker,
            "size": _f(size.get("size") or ticket.get("qty") or 0.0),
            "entry": _f(ticket.get("entry") or size.get("entry") or last or 0.0),
            "stop": _f(ticket.get("stop") or size.get("stop") or 0.0),
            "target": _f(ticket.get("target") or size.get("target") or 0.0),
            "confidence": int(ticket.get("confidence") or 50),
            "main_reason": str(chief.get("summary") or "Chief reviewing similar past trades and desk votes."),
            "main_risk": "Paper-mode rails: 1% risk, 3% daily loss, closed-market gate, kill switch.",
        }

    def _invoke_seat(
        self,
        seat: str,
        prompt: str,
        ctx: dict[str, Any],
        *,
        image_data_url: str | None = None,
        model: str | None = None,
        allow_llm: bool = True,
    ) -> tuple[Any, float, bool]:
        started = datetime.now(timezone.utc)
        seat_cfg = self.models.get_seat(seat)
        chosen = model or str(seat_cfg.get("live_model") or self.settings.llm_model)
        fallback = self.fallback_output(seat, ctx)
        if not allow_llm:
            return fallback, 0.0, False
        result = call_chat_model(
            self.settings,
            model=chosen,
            prompt=prompt,
            image_data_url=image_data_url if seat == "aj" else None,
        )
        latency = float(result.get("latency_ms") or 0.0)
        if result.get("ok") and result.get("text"):
            return result["text"], latency, True
        _ = started
        return fallback, latency, False

    def evaluate_snapshot(
        self,
        snapshot: dict[str, Any],
        *,
        ticker: str | None = None,
        market_snapshot: dict[str, Any] | None = None,
        allow_llm: bool | None = None,
        force_raw: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        market_snapshot = market_snapshot or {}
        ticker = str(
            ticker
            or (snapshot.get("size") or {}).get("symbol")
            or market_snapshot.get("active_symbol")
            or "NVDA"
        ).upper()
        news = snapshot.get("news") or {}
        social = snapshot.get("social") or {}
        bars_5m = self._bars_for(snapshot, ticker, "5m", market_snapshot)
        bars_15m = self._bars_for(snapshot, ticker, "15m", market_snapshot) or bars_5m
        bars_1m = self._bars_for(snapshot, ticker, "1m", market_snapshot) or bars_5m
        if not bars_5m and str(market_snapshot.get("active_symbol") or "").upper() == ticker:
            bars_5m = bars_from_any(market_snapshot.get("active_bars"))
            bars_15m = bars_15m or bars_5m
            bars_1m = bars_1m or bars_5m
        bars_1h = bars_15m
        features = compute_features(
            bars_5m,
            bars_5m=bars_5m,
            bars_15m=bars_15m,
            bars_1h=bars_1h,
            minutes_to_next_news=self._minutes_to_news(news),
            ticker=ticker,
        )
        charts = {}
        for tf, series in (("1m", bars_1m), ("5m", bars_5m), ("15m", bars_15m)):
            png = self.render_chart(ticker, tf, series)
            charts[tf] = {
                "url": f"/api/charts/{ticker}/{tf}.png",
                "bytes": len(png),
                "data_url": png_data_url(png),
            }
        setup_name = "VOLUME_SURGE_BREAKOUT"
        try:
            setup_name = map_setup_name(
                "VOLUME_SURGE_BREAKOUT",
                rvol=float(features.get("volume_vs_20bar_avg") or 0.0),
                vwap_deviation_pct=float(features.get("price_vs_vwap_pct") or 0.0),
            )
        except Exception:
            setup_name = "VOLUME_SURGE_BREAKOUT"
        similar = find_similar_trades(
            {
                "ticker": ticker,
                "setup_name": setup_name,
                "trend_direction": str(features.get("trend_5m") or "CHOP").lower(),
                "trend_5m": features.get("trend_5m"),
                "volume_vs_avg": features.get("volume_vs_20bar_avg"),
                "volume_vs_20bar_avg": features.get("volume_vs_20bar_avg"),
                "atr_14": features.get("atr_14"),
                "last": features.get("last"),
                "session": features.get("session"),
            },
            self.journal.list_trades(closed_only=True, include_shadow=False),
            limit=5,
        )
        from core.llm_runtime import resolved_openai_key

        keyed = bool(resolved_openai_key(self.settings) or self.settings.llm_configured)
        use_llm = keyed if allow_llm is None else bool(allow_llm)
        outputs: dict[str, Any] = {}
        prompts_used: dict[str, Any] = {}
        for seat in SEATS:
            reflections = self.reflections.recent_for_agent(seat, limit=4)
            if seat == "elijah":
                deep = self.reflections.latest_deep()
                if deep:
                    reflections = [{"agent": "elijah", "was_correct": True, "note": deep.get("summary")}] + reflections
            built = self.prompts.build_prompt(
                seat,
                feature_block=str(features.get("feature_block") or format_feature_block(features)),
                news=news,
                social=social,
                reflections=reflections,
                similar=similar if seat in {"tim", "elijah"} else None,
                extras={"ticker": ticker, "setup_name": setup_name},
            )
            prompts_used[seat] = {"version": built["version"], "fixed": built["fixed"], "live": built["live"]}
            ctx = {
                "ticker": ticker,
                "features": features,
                "news": news,
                "social": social,
                "size": snapshot.get("size") or {},
                "vet": snapshot.get("vet") or {},
                "chief": snapshot.get("chief") or {},
            }
            image = charts.get("5m", {}).get("data_url") if seat == "aj" else None
            raw = None
            if force_raw and seat in force_raw:
                raw = force_raw[seat]
            else:
                raw, latency, used_llm = self._invoke_seat(seat, built["combined"], ctx, image_data_url=image, allow_llm=use_llm)
                self.models.record_call(
                    seat=seat,
                    model=str(self.models.get_seat(seat).get("live_model")),
                    role="live",
                    schema_ok=True,
                    latency_ms=latency,
                )
                _ = used_llm

            def _retry(error_prompt: str, seat_name: str = seat, context: dict[str, Any] = ctx, built_prompt: str = built["combined"], img: str | None = image) -> Any:
                retry_raw, _, _ = self._invoke_seat(
                    seat_name,
                    built_prompt + "\n" + error_prompt,
                    context,
                    image_data_url=img,
                    allow_llm=use_llm,
                )
                if isinstance(retry_raw, dict):
                    return retry_raw
                # Deterministic recovery if the model is unavailable.
                return self.fallback_output(seat_name, context)

            # If a test injected invalid JSON, retry once with fallback unless a second invalid payload is provided.
            if force_raw and seat in force_raw:
                def _retry_forced(error_prompt: str, seat_name: str = seat) -> Any:
                    forced_retry = (force_raw or {}).get(f"{seat_name}__retry")
                    if forced_retry is not None:
                        return forced_retry
                    return self.fallback_output(seat_name, ctx)

                validated = validate_or_retry_agent_output(seat, raw, retry_fn=_retry_forced)
            else:
                validated = validate_or_retry_agent_output(seat, raw, retry_fn=_retry)

            if validated.get("ok"):
                outputs[seat] = validated["output"]
                self.agent_states[seat] = {
                    "status": "OK",
                    "error": None,
                    "output": validated["output"],
                    "retried": validated.get("retried"),
                    "version": built["version"],
                }
            else:
                outputs[seat] = None
                self.agent_states[seat] = {
                    "status": "ERROR",
                    "error": validated.get("error"),
                    "output": None,
                    "retried": True,
                    "version": built["version"],
                }

            # Shadow model on this seat: evaluate, never trade.
            shadow_model = self.models.get_seat(seat).get("shadow_model")
            if shadow_model:
                shadow_raw, shadow_latency, _ = self._invoke_seat(
                    seat,
                    built["combined"],
                    ctx,
                    image_data_url=image,
                    model=str(shadow_model),
                    allow_llm=use_llm and self.models.model_available(str(shadow_model)),
                )
                shadow_ok = False
                try:
                    validate_or_retry_agent_output(seat, shadow_raw)
                    shadow_ok = True
                except Exception:
                    shadow_ok = False
                checked = validate_or_retry_agent_output(seat, shadow_raw, retry_fn=lambda _e: self.fallback_output(seat, ctx))
                self.models.record_call(
                    seat=seat,
                    model=str(shadow_model),
                    role="shadow",
                    schema_ok=bool(checked.get("ok")),
                    latency_ms=shadow_latency,
                )
                _ = shadow_ok

            # Shadow prompt candidates for this seat.
            def _cand_fallback(cand: dict[str, Any], seat_name: str = seat, context: dict[str, Any] = ctx) -> dict[str, Any]:
                _ = cand
                return self.fallback_output(seat_name, context)

            self.optimizer.shadow_evaluate(
                seat=seat,
                ticker=ticker,
                live_output=outputs.get(seat),
                fallback_fn=_cand_fallback,
            )

        aj_out = outputs.get("aj") or {}
        what = str(aj_out.get("what_i_see") or "")
        if what:
            line = f"AJ what_i_see: {what}"
            if not self._activity or self._activity[0] != line:
                self._activity.insert(0, line)
                self._activity = self._activity[:20]

        cycle = {
            "ticker": ticker,
            "features": features,
            "feature_block": features.get("feature_block"),
            "charts": {tf: {"url": meta["url"], "bytes": meta["bytes"]} for tf, meta in charts.items()},
            "outputs": outputs,
            "agents": self.agent_states,
            "prompt_versions": self.prompt_versions(),
            "similar_trades": similar,
            "similar_trades_banner": similar.get("banner"),
            "what_i_see": what,
            "activity": list(self._activity),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "paper_mode": True,
        }
        self.last_cycle = cycle
        self.last_outputs = outputs
        return cycle

    def attach_to_snapshot(self, snapshot: dict[str, Any], cycle: dict[str, Any] | None = None) -> dict[str, Any]:
        cycle = cycle or self.last_cycle or {}
        out = dict(snapshot)
        out["cognition"] = {
            "ticker": cycle.get("ticker"),
            "feature_block": cycle.get("feature_block"),
            "features": cycle.get("features"),
            "charts": cycle.get("charts"),
            "outputs": cycle.get("outputs"),
            "agents": cycle.get("agents"),
            "prompt_versions": cycle.get("prompt_versions"),
            "similar_trades": cycle.get("similar_trades"),
            "similar_trades_banner": cycle.get("similar_trades_banner"),
            "what_i_see": cycle.get("what_i_see"),
            "activity": cycle.get("activity"),
        }
        agents = cycle.get("agents") or {}
        for desk, seat in DESK_TO_SEAT.items():
            desk_payload = dict(out.get(desk) or {})
            state = agents.get(seat) or {}
            desk_payload["agent_status"] = state.get("status") or "IDLE"
            desk_payload["agent_error"] = state.get("error")
            desk_payload["agent_output"] = state.get("output")
            if desk == "chart":
                desk_payload["what_i_see"] = cycle.get("what_i_see")
                ticker = str(cycle.get("ticker") or "NVDA")
                desk_payload["chart_png"] = f"/api/charts/{ticker}/5m.png"
            if desk == "chief":
                desk_payload["similar_trades_banner"] = cycle.get("similar_trades_banner") or "0 similar past trades"
                desk_payload["similar_trades"] = cycle.get("similar_trades")
            out[desk] = desk_payload
        return out

    def on_trade_closed(self, trade: dict[str, Any]) -> list[dict[str, Any]]:
        rows = quick_reflect_trade(trade, self.last_outputs)
        stored = []
        for row in rows:
            stored.append(
                self.reflections.record_quick(
                    trade_id=str(row["trade_id"] or trade.get("trade_id") or ""),
                    agent=str(row["agent"]),
                    was_correct=bool(row["was_correct"]),
                    note=str(row["note"]),
                )
            )
            self.optimizer.record_accuracy(
                str(row["agent"]),
                trade_id=str(row["trade_id"] or ""),
                correct=bool(row["was_correct"]),
                result_r=float(trade.get("result_r") or 0.0),
                approved=str((self.last_outputs.get("tim") or {}).get("verdict") or "") == "approve",
            )
        return stored

    def run_deep_reflection(self) -> dict[str, Any]:
        trades = self.journal.list_trades(closed_only=True, include_shadow=False)
        today = datetime.now(timezone.utc).date().isoformat()
        day_trades = [t for t in trades if str(t.get("closed_at") or t.get("timestamp_utc") or "").startswith(today)] or trades[-20:]
        payload = deep_reflect_day(day_trades, self.reflections.list_short(limit=80))
        stored = self.reflections.record_deep(
            as_of_date=payload["as_of_date"],
            summary=payload["summary"],
            patterns=payload["patterns"],
        )
        self._last_eod_date = today
        return stored

    def maybe_eod(self) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        today = now.date().isoformat()
        if self._last_eod_date == today:
            return None
        # After the NY cash session (21:00 UTC) or whenever the calendar day rolls.
        if now.hour >= 21 or self._last_eod_date is not None:
            return self.run_deep_reflection()
        return None

    def learning_payload(self) -> dict[str, Any]:
        return {
            "prompt_versions": self.prompt_versions(),
            "prompt_versions_detail": self.prompts.list_versions(),
            "reflections_short_term": self.reflections.list_short(limit=40),
            "reflections_mid_term": self.reflections.list_deep(limit=10),
            "latest_deep": self.reflections.latest_deep(),
            "prompt_optimization": self.optimizer.comparison(),
            "models": self.models.dashboard_payload(),
            "similar_trades_banner": (self.last_cycle or {}).get("similar_trades_banner") or "0 similar past trades",
            "what_i_see": (self.last_cycle or {}).get("what_i_see"),
            "agent_states": self.agent_states,
            "auto_promote": False,
        }

    def seed_demo_similar_trades(self) -> None:
        """Give --demo a visible 5-trade similar-situation banner without changing live rails."""
        if not self.settings.demo_mode:
            return
        closed = self.journal.list_trades(closed_only=True, include_shadow=False)
        if closed:
            return
        samples = [
            ("NVDA", "target", 145.6),
            ("NVDA", "target", 144.8),
            ("NVDA", "target", 143.2),
            ("NVDA", "stop", 136.0),
            ("NVDA", "stop", 137.2),
        ]
        for idx, (market, reason, exit_price) in enumerate(samples, start=1):
            try:
                self.journal.record_closed_trade(
                    {
                        "trade_id": f"demo-similar-{idx}",
                        "market": market,
                        "setup_name": "VOLUME_SURGE_BREAKOUT",
                        "side": "BUY",
                        "entry_price": 140.0,
                        "stop_price": 136.0,
                        "target_price": 148.0,
                        "exit_price": exit_price,
                        "exit_reason": reason,
                        "qty": 10,
                        "mode": "paper",
                        "timeframe": "5m",
                        "strategy_version": "v1.0",
                        "trend_direction": "up",
                        "atr_volatility": 3.1,
                        "volume_vs_avg": 3.2,
                        "session": "NY",
                        "news_sentiment_score": 40.0,
                        "social_score": 20.0,
                        "vet_score": 80.0,
                        "chief_confidence": 75.0,
                    }
                )
            except Exception as exc:
                logger.warning("Demo similar-trade seed skipped: %s", exc)
                break
