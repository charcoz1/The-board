"""Tests for Skeptic programmatic guardrails & sole-execution enforcement."""

from agents.skeptic import SkepticAgent
from config import Settings
from core.broker import AlpacaPaperBroker
from models.schemas import CatalystReport, RiskCheckResult, SkepticVerdict, TradePlan


def _settings() -> Settings:
    return Settings(
        demo_mode=True,
        min_skeptic_confidence=65,
        min_risk_reward=1.6,
    )


def _catalyst(dilution: bool = False) -> CatalystReport:
    return CatalystReport(
        symbol="NVDA",
        catalyst_summary="Verified hyperscaler order expansion.",
        catalyst_category="product",
        freshness_minutes=10,
        sentiment_score=0.8,
        headline_count=2,
        top_headlines=["NVDA expands GPU orders"],
        dilution_or_offering_risk=dilution,
        is_verified_catalyst=True,
    )


def _plan(rr: float = 2.5, direction: str = "LONG", shares: int = 100) -> TradePlan:
    if direction == "LONG":
        entry, stop, target = 100.0, 98.0, 100.0 + 2.0 * rr
    else:
        entry, stop, target = 100.0, 102.0, 100.0 - 2.0 * rr
    return TradePlan(
        symbol="NVDA",
        direction=direction,  # type: ignore[arg-type]
        entry_price=entry,
        stop_loss=stop,
        take_profit=target,
        risk_per_share=2.0,
        reward_per_share=2.0 * rr,
        risk_reward_ratio=rr,
        position_size=shares,
        dollar_risk=shares * 2.0,
        risk_pct_of_equity=round((shares * 2.0) / 100_000.0 * 100, 4),
        notional_value=shares * 100.0,
        setup_type="breakout",
        tactician_notes="Clean level",
    )


def test_low_confidence_buy_is_downgraded_to_skip():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA",
        raw_command="BUY",
        confidence=58,  # Below 65 threshold
        flaws=["Moderate extension"],
        reasoning="Looks decent",
        catalyst=_catalyst(),
        plan=_plan(rr=2.5),
        risk_check=RiskCheckResult(approved=True),
    )
    assert verdict.command == "SKIP"
    assert verdict.raw_llm_command == "BUY"
    assert verdict.guardrail_override is True
    assert "Confidence 58%" in (verdict.guardrail_reason or "")


def test_poor_rr_buy_is_downgraded_to_skip():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA",
        raw_command="BUY",
        confidence=88,
        flaws=[],
        reasoning="Strong move",
        catalyst=_catalyst(),
        plan=_plan(rr=1.4),  # Below 1.6 threshold
        risk_check=RiskCheckResult(approved=True),
    )
    assert verdict.command == "SKIP"
    assert verdict.guardrail_override is True
    assert "R:R 1.40" in (verdict.guardrail_reason or "")


def test_risk_manager_rejection_forces_skip():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA",
        raw_command="BUY",
        confidence=91,
        flaws=[],
        reasoning="High conviction",
        catalyst=_catalyst(),
        plan=_plan(rr=2.6),
        risk_check=RiskCheckResult(approved=False, reasons=["Daily loss circuit breaker triggered"]),
    )
    assert verdict.command == "SKIP"
    assert verdict.guardrail_override is True
    assert "RiskManager rejected" in (verdict.guardrail_reason or "")


def test_dilution_risk_blocks_buy():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA",
        raw_command="BUY",
        confidence=85,
        flaws=[],
        reasoning="Volume spike",
        catalyst=_catalyst(dilution=True),
        plan=_plan(rr=2.5),
        risk_check=RiskCheckResult(approved=True),
    )
    assert verdict.command == "SKIP"
    assert verdict.guardrail_override is True
    assert "dilution" in (verdict.guardrail_reason or "").lower()


def test_high_conviction_clean_setup_passes_as_buy():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA",
        raw_command="BUY",
        confidence=86,
        flaws=["Monitor VWAP hold"],
        reasoning="Verified catalyst, clean 2.5R asymmetry, risk capped under 1%.",
        catalyst=_catalyst(),
        plan=_plan(rr=2.5),
        risk_check=RiskCheckResult(approved=True),
    )
    assert verdict.command == "BUY"
    assert verdict.guardrail_override is False


def test_broker_refuses_order_when_skeptic_verdict_is_skip():
    broker = AlpacaPaperBroker(_settings())
    skip_verdict = SkepticVerdict(
        symbol="NVDA",
        command="SKIP",
        confidence=55,
        flaws_identified=["Chasing above VWAP"],
        reasoning="Too extended to enter safely.",
    )
    res = broker.submit_bracket_order(_plan(rr=2.5), skip_verdict)
    assert res.executed is False
    assert res.status == "blocked_by_skeptic"


def test_confidence_68_now_passes_calibrated_threshold():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA", raw_command="BUY", confidence=68, flaws=["Minor VWAP stretch"],
        reasoning="Solid aligned setup with minor imperfection.",
        catalyst=_catalyst(), plan=_plan(rr=1.8), risk_check=RiskCheckResult(approved=True),
    )
    assert verdict.command == "BUY"
    assert verdict.guardrail_override is False


