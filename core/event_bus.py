"""Async pub/sub event bus and live state store for the orbital dashboard."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
from typing import Any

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
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

        self.account: AccountSnapshot = AccountSnapshot(
            equity=100_000.0,
            cash=100_000.0,
            buying_power=200_000.0,
            day_pnl=0.0,
            day_pnl_pct=0.0,
            daily_risk_used_pct=0.0,
            open_positions=[],
            market_open=mode == "DEMO",
            market_session="DEMO_SIM" if mode == "DEMO" else "STANDBY",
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
        await self.publish("pipeline_stage", self.active_pipeline)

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

        # Recompute rolling average R:R across evaluated plans
        rrs = [d.plan.risk_reward_ratio for d in self.decisions if d.plan.risk_reward_ratio > 0]
        if rrs:
            self.stats["avg_rr"] = round(sum(rrs) / len(rrs), 2)

        await self.publish(
            "decision",
            {
                "record": record.model_dump(mode="json"),
                "stats": self.stats,
            },
        )

    def get_full_state(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "kill_switch": self.kill_switch,
            "started_at": self.started_at.isoformat(),
            "account": self.account.model_dump(mode="json"),
            "agents": {k: v.model_dump(mode="json") for k, v in self.agents.items()},
            "equity_history": [p.model_dump(mode="json") for p in self.equity_history],
            "tape_symbol": self.tape_symbol,
            "candles": [c.model_dump(mode="json") for c in self.candles],
            "volume_feed": [v.model_dump(mode="json") for v in self.volume_feed],
            "decisions": [d.model_dump(mode="json") for d in self.decisions],
            "active_pipeline": self.active_pipeline,
            "stats": self.stats,
        }
