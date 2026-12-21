"""Strict Pydantic v2 schemas for inter-agent communication and dashboard telemetry."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator

AgentName = Literal[
    "volume_scanner",
    "news_catalyst",
    "tactician",
    "skeptic",
]

Direction = Literal["LONG", "SHORT"]
SkepticCommand = Literal["BUY", "SELL", "SKIP"]

CatalystCategory = Literal[
    "earnings",
    "fda",
    "m_and_a",
    "analyst",
    "macro",
    "product",
    "sympathy",
    "unverified_rumor",
    "none",
]

OrderFlowBias = Literal["BULLISH", "BEARISH", "NEUTRAL"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class VolumeAnomaly(BaseModel):
    """Output of Agent 1: Volume Scanner Agent."""

    symbol: str = Field(..., min_length=1, max_length=10)
    price: float = Field(..., gt=0)
    change_pct: float = Field(..., description="Intraday percent change")
    current_volume: int = Field(..., ge=0)
    avg_volume: int = Field(..., ge=1)
    relative_volume: float = Field(..., gt=0, description="RVOL ratio (e.g. 3.4 means 3.4x normal)")
    vwap: float = Field(..., gt=0)
    vwap_deviation_pct: float = Field(..., description="(price - vwap) / vwap * 100")
    bid_ask_spread_pct: float = Field(..., ge=0)
    bid_ask_size_ratio: float = Field(default=1.0, ge=0, description="Bid size / Ask size")
    order_flow_bias: OrderFlowBias = Field(default="NEUTRAL")
    atr_14: float = Field(..., gt=0, description="14-period ATR for stop/target sizing")
    anomaly_score: int = Field(..., ge=0, le=100, description="LLM-refined anomaly quality score")
    scanner_summary: str = Field(..., min_length=5, max_length=400)
    detected_at: datetime = Field(default_factory=utc_now)


class CatalystReport(BaseModel):
    """Output of Agent 2: News & Catalyst Reader Agent."""

    symbol: str = Field(..., min_length=1, max_length=10)
    catalyst_summary: str = Field(..., min_length=5, max_length=600)
    catalyst_category: CatalystCategory = Field(default="none")
    freshness_minutes: int = Field(default=999, ge=0, description="Age of freshest relevant headline")
    sentiment_score: float = Field(..., ge=-1.0, le=1.0, description="-1.0 strongly bearish to +1.0 strongly bullish")
    headline_count: int = Field(default=0, ge=0)
    top_headlines: list[str] = Field(default_factory=list)
    dilution_or_offering_risk: bool = Field(
        default=False,
        description="True if S-3/ATM/secondary offering or dilution language detected",
    )
    is_verified_catalyst: bool = Field(
        default=False,
        description="True if backed by primary filing, earnings release, or reputable newswire",
    )
    analyzed_at: datetime = Field(default_factory=utc_now)


class TradePlan(BaseModel):
    """Output of Agent 3: Entry & Exit Tactician Agent (with deterministic risk-sizing)."""

    symbol: str = Field(..., min_length=1, max_length=10)
    direction: Direction
    entry_price: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    take_profit: float = Field(..., gt=0)
    risk_per_share: float = Field(..., gt=0)
    reward_per_share: float = Field(..., gt=0)
    risk_reward_ratio: float = Field(..., gt=0)
    position_size: int = Field(..., ge=0, description="Exact shares, capped at <= 1% equity risk")
    dollar_risk: float = Field(..., ge=0)
    risk_pct_of_equity: float = Field(..., ge=0, le=1.05)
    notional_value: float = Field(..., ge=0)
    setup_type: str = Field(default="momentum_breakout", max_length=80)
    tactician_notes: str = Field(..., min_length=5, max_length=500)
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def validate_levels(self) -> "TradePlan":
        if self.direction == "LONG":
            if not (self.stop_loss < self.entry_price < self.take_profit):
                raise ValueError(
                    f"LONG plan requires stop_loss ({self.stop_loss}) < entry ({self.entry_price}) < take_profit ({self.take_profit})"
                )
        else:
            if not (self.take_profit < self.entry_price < self.stop_loss):
                raise ValueError(
                    f"SHORT plan requires take_profit ({self.take_profit}) < entry ({self.entry_price}) < stop_loss ({self.stop_loss})"
                )
        return self


class SkepticVerdict(BaseModel):
    """Output of Agent 4: Skeptic Agent — the SOLE final decision maker."""

    symbol: str = Field(..., min_length=1, max_length=10)
    command: SkepticCommand
    raw_llm_command: SkepticCommand | None = None
    confidence: int = Field(..., ge=0, le=100)
    flaws_identified: list[str] = Field(default_factory=list)
    reasoning: str = Field(..., min_length=10, max_length=1200)
    guardrail_override: bool = Field(
        default=False,
        description="True if programmatic guardrails downgraded BUY/SELL to SKIP",
    )
    guardrail_reason: str | None = None
    decided_at: datetime = Field(default_factory=utc_now)


class RiskCheckResult(BaseModel):
    """Deterministic pre-trade risk gate output."""

    approved: bool
    reasons: list[str] = Field(default_factory=list)
    daily_loss_pct: float = 0.0
    open_positions_count: int = 0
    kill_switch_active: bool = False


class OrderExecutionResult(BaseModel):
    """Broker execution record (only ever created when Skeptic authorizes BUY/SELL)."""

    executed: bool
    symbol: str
    side: Literal["buy", "sell"] | None = None
    qty: int = 0
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    order_id: str | None = None
    status: str = "not_submitted"
    error: str | None = None
    executed_at: datetime = Field(default_factory=utc_now)


class PositionSnapshot(BaseModel):
    symbol: str
    qty: float
    side: Literal["long", "short"] = "long"
    avg_entry_price: float
    current_price: float
    unrealized_pl: float
    unrealized_plpc: float


class AccountSnapshot(BaseModel):
    equity: float
    cash: float
    buying_power: float
    day_pnl: float
    day_pnl_pct: float
    daily_risk_used_pct: float = 0.0
    open_positions: list[PositionSnapshot] = Field(default_factory=list)
    market_open: bool = False
    market_session: str = "CLOSED"
    minutes_to_close: float | None = None
    updated_at: datetime = Field(default_factory=utc_now)


class CandleBar(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    ts: int = 0


class EquityPoint(BaseModel):
    time: str
    equity: float


class AgentStatus(BaseModel):
    name: AgentName
    label: str
    state: Literal["IDLE", "SCANNING", "ANALYZING", "COMPUTING", "DELIBERATING", "COMPLETE", "ERROR"] = "IDLE"
    active_symbol: str | None = None
    last_summary: str = "Standby — awaiting next scan cycle"
    last_updated: datetime = Field(default_factory=utc_now)
    processed_count: int = 0


class DecisionRecord(BaseModel):
    """Full end-to-end audit record of one evaluated ticker for dashboard & logs."""

    id: str
    symbol: str
    timestamp: datetime = Field(default_factory=utc_now)
    anomaly: VolumeAnomaly
    catalyst: CatalystReport
    plan: TradePlan
    verdict: SkepticVerdict
    risk_check: RiskCheckResult
    execution: OrderExecutionResult | None = None
    decision_latency_ms: float | None = None
    prompt_versions: dict[str, str] | None = None
