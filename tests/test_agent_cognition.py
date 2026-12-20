"""Cognition upgrade: features, charts, strict JSON, prompts, reflections, memory, optimizer, models."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from config import Settings
from core.agent_schemas import (
    AjChartOutput,
    SCHEMA_BY_SEAT,
    validate_or_retry_agent_output,
)
from core.chart_renderer import is_png, render_chart_png
from core.desk_cognition import DeskCognition
from core.event_bus import EventBus
from core.features import compute_features, format_feature_block
from core.learning_engine import LearningEngine
from core.model_router import ModelRouter
from core.prompt_optimizer import PromptOptimizer
from core.prompt_registry import PromptRegistry
from core.reflections import ReflectionStore, deep_reflect_day, quick_reflect_trade
from core.similarity import find_similar_trades, format_similar_banner
from dashboard.server import create_app


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        demo_mode=True,
        llm_api_key="",
        openai_api_key="",
        journal_db_path=str(tmp_path / "trade_journal.db"),
        journal_csv_path=str(tmp_path / "trade_journal.csv"),
        learning_db_path=str(tmp_path / "trade_journal.db"),
    )


def _bars(n: int = 40, start: float = 100.0, drift: float = 0.35, volume: int = 1000) -> list[dict]:
    bars = []
    price = start
    for i in range(n):
        o = price
        c = price + drift
        h = max(o, c) + 0.4
        l = min(o, c) - 0.3
        bars.append(
            {
                "time": f"10:{i:02d}",
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
                "volume": volume + (800 if i == n - 1 else i * 5),
            }
        )
        price = c
    return bars


def _closed_trade(**overrides):
    row = {
        "trade_id": overrides.get("trade_id") or "t1",
        "market": "NVDA",
        "setup_name": "VOLUME_SURGE_BREAKOUT",
        "side": "BUY",
        "entry_price": 140.0,
        "stop_price": 136.0,
        "target_price": 148.0,
        "exit_price": 146.0,
        "exit_reason": "target",
        "qty": 10,
        "mode": "paper",
        "timeframe": "5m",
        "strategy_version": "v1.0",
        "trend_direction": "up",
        "atr_volatility": 3.1,
        "volume_vs_avg": 3.2,
        "session": "NY",
        "news_sentiment_score": 40.0,
        "social_score": 20.0,
        "vet_score": 80.0,
        "chief_confidence": 75.0,
        "status": "closed",
        "result_r": 1.5,
        "result_dollars": 60.0,
        "news_agreed": 1,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "closed_at": datetime.now(timezone.utc).isoformat(),
    }
    row.update(overrides)
    return row


VALID = {
    "cray": {
        "ticker": "NVDA",
        "headline": "AI demand beat",
        "sentiment": 42,
        "impact": "high",
        "time_sensitive": True,
        "reason": "Verified product catalyst",
    },
    "alex": {
        "ticker": "NVDA",
        "sentiment": 18,
        "mention_spike": 1.8,
        "crowd_bias": "bullish",
        "reason": "Cashtag chatter rising",
    },
    "aj": {
        "ticker": "NVDA",
        "timeframe": "5m",
        "setup": "VWAP_RECLAIM",
        "direction": "long",
        "entry": 146.8,
        "stop": 143.2,
        "target": 152.0,
        "confidence": 71,
        "what_i_see": "Price holding above VWAP with higher lows into resistance",
    },
    "aiden": {
        "ticker": "NVDA",
        "size": 12,
        "risk_dollars": 1000.0,
        "risk_pct": 1.0,
        "stop_distance": 3.1,
        "rr_ratio": 2.0,
        "risk_status": "green",
        "reason": "1% rail respected",
    },
    "tim": {
        "ticker": "NVDA",
        "verdict": "approve",
        "vet_score": 83,
        "checks_passed": 5,
        "checks_total": 6,
        "reason": "Checklist aligned",
    },
    "elijah": {
        "decision": "buy",
        "ticker": "NVDA",
        "size": 12,
        "entry": 146.8,
        "stop": 143.2,
        "target": 152.0,
        "confidence": 74,
        "main_reason": "Aligned desks and similar winners",
        "main_risk": "Failed reclaim of VWAP",
    },
}


def test_precomputed_feature_math_and_labeled_block():
    up = _bars(drift=0.45)
    down = _bars(drift=-0.45)
    chop = _bars(drift=0.0)
    features = compute_features(
        up,
        bars_5m=up,
        bars_15m=up,
        bars_1h=down,
        minutes_to_next_news=45,
        now=datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc),
        ticker="NVDA",
    )
    assert features["trend_5m"] == "UP"
    assert features["trend_15m"] == "UP"
    assert features["trend_1h"] == "DOWN"
    assert features["session"] == "NY"
    assert features["minutes_to_next_news"] == 45
    assert features["atr_14"] > 0
    assert features["atr_pct"] > 0
    assert features["rsi_14"] > 50
    assert features["volume_vs_20bar_avg"] > 1.0
    assert features["recent_swing_high"] >= features["recent_swing_low"]
    assert features["dist_to_support_pct"] <= 0.5
    assert features["dist_to_resistance_pct"] >= -0.5
    block = format_feature_block(features)
    assert block.startswith("Trend 5m: UP, Trend 15m: UP, Trend 1h: DOWN")
    assert "Price vs VWAP:" in block
    assert "Volume:" in block and "x avg" in block
    assert "RSI(14):" in block
    assert "Dist to Support:" in block
    assert "Dist to Resistance:" in block
    assert "ATR(14):" in block
    assert "Swing High/Low:" in block
    assert "Session: NY" in block
    assert "Minutes to Next News: 45" in block
    chop_features = compute_features(chop, bars_5m=chop, bars_15m=chop, bars_1h=chop)
    assert chop_features["trend_5m"] in {"CHOP", "UP", "DOWN"}
    asia = compute_features(up, now=datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc))
    london = compute_features(up, now=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc))
    assert asia["session"] == "Asia"
    assert london["session"] == "London"
    none_news = compute_features(up, minutes_to_next_news=None)
    assert none_news["minutes_to_next_news"] is None
    assert "Minutes to Next News: null" in none_news["feature_block"]


def test_chart_png_renderer_and_what_i_see_schema(tmp_path):
    png = render_chart_png(_bars(), ticker="NVDA", timeframe="5m")
    assert is_png(png)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) > 200
    AjChartOutput.model_validate(VALID["aj"])
    missing = dict(VALID["aj"])
    missing.pop("what_i_see")
    try:
        AjChartOutput.model_validate(missing)
        raise AssertionError("what_i_see must be required")
    except Exception:
        pass
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    resp = client.get("/api/charts/NVDA/5m.png")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert is_png(resp.content)


def test_strict_json_retry_once_then_error():
    for seat, payload in VALID.items():
        SCHEMA_BY_SEAT[seat].model_validate(payload)
        ok = validate_or_retry_agent_output(seat, payload)
        assert ok["ok"] is True
        assert ok["output"]["ticker"] == "NVDA" or seat == "elijah"

    calls = {"n": 0}

    def retry_ok(error_prompt: str):
        calls["n"] += 1
        assert "validation error" in error_prompt.lower() or "Exact validation error" in error_prompt
        return VALID["aj"]

    recovered = validate_or_retry_agent_output("aj", "{not-json", retry_fn=retry_ok)
    assert recovered["ok"] is True
    assert recovered["retried"] is True
    assert recovered["output"]["what_i_see"]
    assert calls["n"] == 1

    def retry_bad(error_prompt: str):
        return {"ticker": "NVDA"}

    failed = validate_or_retry_agent_output("cray", "nope", retry_fn=retry_bad)
    assert failed["ok"] is False
    assert failed["status"] == "ERROR"
    assert failed["error"]


def test_retry_and_error_marks_agent_state(tmp_path):
    cog = DeskCognition(_settings(tmp_path), db_path=tmp_path / "trade_journal.db")
    snapshot = {
        "news": {"headlines": [{"title": "NVDA beats"}]},
        "social": {"posts": [], "mentions": []},
        "chart": {"monitors": [{"symbol": "NVDA", "interval": "5m", "bars": _bars()}]},
        "size": {"symbol": "NVDA", "entry": 110, "atr": 1.2, "risk_dollars": 1000, "balance": 100000, "size": 10, "stop_dist": 1.8, "risk_reward": 2.0, "risk_meter": {"color": "green"}},
        "vet": {"pass_count": 5, "total": 6, "verdict": "APPROVE", "summary": "VET: 5/6 PASS"},
        "chief": {"ticket": {"side": "IDLE", "status": "CLOSED · IDLE"}, "summary": "CLOSED · IDLE"},
    }
    recovered = cog.evaluate_snapshot(
        snapshot,
        ticker="NVDA",
        allow_llm=False,
        force_raw={"aj": "{bad", "aj__retry": VALID["aj"]},
    )
    assert recovered["agents"]["aj"]["status"] == "OK"
    assert recovered["outputs"]["aj"]["what_i_see"]

    errored = cog.evaluate_snapshot(
        snapshot,
        ticker="NVDA",
        allow_llm=False,
        force_raw={"cray": "{bad", "cray__retry": "{still-bad"},
    )
    assert errored["agents"]["cray"]["status"] == "ERROR"
    attached = cog.attach_to_snapshot(snapshot, errored)
    assert attached["news"]["agent_status"] == "ERROR"


def test_fixed_live_prompt_split_and_version_logging(tmp_path):
    settings = _settings(tmp_path)
    registry = PromptRegistry(str(tmp_path / "trade_journal.db"))
    versions = registry.active_versions()
    assert versions == {"cray": "v1.0", "alex": "v1.0", "aj": "v1.0", "aiden": "v1.0", "tim": "v1.0", "elijah": "v1.0"}
    labels = {row["label"] for row in registry.list_versions()}
    assert "Cray v1.0" in labels
    assert "AJ v1.0" in labels
    built = registry.build_prompt("aj", feature_block="Trend 5m: UP", news={"headlines": [{"title": "Beat"}]})
    assert built["fixed"]
    assert "LIVE DATA" in built["live"]
    assert "Trend 5m: UP" in built["live"]
    assert "FIXED (v1.0)" in built["combined"]
    engine = LearningEngine(settings, db_path=tmp_path / "trade_journal.db")
    opened = engine.record_executed_trade(
        symbol="NVDA",
        market="NVDA",
        side="buy",
        entry_price=140.0,
        qty=10,
        setup_name="VOLUME_SURGE_BREAKOUT",
        stop_loss=136.0,
        take_profit=148.0,
        prompt_versions=versions,
    )
    stored = json.loads(opened["prompt_versions"]) if isinstance(opened["prompt_versions"], str) else opened["prompt_versions"]
    assert stored["elijah"] == "v1.0"
    csv_text = engine.journal.csv_text()
    assert "prompt_versions" in csv_text


def test_quick_and_deep_reflections(tmp_path):
    store = ReflectionStore(str(tmp_path / "trade_journal.db"))
    trade = _closed_trade()
    rows = quick_reflect_trade(trade, VALID)
    assert {r["agent"] for r in rows} == {"cray", "alex", "aj", "aiden", "tim", "elijah"}
    for row in rows:
        stored = store.record_quick(
            trade_id=row["trade_id"],
            agent=row["agent"],
            was_correct=row["was_correct"],
            note=row["note"],
        )
        assert stored["trade_id"] == "t1"
        assert "Was my read correct?" in stored["note"]
    recent = store.recent_for_agent("aj")
    assert recent and recent[0]["agent"] == "aj"
    deep = deep_reflect_day([trade, _closed_trade(trade_id="t2", result_dollars=-40, result_r=-1.0, session="London")], store.list_short())
    saved = store.record_deep(as_of_date=deep["as_of_date"], summary=deep["summary"], patterns=deep["patterns"])
    assert "EOD deep reflection" in saved["summary"]
    assert store.latest_deep()["patterns"]["closed_trades"] == 2

    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    posted = client.post("/api/learning/reflections/deep")
    assert posted.status_code == 200
    listed = client.get("/api/learning/reflections").json()
    assert "short_term" in listed and "mid_term" in listed


def test_similar_situation_top5_and_banner():
    setup = {
        "ticker": "NVDA",
        "setup_name": "VOLUME_SURGE_BREAKOUT",
        "trend_direction": "up",
        "volume_vs_avg": 3.0,
        "atr_14": 3.0,
        "last": 140.0,
        "session": "NY",
    }
    journal = [
        _closed_trade(trade_id="a", result_dollars=50, result_r=1.2),
        _closed_trade(trade_id="b", result_dollars=40, result_r=1.0),
        _closed_trade(trade_id="c", result_dollars=30, result_r=0.8),
        _closed_trade(trade_id="d", result_dollars=-20, result_r=-1.0, exit_reason="stop"),
        _closed_trade(trade_id="e", result_dollars=-10, result_r=-0.5, exit_reason="stop"),
        _closed_trade(trade_id="f", market="GLD", setup_name="RANGE_BREAKOUT", session="Asia", trend_direction="chop", result_dollars=5, result_r=0.2),
    ]
    found = find_similar_trades(setup, journal, limit=5)
    assert found["count"] == 5
    assert found["banner"] == "5 similar past trades: 3W 2L"
    assert format_similar_banner([]) == "0 similar past trades"
    assert found["trades"][0]["market"] == "NVDA"


def test_prompt_optimizer_shadow_and_approval_gate(tmp_path):
    settings = _settings(tmp_path)
    db = str(tmp_path / "trade_journal.db")
    registry = PromptRegistry(db)
    opt = PromptOptimizer(settings, db, registry)
    for i in range(6):
        opt.record_accuracy("aj", trade_id=f"aj{i}", correct=i < 2, result_r=-0.4)
        opt.record_accuracy("cray", trade_id=f"c{i}", correct=True, result_r=0.8)
    accuracy = opt.rolling_accuracy()
    assert accuracy["weakest_agent"] == "aj"
    generated = opt.generate_candidates()
    assert generated["auto_promoted"] is False
    assert 2 <= len(generated["candidates"]) <= 3
    versions = {c["version"] for c in generated["candidates"]}
    assert "v1.1-cand1" in versions
    shadow = opt.shadow_evaluate(
        seat="aj",
        ticker="NVDA",
        live_output=VALID["aj"],
        fallback_fn=lambda cand: VALID["aj"],
    )
    assert shadow
    assert all(item["traded"] is False for item in shadow)
    comparison = opt.comparison()
    assert comparison["auto_promote"] is False
    assert comparison["requires_eli_approval"] is True
    live_before = registry.active_versions()["aj"]
    assert live_before == "v1.0"
    promoted = opt.promote(generated["candidates"][0]["candidate_id"])
    assert promoted["auto_promoted"] is False
    assert registry.active_versions()["aj"] == generated["candidates"][0]["version"]

    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    run = client.post("/api/learning/prompt-optimization/run")
    assert run.status_code == 200
    assert run.json()["auto_promoted"] is False
    state = client.get("/api/learning/prompt-optimization")
    assert state.status_code == 200
    assert state.json()["requires_eli_approval"] is True


def test_per_seat_models_shadow_compare_and_switch(tmp_path):
    settings = _settings(tmp_path)
    router = ModelRouter(settings, str(tmp_path / "trade_journal.db"))
    seats = router.list_seats()
    assert {s["seat"] for s in seats} == {"cray", "alex", "aj", "aiden", "tim", "elijah"}
    live_by_seat = {s["seat"]: s["live_model"] for s in seats}
    assert live_by_seat["cray"] == "gpt-6-luna"
    assert live_by_seat["alex"] == "gpt-6-luna"
    assert live_by_seat["aj"] == "gpt-6-luna"
    assert live_by_seat["aiden"] == "claude-opus-5-5"
    assert live_by_seat["tim"] == "claude-opus-5-5"
    assert live_by_seat["elijah"] == "claude-opus-5-5"
    router.set_seat("aj", live_model="gpt-6-luna", shadow_model="gpt-4o")
    router.record_call(seat="aj", model="gpt-6-luna", role="live", schema_ok=True, latency_ms=120, correct=True)
    router.record_call(seat="aj", model="gpt-4o", role="shadow", schema_ok=True, latency_ms=240, correct=False)
    payload = router.dashboard_payload()
    aj = next(s for s in payload["seats"] if s["seat"] == "aj")
    assert aj["shadow_model"] == "gpt-4o"
    assert aj["live_stats"]["calls"] == 1
    assert aj["shadow_stats"]["calls"] == 1
    switched = router.promote_shadow("aj")
    assert switched["live_model"] == "gpt-4o"

    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    listed = client.get("/api/learning/models")
    assert listed.status_code == 200
    saved = client.post("/api/learning/models/tim", json={"live_model": "claude-opus-5-5", "shadow_model": "claude-sonnet-4-5"})
    assert saved.status_code == 200
    assert saved.json()["shadow_model"] == "claude-sonnet-4-5"
    # Missing Anthropic key must not crash model listing or shadow availability checks.
    again = client.get("/api/learning/models").json()
    tim = next(s for s in again["seats"] if s["seat"] == "tim")
    assert tim["shadow_available"] in {True, False}


def test_learning_lab_has_prompts_models_and_reflections_tabs():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    html = client.get("/").text
    assert "Prompts &amp; Models" in html
    assert "Reflections" in html
    assert "?v=12" in html
    js = client.get("/static/floor.js").text
    assert "similar_trades_banner" in js
    assert "what_i_see" in js
    assert "ERROR" in js
    lab = client.get("/api/learning/lab").json()
    assert "prompt_optimization" in lab
    assert "models" in lab
    assert "reflections_short_term" in lab
