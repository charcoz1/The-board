"""Strategy mutator: try hundreds of variations of the playbook rules on history, kill most.

Each candidate is a base strategy plus filters (direction, time of day, minimum relative
volume, clean setups only) and an exit (target and stop distance). It is scored on the
replayed signals from core.history_study, split by date into three parts:

    TRAIN  (oldest 60%)   pick candidates that made money
    CHECK  (next 25%)     kill the ones that only worked in TRAIN (fitted, not real)
    SEALED (newest 15%)   never used to choose anything; only reported for the survivors

Testing 500 ideas guarantees some look good by luck. TRAIN -> CHECK removes most of those;
the SEALED column is the honest read on what is left. Research only: a survivor is a
suggestion for the owner, never an automatic rule change.
"""

from __future__ import annotations

import random
import time
from datetime import datetime, timezone
from typing import Any, Callable

from core.history_study import GRID, UNTESTABLE
from core.playbook import PLAYBOOK

TRAIN_FRACTION, CHECK_FRACTION = 0.60, 0.25
MIN_TRAIN_TRADES, MIN_CHECK_TRADES = 150, 60
MIN_EDGE_R = 0.03
MAX_LOCKED, MAX_LOCKED_PER_STRATEGY = 7, 2

DIRECTIONS = (("both", "longs and shorts"), ("LONG", "longs only"), ("SHORT", "shorts only"))
WINDOWS = (("any", "all day"), ("first_hour", "first hour"), ("midday", "midday"), ("last_2_hours", "last two hours"))
RVOLS = ((0.0, "any volume"), (1.5, "volume 1.5x+"), (2.5, "volume 2.5x+"))
TRENDS = (("any", "any trend"), ("with", "with the 1-3-12 month trend"), ("against", "against the trend"))
CLEAN = ((False, "traps allowed"), (True, "clean setups only"))
SHORT_NAMES = {"ORB_IN_PLAY": "ORB", "VWAP_RECLAIM": "VWAP reclaim", "SWEEP_REVERSAL": "Sweep reversal", "EMA9_PULLBACK": "9-EMA pullback"}


def build_candidates(n: int = 500, seed: int = 7, trend_n: int | None = None) -> list[dict[str, Any]]:
    """A fixed, reproducible sample of the variation grid (the plain originals always included).

    `n` variations without a trend filter, then `trend_n` (default n // 2) that add one.
    The two groups are sampled separately so adding the trend filter never reshuffles the first.
    """
    trend_n = n // 2 if trend_n is None else trend_n
    strategies = [s.id for s in PLAYBOOK if s.id not in UNTESTABLE]
    full = [
        {"strategy_id": sid, "direction": d, "window": w, "min_rvol": rv, "clean_only": c, "trend": tr, "grid": g}
        for tr, _ in TRENDS
        for sid in strategies for d, _ in DIRECTIONS for w, _ in WINDOWS for rv, _ in RVOLS for c, _ in CLEAN
        for g in range(len(GRID))
    ]
    trended = [c for c in full if c["trend"] != "any"]
    full = [c for c in full if c["trend"] == "any"]
    base_grid = GRID.index((2.0, 1.5))
    originals = [c for c in full if c["direction"] == "both" and c["window"] == "any" and c["min_rvol"] == 0.0
                 and not c["clean_only"] and c["trend"] == "any" and c["grid"] == base_grid]
    rest = [c for c in full if c not in originals]
    random.Random(seed).shuffle(rest)
    random.Random(seed + 1).shuffle(trended)
    picked = originals + rest[: max(0, n - len(originals))] + trended[:trend_n]
    for i, cand in enumerate(picked, start=1):
        target, stop = GRID[cand["grid"]]
        labels = dict(DIRECTIONS)[cand["direction"]], dict(WINDOWS)[cand["window"]], dict(RVOLS)[cand["min_rvol"]], dict(CLEAN)[cand["clean_only"]], dict(TRENDS)[cand["trend"]]
        cand.update(
            id=i, target_r=target, stop_mult=stop, original=cand in originals,
            name=SHORT_NAMES.get(cand["strategy_id"], cand["strategy_id"]),
            label=" · ".join([labels[0], labels[1], labels[2], labels[3], labels[4], f"target {target:g}R", f"stop {stop:g}x"]),
        )
    return picked


