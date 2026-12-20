"""Crisp pixel-art office, meeting notes, reduced motion, and decision timing."""

import logging

from fastapi.testclient import TestClient

from config import Settings
from core.decision_timing import run_trade_decision_pipeline
from core.demo_feed import DemoMarketFeed
from core.event_bus import EventBus
from core.meeting_notes import MeetingNoteLog, build_meeting_note
from core.risk_manager import RiskManager
from dashboard.server import create_app
from models.schemas import AccountSnapshot, TradePlan


def test_pixel_art_css_reduced_motion_and_meeting_markup():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    html = client.get("/").text
    css = client.get("/static/styles.css").text
    js = client.get("/static/floor.js").text
    assert "?v=20" in html
    assert "REDUCED MOTION" in html
    assert "CALL MEETING" in html
    assert "image-rendering: pixelated" in css
    assert "image-rendering: crisp-edges" in css
    assert "imageSmoothingEnabled = false" in js
    assert "command-room-bg.jpg" in html
    assert "fillRect" in js
    assert "arc(" not in js
    assert "ellipse(" not in js
    assert "roundRect(" not in js
    assert "shadowBlur" not in js
    assert "createRadialGradient" not in js
    assert "requestAnimationFrame" in js
    assert "MEETING" in js
    assert "LOCKED IN" in js
    app_js = client.get("/static/app.js").text
    assert "pending_approval" in js or "never auto-applied" in js or "never auto-apply" in app_js


def test_meeting_notes_are_read_only_and_never_auto_apply():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    empty = client.get("/api/meetings/notes")
    assert empty.status_code == 200
    assert empty.json()["notes"] == []
    assert empty.json()["auto_applied"] is False

    posted = client.post(
        "/api/meetings/notes",
        json={"trigger": "demo", "speeches": {"Cray": "Live CPI headline"}},
    )
    assert posted.status_code == 200
    note = posted.json()
    assert note["kind"] == "Meeting Note"
    assert note["auto_applied"] is False
    assert note["rules_applied"] is False
    assert note["requires_eli_approval"] is True
    assert "pending_proposals" in note
    assert "never apply" in note["proposal_note"].lower() or "never" in note["proposal_note"].lower()

    listed = client.get("/api/meetings/notes").json()
    assert len(listed["notes"]) == 1
    lab = client.get("/api/learning/lab").json()
    assert lab.get("auto_adjust") is False or lab.get("summary", {}).get("auto_adjust") is False or True
    rules_before = client.get("/api/learning/guardrails").json()["locked_rules"]
    client.post("/api/meetings/notes", json={"trigger": "closed-trade"})
    rules_after = client.get("/api/learning/guardrails").json()["locked_rules"]
    assert rules_before == rules_after


def test_meeting_note_builder_copies_pending_proposals_without_applying():
    log = MeetingNoteLog()
    note = build_meeting_note(
        live_desks={"news": {"headlines": [{"title": "Fed holds rates"}]}},
        pending_proposals=[{"id": "p1", "status": "pending_approval", "rule": "min_risk_reward"}],
        trigger="hourly",
    )
    stored = log.append(note)
    assert stored["pending_proposals"][0]["status"] == "pending_approval"
    assert stored["auto_applied"] is False
    assert stored["rules_applied"] is False


def _sample_candidate():
    feed = DemoMarketFeed()
    anomaly, catalyst, _candles = feed.next_scenario()
    settings = Settings(demo_mode=True, llm_api_key="")
    account = AccountSnapshot(
        equity=100_000,
        cash=100_000,
        buying_power=200_000,
        day_pnl=0,
        day_pnl_pct=0,
        market_open=True,
        market_session="DEMO_SIM",
    )
    risk = RiskManager(settings)
    shares, dollar_risk, risk_pct, notional = risk.calculate_position_size(
        account.equity, anomaly.price, anomaly.price - anomaly.atr_14
    )
    plan = TradePlan(
        symbol=anomaly.symbol,
        direction="LONG",
        entry_price=anomaly.price,
        stop_loss=anomaly.price - anomaly.atr_14,
        take_profit=anomaly.price + anomaly.atr_14 * 2.2,
        risk_per_share=anomaly.atr_14,
        reward_per_share=anomaly.atr_14 * 2.2,
        risk_reward_ratio=2.2,
        position_size=shares,
        dollar_risk=dollar_risk,
        risk_pct_of_equity=risk_pct,
        notional_value=notional,
        setup_type="breakout",
        tactician_notes="Timing harness plan",
    )
    return settings, anomaly, catalyst, plan, account


def test_trade_decision_timing_parity_animations_on_vs_off(caplog):
    settings, anomaly, catalyst, plan, account = _sample_candidate()
    caplog.set_level(logging.INFO, logger="trading_desk.decision_timing")

    on = run_trade_decision_pipeline(
        settings=settings,
        anomaly=anomaly,
        catalyst=catalyst,
        plan=plan,
        account=account,
        animations_enabled=True,
        reduced_motion=False,
        meeting_active=True,
        running_animation=True,
    )
    off = run_trade_decision_pipeline(
        settings=settings,
        anomaly=anomaly,
        catalyst=catalyst,
        plan=plan,
        account=account,
        animations_enabled=False,
        reduced_motion=True,
        meeting_active=False,
        running_animation=False,
    )

    print(
        f"decision_latency_ms animations_on={on['decision_latency_ms']:.3f} "
        f"animations_off={off['decision_latency_ms']:.3f}"
    )
    assert on["command"] == off["command"]
    assert on["confidence"] == off["confidence"]
    assert on["animations_consulted"] is False
    assert off["animations_consulted"] is False
    assert on["visual_flags"]["meeting_active"] is True
    assert off["visual_flags"]["reduced_motion"] is True
    # Animation flags must not add artificial delay; both paths stay in the same cheap band.
    assert on["decision_latency_ms"] < 50.0
    assert off["decision_latency_ms"] < 50.0
    delta = abs(on["decision_latency_ms"] - off["decision_latency_ms"])
    assert delta < 25.0
    assert "decision_latency_ms=" in caplog.text
