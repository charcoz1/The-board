"""Strategy mutator: honest three-way split, reproducible candidates, read-only screen."""

from __future__ import annotations

import random
from datetime import date, timedelta

from core.history_study import GRID, _exit_grid
from core.mutator import MAX_LOCKED, build_candidates, evaluate
from core.playbook import PlaybookTracker


def _signals(edge_until=None, n_days=300, per_day=6):
    """ORB longs win until `edge_until` (a day index), then are a coin flip that loses to costs."""
    rng, out, d0 = random.Random(3), [], date(2025, 1, 1)
    for i in range(n_days):
        day = (d0 + timedelta(days=i)).isoformat()
        for _ in range(per_day):
            good = edge_until is None or i < edge_until
            for sid in ("ORB_IN_PLAY", "VWAP_RECLAIM"):
                for direction in ("LONG", "SHORT"):
                    edge = 1.3 if (sid == "ORB_IN_PLAY" and direction == "LONG" and good) else 0.8
                    u = rng.random()
                    # a fair coin for a target of t wins 1/(1+t) of the time; edge scales that
                    out.append({"day": day, "strategy_id": sid, "direction": direction, "traps": [],
                                "bucket": "first_hour", "rvol": 2.0,
                                "grid": [(t if u < edge / (1 + t) else -1.0) - 0.02 for t, _ in GRID]})
    return out


def test_candidates_are_reproducible_and_include_the_originals():
    a, b = build_candidates(500), build_candidates(500)
    assert len(a) == 750 and [c["label"] for c in a] == [c["label"] for c in b]
    assert sum(1 for c in a if c["original"]) == 4
    assert len({(c["strategy_id"], c["label"]) for c in a}) == 750


def test_real_edge_survives_and_losers_are_killed():
    out = evaluate(_signals())
    assert out["status"] == "done" and out["tested"] == 750
    assert out["locked"] + (out["kept"] - out["locked"]) + out["killed"] == 750
    locked = [c for c in out["candidates"] if c["status"] == "locked"]
    assert 0 < len(locked) <= MAX_LOCKED
    assert all(c["strategy_id"] == "ORB_IN_PLAY" and c["direction"] in ("LONG", "both") for c in locked)
    assert all(c["status"] == "killed" for c in out["candidates"] if c["strategy_id"] == "VWAP_RECLAIM")
    assert out["sealed_pass"] >= 1


def test_edge_that_vanishes_after_training_is_killed_as_fitted():
    out = evaluate(_signals(edge_until=170))       # edge ends before the check period starts (day 180)
    assert out["locked"] == 0
    assert any("failed the check period" in r for r in out["kill_reasons"])


def test_sealed_period_never_decides_a_verdict():
    sig = _signals()
    base = {c["id"]: c["status"] for c in evaluate(sig)["candidates"]}
    cutoff = sorted({s["day"] for s in sig})[int(300 * 0.85)]
    for s in sig:
        if s["day"] >= cutoff:
            s["grid"] = [-1.0] * len(GRID)        # wreck only the sealed months
    wrecked = evaluate(sig)
    assert {c["id"]: c["status"] for c in wrecked["candidates"]} == base
    assert wrecked["sealed_pass"] == 0


def test_exit_grid_stop_first_and_time_exit():
    rows = [{"mso": 10 + 5 * i, "open": 100, "high": 100.2, "low": 99.8, "close": 100} for i in range(5)]
    rows.append({"mso": 40, "open": 100, "high": 104, "low": 96, "close": 100})   # hits stop and target together
    res = _exit_grid(rows, 0, 100.0, 1.0, 1.5)
    assert len(res) == len(GRID) and all(r < -1.0 for r in res)                   # stop wins, plus costs
    flat = _exit_grid(rows[:5], 0, 100.0, 1.0, 1.5)
    assert all(-0.1 < r <= 0 for r in flat)


def test_mutations_are_stored_and_the_engine_screen_is_read_only(tmp_path):
    tracker = PlaybookTracker(tmp_path / "pb.db")
    assert tracker.mutations() is None
    tracker.save_mutations({"status": "done", "tested": 500})
    assert tracker.mutations()["tested"] == 500
    js = open("dashboard/static/engine.js").read()
    assert js.count("fetch(") == 5 and "/api/dip" in js and "/api/activity" in js and "/api/playbook/mutations" in js and "/api/quant" in js and "/api/night" in js
    for banned in ("POST", "kill-switch", "/api/kill", "/approve", "WebSocket", "/history/run"):
        assert banned not in js
    html = open("dashboard/static/index.html").read()
    assert "engine.js?v=" in html and "engine.css?v=" in html
    server = open("dashboard/server.py").read()
    assert '@app.get("/api/playbook/mutations")' in server
    src = open("core/mutator.py").read() + open("core/orchestrator.py").read()
    assert "max_risk_per_trade_pct =" not in src and "PLAYBOOK[" not in src   # never rewrites limits or rules