def _score(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if not n:
        return {"trades": 0, "win_rate": 0.0, "expectancy_r": 0.0, "profit_factor": 0.0}
    wins = [v for v in values if v > 0]
    loss = -sum(v for v in values if v <= 0)
    return {
        "trades": n,
        "win_rate": round(len(wins) / n * 100.0, 1),
        "expectancy_r": round(sum(values) / n, 3),
        "profit_factor": round(sum(wins) / loss, 2) if loss > 0 else 0.0,
    }


def _verdict(train: dict[str, Any], check: dict[str, Any], scale: float = 1.0) -> tuple[str, str]:
    if train["trades"] < MIN_TRAIN_TRADES * scale or check["trades"] < MIN_CHECK_TRADES * scale:
        return "killed", "too few trades to trust"
    if train["expectancy_r"] <= 0:
        return "killed", "lost money in training"
    if check["expectancy_r"] <= 0:
        return "killed", "worked in training, failed the check period (fitted to the past)"
    if check["expectancy_r"] < MIN_EDGE_R or train["expectancy_r"] < MIN_EDGE_R:
        return "killed", "edge too thin to survive real costs"
    if check["profit_factor"] < 1.05:
        return "killed", "wins barely cover losses"
    return "kept", "made money in training and again in the check period"


def evaluate(signals: list[dict[str, Any]], *, n: int = 500, pause: Callable[[], None] | None = None, sample_scale: float = 1.0) -> dict[str, Any]:
    days = sorted({s["day"] for s in signals})
    if len(days) < 20:
        return {"status": "no_data", "candidates": [], "tested": 0}
    train_end = days[int(len(days) * TRAIN_FRACTION)]
    check_end = days[int(len(days) * (TRAIN_FRACTION + CHECK_FRACTION))]
    by_strategy: dict[str, list[dict[str, Any]]] = {}
    for s in signals:
        by_strategy.setdefault(s["strategy_id"], []).append(s)

    results: list[dict[str, Any]] = []
    for cand in build_candidates(n):
        g, d, w, rv, clean, tr = cand["grid"], cand["direction"], cand["window"], cand["min_rvol"], cand["clean_only"], cand["trend"]
        train, check, sealed = [], [], []
        for s in by_strategy.get(cand["strategy_id"], ()):
            if (d != "both" and s["direction"] != d) or (w != "any" and s["bucket"] != w):
                continue
            if s["rvol"] < rv or (clean and s["traps"]) or (tr != "any" and s.get("trend", "flat") != tr):
                continue
            (train if s["day"] < train_end else check if s["day"] < check_end else sealed).append(s["grid"][g])
        t, c, z = _score(train), _score(check), _score(sealed)
        status, reason = _verdict(t, c, sample_scale)
        results.append({**{k: cand[k] for k in ("id", "strategy_id", "name", "label", "direction", "window", "min_rvol", "clean_only", "trend", "target_r", "stop_mult", "original")},
                        "train": t, "check": c, "sealed": z, "status": status, "reason": reason})
        if pause:
            pause()

    kept = sorted((r for r in results if r["status"] == "kept"),
                  key=lambda r: min(r["train"]["expectancy_r"], r["check"]["expectancy_r"]), reverse=True)
    per: dict[str, int] = {}
    locked = []
    for r in kept:
        if len(locked) >= MAX_LOCKED or per.get(r["strategy_id"], 0) >= MAX_LOCKED_PER_STRATEGY:
            continue
        per[r["strategy_id"]] = per.get(r["strategy_id"], 0) + 1
        r["status"] = "locked"
        locked.append(r)
    for slot, r in enumerate(locked, start=1):
        r["slot"] = slot
    reasons: dict[str, int] = {}
    for r in results:
        if r["status"] == "killed":
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    sealed_ok = sum(1 for r in locked if r["sealed"]["trades"] >= 20 and r["sealed"]["expectancy_r"] > 0)
    return {
        "status": "done",
        "tested": len(results),
        "locked": len(locked),
        "kept": sum(1 for r in results if r["status"] in ("kept", "locked")),
        "killed": sum(1 for r in results if r["status"] == "killed"),
        "sealed_pass": sealed_ok,
        "kill_reasons": reasons,
        "periods": {"train": [days[0], train_end], "check": [train_end, check_end], "sealed": [check_end, days[-1]]},
        "signals": len(signals),
        "candidates": results,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def live_survivor(mutations: dict[str, Any] | None, match: Any, *, minutes_since_open: float, rvol: float, trend: int = 0) -> dict[str, Any] | None:
    """The best-ranked locked survivor whose filters fit a live playbook match, if any."""
    from core.history_study import _time_bucket

    bucket = _time_bucket(minutes_since_open)
    locked = sorted(
        (c for c in (mutations or {}).get("candidates", []) if c.get("status") == "locked"),
        key=lambda c: c.get("slot", 99),
    )
    for c in locked:
        if c["strategy_id"] != match.strategy_id:
            continue
        if c["direction"] != "both" and c["direction"] != match.direction:
            continue
        if c["window"] != "any" and c["window"] != bucket:
            continue
        if rvol < float(c["min_rvol"]) or (c["clean_only"] and match.traps):
            continue
        want = c.get("trend", "any")
        if want != "any":
            sign = 1 if match.direction == "LONG" else -1
            if not trend or (want == "with") != (trend == sign):
                continue
        return c
    return None


def run(signals: list[dict[str, Any]], *, throttle: bool = True) -> dict[str, Any]:
    return evaluate(signals, pause=(lambda: time.sleep(0.003)) if throttle else None)
