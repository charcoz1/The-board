"""Social-strategy playbook: popular day-trading setups, their known failure modes, and a
shadow tracker that measures how each one ACTUALLY performs on this desk's tickers.

Why this exists
---------------
Strategies posted on social media come with win rates nobody can verify. Instead of trusting
them, the desk encodes each one as (a) deterministic entry rules and (b) the failure modes
("traps") its own critics and replications report. Every candidate the scanner finds is
tagged with the strategies it matches and the traps present. Each match becomes a SHADOW
signal (never an order) marked to stop / target / time, so the desk builds its own record:

    "ORB without high relative volume: 1W 6L, -0.71R"  -> a lesson learned from mistakes

Governance
----------
* Shadow signals never reach the broker and never change a live rule.
* Nothing here is a statistical conclusion under MIN_SAMPLE_SIZE (50) closed signals.
* The playbook only reaches Tim's / Elijah's prompts when the OWNER sets
  PLAYBOOK_LIVE_CONTEXT=true. Bots cannot flip that switch.
"""

from __future__ import annotations

import json
import random
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Callable

from core.features import classify_trend, rsi_14
from core.guardrails import MIN_SAMPLE_SIZE

NY_TZ = ZoneInfo("America/New_York")
TARGET_R = 2.0
MAX_SIGNAL_AGE_MINUTES = 390  # a signal lives until the session ends (flat before the bell)
RESIGNAL_COOLDOWN_MINUTES = 30


@dataclass(frozen=True)
class Strategy:
    id: str
    name: str
    approved_setup: str  # must be one of trade_journal.APPROVED_SETUPS
    source: str
    claimed: str
    evidence: str  # honest grade of the public evidence
    rules: tuple[str, ...]
    traps: dict[str, str]  # trap id -> plain-language failure mode


PLAYBOOK: tuple[Strategy, ...] = (
    Strategy(
        id="ORB_IN_PLAY",
        name="5-min ORB · stocks in play",
        approved_setup="ORB_BREAKOUT",
        source="Zarattini, Barbon & Aziz (2024) working paper; widely shared on X / YouTube",
        claimed="Sharpe 2.8, +1,600% net 2016-2023 on the top-20 stocks in play",
        evidence="B — peer-style paper + replications; edge shrinks or vanishes without the in-play filter and after costs",
        rules=(
            "Within the first 2 hours, price breaks the opening 5-minute range",
            "Trade in the direction of the break, with the day's move",
            "Only on stocks in play: relative volume well above normal",
        ),
        traps={
            "not_in_play": "Relative volume under 2x — the paper's edge comes from stocks in play",
            "late_breakout": "Breakout more than 60 minutes after the open",
            "wide_spread": "Spread above 0.15% — costs are what kill ORB in replications",
            "extended": "Already more than 2.5% away from VWAP (chasing)",
        },
    ),
    Strategy(
        id="VWAP_RECLAIM",
        name="VWAP reclaim",
        approved_setup="VWAP_RECLAIM",
        source="Popular across TradingView, FinTwit and trading-journal blogs",
        claimed="~59% win rate, profit factor 2.75 (author's own backtest, 125 parameter sets tried)",
        evidence="C — self-reported, heavy parameter search (overfitting risk)",
        rules=(
            "Price spends several bars on the wrong side of VWAP",
            "Then closes back through VWAP with volume",
            "Trade in the direction of the reclaim",
        ),
        traps={
            "against_trend": "Reclaim against the intraday trend",
            "chop": "Four or more VWAP crosses in the last hour — a chop day",
            "no_volume": "Relative volume under 1.5x — reclaim without participation",
        },
    ),
    Strategy(
        id="SWEEP_REVERSAL",
        name="Liquidity sweep → VWAP reversal",
        approved_setup="VWAP_RECLAIM",
        source="ICT-style setup, heavily posted on TikTok / X / TradingView",
        claimed="65-75% on 'properly identified' sweeps (vendor figure, unsourced)",
        evidence="D — no independent backtest found",
        rules=(
            "Price takes out a recent swing high / low (the sweep)",
            "Then closes back inside the range",
            "And reclaims VWAP in the reversal direction",
        ),
        traps={
            "trend_day": "Fading a strong one-directional trend day",
            "news_driven": "A fresh verified catalyst is driving the move being faded",
            "no_volume": "Relative volume under 1.5x",
        },
    ),
    Strategy(
        id="EMA9_PULLBACK",
        name="9-EMA pullback",
        approved_setup="PULLBACK_CONTINUATION",
        source="Classic momentum-trader setup; countless TradingView scripts",
        claimed="52.5% win rate, profit factor 1.18 over 120 trades (single author)",
        evidence="C — thin edge even in the author's own test; costs can erase it",
        rules=(
            "9 EMA above 20 EMA and price above VWAP (mirror for shorts)",
            "Price pulls back to touch the 9 EMA",
            "And closes back on the trend side",
        ),
        traps={
            "extended_rsi": "RSI above 75 / below 25 — late in the move",
            "chop": "Four or more VWAP crosses in the last hour",
            "midday": "Lunch session (11:30-14:00 ET) — low participation",
        },
    ),
    Strategy(
        id="CATALYST_GAP_GO",
        name="Catalyst gap-and-go",
        approved_setup="CATALYST_MOMENTUM",
        source="Small-cap momentum community (YouTube / Discord day-trading rooms)",
        claimed="Popular; rarely quantified",
        evidence="D — no independent backtest found",
        rules=(
            "Verified fresh catalyst",
            "Move of 3%+ on 3x+ relative volume",
            "Price holding the VWAP side of the move",
        ),
        traps={
            "dilution": "Dilution / offering risk flagged by Cray",
            "chase": "More than 3% extended from VWAP",
            "stale_news": "Catalyst more than 2 hours old",
            "late": "More than 90 minutes after the open",
        },
    ),
)

