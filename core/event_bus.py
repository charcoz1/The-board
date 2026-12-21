"""Async pub/sub event bus and live state store for the orbital dashboard."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
from typing import Any

from core.department_health import compute_department_health, compute_earnings
from models.schemas import (
    AccountSnapshot,
    AgentName,
    AgentStatus,
    CandleBar,
    DecisionRecord,
    EquityPoint,
    VolumeAnomaly,
)


class EventBus:
    """In-memory pub/sub state hub broadcasting real-time events to WebSocket clients."""

    def __init__(self, mode: str = "DEMO") -> None:
        self.mode: str = mode
        self.kill_switch: bool = False
        self.started_at: datetime = datetime.now(timezone.utc)
        self.starting_equity: float = 100_000.0
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

        self.account: AccountSnapshot = AccountSnapshot(
            equity=100_000.0,
            cash=100_000.0,
            buying_power=200_000.0,
            day_pnl=0.0,
            day_pnl_pct=0.0,
            daily_risk_used_pct=0.0,
            open_positions=[],
            market_open=False,
            market_session="CLOSED" if mode == "DEMO" else "STANDBY",
        )

        self.agents: dict[AgentName, AgentStatus] = {
            "volume_scanner": AgentStatus(name="volume_scanner", label="Volume Scanner"),
            "news_catalyst": AgentStatus(name="news_catalyst", label="News & Catalyst"),
            "tactician": AgentStatus(name="tactician", label="Entry & Exit Tactician"),
            "skeptic": AgentStatus(name="skeptic", label="Skeptic (Final Gate)"),
        }

        self.equity_history: deque[EquityPoint] = deque(maxlen=120)
        self.tape_symbol: str = "NVDA"
        self.candles: deque[CandleBar] = deque(maxlen=60)
        self.volume_feed: deque[VolumeAnomaly] = deque(maxlen=25)
        self.decisions: deque[DecisionRecord] = deque(maxlen=40)

        # Active pipeline telemetry for the Orbital Core
        self.active_pipeline: dict[str, Any] = {
            "symbol": None,
            "stage": "IDLE",
            "beam_from": None,
            "anomaly": None,
            "catalyst": None,
            "plan": None,
            "verdict": None,
            "risk_check": None,
            "execution": None,
        }

        # Aggregate KPIs
        self.stats: dict[str, Any] = {
            "total_scanned": 0,
            "total_evaluated": 0,
            "buy_count": 0,
            "sell_count": 0,
            "skip_count": 0,
            "guardrail_blocks": 0,
            "win_rate_pct": 0.0,
            "avg_rr": 0.0,
            "wins": 0,
            "losses": 0,
            "executed_count": 0,
        }

        # Runtime counters used by City HQ department health telemetry
        self.runtime: dict[str, Any] = {
            "scan_cycles": 0,
            "scan_hits": 0,
            "zero_anomaly_streak": 0,
            "catalyst_reads": 0,
            "catalyst_verified": 0,
            "catalyst_errors": 0,
            "broker_connected": mode == "DEMO",
            "min_relative_volume": 2.5,
            "min_skeptic_confidence": 65,
            "min_risk_reward": 1.6,
        }
        # Seed numeric City HQ telemetry immediately so cards never render "--%".
        self.department_health: dict[str, Any] = self.get_department_health()
        self.earnings: dict[str, Any] = self.get_earnings()
        self.market_screen: dict[str, Any] = {
            "source": "demo",
            "source_label": "DEMO CANDLES",
            "real_data": False,
            "interval": "15Min",
            "active_symbol": "NVDA",
            "tickers": [],
            "bars": {},
            "active_bars": [],
            "headlines": [],
            "desks": {},
        }
        self.live_desks: dict[str, Any] = {
            "updated_at": None,
            "news": {"headlines": [], "article": {}, "sentiment": [], "source": "pending"},
            "social": {"posts": [], "reddit": [], "mentions": [], "source": "pending"},
            "chart": {"monitors": [], "source": "pending"},
            "size": {},
            "vet": {},
            "chief": {},
            "source_flags": {},
        }
        self.playbook: dict[str, Any] = {}
        self.learning_summary: dict[str, Any] = {
            "system": "structured_learning_governance",
            "active_strategy_version": "v1.0",
            "journal_trade_count": 0,
            "pending_proposals": 0,
            "drift_paused": False,
            "drift": {"status": "OK", "drift_paused": False},
            "auto_adjust": False,
            "total_lessons": 0,
            "market_regime": "QUIET",
            "adaptive_thresholds": {
                "min_skeptic_confidence": 65,
                "min_relative_volume": 2.5,
                "min_risk_reward": 1.6,
                "auto_adjust": False,
            },
            "top_tickers": [],
            "recent_lessons": ["0 / 50 trades — NOT ENOUGH DATA"],
            "adaptation_score": 0,
            "rolling_win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "closed_trades": 0,
            "open_trades": 0,
        }

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    async def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        message = {
            "type": event_type,
            "ts": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }
        stale: list[asyncio.Queue[dict[str, Any]]] = []
        for q in self._subscribers:
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                stale.append(q)
        for q in stale:
            self._subscribers.discard(q)

    async def update_agent(
        self,
        name: AgentName,
        state: str,
        active_symbol: str | None = None,
        last_summary: str | None = None,
        increment: bool = False,
    ) -> None:
        agent = self.agents[name]
        agent.state = state  # type: ignore[assignment]
        if active_symbol is not None:
            agent.active_symbol = active_symbol
        if last_summary is not None:
            agent.last_summary = last_summary
        if increment:
            agent.processed_count += 1
        agent.last_updated = datetime.now(timezone.utc)
        await self.publish("agent_status", agent.model_dump(mode="json"))

    async def update_pipeline(self, **kwargs: Any) -> None:
        self.active_pipeline.update(kwargs)
        payload = dict(self.active_pipeline)
        payload["department_health"] = self.get_department_health()
        payload["earnings"] = self.get_earnings()
        payload["learning_summary"] = self.get_learning_summary()
        await self.publish("pipeline_stage", payload)

    async def push_account(self, snapshot: AccountSnapshot) -> None:
        self.account = snapshot
        ts_label = snapshot.updated_at.strftime("%H:%M:%S")
        self.equity_history.append(EquityPoint(time=ts_label, equity=round(snapshot.equity, 2)))
        await self.publish(
            "account_update",
            {
                "account": snapshot.model_dump(mode="json"),
                "equity_point": {"time": ts_label, "equity": round(snapshot.equity, 2)},
                "stats": self.stats,
                "earnings": self.get_earnings(),
                "department_health": self.get_department_health(),
                "learning_summary": self.get_learning_summary(),
            },
        )

    async def push_volume_anomaly(self, anomaly: VolumeAnomaly) -> None:
        self.volume_feed.appendleft(anomaly)
        self.stats["total_scanned"] += 1
        await self.publish("volume_anomaly", anomaly.model_dump(mode="json"))

    async def push_candles(self, symbol: str, candles: list[CandleBar]) -> None:
        self.tape_symbol = symbol
        self.candles = deque(candles[-60:], maxlen=60)
        await self.publish(
            "tape_candles",
            {
                "symbol": symbol,
                "candles": [c.model_dump(mode="json") for c in self.candles],
            },
        )

    async def push_decision(self, record: DecisionRecord) -> None:
        self.decisions.appendleft(record)
        self.stats["total_evaluated"] += 1
        cmd = record.verdict.command
        if cmd == "BUY":
            self.stats["buy_count"] += 1
        elif cmd == "SELL":
            self.stats["sell_count"] += 1
        else:
            self.stats["skip_count"] += 1
        if record.verdict.guardrail_override:
            self.stats["guardrail_blocks"] += 1
        if record.execution is not None and record.execution.executed:
            self.stats["executed_count"] = int(self.stats.get("executed_count", 0) or 0) + 1

        # Recompute rolling average R:R across evaluated plans
        rrs = [d.plan.risk_reward_ratio for d in self.decisions if d.plan.risk_reward_ratio > 0]
        if rrs:
            self.stats["avg_rr"] = round(sum(rrs) / len(rrs), 2)

        await self.publish(
            "decision",
            {
                "record": record.model_dump(mode="json"),
                "stats": self.stats,
                "earnings": self.get_earnings(),
                "department_health": self.get_department_health(),
                "learning_summary": self.get_learning_summary(),
            },
        )

    def configure_runtime(self, **kwargs: Any) -> None:
        self.runtime.update(kwargs)

    def record_scan_cycle(self, hit: bool) -> None:
        self.runtime["scan_cycles"] = int(self.runtime.get("scan_cycles", 0) or 0) + 1
        if hit:
            self.runtime["scan_hits"] = int(self.runtime.get("scan_hits", 0) or 0) + 1
            self.runtime["zero_anomaly_streak"] = 0
        else:
            self.runtime["zero_anomaly_streak"] = int(self.runtime.get("zero_anomaly_streak", 0) or 0) + 1

    def record_catalyst_read(self, verified: bool, error: bool = False) -> None:
        self.runtime["catalyst_reads"] = int(self.runtime.get("catalyst_reads", 0) or 0) + 1
        if verified:
            self.runtime["catalyst_verified"] = int(self.runtime.get("catalyst_verified", 0) or 0) + 1
        if error:
            self.runtime["catalyst_errors"] = int(self.runtime.get("catalyst_errors", 0) or 0) + 1

    def get_department_health(self) -> dict[str, Any]:
        self.department_health = compute_department_health(self)
        return self.department_health

    def get_earnings(self) -> dict[str, Any]:
        self.earnings = compute_earnings(self)
        return self.earnings

    def set_learning_summary(self, summary: dict[str, Any]) -> None:
        self.learning_summary = dict(summary or {})

    def get_learning_summary(self) -> dict[str, Any]:
        return dict(self.learning_summary or {})

    def set_market_screen(self, snapshot: dict[str, Any]) -> None:
        self.market_screen = dict(snapshot or {})

    def get_market_screen(self) -> dict[str, Any]:
        return dict(self.market_screen or {})

    async def push_market_screen(self, snapshot: dict[str, Any] | None = None) -> None:
        if snapshot is not None:
            self.set_market_screen(snapshot)
        await self.publish("market_screen", self.get_market_screen())

    def set_live_desks(self, snapshot: dict[str, Any]) -> None:
        self.live_desks = dict(snapshot or {})

    def get_live_desks(self) -> dict[str, Any]:
        return dict(self.live_desks or {})

    async def push_live_desks(self, snapshot: dict[str, Any] | None = None) -> None:
        if snapshot is not None:
            self.set_live_desks(snapshot)
        await self.publish("live_desks", self.get_live_desks())

    async def push_learning_summary(self, summary: dict[str, Any] | None = None) -> None:
        if summary is not None:
            self.set_learning_summary(summary)
        await self.publish("learning_update", self.get_learning_summary())

    def get_full_state(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "kill_switch": self.kill_switch,
            "started_at": self.started_at.isoformat(),
            "starting_equity": self.starting_equity,
            "account": self.account.model_dump(mode="json"),
            "agents": {k: v.model_dump(mode="json") for k, v in self.agents.items()},
            "equity_history": [p.model_dump(mode="json") for p in self.equity_history],
            "tape_symbol": self.tape_symbol,
            "candles": [c.model_dump(mode="json") for c in self.candles],
            "volume_feed": [v.model_dump(mode="json") for v in self.volume_feed],
            "decisions": [d.model_dump(mode="json") for d in self.decisions],
            "active_pipeline": self.active_pipeline,
            "stats": self.stats,
            "runtime": dict(self.runtime),
            "earnings": self.get_earnings(),
            "department_health": self.get_department_health(),
            "learning_summary": self.get_learning_summary(),
            "market_screen": self.get_market_screen(),
            "live_desks": self.get_live_desks(),
            "playbook": dict(self.playbook or {}),
        }
