"""Search for a crypto night setup that survives data it was not chosen on.

The night desk's chart setups were written by hand and lose money in replay. This module does
for crypto what `core/mutator.py` does for stocks: replay every signal on real prices, try a grid
of variations (timeframe, setup type, trend filter, stop width, target, holding time), and keep
only variations that make money after fees in TRAIN and again in CHECK. The SEALED period never
decides anything; it is only reported, and it decides whether a kept rule may trade full probe
size. With hundreds of variations a few pass by luck, so "kept" is a candidate, not a proof.
"""

from __future__ import annotations

import bisect
import time
from typing import Any, Callable

from core.night_desk import _ema, chart_signal, find_levels

FEE_PCT = 0.005                    # about 0.25% in and 0.25% out on Alpaca crypto
FRAMES = (15, 60)                  # minutes per entry bar
KINDS = ("any", "bounce", "breakout", "pullback")
TRENDS = ("any", "up", "down")
STOPS = (0.015, 0.03, 0.05)        # minimum stop distance
TARGETS = (1.5, 2.0, 3.0)          # target in multiples of the risk
HOLDS_H = (24, 72)
TRAIN_FRAC, CHECK_FRAC = 0.60, 0.25
MIN_TRAIN_TRADES, MIN_CHECK_TRADES, MIN_EDGE_R = 60, 25, 0.03
MIN_SEALED_TRADES = 15
MAX_LOCKED = 3


def hourly_trend(closes: list[float]) -> str:
    """up / down / flat from 1-hour closes (20 vs 50 average and price on the right side)."""
    if len(closes) < 60:
        return "flat"
    e20, e50 = _ema(closes, 20)[-1], _ema(closes, 50)[-1]
    if e20 > e50 and closes[-1] > e20:
        return "up"
    if e20 < e50 and closes[-1] < e20:
        return "down"
    return "flat"