STRATEGY_BY_ID = {s.id: s for s in PLAYBOOK}


@dataclass
class PlaybookMatch:
    strategy_id: str
    direction: str  # LONG | SHORT
    traps: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def strategy(self) -> Strategy:
        return STRATEGY_BY_ID[self.strategy_id]

    @property
    def clean(self) -> bool:
        return not self.traps

    def to_dict(self) -> dict[str, Any]:
        s = self.strategy
        return {
            "strategy_id": s.id,
            "name": s.name,
            "approved_setup": s.approved_setup,
            "direction": self.direction,
            "traps": list(self.traps),
            "trap_labels": [s.traps.get(t, t) for t in self.traps],
            "clean": self.clean,
            "note": self.note,
        }


# --------------------------------------------------------------------------- helpers
def _f(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if out == out else default  # NaN guard


def _bars(raw: Any) -> list[dict[str, float]]:
    out: list[dict[str, float]] = []
    for bar in raw or []:
        if hasattr(bar, "model_dump"):
            bar = bar.model_dump()
        if not isinstance(bar, dict):
            continue
        o, h, l, c = _f(bar.get("open")), _f(bar.get("high")), _f(bar.get("low")), _f(bar.get("close"))
        if min(o, h, l, c) <= 0:
            continue
        out.append(
            {"open": o, "high": h, "low": l, "close": c, "volume": _f(bar.get("volume")), "time": str(bar.get("time") or "")}
        )
    return out


def session_open_utc(now: datetime | None = None) -> datetime:
    """Today's 09:30 New York open, as a UTC datetime."""
    now = now or datetime.now(timezone.utc)
    ny = now.astimezone(NY_TZ)
    return ny.replace(hour=9, minute=30, second=0, microsecond=0).astimezone(timezone.utc)


def minutes_since_open(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    return (now - session_open_utc(now)).total_seconds() / 60.0


def _session_slice(bars: list[dict[str, Any]], open_label: str | None) -> tuple[list[dict[str, Any]], bool]:
    """Bars from the opening bar onward. Second value says whether the open bar was found."""
    if open_label:
        for i in range(len(bars) - 1, -1, -1):
            if bars[i].get("time") == open_label:
                return bars[i:], True
    return bars, False


def _ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    k = 2.0 / (period + 1)
    ema = values[0]
    for v in values[1:]:
        ema = v * k + ema * (1 - k)
    return ema


def _running_vwap(bars: list[dict[str, float]]) -> list[float]:
    out: list[float] = []
    pv = vol = 0.0
    for b in bars:
        typical = (b["high"] + b["low"] + b["close"]) / 3.0
        v = b["volume"] or 1.0
        pv += typical * v
        vol += v
        out.append(pv / vol if vol else typical)
    return out


def _vwap_crosses(bars: list[dict[str, float]], lookback: int = 12) -> int:
    if len(bars) < 3:
        return 0
    vw = _running_vwap(bars)
    sides = [1 if b["close"] >= v else -1 for b, v in zip(bars, vw)][-lookback:]
    return sum(1 for a, b in zip(sides, sides[1:]) if a != b)


def signal_risk(bars: list[dict[str, Any]], price: float, daily_atr: float = 0.0) -> float:
    """Dollar distance from entry to stop (1R). Shared by the live ledger and the history study.

    1.5x the average true range of the last 14 five-minute bars, never tighter than 0.25% of
    price. Falls back to a quarter of the daily ATR when there are too few intraday bars.
    """
    floor = price * 0.0025
    recent = bars[-15:] if bars else []
    if len(recent) >= 15:
        trs = [
            max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"]))
            for a, b in zip(recent, recent[1:])
        ]
        return max(1.5 * sum(trs) / len(trs), floor)
    return max(daily_atr * 0.25, floor)


def build_context(
    *,
    anomaly: Any,
    catalyst: Any = None,
    bars: Any = None,
    minutes_since_open: float | None = None,
    open_bar_label: str | None = None,
) -> dict[str, Any]:
    """Flatten the desk's own objects into the plain dict the detectors read.

    `open_bar_label` is the "HH:MM" label of the session's first 5-minute bar (same clock the
    candle feed uses). When that bar is present, VWAP and the opening range are anchored to it.
    """
    get = (lambda o, k, d=None: getattr(o, k, d) if not isinstance(o, dict) else o.get(k, d))
    session, anchored = _session_slice(_bars(bars), open_bar_label)
    return {
        "anchored": anchored,
        "symbol": str(get(anomaly, "symbol", "")).upper(),
        "price": _f(get(anomaly, "price")),
        "change_pct": _f(get(anomaly, "change_pct")),
        "rvol": _f(get(anomaly, "relative_volume")),
        "vwap": _f(get(anomaly, "vwap")),
        "vwap_dev_pct": _f(get(anomaly, "vwap_deviation_pct")),
        "spread_pct": _f(get(anomaly, "bid_ask_spread_pct")),
        "atr": _f(get(anomaly, "atr_14")),
        "catalyst_verified": bool(get(catalyst, "is_verified_catalyst", False)) if catalyst is not None else False,
        "sentiment": _f(get(catalyst, "sentiment_score")) if catalyst is not None else 0.0,
        "dilution": bool(get(catalyst, "dilution_or_offering_risk", False)) if catalyst is not None else False,
        "freshness_minutes": _f(get(catalyst, "freshness_minutes"), 9999.0) if catalyst is not None else 9999.0,
        "bars": session,
        "minutes_since_open": minutes_since_open,
    }


# --------------------------------------------------------------------------- detectors
def _detect_orb(ctx: dict[str, Any]) -> PlaybookMatch | None:
    mso = ctx["minutes_since_open"]
    if mso is None or not (5 <= mso <= 120):
        return None
    bars, price = ctx["bars"], ctx["price"]
    direction = None
    if ctx.get("anchored") and len(bars) >= 2:
        opening = bars[0]
        if price > opening["high"]:
            direction = "LONG"
        elif price < opening["low"]:
            direction = "SHORT"
        note = f"opening range {opening['low']:.2f}-{opening['high']:.2f}"
    else:
        # No session bars: fall back to a move with the VWAP side confirming it.
        if ctx["change_pct"] >= 1.5 and ctx["vwap_dev_pct"] > 0:
            direction = "LONG"
        elif ctx["change_pct"] <= -1.5 and ctx["vwap_dev_pct"] < 0:
            direction = "SHORT"
        note = "opening range inferred (no session bars)"
    if not direction:
        return None
    traps = []
    if ctx["rvol"] < 2.0:
        traps.append("not_in_play")
    if mso > 60:
        traps.append("late_breakout")
    if ctx["spread_pct"] > 0.15:
        traps.append("wide_spread")
    if abs(ctx["vwap_dev_pct"]) > 2.5:
        traps.append("extended")
    return PlaybookMatch("ORB_IN_PLAY", direction, traps, note)


def _detect_vwap_reclaim(ctx: dict[str, Any]) -> PlaybookMatch | None:
    bars = ctx["bars"]
    if len(bars) < 6:
        return None
    vw = _running_vwap(bars)
    sides = [1 if b["close"] >= v else -1 for b, v in zip(bars, vw)]
    last, prior = sides[-1], sides[-7:-1]
    if last == 1 and prior.count(-1) >= 3 and sides[-2] == -1:
        direction = "LONG"
    elif last == -1 and prior.count(1) >= 3 and sides[-2] == 1:
        direction = "SHORT"
    else:
        return None
    traps = []
    trend = classify_trend(bars)
    if (direction == "LONG" and trend == "DOWN") or (direction == "SHORT" and trend == "UP"):
        traps.append("against_trend")
    if _vwap_crosses(bars) >= 4:
        traps.append("chop")
    if ctx["rvol"] < 1.5:
        traps.append("no_volume")
    return PlaybookMatch("VWAP_RECLAIM", direction, traps, f"reclaimed VWAP {vw[-1]:.2f}")


def _detect_sweep_reversal(ctx: dict[str, Any]) -> PlaybookMatch | None:
    bars = ctx["bars"]
    if len(bars) < 14:
        return None
    window, recent = bars[-23:-3], bars[-3:]
    if len(window) < 8:
        return None
    swing_low = min(b["low"] for b in window)
    swing_high = max(b["high"] for b in window)
    vwap = _running_vwap(bars)[-1]
    last_close = bars[-1]["close"]
    direction = None
    if min(b["low"] for b in recent) < swing_low and last_close > swing_low and last_close > vwap:
        direction, level = "LONG", swing_low
    elif max(b["high"] for b in recent) > swing_high and last_close < swing_high and last_close < vwap:
        direction, level = "SHORT", swing_high
    if not direction:
        return None
    traps = []
    trend = classify_trend(bars)
    if (direction == "LONG" and trend == "DOWN") or (direction == "SHORT" and trend == "UP"):
        traps.append("trend_day")
    opposing = ctx["sentiment"] < -0.3 if direction == "LONG" else ctx["sentiment"] > 0.3
    if ctx["catalyst_verified"] and ctx["freshness_minutes"] <= 60 and opposing:
        traps.append("news_driven")
    if ctx["rvol"] < 1.5:
        traps.append("no_volume")
    return PlaybookMatch("SWEEP_REVERSAL", direction, traps, f"swept {level:.2f} and reclaimed")


def _detect_ema_pullback(ctx: dict[str, Any]) -> PlaybookMatch | None:
    bars = ctx["bars"]
    if len(bars) < 21:
        return None
    closes = [b["close"] for b in bars]
    ema9, ema20 = _ema(closes[-30:], 9), _ema(closes[-40:], 20)
    vwap = _running_vwap(bars)[-1]
    last = bars[-1]
    direction = None
    if ema9 > ema20 and last["close"] > vwap and last["low"] <= ema9 * 1.001 and last["close"] > ema9:
        direction = "LONG"
    elif ema9 < ema20 and last["close"] < vwap and last["high"] >= ema9 * 0.999 and last["close"] < ema9:
        direction = "SHORT"
    if not direction:
        return None
    traps = []
    rsi = rsi_14(bars)
    if (direction == "LONG" and rsi > 75) or (direction == "SHORT" and rsi < 25):
        traps.append("extended_rsi")
    if _vwap_crosses(bars) >= 4:
        traps.append("chop")
    mso = ctx["minutes_since_open"]
    if mso is not None and 120 <= mso <= 270:
        traps.append("midday")
    return PlaybookMatch("EMA9_PULLBACK", direction, traps, f"tagged 9 EMA {ema9:.2f}")


def _detect_catalyst_gap_go(ctx: dict[str, Any]) -> PlaybookMatch | None:
    if not ctx["catalyst_verified"] or abs(ctx["change_pct"]) < 3.0 or ctx["rvol"] < 3.0:
        return None
    if ctx["change_pct"] > 0 and ctx["sentiment"] > 0 and ctx["vwap_dev_pct"] >= 0:
        direction = "LONG"
    elif ctx["change_pct"] < 0 and ctx["sentiment"] < 0 and ctx["vwap_dev_pct"] <= 0:
        direction = "SHORT"
    else:
        return None
    traps = []
    if ctx["dilution"]:
        traps.append("dilution")
    if abs(ctx["vwap_dev_pct"]) > 3.0:
        traps.append("chase")
    if ctx["freshness_minutes"] > 120:
        traps.append("stale_news")
    mso = ctx["minutes_since_open"]
    if mso is not None and mso > 90:
        traps.append("late")
    return PlaybookMatch("CATALYST_GAP_GO", direction, traps, "verified catalyst with volume")


DETECTORS: tuple[Callable[[dict[str, Any]], PlaybookMatch | None], ...] = (
    _detect_orb,
    _detect_vwap_reclaim,
    _detect_sweep_reversal,
    _detect_ema_pullback,
    _detect_catalyst_gap_go,
)


def match_playbook(ctx: dict[str, Any]) -> list[PlaybookMatch]:
    """Every playbook strategy this candidate matches right now, with the traps present."""
    if _f(ctx.get("price")) <= 0:
        return []
    matches: list[PlaybookMatch] = []
    for detect in DETECTORS:
        try:
            hit = detect(ctx)
        except Exception:
            hit = None
        if hit:
            matches.append(hit)
    return matches


# --------------------------------------------------------------------------- shadow tracker
def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _bucket(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    wins = sum(1 for r in rows if _f(r["result_r"]) > 0)
    expectancy = round(sum(_f(r["result_r"]) for r in rows) / n, 3) if n else 0.0
    return {
        "closed": n,
        "wins": wins,
        "losses": n - wins,
        "win_rate": round(wins / n * 100.0, 1) if n else 0.0,
        "expectancy_r": expectancy,
        "eligible": n >= MIN_SAMPLE_SIZE,
        "sample_label": f"{n} / {MIN_SAMPLE_SIZE}" + ("" if n >= MIN_SAMPLE_SIZE else " — NOT ENOUGH DATA"),
    }


class PlaybookTracker:
    """SQLite-backed shadow ledger for playbook signals. Never talks to the broker."""

    def __init__(self, db_path: str | Path, *, demo: bool = False) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.demo = demo
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS playbook_signals (
                    signal_id TEXT PRIMARY KEY,
                    ts TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    entry REAL NOT NULL,
                    stop REAL NOT NULL,
                    target REAL NOT NULL,
                    traps TEXT NOT NULL DEFAULT '[]',
                    note TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'open',
                    exit_price REAL,
                    exit_reason TEXT,
                    result_r REAL,
                    closed_ts TEXT,
                    desk_verdict TEXT,
                    marks INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS engine_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, candidate_id INTEGER NOT NULL, "
                "name TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL, qty INTEGER NOT NULL, entry REAL NOT NULL, stop REAL NOT NULL, "
                "target REAL NOT NULL, status TEXT NOT NULL, note TEXT)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS mutation_study (id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS history_study (id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _rows(self, where: str = "", params: tuple = ()) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM playbook_signals {where}", params).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            try:
                item["traps"] = json.loads(item.get("traps") or "[]")
            except ValueError:
                item["traps"] = []
            out.append(item)
        return out

    # -- writes -------------------------------------------------------------
    def record(
        self,
        matches: list[PlaybookMatch],
        *,
        symbol: str,
        price: float,
        atr: float,
        bars: Any = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Open one shadow signal per match (deduped per strategy+symbol). Returns the new rows."""
        now = now or _utc_now()
        symbol = symbol.upper()
        price, atr = _f(price), _f(atr)
        if price <= 0:
            return []
        risk = signal_risk(_bars(bars), price, atr)
        # Demo has a handful of looping tickers: only an OPEN signal blocks a new one there.
        cooldown = 0 if self.demo else RESIGNAL_COOLDOWN_MINUTES
        cutoff = (now - timedelta(minutes=cooldown)).isoformat() if cooldown else "9999"
        opened: list[dict[str, Any]] = []
        with self._connect() as conn:
            for m in matches:
                dup = conn.execute(
                    "SELECT 1 FROM playbook_signals WHERE strategy_id=? AND symbol=? AND (status='open' OR ts>=?) LIMIT 1",
                    (m.strategy_id, symbol, cutoff),
                ).fetchone()
                if dup:
                    continue
                sign = 1.0 if m.direction == "LONG" else -1.0
                row = {
                    "signal_id": uuid.uuid4().hex[:12],
                    "ts": now.isoformat(),
                    "strategy_id": m.strategy_id,
                    "symbol": symbol,
                    "direction": m.direction,
                    "entry": round(price, 4),
                    "stop": round(price - sign * risk, 4),
                    "target": round(price + sign * risk * TARGET_R, 4),
                    "traps": json.dumps(m.traps),
                    "note": m.note,
                }
                conn.execute(
                    "INSERT INTO playbook_signals(signal_id, ts, strategy_id, symbol, direction, entry, stop, target, traps, note)"
                    " VALUES(:signal_id, :ts, :strategy_id, :symbol, :direction, :entry, :stop, :target, :traps, :note)",
                    row,
                )
                row["traps"] = list(m.traps)
                opened.append(row)
        return opened

    def attach_verdict(self, symbol: str, command: str) -> None:
        """Remember what the live desk decided on a symbol with open shadow signals."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE playbook_signals SET desk_verdict=? WHERE symbol=? AND status='open' AND desk_verdict IS NULL",
                (str(command).upper(), symbol.upper()),
            )

    def mark(
        self,
        prices: dict[str, float],
        *,
        now: datetime | None = None,
        flatten: bool = False,
    ) -> list[dict[str, Any]]:
        """Mark open signals to stop / target / time using the latest sampled quotes.

        Resolution uses sampled quotes (one per scan cycle), not tick data: a signal that
        touches its target and reverses between samples is missed. Stops are filled at the
        sampled price (capped at -1.5R); targets are filled at exactly +TARGET_R.
        """
        now = now or _utc_now()
        prices = {str(k).upper(): _f(v) for k, v in (prices or {}).items()}
        closed: list[dict[str, Any]] = []
        for sig in self._rows("WHERE status='open'"):
            entry, stop, target = _f(sig["entry"]), _f(sig["stop"]), _f(sig["target"])
            sign = 1.0 if sig["direction"] == "LONG" else -1.0
            risk = abs(entry - stop) or 1e-9
            px = prices.get(sig["symbol"], 0.0)
            reason = None
            result = 0.0
            if self.demo:
                # Demo mode has no moving quotes: resolve on a seeded coin weighted by traps.
                if int(sig.get("marks") or 0) >= 2:
                    rng = random.Random(sig["signal_id"])
                    win = rng.random() < max(0.15, 0.58 - 0.17 * len(sig["traps"]))
                    reason, result = ("target", TARGET_R) if win else ("stop", -1.0)
                    px = target if win else stop
            elif px > 0:
                move_r = (px - entry) * sign / risk
                age_min = (now - datetime.fromisoformat(sig["ts"])).total_seconds() / 60.0
                if move_r <= -1.0:
                    reason, result = "stop", max(-1.5, round(move_r, 3))
                elif move_r >= TARGET_R:
                    reason, result = "target", TARGET_R
                elif flatten or age_min >= MAX_SIGNAL_AGE_MINUTES:
                    reason, result = "time", round(move_r, 3)
            with self._connect() as conn:
                if reason:
                    conn.execute(
                        "UPDATE playbook_signals SET status='closed', exit_price=?, exit_reason=?, result_r=?, closed_ts=?, marks=marks+1 WHERE signal_id=?",
                        (round(px, 4), reason, result, now.isoformat(), sig["signal_id"]),
                    )
                    sig.update(status="closed", exit_price=px, exit_reason=reason, result_r=result)
                    closed.append(sig)
                else:
                    conn.execute("UPDATE playbook_signals SET marks=marks+1 WHERE signal_id=?", (sig["signal_id"],))
        return closed

    # -- history study ------------------------------------------------------
    def save_history(self, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO history_study(id, payload, updated_at) VALUES(1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                (json.dumps(payload), _utc_now().isoformat()),
            )

    def save_mutations(self, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO mutation_study(id, payload, updated_at) VALUES(1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                (json.dumps(payload), _utc_now().isoformat()),
            )

    def record_engine_order(self, **row: Any) -> None:
        try:
            from core.activity import ACTIVITY

            ACTIVITY.order(row)
        except Exception:
            pass
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO engine_orders(ts, candidate_id, name, symbol, side, qty, entry, stop, target, status, note) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_utc_now().isoformat(), int(row["candidate_id"]), str(row["name"]), str(row["symbol"]).upper(), str(row["side"]),
                 int(row["qty"]), float(row["entry"]), float(row["stop"]), float(row["target"]), str(row["status"]), str(row.get("note") or "")[:300]),
            )

    def engine_orders(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM engine_orders ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def mutations(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM mutation_study WHERE id = 1").fetchone()
        try:
            return json.loads(row["payload"]) if row else None
        except ValueError:
            return None

    def history(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM history_study WHERE id = 1").fetchone()
        if not row:
            return None
        try:
            return json.loads(row["payload"])
        except ValueError:
            return None

    # -- reads --------------------------------------------------------------
    def open_symbols(self) -> list[str]:
        return sorted({r["symbol"] for r in self._rows("WHERE status='open'")})

    def stats(self) -> dict[str, Any]:
        closed = self._rows("WHERE status='closed'")
        open_rows = self._rows("WHERE status='open'")
        out: dict[str, Any] = {}
        for s in PLAYBOOK:
            mine = [r for r in closed if r["strategy_id"] == s.id]
            clean = [r for r in mine if not r["traps"]]
            trapped = [r for r in mine if r["traps"]]
            traps = {}
            for trap_id, label in s.traps.items():
                with_trap = [r for r in mine if trap_id in r["traps"]]
                traps[trap_id] = {"label": label, **_bucket(with_trap)}
            out[s.id] = {
                **_bucket(mine),
                "open": sum(1 for r in open_rows if r["strategy_id"] == s.id),
                "clean": _bucket(clean),
                "trapped": _bucket(trapped),
                "traps": traps,
            }
        return out

    def lessons(self, limit: int = 8) -> list[dict[str, Any]]:
        """Mistakes worth remembering: traps that have actually cost shadow R on this desk."""
        stats = self.stats()
        lessons: list[dict[str, Any]] = []
        for s in PLAYBOOK:
            st = stats[s.id]
            for trap_id, bucket in st["traps"].items():
                if bucket["closed"] < 3:
                    continue
                clean = st["clean"]
                delta = round(bucket["expectancy_r"] - clean["expectancy_r"], 3) if clean["closed"] else None
                lessons.append(
                    {
                        "strategy_id": s.id,
                        "strategy": s.name,
                        "trap_id": trap_id,
                        "trap": bucket["label"],
                        "closed": bucket["closed"],
                        "wins": bucket["wins"],
                        "losses": bucket["losses"],
                        "expectancy_r": bucket["expectancy_r"],
                        "vs_clean_r": delta,
                        "eligible": bucket["eligible"],
                        "sample_label": bucket["sample_label"],
                        "text": (
                            f"{s.name}: with '{bucket['label'].split(' — ')[0]}' "
                            f"{bucket['wins']}W {bucket['losses']}L, {bucket['expectancy_r']:+.2f}R"
                        ),
                    }
                )
        lessons.sort(key=lambda item: item["expectancy_r"])
        return lessons[:limit]

    def snapshot(self, *, live_context: bool = False) -> dict[str, Any]:
        stats = self.stats()
        recent = sorted(self._rows(), key=lambda r: r["ts"], reverse=True)[:14]
        return {
            "min_sample_size": MIN_SAMPLE_SIZE,
            "live_context": bool(live_context),
            "demo": self.demo,
            "strategies": [
                {
                    "id": s.id,
                    "name": s.name,
                    "approved_setup": s.approved_setup,
                    "source": s.source,
                    "claimed": s.claimed,
                    "evidence": s.evidence,
                    "rules": list(s.rules),
                    "stats": stats[s.id],
                }
                for s in PLAYBOOK
            ],
            "recent": [
                {
                    **{k: r[k] for k in ("signal_id", "ts", "strategy_id", "symbol", "direction", "entry", "stop", "target", "status", "exit_reason", "result_r", "desk_verdict", "note")},
                    "name": STRATEGY_BY_ID[r["strategy_id"]].name if r["strategy_id"] in STRATEGY_BY_ID else r["strategy_id"],
                    "traps": r["traps"],
                    "trap_labels": [
                        STRATEGY_BY_ID[r["strategy_id"]].traps.get(t, t).split(" — ")[0] if r["strategy_id"] in STRATEGY_BY_ID else t
                        for t in r["traps"]
                    ],
                }
                for r in recent
            ],
            "lessons": self.lessons(),
            "history": self.history(),
        }

    def prompt_text(self, matches: list[PlaybookMatch]) -> str:
        """Advisory block for Tim / Elijah (only used when the owner enables live context)."""
        if not matches:
            return "PLAYBOOK (advisory): this candidate matches no tracked social strategy."
        stats = self.stats()
        lines = ["PLAYBOOK (advisory, shadow-tracked; never overrides risk rules):"]
        for m in matches:
            s = m.strategy
            st = stats[s.id]
            lines.append(
                f"- Matches {s.name} ({m.direction}). Public evidence: {s.evidence}. "
                f"Desk shadow record: {st['wins']}W {st['losses']}L, {st['expectancy_r']:+.2f}R ({st['sample_label']})."
            )
            hist = ((self.history() or {}).get("strategies") or {}).get(s.id) or {}
            if hist.get("testable") and hist["all"]["trades"]:
                lines.append(
                    f"  History replay: {hist['all']['trades']} trades, {hist['all']['expectancy_r']:+.2f}R per trade; "
                    f"held-back check year {hist['check']['expectancy_r']:+.2f}R over {hist['check']['trades']} trades."
                )
            for trap in m.traps:
                bucket = st["traps"][trap]
                lines.append(
                    f"  ! Known failure mode present: {bucket['label']} "
                    f"(desk record with this trap: {bucket['wins']}W {bucket['losses']}L, {bucket['sample_label']})."
                )
        lines.append(f"No statistical conclusions under {MIN_SAMPLE_SIZE} closed signals.")
        return "\n".join(lines)
