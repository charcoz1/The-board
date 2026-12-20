"""Deterministic department health / update-needed telemetry for City HQ."""

from core.department_health import clamp_pct, compute_department_health, compute_earnings
from core.event_bus import EventBus
from dashboard.server import create_app
from fastapi.testclient import TestClient
from models.schemas import (
    AccountSnapshot,
    CatalystReport,
    DecisionRecord,
    OrderExecutionResult,
    RiskCheckResult,
    SkepticVerdict,
    TradePlan,
    VolumeAnomaly,
)


def _anomaly(symbol: str = "NVDA", score: int = 90, rvol: float = 3.8) -> VolumeAnomaly:
    return VolumeAnomaly(
        symbol=symbol,
        price=142.50,
        change_pct=2.4,
        current_volume=12_000_000,
        avg_volume=3_000_000,
        relative_volume=rvol,
        vwap=140.0,
        vwap_deviation_pct=1.2,
        bid_ask_spread_pct=0.04,
        bid_ask_size_ratio=1.6,
        order_flow_bias="BULLISH",
        atr_14=3.1,
        anomaly_score=score,
        scanner_summary="Clean RVOL spike holding above VWAP.",
    )


def _catalyst(symbol: str = "NVDA", verified: bool = True, category: str = "earnings") -> CatalystReport:
    return CatalystReport(
        symbol=symbol,
        catalyst_summary="Verified earnings beat with raised guidance.",
        catalyst_category=category,  # type: ignore[arg-type]
        freshness_minutes=12,
        sentiment_score=0.7,
        headline_count=1,
        top_headlines=[f"{symbol} earnings beat"],
        is_verified_catalyst=verified,
    )


def _plan(symbol: str = "NVDA", rr: float = 2.1, risk_pct: float = 0.95, size: int = 40) -> TradePlan:
    return TradePlan(
        symbol=symbol,
        direction="LONG",
        entry_price=142.50,
        stop_loss=140.00,
        take_profit=147.75,
        risk_per_share=2.50,
        reward_per_share=5.25,
        risk_reward_ratio=rr,
        position_size=size,
        dollar_risk=100.0,
        risk_pct_of_equity=risk_pct,
        notional_value=5700.0,
        tactician_notes="1% risk long above VWAP.",
    )


def _verdict(symbol: str = "NVDA", command: str = "BUY", confidence: int = 84) -> SkepticVerdict:
    return SkepticVerdict(
        symbol=symbol,
        command=command,  # type: ignore[arg-type]
        confidence=confidence,
        reasoning="Aligned RVOL, verified catalyst, and risk-capped sizing.",
    )


def _record(
    symbol: str = "NVDA",
    command: str = "BUY",
    executed: bool = True,
    verified: bool = True,
    category: str = "earnings",
    rr: float = 2.1,
) -> DecisionRecord:
    return DecisionRecord(
        id="abc123",
        symbol=symbol,
        anomaly=_anomaly(symbol),
        catalyst=_catalyst(symbol, verified=verified, category=category),
        plan=_plan(symbol, rr=rr),
        verdict=_verdict(symbol, command=command),
        risk_check=RiskCheckResult(approved=True),
        execution=OrderExecutionResult(executed=executed, symbol=symbol, status="filled" if executed else "skipped"),
    )


def _bus_with_open_market() -> EventBus:
    bus = EventBus(mode="DEMO")
    bus.account = AccountSnapshot(
        equity=101_420.50,
        cash=68_420.50,
        buying_power=136_841.00,
        day_pnl=1420.50,
        day_pnl_pct=1.42,
        market_open=True,
        market_session="DEMO_LIVE",
    )
    bus.stats["win_rate_pct"] = 66.7
    bus.stats["wins"] = 8
    bus.stats["losses"] = 4
    bus.stats["avg_rr"] = 2.05
    return bus


def test_clamp_pct_bounds():
    assert clamp_pct(-12) == 0
    assert clamp_pct(140.4) == 100
    assert clamp_pct(81.6) == 82


def test_earnings_from_live_account_and_executions():
    bus = _bus_with_open_market()
    bus.decisions.appendleft(_record(executed=True))
    bus.stats["executed_count"] = 1
    earnings = compute_earnings(bus)
    assert earnings["current_equity"] == 101_420.50
    assert earnings["total_pnl"] == 1420.50
    assert earnings["day_pnl"] == 1420.50
    assert earnings["win_rate_pct"] == 66.7
    assert earnings["executed_trades"] == 1


def test_healthy_scanner_and_tactician_after_clean_cycles():
    bus = _bus_with_open_market()
    for _ in range(5):
        bus.record_scan_cycle(hit=True)
        bus.record_catalyst_read(verified=True, error=False)
    bus.volume_feed.appendleft(_anomaly(score=92, rvol=3.8))
    bus.decisions.appendleft(_record())
    bus.stats["total_evaluated"] = 6
    bus.stats["skip_count"] = 2
    bus.stats["buy_count"] = 4
    health = compute_department_health(bus)
    scanner = health["departments"]["volume_scanner"]
    tactician = health["departments"]["tactician"]
    assert scanner["health_pct"] >= 90
    assert scanner["update_needed_pct"] == 100 - scanner["health_pct"]
    assert "RVOL filter" in scanner["note"]
    assert tactician["health_pct"] >= 90
    assert "avg R:R" in tactician["note"]
    assert health["overall_health_pct"] >= 85


