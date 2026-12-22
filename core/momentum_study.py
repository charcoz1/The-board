"""Test of the published intraday momentum method on index funds (research only; places no orders).

Method (Zarattini, Aziz, Barbon 2024, widely shared on trading social media): each day draw a
"noise area" around the open from the average move at that time of day over the last 14 days.
Every 30 minutes, go long if price is above the area, short if below; leave when it comes back
inside (or through the day's VWAP), and always by the close.

This replays it on years of 5-minute bars, net of a cost per trade, and scores TRAIN / CHECK /
SEALED by date. A variation is "kept" only if it made money in TRAIN and in CHECK. On two years
of hourly prices (a rough local proxy) it was about zero on SPY and slightly positive on QQQ, so
it does not trade until this proper test says it should.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

from core.history_study import _sessions

SYMBOLS = ("QQQ", "SPY", "IWM", "DIA")
LOOKBACK_DAYS = 14
CHECK_EVERY = 30                    # minutes
COST = 0.0002                       # 2 basis points per round trip
TRAIN_FRAC, CHECK_FRAC = 0.60, 0.25
MIN_EDGE = 0.0001                   # +0.01% per day, after costs
VARIATIONS = [{"mult": m, "vwap": v, "shorts": s} for m in (1.0, 1.5) for v in (True, False) for s in (True, False)]


def day_result(history: list[list[dict[str, Any]]], rows: list[dict[str, Any]], prev_close: float, *, mult: float, vwap: bool, shorts: bool) -> tuple[float, int]:
    """One day's net return and number of trades. `history` is the previous sessions, oldest first."""
    moves: dict[int, list[float]] = {}
    for past in history[-LOOKBACK_DAYS:]:
        day_open = past[0]["open"]
        for r in past:
            moves.setdefault(r["mso"], []).append(abs(r["close"] / day_open - 1.0))
    day_open, pos, entry, pnl, trades, pv, vol = rows[0]["open"], 0, 0.0, 0.0, 0, 0.0, 0.0
    for k, r in enumerate(rows):
        pv += (r["high"] + r["low"] + r["close"]) / 3.0 * r["volume"]
        vol += r["volume"]
        last = k == len(rows) - 1
        if r["mso"] % CHECK_EVERY and not last:
            continue
        price, avg = r["close"], (pv / vol if vol else r["close"])
        sigma = mult * (sum(moves.get(r["mso"], [0.0])) / max(1, len(moves.get(r["mso"], [0.0]))))
        upper, lower = max(day_open, prev_close) * (1 + sigma), min(day_open, prev_close) * (1 - sigma)
        if pos > 0 and (last or price < (max(upper, avg) if vwap else upper)):
            pnl, pos, trades = pnl + price / entry - 1.0 - COST, 0, trades + 1
        elif pos < 0 and (last or price > (min(lower, avg) if vwap else lower)):
            pnl, pos, trades = pnl + entry / price - 1.0 - COST, 0, trades + 1
        if pos == 0 and not last:
            if price > upper:
                pos, entry = 1, price
            elif price < lower and shorts:
                pos, entry = -1, price
    return pnl, trades


def _stats(days: list[tuple[float, int]]) -> dict[str, Any]:
    rets = [d[0] for d in days]
    n = len(rets)
    if n < 2:
        return {"days": n, "trades": 0, "pct_per_day": 0.0, "sharpe": 0.0}
    mean = sum(rets) / n
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / n) or 1e-9
    return {"days": n, "trades": sum(d[1] for d in days), "pct_per_day": round(mean * 100, 4), "sharpe": round(mean / sd * math.sqrt(252), 2)}


def study_symbol(symbol: str, bars: list[dict[str, Any]]) -> dict[str, Any]:
    sessions = [rows for _, rows in _sessions(bars)]
    if len(sessions) < 120:
        return {"symbol": symbol, "status": "not enough history", "days": len(sessions), "variations": []}
    usable = len(sessions) - LOOKBACK_DAYS
    cut_a, cut_b = LOOKBACK_DAYS + int(usable * TRAIN_FRAC), LOOKBACK_DAYS + int(usable * (TRAIN_FRAC + CHECK_FRAC))
    out = []
    for v in VARIATIONS:
        days = [day_result(sessions[max(0, i - LOOKBACK_DAYS):i], sessions[i], sessions[i - 1][-1]["close"], **v) for i in range(LOOKBACK_DAYS, len(sessions))]
        split = (days[:cut_a - LOOKBACK_DAYS], days[cut_a - LOOKBACK_DAYS:cut_b - LOOKBACK_DAYS], days[cut_b - LOOKBACK_DAYS:])
        train, check, sealed = (_stats(p) for p in split)
        out.append({**v, "train": train, "check": check, "sealed": sealed,
                    "kept": train["pct_per_day"] >= MIN_EDGE * 100 and check["pct_per_day"] >= MIN_EDGE * 100})
    out.sort(key=lambda r: min(r["train"]["pct_per_day"], r["check"]["pct_per_day"]), reverse=True)
    return {"symbol": symbol, "status": "done", "days": len(sessions), "variations": out}


def run(fetch: Callable[[str], list[dict[str, Any]]], symbols: tuple[str, ...] = SYMBOLS, pause: float = 0.0) -> dict[str, Any]:
    started, results = time.time(), []
    for symbol in symbols:
        try:
            results.append(study_symbol(symbol, fetch(symbol)))
        except Exception as exc:
            results.append({"symbol": symbol, "status": f"failed: {str(exc)[:80]}", "variations": []})
        if pause:
            time.sleep(pause)
    kept = sum(1 for r in results for v in r["variations"] if v["kept"])
    return {"status": "done", "seconds": round(time.time() - started), "tested": sum(len(r["variations"]) for r in results), "kept": kept, "symbols": results}
