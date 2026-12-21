"""Research desk maths: each formula checked against a hand-computed value."""

from __future__ import annotations

from core.history_study import study_symbol
from core.mutator import build_candidates, live_survivor
from core.quant import PROBE_RISK_PCT, build_report, formulaic_alphas, kelly, positioning, realized_vol, risk_parity, survivor_sizing, trend_sign, tsmom, vol_regime
from types import SimpleNamespace


def test_tsmom_uses_1_3_12_month_lookbacks():
    closes = [100.0] * 253
    closes[-1] = 110.0                     # up over all three lookbacks
    t = tsmom(closes)
    assert t["returns"] == {"1m": 10.0, "3m": 10.0, "12m": 10.0} and t["signal"] == 1.0 and t["label"] == "up"
    closes[-22] = 120.0                    # 1-month return now negative, the others still positive
    assert tsmom(closes)["signal"] == round(1 / 3, 2) and tsmom(closes)["label"] == "mixed"
    assert tsmom([100.0] * 30 + [90.0])["returns"]["12m"] is None
    assert trend_sign([100.0] * 10) == 0 and trend_sign([100.0] * 70 + [90.0]) == -1


def test_risk_parity_weights_are_inverse_to_volatility():
    w = risk_parity({"CALM": 10.0, "WILD": 40.0, "DEAD": 0.0})
    assert w == {"CALM": 80.0, "WILD": 20.0}
    assert realized_vol([100.0] * 80) == 0.0


def test_kelly_matches_the_formula_and_never_exceeds_the_hard_cap():
    k = kelly(60.0, 1.0)                   # f = 0.6 - 0.4/1 = 20%
    assert k["full_pct"] == 20.0 and k["fractional_pct"] == 5.0 and k["suggested_risk_pct"] == 1.0
    assert kelly(40.0, 1.0)["suggested_risk_pct"] == 0.0        # losing game: bet nothing
    assert kelly(51.0, 1.0)["suggested_risk_pct"] == 0.5        # 2% full, quarter = 0.5%


def test_survivor_sizing_uses_sealed_months_and_probes_without_edge():
    cand = lambda i, wr, pf, n: {"id": i, "slot": i, "status": "locked", "name": "X", "sealed": {"win_rate": wr, "profit_factor": pf, "trades": n}}  # noqa: E731
    rows = survivor_sizing({"candidates": [cand(1, 40.0, 0.7, 80), cand(2, 55.0, 1.5, 80), cand(3, 80.0, 3.0, 5)]})
    assert rows[0]["probe"] and rows[0]["engine_risk_pct"] == PROBE_RISK_PCT
    assert not rows[1]["probe"] and 0 < rows[1]["engine_risk_pct"] <= 1.0
    assert rows[2]["probe"]                 # too few sealed trades to trust


def test_alphas_rank_across_symbols_and_alpha101_matches_its_formula():
    bar = lambda o, h, l, c, v: {"open": o, "high": h, "low": l, "close": c, "volume": v}  # noqa: E731
    panel = {"UP": [bar(10, 10, 10, 10, 100), bar(10, 11, 10, 11, 200)], "DN": [bar(10, 10, 10, 10, 100), bar(10, 10, 9, 9, 200)]}
    a = formulaic_alphas(panel)
    assert a["UP"]["a101"] == 1.0 and a["DN"]["a101"] == 0.0     # (close-open)/(high-low): +1 vs -1
    assert 0 <= a["UP"]["composite"] <= 1


def test_volatility_and_positioning_summaries():
    assert vol_regime(17.4, 20.3)["level"] == "normal" and vol_regime(17.4, 20.3)["ratio"] < 1
    assert "stress" in vol_regime(35.0, 30.0)["term"] and vol_regime(None, None) == {"available": False}
    rows = [{"report_date_as_yyyy_mm_dd": f"2026-01-{i:02d}", "open_interest_all": "1000", "asset_mgr_positions_long": str(500 - i * 10),
             "asset_mgr_positions_short": "100", "lev_money_positions_long": "100", "lev_money_positions_short": "200"} for i in range(1, 11)]
    p = positioning(rows)
    assert p["asset_managers_net_pct"] == 39.0 and p["asset_managers_percentile"] == 100 and p["leveraged_funds_net_pct"] == -10.0
    assert positioning(rows[:3]) is None


def test_report_survives_missing_sources():
    bars = [{"open": 100 + i * 0.1, "high": 101 + i * 0.1, "low": 99 + i * 0.1, "close": 100 + i * 0.1, "volume": 1000 + i} for i in range(300)]
    r = build_report({"AAA": bars, "BBB": bars[:5]}, vix=None, vix3m=None, cot={"S&P 500 futures": []}, mutations=None)
    assert r["status"] == "done" and [s["symbol"] for s in r["symbols"]] == ["AAA"]
    assert r["symbols"][0]["trend"]["label"] == "up" and r["positioning"]["S&P 500 futures"] is None and r["sizing"] == []


def test_trend_is_a_mutator_filter_and_gates_live_orders():
    cands = build_candidates(500)
    assert {c["trend"] for c in cands} == {"any", "with", "against"}
    cand = {"id": 1, "slot": 1, "status": "locked", "strategy_id": "ORB_IN_PLAY", "direction": "both", "window": "any", "min_rvol": 0.0, "clean_only": False, "trend": "with"}
    m = SimpleNamespace(strategy_id="ORB_IN_PLAY", direction="LONG", traps=[])
    kw = dict(minutes_since_open=20, rvol=2.0)
    assert live_survivor({"candidates": [cand]}, m, trend=1, **kw)["id"] == 1
    assert live_survivor({"candidates": [cand]}, m, trend=-1, **kw) is None
    assert live_survivor({"candidates": [cand]}, m, trend=0, **kw) is None       # unknown trend: stand aside
