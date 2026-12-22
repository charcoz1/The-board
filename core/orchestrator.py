"""24/7 Autonomous Orchestrator driving the 4-agent trading pipeline.

Coordinates:
  1. Volume Scanner Agent -> detects unusual RVOL > 2.5x anomalies
  2. News & Catalyst Reader Agent -> explains why it's moving + sentiment + dilution flag
  3. Entry & Exit Tactician Agent -> precise entry/SL/TP + deterministic 1% risk sizing
  4. Skeptic Agent (Sole Final Gate) -> strict devil's advocate + hard programmatic guardrails

Market-hours aware: actively scans during regular/extended market hours, and runs
low-frequency health checks / pre-market prep heartbeats off-hours.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import time
import uuid
from datetime import datetime, timezone

from agents.news_catalyst import NewsCatalystAgent
from agents.skeptic import SkepticAgent
from agents.tactician import TacticianAgent
from agents.volume_scanner import VolumeScannerAgent
from config import Settings
from core.broker import AlpacaPaperBroker
from core.demo_feed import DemoMarketFeed
from core.desk_cognition import DeskCognition
from core.event_bus import EventBus
from core.learning_engine import LearningEngine
from core.history_study import run_study
from core.mutator import live_survivor, run as run_mutator
from core import quant
from core.night_desk import NightDesk
from core.dip_desk import DipDesk
from core.momentum_desk import MomentumDesk
from core.playbook import PLAYBOOK as _PLAYBOOK, signal_risk
from core.playbook import PlaybookTracker, build_context, match_playbook, minutes_since_open, session_open_utc
from core.risk_manager import RiskManager
from models.schemas import (
    CatalystReport,
    DecisionRecord,
    EquityPoint,
    OrderExecutionResult,
    SkepticVerdict,
    TradePlan,
    VolumeAnomaly,
)
from notifications.telegram import TelegramNotifier

logger = logging.getLogger("trading_desk.orchestrator")
audit_logger = logging.getLogger("trading_desk.audit")


class TradingOrchestrator:
    def __init__(
        self,
        settings: Settings,
        event_bus: EventBus,
        risk_manager: RiskManager | None = None,
        broker: AlpacaPaperBroker | None = None,
    ) -> None:
        self.settings = settings
        self.bus = event_bus
        self.risk_manager = risk_manager or RiskManager(settings)
        self.broker = broker or AlpacaPaperBroker(settings)
        self.telegram = TelegramNotifier(settings)
        self.learning = LearningEngine(settings)
        self.cognition = DeskCognition(settings, db_path=self.learning.db_path)
        if settings.demo_mode:
            self.cognition.seed_demo_similar_trades()
        self._last_position_prices: dict[str, float] = {}
        self._eod_flatten_date: str | None = None
        # Shadow ledger for social-strategy signals. Never places orders, never edits rules.
        self.playbook = PlaybookTracker(
            Path(self.learning.db_path).with_name("playbook_demo.db" if settings.demo_mode else "playbook.db"),
            demo=settings.demo_mode,
        )
        self.quant_report: dict = {"status": "not_run", "symbols": []}
        self.night_desk: NightDesk | None = None
        self.dip_desk: DipDesk | None = None
        self.momentum_study: dict = {"status": "not_run"}
        self.momentum_desk: MomentumDesk | None = None
        self._engine_cache: dict | None = None
        self._engine_cache_at = 0.0
        self._engine_last: dict = {}
        self.bus.playbook = self.playbook.snapshot(live_context=settings.playbook_live_context)

        # Strictly 4 specialized AI agents
        self.volume_scanner = VolumeScannerAgent(settings)
        self.news_catalyst = NewsCatalystAgent(settings)
        self.tactician = TacticianAgent(settings, self.risk_manager)
        self.skeptic = SkepticAgent(settings)

        self.demo_feed = DemoMarketFeed() if settings.demo_mode else None
        self._stop_event = asyncio.Event()
        self._last_heartbeat = datetime.now(timezone.utc)
        self.bus.configure_runtime(
            broker_connected=True if settings.demo_mode else self.broker.is_connected,
            min_relative_volume=settings.min_relative_volume,
            min_skeptic_confidence=settings.min_skeptic_confidence,
            min_risk_reward=settings.min_risk_reward,
        )
        self._sync_learning_runtime()
        self.bus.runtime["free_trading"] = self.settings.free_trading
        if self.settings.free_trading:
            logger.warning("PAPER TEST MODE: trade limits are OFF (owner switch PAPER_FREE_TRADING). Paper money only.")
        self._last_weekly_check = datetime.now(timezone.utc)

    def stop(self) -> None:
        self._stop_event.set()

    def set_kill_switch(self, active: bool) -> None:
        if active:
            self.risk_manager.activate_kill_switch("dashboard_toggle")
        else:
            self.risk_manager.deactivate_kill_switch()
        self.bus.kill_switch = active

    async def run_forever(self) -> None:
        """Main 24/7 autonomous daemon loop."""
        logger.info(
            "Starting Autonomous Trading Desk Orchestrator | mode=%s | watchlist=%d symbols",
            "DEMO" if self.settings.demo_mode else "ALPACA_PAPER",
            len(self.settings.watchlist_symbols),
        )

        if self.demo_feed:
            # Seed initial equity curve and run an immediate warmup cycle so UI is alive on load
            for t, eq in self.demo_feed.initial_equity_curve():
                self.bus.equity_history.append(EquityPoint(time=t, equity=eq))
            self.bus.stats["win_rate_pct"] = 66.7
            self.bus.stats["wins"] = 8
            self.bus.stats["losses"] = 4
            await self.bus.push_account(self.demo_feed.get_account_snapshot())
            await self.bus.push_learning_summary(self.learning.summary())

        self._quant_task = asyncio.create_task(self._quant_loop())
        if self.settings.night_trading and getattr(self.broker, "_client", None) is not None:
            self.night_desk = NightDesk(
                self.settings, trading_client=self.broker._client, risk_manager=self.risk_manager, ledger=self.playbook,
                stock_data_client=getattr(self.volume_scanner, "_data_client", None),
            )
            self._night_task = asyncio.create_task(self.night_desk.run(self._stop_event))
        if self.settings.dip_trading and getattr(self.broker, "_client", None) is not None:
            self.dip_desk = DipDesk(self.settings, trading_client=self.broker._client, risk_manager=self.risk_manager, ledger=self.playbook)
            self._dip_task = asyncio.create_task(self.dip_desk.run(self._stop_event))
        if not self.settings.demo_mode:
            self._momentum_task = asyncio.create_task(self._run_momentum_study())
        if self.settings.momentum_trading and getattr(self.broker, "_client", None) is not None:
            self.momentum_desk = MomentumDesk(
                self.settings, trading_client=self.broker._client, risk_manager=self.risk_manager, ledger=self.playbook,
                data_client=getattr(self.volume_scanner, "_data_client", None), study=lambda: self.momentum_study)
            self._momentum_desk_task = asyncio.create_task(self.momentum_desk.run(self._stop_event))
        if not self.settings.demo_mode:
            self._history_task = asyncio.create_task(self.run_history_study())

        if self.telegram.enabled:
            await self.telegram.send_message(
                f"🚀 <b>Autonomous Trading Desk Online</b>\n"
                f"Mode: <code>{'DEMO' if self.settings.demo_mode else 'ALPACA PAPER'}</code>\n"
                f"Watchlist: {len(self.settings.watchlist_symbols)} US equities | Max Risk: {self.settings.max_risk_per_trade_pct}%"
            )

        while not self._stop_event.is_set():
            try:
                await self._maybe_weekly_review()
                try:
                    self.cognition.maybe_eod()
                except Exception as exc:
                    logger.warning("EOD deep reflection skipped: %s", exc)
                if self.settings.demo_mode:
                    await self.run_demo_cycle()
                    await self._sleep_interruptible(min(self.settings.scan_interval_seconds, 6))
                else:
                    await self.run_paper_cycle()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Unhandled error in orchestrator loop: %s", exc)
                await self._sleep_interruptible(15)

        logger.info("Trading Orchestrator stopped cleanly.")

    async def run_demo_cycle(self) -> DecisionRecord:
        """Execute one full realistic 4-agent cycle in --demo mode."""
        assert self.demo_feed is not None
        self.demo_feed.advance_cycle()
        await self._reconcile_learning(is_demo=True)
        await self._mark_playbook({})
        self._apply_locked_rules()
        account = self.demo_feed.get_account_snapshot()
        await self.bus.push_account(account)

        # Stage 1: Volume Scanner
        await self.bus.update_agent("volume_scanner", "SCANNING", last_summary="Scanning US equities for RVOL > 2.5x...")
        anomaly, catalyst, candles = self.demo_feed.next_scenario()
        await self.bus.push_candles(anomaly.symbol, candles)
        await self.bus.push_volume_anomaly(anomaly)
        self.learning.record_scan_sample(
            symbol=anomaly.symbol,
            relative_volume=anomaly.relative_volume,
            change_pct=anomaly.change_pct,
            atr_14=anomaly.atr_14,
            price=anomaly.price,
        )
        self.bus.record_scan_cycle(hit=True)
        await self.bus.update_agent(
            "volume_scanner",
            "COMPLETE",
            active_symbol=anomaly.symbol,
            last_summary=f"{anomaly.symbol}: {anomaly.relative_volume:.1f}x RVOL ({anomaly.order_flow_bias})",
            increment=True,
        )
        await self.bus.update_pipeline(
            symbol=anomaly.symbol,
            stage="VOLUME_SCANNER",
            beam_from="volume_scanner",
            anomaly=anomaly.model_dump(mode="json"),
            catalyst=None,
            plan=None,
            verdict=None,
            risk_check=None,
            execution=None,
        )
        await asyncio.sleep(0.6)

        return await self._evaluate_candidate(anomaly, prebuilt_catalyst=catalyst, is_demo=True)

    async def run_paper_cycle(self) -> None:
        """Execute one live Alpaca Paper Trading scan & evaluation cycle (market-hours aware)."""
        self.bus.configure_runtime(broker_connected=self.broker.is_connected)
        if not self.broker.is_connected:
            logger.error("Alpaca broker not connected. Check ALPACA_API_KEY / ALPACA_SECRET_KEY in .env.")
            await self._sleep_interruptible(self.settings.off_hours_heartbeat_seconds)
            return

        account = await asyncio.to_thread(self.broker.get_account_snapshot)
        await self._reconcile_learning(is_demo=False, account=account)
        self._apply_locked_rules()
        await self.bus.push_account(account)

        if not account.market_open:
            now = datetime.now(timezone.utc)
            await self.bus.update_agent(
                "volume_scanner",
                "IDLE",
                last_summary="US Market CLOSED — off-hours health heartbeat active",
            )
            await self.bus.update_agent(
                "news_catalyst",
                "IDLE",
                last_summary="Market closed — monitoring watchlist",
            )
            await self.bus.update_agent(
                "tactician",
                "IDLE",
                last_summary="Market closed — monitoring watchlist",
            )
            await self.bus.update_agent(
                "skeptic",
                "IDLE",
                last_summary="Market closed — monitoring watchlist",
            )
            if (now - self._last_heartbeat).total_seconds() >= self.settings.off_hours_heartbeat_seconds:
                self._last_heartbeat = now
                logger.info(
                    "Off-hours heartbeat | Market CLOSED | Equity=${:,.2f} | Open Positions=%d",
                    account.equity,
                    len(account.open_positions),
                )
            await self._sleep_interruptible(min(60, self.settings.off_hours_heartbeat_seconds))
            return

        # Day-trading session discipline: flat before the bell, no fresh entries into it.
        mtc = account.minutes_to_close
        if mtc is not None and mtc <= self.settings.eod_flatten_minutes_before_close:
            await self._mark_playbook(flatten=True)
            await self._eod_flatten(account)
            await self._sleep_interruptible(min(60, self.settings.scan_interval_seconds))
            return
        if not self.settings.free_trading and mtc is not None and mtc <= self.settings.no_new_entries_minutes_before_close:
            await self.bus.update_agent(
                "volume_scanner",
                "IDLE",
                last_summary=f"Closing bell in {mtc:.0f}m — no new entries, brackets managing exits",
            )
            await self._sleep_interruptible(self.settings.scan_interval_seconds)
            return

        await self._mark_playbook()

        # Market is OPEN: run Agent 1 (Volume Scanner)
        await self.bus.update_agent("volume_scanner", "SCANNING", last_summary="Scanning Alpaca market data...")
        anomalies = await self.volume_scanner.scan_universe()
        if not anomalies:
            self.bus.record_scan_cycle(hit=False)
            await self.bus.update_agent(
                "volume_scanner",
                "IDLE",
                last_summary=f"No tickers > {self.settings.min_relative_volume:.1f}x RVOL this cycle",
            )
            await self._sleep_interruptible(self.settings.scan_interval_seconds)
            return

        # Drop names the risk gate would reject anyway (already held / in cooldown) BEFORE
        # spending news + LLM calls on them, so fresh setups get the two evaluation slots.
        held = {p.symbol.upper() for p in account.open_positions}
        tradeable = [
            a for a in anomalies
            if a.symbol.upper() not in held
            and (self.settings.free_trading or not self.risk_manager.is_in_cooldown(a.symbol))
        ]
        if not tradeable:
            self.bus.record_scan_cycle(hit=False)
            await self.bus.update_agent(
                "volume_scanner",
                "IDLE",
                last_summary=f"{len(anomalies)} hot ticker(s), all already held or in cooldown",
            )
            await self._sleep_interruptible(self.settings.scan_interval_seconds)
            return

        # Evaluate the highest-scoring tradeable anomalies this cycle (owner setting)
        for anomaly in tradeable[: self.settings.max_evaluations_per_scan]:
            if self._stop_event.is_set():
                break
            candles = await asyncio.to_thread(self.volume_scanner.fetch_intraday_candles, anomaly.symbol)
            if candles:
                await self.bus.push_candles(anomaly.symbol, candles)
            await self.bus.push_volume_anomaly(anomaly)
            self.learning.record_scan_sample(
                symbol=anomaly.symbol,
                relative_volume=anomaly.relative_volume,
                change_pct=anomaly.change_pct,
                atr_14=anomaly.atr_14,
                price=anomaly.price,
            )
            self.bus.record_scan_cycle(hit=True)
            await self.bus.update_agent(
                "volume_scanner",
                "COMPLETE",
                active_symbol=anomaly.symbol,
                last_summary=f"{anomaly.symbol}: {anomaly.relative_volume:.1f}x RVOL ({anomaly.order_flow_bias})",
                increment=True,
            )
            await self._evaluate_candidate(anomaly, prebuilt_catalyst=None, is_demo=False)

        # Extra shadow samples: movers that did not get an evaluation slot still get their
        # playbook match recorded (no news, no LLM, no orders).
        for anomaly in [a for a in anomalies if a not in tradeable[: self.settings.max_evaluations_per_scan]][:4]:
            if self._stop_event.is_set():
                break
            bars = await asyncio.to_thread(self.volume_scanner.fetch_intraday_candles, anomaly.symbol)
            await self._playbook_observe(anomaly, None, bars, is_demo=False, publish=False)

        await self._sleep_interruptible(self.settings.scan_interval_seconds)

    async def _evaluate_candidate(
        self,
        anomaly: VolumeAnomaly,
        prebuilt_catalyst: CatalystReport | None = None,
        is_demo: bool = False,
    ) -> DecisionRecord:
        """Run Agents 2 -> 3 -> RiskGate -> Agent 4 (Skeptic) -> Broker Execution."""
        decision_started = time.perf_counter()
        account = self.bus.account

        # Stage 2: News & Catalyst Reader Agent
        await self.bus.update_agent(
            "news_catalyst",
            "ANALYZING",
            active_symbol=anomaly.symbol,
            last_summary=f"Reading live news & filings for {anomaly.symbol}...",
        )
        try:
            catalyst = prebuilt_catalyst or await self.news_catalyst.analyze(anomaly)
        except Exception:
            self.bus.record_catalyst_read(verified=False, error=True)
            await self.bus.update_agent(
                "news_catalyst",
                "ERROR",
                active_symbol=anomaly.symbol,
                last_summary=f"Catalyst read failed for {anomaly.symbol}",
            )
            raise
        self.bus.record_catalyst_read(verified=bool(catalyst.is_verified_catalyst), error=False)
        await self.bus.update_agent(
            "news_catalyst",
            "COMPLETE",
            active_symbol=anomaly.symbol,
            last_summary=f"{anomaly.symbol}: {catalyst.catalyst_category} (sent {catalyst.sentiment_score:+.2f})",
            increment=True,
        )
        await self.bus.update_pipeline(
            stage="NEWS_CATALYST",
            beam_from="news_catalyst",
            catalyst=catalyst.model_dump(mode="json"),
        )
        playbook_matches = await self._playbook_observe(
            anomaly, catalyst, list(self.bus.candles), is_demo=is_demo
        )
        if is_demo:
            await asyncio.sleep(0.5)

        # Stage 3: Entry & Exit Tactician Agent (strict 1% deterministic risk sizing)
        await self.bus.update_agent(
            "tactician",
            "COMPUTING",
            active_symbol=anomaly.symbol,
            last_summary=f"Calculating levels & 1% max risk sizing for {anomaly.symbol}...",
        )
        learning_context = self.learning.learning_context(anomaly.symbol)
        if self.settings.playbook_live_context:
            # Owner-enabled only: advisory shadow record, never a rule change.
            learning_context += "\n\n" + self.playbook.prompt_text(playbook_matches)
        plan = await self.tactician.build_plan(anomaly, catalyst, account, learning_context=learning_context)
        await self.bus.update_agent(
            "tactician",
            "COMPLETE",
            active_symbol=anomaly.symbol,
            last_summary=(
                f"{plan.direction} {plan.position_size}sh @ ${plan.entry_price:.2f} | "
                f"R:R {plan.risk_reward_ratio:.2f} | Risk {plan.risk_pct_of_equity:.2f}%"
            ),
            increment=True,
        )
        await self.bus.update_pipeline(
            stage="TACTICIAN",
            beam_from="tactician",
            plan=plan.model_dump(mode="json"),
        )
        if is_demo:
            await asyncio.sleep(0.5)

        # Deterministic Pre-Trade Risk Gate
        risk_check = self.risk_manager.evaluate_trade(plan, account)
        if self.learning.drift_paused and not self.settings.free_trading:
            risk_check.approved = False
            risk_check.reasons = list(risk_check.reasons) + [
                "DRIFT PAUSED: live performance drifted below paper/backtest baseline"
            ]

        # Stage 4: Skeptic Agent (Sole Final Decision Maker)
        await self.bus.update_agent(
            "skeptic",
            "DELIBERATING",
            active_symbol=anomaly.symbol,
            last_summary=f"Auditing {anomaly.symbol} {plan.direction} for traps & risk flaws...",
        )
        verdict = await self.skeptic.deliberate(
            anomaly, catalyst, plan, account, risk_check, learning_context=learning_context
        )
        await self.bus.update_agent(
            "skeptic",
            "COMPLETE",
            active_symbol=anomaly.symbol,
            last_summary=f"{verdict.command} {anomaly.symbol} ({verdict.confidence}% conf)",
            increment=True,
        )

        # Execution: ONLY allowed when Skeptic explicitly outputs BUY or SELL (and no guardrail override)
        execution: OrderExecutionResult
        if verdict.command in ("BUY", "SELL") and not verdict.guardrail_override:
            if is_demo and self.demo_feed:
                side = "buy" if verdict.command == "BUY" else "sell"
                rotated = self.demo_feed.simulate_fill(anomaly.symbol, side, plan.position_size, plan.entry_price)
                if rotated and any(t.get("symbol") == str(rotated.get("symbol")) for t in self.learning.open_trades):
                    self._journal_closed_snapshot(rotated, catalyst_category=catalyst.catalyst_category)
                self.risk_manager.record_trade_timestamp(anomaly.symbol)
                execution = OrderExecutionResult(
                    executed=True,
                    symbol=anomaly.symbol,
                    side=side,
                    qty=plan.position_size,
                    entry_price=plan.entry_price,
                    stop_loss=plan.stop_loss,
                    take_profit=plan.take_profit,
                    order_id=f"DEMO-{uuid.uuid4().hex[:8].upper()}",
                    status="filled_simulated",
                )
            elif anomaly.symbol.upper() in await asyncio.to_thread(self.broker.pending_order_symbols):
                execution = OrderExecutionResult(
                    executed=False, symbol=anomaly.symbol, status="skipped_order_pending",
                    error="An order for this stock is already working (possibly the engine's); not adding another.",
                )
            else:
                execution = await asyncio.to_thread(self.broker.submit_bracket_order, plan, verdict)
                if execution.executed:
                    self.risk_manager.record_trade_timestamp(anomaly.symbol)
            if execution.executed:
                news_score = max(-100.0, min(100.0, float(catalyst.sentiment_score) * 100.0))
                live = self.bus.get_live_desks() if hasattr(self.bus, "get_live_desks") else {}
                social_score = 0.0
                vet_score = 50.0
                try:
                    mentions = ((live.get("social") or {}).get("mentions") or [])
                    for row in mentions:
                        if str(row.get("symbol") or "").upper() == anomaly.symbol:
                            social_score = max(-100.0, min(100.0, (float(row.get("spike") or 1.0) - 1.0) * 40.0))
                            break
                    vet = live.get("vet") or {}
                    items = vet.get("items") or []
                    if items:
                        passed = sum(1 for it in items if it.get("status") == "pass")
                        vet_score = round(passed / max(len(items), 1) * 100.0, 1)
                except Exception:
                    pass
                minutes_to_news = None
                if catalyst.catalyst_category not in {"none", ""}:
                    minutes_to_news = -int(catalyst.freshness_minutes)
                self.learning.record_executed_trade(
                    symbol=anomaly.symbol,
                    market=anomaly.symbol,
                    side=execution.side or ("buy" if verdict.command == "BUY" else "sell"),
                    entry_price=float(execution.entry_price or plan.entry_price),
                    qty=int(execution.qty or plan.position_size),
                    setup_name=plan.setup_type,
                    catalyst_verified=bool(catalyst.is_verified_catalyst),
                    rvol=anomaly.relative_volume,
                    volume_vs_avg=anomaly.relative_volume,
                    risk_reward=plan.risk_reward_ratio,
                    skeptic_confidence=verdict.confidence,
                    chief_confidence=verdict.confidence,
                    news_sentiment_score=news_score,
                    social_score=social_score,
                    vet_score=vet_score,
                    stop_loss=plan.stop_loss,
                    take_profit=plan.take_profit,
                    atr_14=anomaly.atr_14,
                    change_pct=anomaly.change_pct,
                    order_flow=anomaly.order_flow_bias,
                    vwap_deviation_pct=anomaly.vwap_deviation_pct,
                    minutes_to_major_news=minutes_to_news,
                    timeframe="5m",
                    mode="paper_test" if self.settings.free_trading else ("paper" if self.settings.alpaca_paper else "live"),
                    fees=0.0,
                    slippage=0.0,
                    prompt_versions=self.cognition.prompt_versions(),
                )
                self._sync_learning_runtime()
                await self.bus.push_learning_summary(self.learning.summary())
        else:
            execution = OrderExecutionResult(
                executed=False,
                symbol=anomaly.symbol,
                status="skipped_by_skeptic",
            )

        decision_latency_ms = (time.perf_counter() - decision_started) * 1000.0
        record = DecisionRecord(
            id=uuid.uuid4().hex[:10],
            symbol=anomaly.symbol,
            anomaly=anomaly,
            catalyst=catalyst,
            plan=plan,
            verdict=verdict,
            risk_check=risk_check,
            execution=execution,
            decision_latency_ms=decision_latency_ms,
            prompt_versions=self.cognition.prompt_versions(),
        )

        await self.bus.update_pipeline(
            stage="SKEPTIC_VERDICT",
            beam_from="skeptic",
            verdict=verdict.model_dump(mode="json"),
            risk_check=risk_check.model_dump(mode="json"),
            execution=execution.model_dump(mode="json"),
        )
        await self.bus.push_decision(record)
        try:
            self.playbook.attach_verdict(anomaly.symbol, verdict.command)
        except Exception as exc:
            logger.debug("Playbook verdict tag skipped: %s", exc)

        audit_logger.info(
            "VERDICT=%s | SYM=%s | CONF=%d%% | RR=%.2f | QTY=%d | RISK=%.2f%% | OVERRIDE=%s | EXEC=%s | decision_latency_ms=%.3f | FLAWS=%s",
            verdict.command,
            anomaly.symbol,
            verdict.confidence,
            plan.risk_reward_ratio,
            plan.position_size,
            plan.risk_pct_of_equity,
            verdict.guardrail_override,
            execution.status,
            decision_latency_ms,
            verdict.flaws_identified,
        )

        if self.telegram.enabled and (verdict.command in ("BUY", "SELL") or verdict.guardrail_override):
            await self.telegram.send_decision_alert(record)

        return record

    def _apply_locked_rules(self) -> None:
        """Apply the human-approved active strategy version. Never auto-tune."""
        self.learning.apply_active_rules(self.settings)
        self.learning.enforce_hard_limits(self.settings)
        self.risk_manager.settings = self.settings
        self._sync_learning_runtime()

    def _sync_learning_runtime(self) -> None:
        summary = self.learning.summary()
        self.bus.set_learning_summary(summary)
        rules = summary.get("locked_rules") or summary.get("adaptive_thresholds") or {}
        self.bus.configure_runtime(
            min_relative_volume=rules.get("min_relative_volume", self.settings.min_relative_volume),
            min_skeptic_confidence=rules.get("min_skeptic_confidence", self.settings.min_skeptic_confidence),
            min_risk_reward=rules.get("min_risk_reward", self.settings.min_risk_reward),
        )
        closed = int(summary.get("closed_trades") or 0)
        if closed:
            self.bus.stats["wins"] = int(summary.get("wins") or 0)
            self.bus.stats["losses"] = int(summary.get("losses") or 0)
            self.bus.stats["win_rate_pct"] = float(summary.get("rolling_win_rate_pct") or 0.0)

    def _journal_closed_snapshot(self, snapshot: dict, catalyst_category: str = "none") -> None:
        closed = self.learning.record_closed_outcome(
            symbol=str(snapshot["symbol"]),
            exit_price=float(snapshot["exit_price"]),
            side=str(snapshot.get("side") or "buy"),
            entry_price=float(snapshot.get("entry_price") or snapshot["exit_price"]),
            qty=int(snapshot.get("qty") or 0),
            catalyst_category=catalyst_category,
            exit_reason="time",
        )
        try:
            if closed:
                self.cognition.on_trade_closed(closed)
        except Exception as exc:
            logger.warning("Quick reflection skipped: %s", exc)

    async def _maybe_weekly_review(self) -> None:
        report = self.learning.maybe_generate_weekly_report()
        drift = self.learning.evaluate_drift()
        if drift.get("newly_paused") and self.telegram.enabled:
            await self.telegram.send_message(
                "🛑 <b>DRIFT PAUSED</b>\n"
                f"{drift.get('reason')}\n"
                "Trading is paused until Eli inspects and resumes from the Learning Lab."
            )
        if report and self.telegram.enabled:
            best = report.get("top_best") or []
            worst = report.get("top_worst") or []
            await self.telegram.send_message(
                "📘 <b>Weekly Learning Review</b>\n"
                f"Closed trades: {report.get('closed_trades')}\n"
                f"Status: {report.get('ranking_status')}\n"
                f"Best: {', '.join(str(b.get('name')) for b in best) or 'NOT ENOUGH DATA (need 50+ trades)'}\n"
                f"Worst: {', '.join(str(b.get('name')) for b in worst) or 'NOT ENOUGH DATA (need 50+ trades)'}\n"
                f"Pending proposals: {len(report.get('pending_proposals') or [])} (never auto-applied)"
            )
        if report or drift.get("newly_paused"):
            self._sync_learning_runtime()
            await self.bus.push_learning_summary(self.learning.summary())

    async def _playbook_observe(self, anomaly, catalyst, bars, *, is_demo: bool, publish: bool = True) -> list:
        """Tag a candidate with the social strategies it matches and open SHADOW signals.

        Purely observational: no orders, no rule changes. Failures never block a decision.
        """
        try:
            now = datetime.now(timezone.utc)
            mso = 35.0 if is_demo else minutes_since_open(now)
            ctx = build_context(
                anomaly=anomaly,
                catalyst=catalyst,
                bars=bars,
                minutes_since_open=mso,
                open_bar_label=None if is_demo else session_open_utc(now).strftime("%H:%M"),
            )
            matches = match_playbook(ctx)
            opened = self.playbook.record(matches, symbol=anomaly.symbol, price=anomaly.price, atr=anomaly.atr_14, bars=ctx["bars"], now=now)
            if not is_demo and self.settings.engine_trading:
                await self._engine_trade(anomaly, ctx, matches, mso)
            if publish:
                await self.bus.update_pipeline(playbook=[m.to_dict() for m in matches])
            if opened or publish:
                await self._publish_playbook()
            return matches
        except Exception as exc:
            logger.warning("Playbook observe skipped for %s: %s", getattr(anomaly, "symbol", "?"), exc)
            return []

    async def _quant_loop(self) -> None:
        """Refresh the research report (trend, risk parity, alphas, volatility, positioning) every 30 minutes."""
        while not self._stop_event.is_set():
            try:
                symbols = list(self.settings.watchlist_symbols)[:20]
                report = await asyncio.to_thread(quant.gather, symbols, self.playbook.mutations())
                if report.get("status") == "done":
                    self.quant_report = report
            except Exception as exc:
                logger.warning("Research refresh failed: %s", exc)
            await self._sleep_interruptible(1800)

    def _quant_trend(self, symbol: str) -> int:
        for row in self.quant_report.get("symbols") or []:
            if row["symbol"] == symbol:
                return {"up": 1, "down": -1}.get(row["trend"]["label"], 0)
        return 0

    async def _engine_trade(self, anomaly, ctx: dict, matches: list, mso: float) -> None:
        """Place a PAPER bracket order when a live setup fits one of the engine's locked survivors.

        Owner-enabled, paper account only. Still passes the deterministic risk gate
        (kill switch, 1% risk cap, no duplicate position, buying power).
        """
        try:
            mutations = self._engine_cache
            if mutations is None or time.time() - self._engine_cache_at > 300:
                mutations = self._engine_cache = self.playbook.mutations() or {}
                self._engine_cache_at = time.time()
            for match in matches:
                cand = live_survivor(mutations, match, minutes_since_open=mso, rvol=float(ctx.get("rvol") or 0.0),
                                     trend=self._quant_trend(anomaly.symbol))
                if not cand:
                    continue
                key = (cand["id"], anomaly.symbol)
                if time.time() - self._engine_last.get(key, 0.0) < 1800:
                    continue
                price = float(anomaly.price)
                sign = 1.0 if match.direction == "LONG" else -1.0
                risk = signal_risk(ctx.get("bars") or [], price, float(anomaly.atr_14 or 0.0)) / 1.5 * float(cand["stop_mult"])
                stop, target = round(price - sign * risk, 2), round(price + sign * risk * float(cand["target_r"]), 2)
                if stop <= 0 or abs(price - stop) < 0.01 or abs(target - price) < 0.01:
                    continue
                account = await asyncio.to_thread(self.broker.get_account_snapshot)
                shares, dollar_risk, risk_pct, notional = self.risk_manager.calculate_position_size(account.equity, price, stop)
                # Thorp: scale down to quarter-Kelly from the sealed record; a probe size when no edge is proven.
                sizing = next((s for s in quant.survivor_sizing(mutations) if s["id"] == cand["id"]), None)
                risk_frac = min(1.0, (sizing["engine_risk_pct"] if sizing else quant.PROBE_RISK_PCT) / max(risk_pct, 1e-9)) if risk_pct > 0 else 0.0
                shares = int(shares * risk_frac)
                dollar_risk, risk_pct, notional = round(shares * abs(price - stop), 2), round(risk_pct * risk_frac, 4), round(shares * price, 2)
                strategy = next(s for s in _PLAYBOOK if s.id == cand["strategy_id"])
                label = f"Alpha engine survivor #{cand['id']} ({cand['name']}: {cand['label']})"
                plan = TradePlan(
                    symbol=anomaly.symbol, direction=match.direction, entry_price=price, stop_loss=stop, take_profit=target,
                    risk_per_share=abs(price - stop), reward_per_share=abs(target - price),
                    risk_reward_ratio=round(abs(target - price) / abs(price - stop), 2),
                    position_size=shares, dollar_risk=dollar_risk, risk_pct_of_equity=min(1.0, risk_pct), notional_value=notional,
                    setup_type=strategy.approved_setup, tactician_notes=label[:500],
                )
                check = self.risk_manager.evaluate_trade(plan, account)
                self._engine_last[key] = time.time()
                side = "buy" if sign > 0 else "sell"
                row = dict(candidate_id=cand["id"], name=cand["name"], symbol=anomaly.symbol, side=side, qty=shares, entry=price, stop=stop, target=target)
                if not check.approved or shares <= 0:
                    self.playbook.record_engine_order(**row, status="blocked", note="; ".join(check.reasons) or "size is zero")
                    continue
                if anomaly.symbol.upper() in await asyncio.to_thread(self.broker.pending_order_symbols):
                    self.playbook.record_engine_order(**row, status="blocked", note="an order for this stock is already working")
                    continue
                verdict = SkepticVerdict(
                    symbol=anomaly.symbol, command="BUY" if sign > 0 else "SELL", confidence=50,
                    reasoning=f"Rule-based paper order, not a bot decision. {label}"[:1200],
                )
                execution = await asyncio.to_thread(self.broker.submit_bracket_order, plan, verdict)
                self.playbook.record_engine_order(**row, status="placed" if execution.executed else "rejected", note=execution.error or execution.order_id or "")
                if not execution.executed:
                    continue
                logger.info("ENGINE paper order: %s %s x%d (survivor #%s)", side, anomaly.symbol, shares, cand["id"])
                self.risk_manager.record_trade_timestamp(anomaly.symbol)
                self.learning.record_executed_trade(
                    symbol=anomaly.symbol, market=anomaly.symbol, side=side,
                    entry_price=float(execution.entry_price or price), qty=int(execution.qty or shares),
                    setup_name=strategy.approved_setup, catalyst_verified=False,
                    rvol=anomaly.relative_volume, volume_vs_avg=anomaly.relative_volume,
                    risk_reward=plan.risk_reward_ratio, skeptic_confidence=50, chief_confidence=50,
                    news_sentiment_score=0.0, social_score=0.0, vet_score=50.0,
                    stop_loss=stop, take_profit=target, atr_14=anomaly.atr_14, change_pct=anomaly.change_pct,
                    order_flow=anomaly.order_flow_bias, vwap_deviation_pct=anomaly.vwap_deviation_pct,
                    timeframe="5m", mode="paper_engine", fees=0.0, slippage=0.0,
                    prompt_versions=self.cognition.prompt_versions(),
                )
                return  # one engine order per symbol per pass
        except Exception as exc:
            logger.warning("Engine paper trade skipped for %s: %s", getattr(anomaly, "symbol", "?"), exc)

    async def _mark_playbook(self, prices: dict[str, float] | None = None, *, flatten: bool = False) -> None:
        """Mark open shadow signals to stop / target / time."""
        try:
            if prices is None:
                symbols = self.playbook.open_symbols()
                if not symbols:
                    return
                prices = await asyncio.to_thread(self.volume_scanner.fetch_latest_prices, symbols)
            closed = self.playbook.mark(prices, flatten=flatten)
            if closed:
                await self._publish_playbook()
        except Exception as exc:
            logger.warning("Playbook mark skipped: %s", exc)

    async def run_history_study(self, *, force: bool = False) -> None:
        """Replay the playbook over years of 5-minute bars in a worker thread (read-only research)."""
        if self.settings.demo_mode or getattr(self, "_history_running", False):
            return
        existing = self.playbook.history() or {}
        if not force and existing.get("status") == "done" and self.playbook.mutations():
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(existing["updated_at"])
                if age.days < 7:
                    return
            except (KeyError, ValueError):
                pass
        self._history_running = True
        symbols = list(self.settings.watchlist_symbols)[: self.settings.history_study_symbols]
        years = self.settings.history_study_years
        logger.info("History study starting: %d symbols, %d years of 5-minute bars", len(symbols), years)
        try:
            payload = await asyncio.to_thread(
                run_study,
                symbols,
                lambda sym: self.volume_scanner.fetch_history_bars(sym, years=years),
                on_progress=self.playbook.save_history,
                on_signals=lambda sigs: self.playbook.save_mutations(run_mutator(sigs)),
            )
            payload["years"] = years
            self.playbook.save_history(payload)
            logger.info("History study %s: %d signals over %s..%s in %.0fs",
                        payload["status"], payload["signals"], payload["from"], payload["to"], payload["seconds"])
            await self._publish_playbook()
        except Exception as exc:
            logger.warning("History study failed: %s", exc)
        finally:
            self._history_running = False

    async def _run_momentum_study(self) -> None:
        """Research only: test the published intraday momentum method on 3 years of 5-minute bars."""
        from core import momentum_study

        await asyncio.sleep(480)                      # let the history study use the data API first
        self.momentum_study = {"status": "running"}
        try:
            self.momentum_study = await asyncio.to_thread(
                momentum_study.run, lambda sym: self.volume_scanner.fetch_history_bars(sym, years=self.settings.history_study_years), momentum_study.SYMBOLS, 1.0)
            logger.warning("MOMENTUM STUDY done: %s tested, %s kept", self.momentum_study.get("tested"), self.momentum_study.get("kept"))
            from core.activity import ACTIVITY

            ACTIVITY.log("research", f"Intraday momentum test finished on 3 years of 5-minute prices: {self.momentum_study.get('kept')} of {self.momentum_study.get('tested')} variations passed", kind="research")
        except Exception as exc:
            self.momentum_study = {"status": f"failed: {str(exc)[:120]}"}

    async def _publish_playbook(self) -> None:
        snapshot = self.playbook.snapshot(live_context=self.settings.playbook_live_context)
        self.bus.playbook = snapshot
        await self.bus.publish("playbook_update", snapshot)

    async def _eod_flatten(self, account) -> None:
        """Cancel working orders and flatten the book before the closing bell (exit reason: time)."""
        today = datetime.now(timezone.utc).date().isoformat()
        first_call_today = self._eod_flatten_date != today
        self._eod_flatten_date = today
        if not account.open_positions and not first_call_today:
            return
        result = await asyncio.to_thread(self.broker.flatten_all, bool(self.settings.night_trading), set(self.dip_desk.owned) if self.dip_desk else set())
        for agent in ("volume_scanner", "news_catalyst", "tactician", "skeptic"):
            await self.bus.update_agent(
                agent,
                "IDLE",
                last_summary=f"EOD FLAT — {result.get('positions', 0)} position(s) closed before the bell",
            )
        if result.get("positions") or result.get("errors"):
            await asyncio.sleep(2.0)
            try:
                fresh = await asyncio.to_thread(self.broker.get_account_snapshot)
                await self._reconcile_learning(is_demo=False, account=fresh)
                await self.bus.push_account(fresh)
            except Exception as exc:
                logger.warning("Post-flatten reconcile deferred to next cycle: %s", exc)
            if self.telegram.enabled:
                await self.telegram.send_message(
                    f"🔔 <b>EOD FLATTEN</b>\nClosed {result.get('positions', 0)} position(s) before the bell"
                    + (f" — ⚠️ {result['errors']} error(s), check Alpaca" if result.get("errors") else "")
                )

    async def _reconcile_learning(self, is_demo: bool, account=None) -> None:
        """Close journaled trades whose positions have left the book."""
        if is_demo and self.demo_feed:
            open_symbols = {str(t.get("symbol")) for t in self.learning.open_trades}
            for snapshot in self.demo_feed.close_aged_positions(max_age_cycles=2):
                if str(snapshot.get("symbol")) in open_symbols:
                    self._journal_closed_snapshot(snapshot)
            live_account = self.demo_feed.get_account_snapshot()
        else:
            live_account = account
        if live_account is None:
            return
        prices = {p.symbol.upper(): float(p.current_price) for p in live_account.open_positions}
        prices.update(self._last_position_prices)
        fill_reasons: dict[str, str] = {}
        waiting: set[str] = set()
        if not is_demo:
            # Real exit fills from the broker beat the last price we happened to see.
            held = {p.symbol.upper() for p in live_account.open_positions}
            # A trade whose entry order is still working has not closed: it has not opened yet.
            waiting = await asyncio.to_thread(self.broker.pending_order_symbols)
            held |= waiting
            gone = [
                t for t in self.learning.open_trades
                if str(t.get("market") or t.get("symbol") or "").upper() not in held
            ]
            if gone:
                fills = await asyncio.to_thread(self.broker.exit_fills, gone)
                for sym, fill in fills.items():
                    prices[sym] = fill["price"]
                    if fill.get("reason"):
                        fill_reasons[sym] = fill["reason"]
        flattened_today = self._eod_flatten_date == datetime.now(timezone.utc).date().isoformat()
        closed = self.learning.reconcile_closed_positions(
            open_symbols=[p.symbol for p in live_account.open_positions] + sorted(waiting),
            price_by_symbol=prices,
            fallback_reason="time" if flattened_today else "manual",
            reason_by_symbol=fill_reasons,
        )
        if closed:
            for row in closed if isinstance(closed, list) else [closed]:
                try:
                    if isinstance(row, dict):
                        self.cognition.on_trade_closed(row)
                except Exception as exc:
                    logger.warning("Quick reflection skipped: %s", exc)
        self._last_position_prices = {
            p.symbol.upper(): float(p.current_price) for p in live_account.open_positions
        }
        if closed:
            self._sync_learning_runtime()
            await self.bus.push_learning_summary(self.learning.summary())
        else:
            self._sync_learning_runtime()

    async def _sleep_interruptible(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