def collect_signals(symbol: str, fast: list[dict[str, float]], slow: list[dict[str, float]], frame: int,
                    pause: Callable[[], None] | None = None) -> list[dict[str, Any]]:
    """Every chart signal on `fast` bars, with the result of each stop / target / hold combination."""
    out: list[dict[str, Any]] = []
    slow_end = [b["ts"] + 3600 for b in slow]
    bar_s, cached_k, levels = frame * 60, -1, []
    for i in range(100, len(fast) - 1):
        if pause and i % 2000 == 0:
            pause()
        k = bisect.bisect_right(slow_end, fast[i]["ts"] + bar_s)     # hourly bars finished by this bar's close
        if k < 60:
            continue
        if k != cached_k:
            cached_k, levels = k, find_levels(slow[max(0, k - 120):k])
        plan, _, _ = chart_signal(fast[i - 99:i + 1], slow[max(0, k - 120):k], asset="crypto", allow_short=False, min_stop_pct=0.0, levels=levels)
        if not plan:
            continue
        entry, results = plan["entry"], {}
        for sp in STOPS:
            risk = max(plan["risk"], entry * sp)
            stop, open_keys = entry - risk, {(t, h) for t in TARGETS for h in HOLDS_H}
            for j in range(i + 1, min(len(fast), i + 1 + max(HOLDS_H) * 60 // frame)):
                bar, held_h = fast[j], (j - i) * frame / 60.0
                if bar["low"] <= stop:
                    for key in open_keys:
                        results[(sp,) + key] = (-1.0, bar["ts"])
                    open_keys = set()
                    break
                for key in list(open_keys):
                    if bar["high"] >= entry + risk * key[0]:
                        results[(sp,) + key] = (key[0], bar["ts"])
                        open_keys.discard(key)
                    elif held_h >= key[1]:
                        results[(sp,) + key] = ((bar["close"] - entry) / risk, bar["ts"])
                        open_keys.discard(key)
                if not open_keys:
                    break
            for key in open_keys:                                   # data ended first: mark at the last bar
                results[(sp,) + key] = ((fast[-1]["close"] - entry) / risk, fast[-1]["ts"])
            for key in [x for x in results if x[0] == sp]:
                r, ts = results[key]
                results[key] = (r - entry * FEE_PCT / risk, ts)
        out.append({"symbol": symbol, "frame": frame, "ts": fast[i]["ts"], "kind": plan["kind"],
                    "trend": hourly_trend([b["close"] for b in slow[max(0, k - 220):k]]), "results": results})
    return out


def _stats(rs: list[float]) -> dict[str, Any]:
    n = len(rs)
    return {"n": n, "mean_r": round(sum(rs) / n, 3) if n else 0.0, "win_pct": round(100.0 * sum(1 for r in rs if r > 0) / n, 1) if n else 0.0}


def evaluate(signals: list[dict[str, Any]]) -> dict[str, Any]:
    """Score every variation on TRAIN / CHECK / SEALED and lock the few that pass the first two."""
    if not signals:
        return {"status": "no_data", "tested": 0, "kept": 0, "locked": [], "best": []}
    t0, t1 = min(s["ts"] for s in signals), max(s["ts"] for s in signals)
    cut_a, cut_b = t0 + (t1 - t0) * TRAIN_FRAC, t0 + (t1 - t0) * (TRAIN_FRAC + CHECK_FRAC)
    by_frame: dict[int, dict[str, list[dict[str, Any]]]] = {}
    for s in sorted(signals, key=lambda x: x["ts"]):
        by_frame.setdefault(s["frame"], {}).setdefault(s["symbol"], []).append(s)
    rows = []
    for frame in FRAMES:
        for kind in KINDS:
            for trend in TRENDS:
                picked = {sym: [s for s in sigs if (kind == "any" or s["kind"] == kind) and (trend == "any" or s["trend"] == trend)]
                          for sym, sigs in by_frame.get(frame, {}).items()}
                for sp in STOPS:
                    for tgt in TARGETS:
                        for hold in HOLDS_H:
                            parts: tuple[list[float], list[float], list[float]] = ([], [], [])
                            for sigs in picked.values():
                                busy_until = 0.0
                                for s in sigs:                       # one trade per coin at a time, like the live desk
                                    if s["ts"] < busy_until:
                                        continue
                                    r, busy_until = s["results"][(sp, tgt, hold)]
                                    parts[0 if s["ts"] < cut_a else 1 if s["ts"] < cut_b else 2].append(r)
                            train, check, sealed = (_stats(p) for p in parts)
                            kept = (train["n"] >= MIN_TRAIN_TRADES and check["n"] >= MIN_CHECK_TRADES
                                    and train["mean_r"] >= MIN_EDGE_R and check["mean_r"] >= MIN_EDGE_R)
                            rows.append({"frame": frame, "kind": kind, "trend": trend, "stop_pct": sp, "target_r": tgt, "hold_h": hold,
                                         "train": train, "check": check, "sealed": sealed, "kept": kept,
                                         "proven": kept and sealed["n"] >= MIN_SEALED_TRADES and sealed["mean_r"] > 0})
    enough = [r for r in rows if r["train"]["n"] >= MIN_TRAIN_TRADES and r["check"]["n"] >= MIN_CHECK_TRADES]
    rank = lambda r: min(r["train"]["mean_r"], r["check"]["mean_r"])  # noqa: E731
    locked, seen = [], set()
    for r in sorted((r for r in rows if r["kept"]), key=rank, reverse=True):
        if (r["frame"], r["kind"]) in seen:
            continue
        seen.add((r["frame"], r["kind"]))
        locked.append(r)
        if len(locked) >= MAX_LOCKED:
            break
    return {"status": "done", "tested": len(rows), "enough_trades": len(enough), "kept": sum(1 for r in rows if r["kept"]),
            "signals": len(signals), "days": round((t1 - t0) / 86400), "locked": locked,
            "best": sorted(enough, key=rank, reverse=True)[:3], "finished_at": time.time()}


def run(bars_by_frame: dict[int, dict[str, list[dict[str, float]]]], pause: Callable[[], None] | None = None) -> dict[str, Any]:
    """`bars_by_frame[15]` and `[60]` map symbol -> completed bars; hourly bars also provide the levels."""
    signals: list[dict[str, Any]] = []
    hourly = bars_by_frame.get(60) or {}
    for frame in FRAMES:
        for symbol, fast in (bars_by_frame.get(frame) or {}).items():
            if hourly.get(symbol):
                signals += collect_signals(symbol, fast, hourly[symbol], frame, pause)
    return evaluate(signals)
