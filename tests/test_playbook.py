"""Social-strategy playbook: detectors, trap tagging, shadow ledger, governance."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import Settings
from core.guardrails import MIN_SAMPLE_SIZE
from core.playbook import (
    PLAYBOOK,
    PlaybookMatch,
    PlaybookTracker,
    TARGET_R,
    build_context,
    match_playbook,
    minutes_since_open,
)
from core.trade_journal import APPROVED_SETUPS

ROOT = Path(__file__).resolve().parents[1]


def _anomaly(**kw):
    base = dict(symbol="NVDA", price=101.0, change_pct=2.4, relative_volume=3.2, vwap=100.2,
                vwap_deviation_pct=0.8, bid_ask_spread_pct=0.04, atr_14=1.0)
    base.update(kw)
    return base


def _bar(t, o, h, l, c, v=1000):
    return {"time": t, "open": o, "high": h, "low": l, "close": c, "volume": v}


def test_every_strategy_maps_to_an_approved_setup_and_has_traps():
    assert len(PLAYBOOK) >= 5
    for s in PLAYBOOK:
        assert s.approved_setup in APPROVED_SETUPS
        assert s.traps and s.rules and s.evidence and s.source


def test_orb_clean_when_in_play_and_flags_low_rvol():
    bars = [_bar("14:30", 100, 100.6, 99.8, 100.4), _bar("14:35", 100.4, 100.9, 100.3, 100.8)]
    ctx = build_context(anomaly=_anomaly(), bars=bars, minutes_since_open=12, open_bar_label="14:30")
    orb = [m for m in match_playbook(ctx) if m.strategy_id == "ORB_IN_PLAY"]
    assert orb and orb[0].direction == "LONG" and orb[0].clean

    ctx = build_context(anomaly=_anomaly(relative_volume=1.2), bars=bars, minutes_since_open=75, open_bar_label="14:30")
    orb = [m for m in match_playbook(ctx) if m.strategy_id == "ORB_IN_PLAY"][0]
    assert "not_in_play" in orb.traps and "late_breakout" in orb.traps


def test_orb_does_not_fire_inside_the_opening_range():
    bars = [_bar("14:30", 100, 102, 99, 101), _bar("14:35", 101, 101.5, 100.5, 101)]
    ctx = build_context(anomaly=_anomaly(price=101.0), bars=bars, minutes_since_open=12, open_bar_label="14:30")
    assert not [m for m in match_playbook(ctx) if m.strategy_id == "ORB_IN_PLAY"]


def test_vwap_reclaim_detected_after_time_below_vwap():
    bars = [_bar("a", 100, 100.2, 99.9, 100.0, 5000)]
    bars += [_bar("b", 99.6, 99.7, 99.3, 99.5) for _ in range(6)]
    bars += [_bar("c", 99.5, 100.6, 99.5, 100.5, 4000)]
    ctx = build_context(anomaly=_anomaly(price=100.5), bars=bars, minutes_since_open=150)
    hits = [m for m in match_playbook(ctx) if m.strategy_id == "VWAP_RECLAIM"]
    assert hits and hits[0].direction == "LONG"


def test_catalyst_gap_go_flags_dilution_and_chase():
    cat = dict(is_verified_catalyst=True, sentiment_score=0.7, dilution_or_offering_risk=True, freshness_minutes=20)
    ctx = build_context(anomaly=_anomaly(change_pct=6.0, relative_volume=4.0, vwap_deviation_pct=3.6),
                        catalyst=cat, bars=[], minutes_since_open=40)
    hit = [m for m in match_playbook(ctx) if m.strategy_id == "CATALYST_GAP_GO"][0]
    assert {"dilution", "chase"} <= set(hit.traps)


def test_shadow_ledger_marks_stop_target_and_time(tmp_path):
    tracker = PlaybookTracker(tmp_path / "pb.db")
    t0 = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
    for sym in ("AAA", "BBB", "CCC"):
        opened = tracker.record([PlaybookMatch("ORB_IN_PLAY", "LONG", ["not_in_play"])], symbol=sym, price=100.0, atr=1.0, now=t0)
        assert len(opened) == 1 and opened[0]["stop"] < 100.0 < opened[0]["target"]
    # duplicate while open is ignored
    assert tracker.record([PlaybookMatch("ORB_IN_PLAY", "LONG")], symbol="AAA", price=100.0, atr=1.0, now=t0) == []

    closed = tracker.mark({"AAA": 102.0, "BBB": 98.9, "CCC": 100.2}, now=t0 + timedelta(minutes=10))
    by = {c["symbol"]: c for c in closed}
    assert by["AAA"]["exit_reason"] == "target" and by["AAA"]["result_r"] == TARGET_R
    assert by["BBB"]["exit_reason"] == "stop" and by["BBB"]["result_r"] <= -1.0
    assert "CCC" not in by
    closed = tracker.mark({"CCC": 100.2}, now=t0 + timedelta(minutes=400))
    assert closed[0]["exit_reason"] == "time" and 0 < closed[0]["result_r"] < 1

    st = tracker.stats()["ORB_IN_PLAY"]
    assert st["closed"] == 3 and st["wins"] == 2 and st["trapped"]["closed"] == 3
    assert st["eligible"] is False and "NOT ENOUGH DATA" in st["sample_label"]
    lessons = tracker.lessons()
    assert lessons and lessons[0]["trap_id"] == "not_in_play" and lessons[0]["eligible"] is False


def test_snapshot_and_prompt_text_state_the_sample_rule(tmp_path):
    tracker = PlaybookTracker(tmp_path / "pb.db")
    snap = tracker.snapshot()
    assert snap["min_sample_size"] == MIN_SAMPLE_SIZE == 50
    assert snap["live_context"] is False and len(snap["strategies"]) == len(PLAYBOOK)
    text = tracker.prompt_text([PlaybookMatch("ORB_IN_PLAY", "LONG", ["not_in_play"])])
    assert "advisory" in text and "never overrides risk rules" in text and "50 closed signals" in text


def test_playbook_is_shadow_only_and_owner_gated():
    assert Settings.model_fields["playbook_live_context"].default is False
    src = (ROOT / "core" / "playbook.py").read_text()
    for forbidden in ("submit_bracket_order", "broker", "apply_active_rules", "approve_proposal", "max_risk_per_trade"):
        assert forbidden not in src.replace("Never talks to the broker", "").replace("never reach the broker", "")
    orch = (ROOT / "core" / "orchestrator.py").read_text()
    assert "if self.settings.playbook_live_context:" in orch
    from core import guardrails
    assert "playbook_live_context" not in str(getattr(guardrails, "MUTABLE_RULE_KEYS", ""))


def test_minutes_since_open_uses_new_york_clock():
    # 2026-12-21 is EST: 09:30 ET == 14:30 UTC
    assert minutes_since_open(datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)) == 30
    # 2026-07-01 is EDT: 09:30 ET == 13:30 UTC
    assert minutes_since_open(datetime(2026, 7, 1, 14, 0, tzinfo=timezone.utc)) == 30


def test_arena_view_is_wired_and_read_only():
    static = ROOT / "dashboard" / "static"
    html = (static / "index.html").read_text()
    assert "/static/arena.css?v=47" in html
    assert html.index("/static/holo.js?v=47") < html.index("/static/arena.js?v=47")
    js = (static / "arena.js").read_text()
    # presentation only: one read-only GET, no control endpoints, no writes
    assert js.count("fetch(") == 1 and 'fetch("/api/playbook"' in js
    for forbidden in ("POST", "kill-switch", "/api/kill", "/approve", "/api/learning/proposals", "WebSocket"):
        assert forbidden not in js
    assert "window.floorOpenZoom" in js and "crewCommsAll" in js
    assert "window.crewCommsAll" in (static / "crew.js").read_text()
    css = (static / "arena.css").read_text()
    assert "prefers-reduced-motion" in css and "body.arena-on .room-layout" in css


def test_playbook_endpoint_serves_snapshot(tmp_path):
    from fastapi.testclient import TestClient

    from core.event_bus import EventBus
    from dashboard.server import create_app

    bus = EventBus()
    bus.playbook = PlaybookTracker(tmp_path / "pb.db").snapshot()
    client = TestClient(create_app(bus))
    body = client.get("/api/playbook").json()
    assert [s["id"] for s in body["strategies"]] == [s.id for s in PLAYBOOK]
    assert body["live_context"] is False
    assert "playbook" in client.get("/api/state").json()