def test_zero_anomaly_streak_raises_scanner_update_needed():
    bus = _bus_with_open_market()
    for _ in range(5):
        bus.record_scan_cycle(hit=False)
    health = compute_department_health(bus)
    scanner = health["departments"]["volume_scanner"]
    assert scanner["metrics"]["zero_anomaly_streak"] == 5
    assert scanner["health_pct"] < 80
    assert scanner["update_needed_pct"] > 20
    assert "Zero-anomaly streak" in scanner["note"]


def test_catalyst_error_and_unverified_rate_need_tuning():
    bus = _bus_with_open_market()
    for _ in range(4):
        bus.record_catalyst_read(verified=False, error=True)
    bus.decisions.appendleft(_record(verified=False, category="unverified_rumor", command="SKIP", executed=False))
    health = compute_department_health(bus)
    catalyst = health["departments"]["news_catalyst"]
    assert catalyst["metrics"]["error_rate"] == 1.0
    assert catalyst["health_pct"] < 70
    assert "error rate" in catalyst["note"].lower() or "verification" in catalyst["note"].lower()


def test_low_rr_flags_tactician_update():
    bus = _bus_with_open_market()
    bus.stats["avg_rr"] = 1.15
    bus.decisions.appendleft(_record(rr=1.15))
    health = compute_department_health(bus)
    tactician = health["departments"]["tactician"]
    assert tactician["health_pct"] < 90
    assert "below" in tactician["note"]
    assert tactician["update_needed_pct"] == 100 - tactician["health_pct"]


def test_high_skeptic_skip_rate_recommends_confidence_review():
    bus = _bus_with_open_market()
    bus.stats["total_evaluated"] = 10
    bus.stats["skip_count"] = 9
    bus.stats["buy_count"] = 1
    health = compute_department_health(bus)
    skeptic = health["departments"]["skeptic"]
    assert skeptic["metrics"]["skip_rate"] == 0.9
    assert skeptic["health_pct"] < 80
    assert "MIN_SKEPTIC_CONFIDENCE" in skeptic["note"]
    assert skeptic["status_label"].endswith("Needs Tuning")


def test_off_hours_and_broker_disconnect_notes():
    bus = EventBus(mode="PAPER")
    bus.account = AccountSnapshot(
        equity=100_000.0,
        cash=100_000.0,
        buying_power=200_000.0,
        day_pnl=0.0,
        day_pnl_pct=0.0,
        market_open=False,
        market_session="CLOSED",
    )
    bus.configure_runtime(broker_connected=True)
    health = compute_department_health(bus)
    assert health["overall_health_pct"] == 100
    assert health["overall_update_needed_pct"] == 0
    assert health["departments"]["volume_scanner"]["note"] == "Market closed — standing by for US open"
    assert health["departments"]["skeptic"]["note"] == "Market closed — standing by for US open"
    for dept in health["departments"].values():
        assert dept["health_pct"] == 100
        assert dept["update_needed_pct"] == 0

    bus.configure_runtime(broker_connected=False)
    disconnected = compute_department_health(bus)
    assert "disconnected" in disconnected["departments"]["volume_scanner"]["note"].lower()
    assert "connectivity" in disconnected["departments"]["skeptic"]["note"].lower()
    assert disconnected["broker_connected"] is False


def test_kill_switch_caps_president_health():
    bus = _bus_with_open_market()
    bus.kill_switch = True
    bus.stats["total_evaluated"] = 4
    bus.stats["skip_count"] = 1
    health = compute_department_health(bus)
    assert health["departments"]["skeptic"]["health_pct"] <= 40
    assert "Kill switch" in health["departments"]["skeptic"]["note"]


def test_api_state_and_departments_include_health_telemetry():
    bus = _bus_with_open_market()
    bus.record_scan_cycle(hit=True)
    bus.record_catalyst_read(verified=True)
    app = create_app(event_bus=bus)
    client = TestClient(app)

    state = client.get("/api/state").json()
    assert "department_health" in state
    assert "earnings" in state
    assert set(state["department_health"]["departments"]) == {
        "volume_scanner",
        "news_catalyst",
        "tactician",
        "skeptic",
    }
    for dept in state["department_health"]["departments"].values():
        assert 0 <= dept["health_pct"] <= 100
        assert dept["update_needed_pct"] == 100 - dept["health_pct"]
        assert dept["note"]

    departments = client.get("/api/departments")
    assert departments.status_code == 200
    payload = departments.json()
    assert payload["department_health"]["overall_health_pct"] == state["department_health"]["overall_health_pct"]
    assert payload["earnings"]["current_equity"] == 101_420.50


def test_fresh_event_bus_seeds_numeric_department_health():
    paper = EventBus(mode="PAPER")
    paper.configure_runtime(broker_connected=True)
    paper_state = paper.get_full_state()
    health = paper_state["department_health"]
    assert health["overall_health_pct"] == 100
    assert health["overall_update_needed_pct"] == 0
    for dept in health["departments"].values():
        assert isinstance(dept["health_pct"], int)
        assert dept["health_pct"] == 100
        assert dept["update_needed_pct"] == 0
        assert dept["note"] == "Market closed — standing by for US open"

    demo = EventBus(mode="DEMO")
    demo_health = demo.get_full_state()["department_health"]
    assert demo_health["overall_health_pct"] == 100
    for dept in demo_health["departments"].values():
        assert dept["health_pct"] == 100
        assert "--" not in str(dept["health_pct"])