def test_rr_between_1_6_and_2_0_now_passes():
    skeptic = SkepticAgent(_settings())
    verdict = skeptic.apply_guardrails(
        symbol="NVDA", raw_command="SELL", confidence=74, flaws=[],
        reasoning="Bearish catalyst with 1.8R asymmetry.",
        catalyst=_catalyst(), plan=_plan(rr=1.8, direction="SHORT"), risk_check=RiskCheckResult(approved=True),
    )
    assert verdict.command == "SELL"


def test_heuristic_approves_good_imperfect_setup_and_vetoes_dealbreakers():
    from models.schemas import VolumeAnomaly

    skeptic = SkepticAgent(_settings())

    def anomaly(**kw):
        base = dict(symbol="NVDA", price=100.0, change_pct=3.0, current_volume=9_000_000, avg_volume=3_000_000,
                    relative_volume=3.0, vwap=99.0, vwap_deviation_pct=1.0, bid_ask_spread_pct=0.06,
                    bid_ask_size_ratio=1.5, order_flow_bias="BULLISH", atr_14=2.0, anomaly_score=85,
                    scanner_summary="3.0x RVOL breakout")
        base.update(kw)
        return VolumeAnomaly(**base)

    ok = RiskCheckResult(approved=True)
    # Good setup with a minor imperfection (slightly wider spread, moderate VWAP stretch) -> BUY
    out = skeptic._strict_heuristic_deliberation(
        anomaly(vwap_deviation_pct=2.8, bid_ask_spread_pct=0.22), _catalyst(), _plan(rr=1.8), ok)
    assert out.command == "BUY"
    assert 65 <= out.confidence <= 90

    # Unverified rumor but strong volume/price confirmation -> still tradeable
    rumor = _catalyst().model_copy(update={"is_verified_catalyst": False, "catalyst_category": "unverified_rumor"})
    out = skeptic._strict_heuristic_deliberation(anomaly(), rumor, _plan(rr=1.8), ok)
    assert out.command == "BUY"

    # Pure unverified rumor with no confirmation (opposing flow, no price move) -> SKIP
    out = skeptic._strict_heuristic_deliberation(
        anomaly(change_pct=0.1, order_flow_bias="BEARISH"), rumor, _plan(rr=1.8), ok)
    assert out.command == "SKIP"

    # Extreme parabolic chase + wide spread -> SKIP
    out = skeptic._strict_heuristic_deliberation(
        anomaly(vwap_deviation_pct=4.6, bid_ask_spread_pct=0.33), _catalyst(), _plan(rr=2.4), ok)
    assert out.command == "SKIP"

    # Dilution on LONG -> SKIP
    out = skeptic._strict_heuristic_deliberation(anomaly(), _catalyst(dilution=True), _plan(rr=2.4), ok)
    assert out.command == "SKIP"

    # Broken R:R -> SKIP
    out = skeptic._strict_heuristic_deliberation(anomaly(), _catalyst(), _plan(rr=1.3), ok)
    assert out.command == "SKIP"


def test_test_mode_lets_confirmed_setups_trade_without_verified_news():
    from models.schemas import VolumeAnomaly

    def anomaly(**kw):
        base = dict(symbol="NVDA", price=100.0, change_pct=1.2, current_volume=5_000_000, avg_volume=3_000_000,
                    relative_volume=1.7, vwap=99.5, vwap_deviation_pct=0.5, bid_ask_spread_pct=0.05,
                    bid_ask_size_ratio=1.2, order_flow_bias="NEUTRAL", atr_14=2.0, anomaly_score=70,
                    scanner_summary="1.7x RVOL")
        base.update(kw)
        return VolumeAnomaly(**base)

    ok = RiskCheckResult(approved=True)
    rumor = _catalyst().model_copy(update={"is_verified_catalyst": False, "catalyst_category": "unverified_rumor"})
    mk = lambda **kw: SkepticAgent(Settings(alpaca_api_key="x", alpaca_secret_key="x", min_skeptic_confidence=65, min_risk_reward=1.6, **kw))  # noqa: E731
    strict = mk(paper_free_trading=False)
    test_mode = mk(paper_free_trading=True, alpaca_paper=True)
    real_money = mk(paper_free_trading=True, alpaca_paper=False)

    # 1.7x volume with price moving the right way: only test mode on paper takes it
    assert strict._strict_heuristic_deliberation(anomaly(), rumor, _plan(rr=1.8), ok).command == "SKIP"
    assert real_money._strict_heuristic_deliberation(anomaly(), rumor, _plan(rr=1.8), ok).command == "SKIP"
    assert test_mode._strict_heuristic_deliberation(anomaly(), rumor, _plan(rr=1.8), ok).command == "BUY"
    # still skipped in test mode: thin volume, price not moving, or the tape against it
    for weak in (anomaly(relative_volume=1.1), anomaly(change_pct=0.1), anomaly(order_flow_bias="BEARISH")):
        assert test_mode._strict_heuristic_deliberation(weak, rumor, _plan(rr=1.8), ok).command == "SKIP"
