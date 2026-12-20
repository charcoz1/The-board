"""Realistic live market simulator for --demo mode.

Generates believable US equity volume spikes (RVOL > 2.5x), 5m candlestick bars,
catalysts (including both verified institutional catalysts and bull/bear traps so
the strict Skeptic actively rejects weak setups), and simulated paper account P&L.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from typing import Any

from core.live_prices import market_session_label
from models.schemas import (
    AccountSnapshot,
    CandleBar,
    CatalystReport,
    PositionSnapshot,
    VolumeAnomaly,
)

DEMO_SCENARIOS: list[dict[str, Any]] = [
    {
        "symbol": "NVDA",
        "base_price": 146.80,
        "change_pct": 3.45,
        "rvol": 4.2,
        "vwap_dev": 1.15,
        "spread": 0.04,
        "ba_ratio": 1.85,
        "flow": "BULLISH",
        "atr": 3.10,
        "score": 92,
        "scanner_summary": "4.2x RVOL institutional sweep above VWAP; 1.85 bid/ask size imbalance on dark-pool prints.",
        "catalyst": {
            "catalyst_summary": "Hyperscaler AI cluster order expansion confirmed in 8-K supplier update; Morgan Stanley reiterates Overweight.",
            "catalyst_category": "product",
            "freshness_minutes": 14,
            "sentiment_score": 0.82,
            "top_headlines": [
                "NVDA: Major cloud hyperscaler expands next-gen GPU rack commitment for Q2",
                "Morgan Stanley raises NVDA data-center revenue estimate following channel checks",
            ],
            "dilution_or_offering_risk": False,
            "is_verified_catalyst": True,
        },
    },
    {
        "symbol": "SMCI",
        "base_price": 41.20,
        "change_pct": 7.80,
        "rvol": 3.9,
        "vwap_dev": 4.65,
        "spread": 0.31,
        "ba_ratio": 0.92,
        "flow": "NEUTRAL",
        "atr": 2.40,
        "score": 68,
        "scanner_summary": "3.9x RVOL retail momentum burst stretched +4.65% above VWAP with widening 0.31% spread.",
        "catalyst": {
            "catalyst_summary": "Unconfirmed social media chatter regarding server contract renewal; no SEC filing or company release.",
            "catalyst_category": "unverified_rumor",
            "freshness_minutes": 48,
            "sentiment_score": 0.38,
            "top_headlines": [
                "SMCI spikes intraday on unverified X/social rumor; company has not commented",
            ],
            "dilution_or_offering_risk": False,
            "is_verified_catalyst": False,
        },
    },
    {
        "symbol": "AMD",
        "base_price": 162.40,
        "change_pct": -2.85,
        "rvol": 3.4,
        "vwap_dev": -1.35,
        "spread": 0.06,
        "ba_ratio": 0.54,
        "flow": "BEARISH",
        "atr": 3.60,
        "score": 87,
        "scanner_summary": "3.4x RVOL heavy distribution below VWAP; aggressive offer stacking (0.54 bid/ask ratio).",
        "catalyst": {
            "catalyst_summary": "Tier-1 investment bank downgrades AMD to Neutral citing near-term client CPU inventory digestion.",
            "catalyst_category": "analyst",
            "freshness_minutes": 22,
            "sentiment_score": -0.71,
            "top_headlines": [
                "Goldman Sachs trims AMD FY gross margin outlook on PC channel inventory overhang",
                "AMD slips below 20-day moving average on heavy institutional block selling",
            ],
            "dilution_or_offering_risk": False,
            "is_verified_catalyst": True,
        },
    },
    {
        "symbol": "IONQ",
        "base_price": 34.90,
        "change_pct": 5.20,
        "rvol": 5.1,
        "vwap_dev": 2.90,
        "spread": 0.28,
        "ba_ratio": 1.12,
        "flow": "BULLISH",
        "atr": 2.15,
        "score": 74,
        "scanner_summary": "5.1x RVOL high-beta spike; erratic prints near intraday high.",
        "catalyst": {
            "catalyst_summary": "Company files mixed shelf S-3 registration statement enabling up to $500M at-the-market equity offering.",
            "catalyst_category": "macro",
            "freshness_minutes": 19,
            "sentiment_score": -0.25,
            "top_headlines": [
                "IONQ files Form S-3 shelf registration for potential ATM secondary stock offering",
            ],
            "dilution_or_offering_risk": True,
            "is_verified_catalyst": True,
        },
    },
    {
        "symbol": "PLTR",
        "base_price": 78.60,
        "change_pct": 4.10,
        "rvol": 3.6,
        "vwap_dev": 1.40,
        "spread": 0.05,
        "ba_ratio": 1.72,
        "flow": "BULLISH",
        "atr": 2.05,
        "score": 90,
        "scanner_summary": "3.6x RVOL sustained accumulation holding tight above VWAP with strong institutional bid absorption.",
        "catalyst": {
            "catalyst_summary": "US Department of Defense awards $480M multi-year AIP expansion contract per official DoD release.",
            "catalyst_category": "product",
            "freshness_minutes": 11,
            "sentiment_score": 0.86,
            "top_headlines": [
                "DoD awards Palantir $480M enterprise AI platform contract expansion",
                "PLTR commercial & government backlog accelerates on verified contract win",
            ],
            "dilution_or_offering_risk": False,
            "is_verified_catalyst": True,
        },
    },
    {
        "symbol": "TSLA",
        "base_price": 268.50,
        "change_pct": 1.95,
        "rvol": 2.8,
        "vwap_dev": 0.85,
        "spread": 0.04,
        "ba_ratio": 1.38,
        "flow": "BULLISH",
        "atr": 6.40,
        "score": 81,
        "scanner_summary": "2.8x RVOL opening range breakout on tight spread and steady call-sweep delta hedging.",
        "catalyst": {
            "catalyst_summary": "Quarterly vehicle delivery consensus revised higher after China weekly insured registration beat.",
            "catalyst_category": "earnings",
            "freshness_minutes": 35,
            "sentiment_score": 0.64,
            "top_headlines": [
                "Tesla China weekly insured registrations rise 18% WoW ahead of quarter-end",
            ],
            "dilution_or_offering_risk": False,
            "is_verified_catalyst": True,
        },
    },
]


class DemoMarketFeed:
    """Stateful realistic simulator for --demo mode."""

    def __init__(self, starting_equity: float = 100_000.0) -> None:
        self.starting_equity = starting_equity
        self.equity = starting_equity + 1_420.50
        self.cash = 68_420.50
        self._cursor = 0
        self._cycle = 0
        self._opened_cycle: dict[str, int] = {"MSFT": 0, "AVGO": 0}
        self._positions: dict[str, PositionSnapshot] = {
            "MSFT": PositionSnapshot(
                symbol="MSFT",
                qty=45,
                side="long",
                avg_entry_price=432.10,
                current_price=438.45,
                unrealized_pl=285.75,
                unrealized_plpc=1.47,
            ),
            "AVGO": PositionSnapshot(
                symbol="AVGO",
                qty=60,
                side="long",
                avg_entry_price=181.20,
                current_price=184.90,
                unrealized_pl=222.00,
                unrealized_plpc=2.04,
            ),
        }

    def initial_equity_curve(self, points: int = 36) -> list[tuple[str, float]]:
        """Generate a realistic intraday equity curve leading up to current equity."""
        now = datetime.now(timezone.utc)
        curve: list[tuple[str, float]] = []
        val = self.starting_equity - 180.0
        for i in range(points):
            t = (now - timedelta(minutes=(points - i) * 5)).strftime("%H:%M")
            drift = 44.0 + math.sin(i * 0.45) * 95.0 + random.uniform(-65.0, 85.0)
            val = max(self.starting_equity - 900.0, val + drift)
            curve.append((t, round(val, 2)))
        self.equity = curve[-1][1]
        return curve

    def next_scenario(self) -> tuple[VolumeAnomaly, CatalystReport, list[CandleBar]]:
        """Cycle through realistic scenarios with slight live price jitter."""
        raw = DEMO_SCENARIOS[self._cursor % len(DEMO_SCENARIOS)]
        self._cursor += 1

        jitter = random.uniform(-0.004, 0.004)
        price = round(raw["base_price"] * (1.0 + jitter), 2)
        vwap = round(price / (1.0 + raw["vwap_dev"] / 100.0), 2)
        avg_vol = random.randint(4_500_000, 18_000_000)
        rvol = round(raw["rvol"] + random.uniform(-0.2, 0.35), 2)
        curr_vol = int(avg_vol * rvol)

        anomaly = VolumeAnomaly(
            symbol=raw["symbol"],
            price=price,
            change_pct=round(raw["change_pct"] + random.uniform(-0.25, 0.25), 2),
            current_volume=curr_vol,
            avg_volume=avg_vol,
            relative_volume=rvol,
            vwap=vwap,
            vwap_deviation_pct=raw["vwap_dev"],
            bid_ask_spread_pct=raw["spread"],
            bid_ask_size_ratio=raw["ba_ratio"],
            order_flow_bias=raw["flow"],
            atr_14=raw["atr"],
            anomaly_score=raw["score"],
            scanner_summary=raw["scanner_summary"],
        )

        cat = raw["catalyst"]
        catalyst = CatalystReport(
            symbol=raw["symbol"],
            catalyst_summary=cat["catalyst_summary"],
            catalyst_category=cat["catalyst_category"],
            freshness_minutes=cat["freshness_minutes"],
            sentiment_score=cat["sentiment_score"],
            headline_count=len(cat["top_headlines"]),
            top_headlines=list(cat["top_headlines"]),
            dilution_or_offering_risk=cat["dilution_or_offering_risk"],
            is_verified_catalyst=cat["is_verified_catalyst"],
        )

        candles = self.generate_candles(price, raw["atr"], raw["change_pct"])
        return anomaly, catalyst, candles

    def generate_candles(self, last_price: float, atr: float, change_pct: float, count: int = 40) -> list[CandleBar]:
        now = datetime.now(timezone.utc)
        bars: list[CandleBar] = []
        trend_step = (last_price * (change_pct / 100.0)) / count
        px = last_price - trend_step * count
        step_vol = atr * 0.14

        for i in range(count):
            t = (now - timedelta(minutes=(count - i) * 5)).strftime("%H:%M")
            o = px
            delta = trend_step + random.uniform(-step_vol, step_vol)
            c = max(1.0, o + delta)
            h = max(o, c) + random.uniform(0.02, step_vol * 0.8)
            l = max(0.5, min(o, c) - random.uniform(0.02, step_vol * 0.8))
            vol = int(random.uniform(120_000, 480_000) * (2.6 if i > count - 6 else 1.0))
            bars.append(
                CandleBar(
                    time=t,
                    open=round(o, 2),
                    high=round(h, 2),
                    low=round(l, 2),
                    close=round(c, 2),
                    volume=vol,
                )
            )
            px = c
        return bars

    def get_account_snapshot(self) -> AccountSnapshot:
        """Return live-ticking simulated account snapshot."""
        # Slight mark-to-market drift on open positions
        total_upl = 0.0
        for sym, pos in self._positions.items():
            tick = pos.current_price * random.uniform(-0.0012, 0.0018)
            pos.current_price = round(max(1.0, pos.current_price + tick), 2)
            diff = (pos.current_price - pos.avg_entry_price) * (1 if pos.side == "long" else -1)
            pos.unrealized_pl = round(diff * pos.qty, 2)
            pos.unrealized_plpc = round((diff / pos.avg_entry_price) * 100.0, 2)
            total_upl += pos.unrealized_pl

        self.equity = round(self.equity + random.uniform(-45.0, 75.0), 2)
        day_pnl = round(self.equity - self.starting_equity, 2)
        day_pnl_pct = round((day_pnl / self.starting_equity) * 100.0, 2)
        risk_used = round(abs(min(0.0, day_pnl_pct)), 2)

        session = market_session_label()
        session_open = session == "OPEN"
        return AccountSnapshot(
            equity=self.equity,
            cash=round(self.cash, 2),
            buying_power=round(self.cash * 2.0, 2),
            day_pnl=day_pnl,
            day_pnl_pct=day_pnl_pct,
            daily_risk_used_pct=risk_used,
            open_positions=list(self._positions.values()),
            market_open=session_open,
            market_session="DEMO_LIVE" if session_open else session,
            updated_at=datetime.now(timezone.utc),
        )

    def simulate_fill(self, symbol: str, side: str, qty: int, entry_price: float) -> dict[str, Any] | None:
        """Open a simulated position. Returns a closed-position snapshot if one was rotated out."""
        closed: dict[str, Any] | None = None
        if len(self._positions) >= 4:
            # Rotate oldest simulated position to keep demo active
            oldest = next(iter(self._positions))
            closed = self._close_position(oldest, reason="rotated")
        self._positions[symbol] = PositionSnapshot(
            symbol=symbol,
            qty=qty,
            side="long" if side == "buy" else "short",
            avg_entry_price=entry_price,
            current_price=entry_price,
            unrealized_pl=0.0,
            unrealized_plpc=0.0,
        )
        self._opened_cycle[symbol] = self._cycle
        return closed

    def advance_cycle(self) -> None:
        self._cycle += 1

    def close_aged_positions(self, max_age_cycles: int = 2) -> list[dict[str, Any]]:
        """Close demo positions that have aged enough for a simulated outcome."""
        closed: list[dict[str, Any]] = []
        for symbol in list(self._positions):
            opened = int(self._opened_cycle.get(symbol, 0))
            if self._cycle - opened >= max_age_cycles:
                snapshot = self._close_position(symbol, reason="aged")
                if snapshot:
                    closed.append(snapshot)
        return closed

    def _close_position(self, symbol: str, reason: str = "aged") -> dict[str, Any] | None:
        pos = self._positions.pop(symbol, None)
        self._opened_cycle.pop(symbol, None)
        if pos is None:
            return None
        # Deterministic demo outcome: winners drift further in-favor, losers fade.
        favorable = (hash(symbol) + self._cycle) % 3 != 0
        drift = 0.012 if favorable else -0.009
        direction = 1.0 if pos.side == "long" else -1.0
        exit_price = round(max(0.5, pos.avg_entry_price * (1.0 + drift * direction)), 2)
        return {
            "symbol": symbol,
            "side": "buy" if pos.side == "long" else "sell",
            "qty": int(pos.qty),
            "entry_price": float(pos.avg_entry_price),
            "exit_price": exit_price,
            "reason": reason,
        }
