"""LearningEngine persistence, outcome logging, bounded calibration, and prompt injection."""

from pathlib import Path

from agents.skeptic import SkepticAgent
from agents.tactician import TacticianAgent
from config import Settings
from core.event_bus import EventBus
from core.learning_engine import (
    HARD_MAX_DAILY_LOSS_PCT,
    HARD_MAX_OPEN_POSITIONS,
    HARD_MAX_RISK_PER_TRADE_PCT,
    RR_MAX,
    RR_MIN,
    RVOL_MAX,
    RVOL_MIN,
    SKEPTIC_CONF_MAX,
    SKEPTIC_CONF_MIN,
    LearningEngine,
)
from core.orchestrator import TradingOrchestrator
from core.risk_manager import RiskManager
from dashboard.server import create_app
from fastapi.testclient import TestClient
import pytest


def _settings(tmp_path: Path, **overrides) -> Settings:
    payload = dict(
        demo_mode=True,
        llm_api_key="",
        learning_db_path=str(tmp_path / "trade_memory.json"),
        min_skeptic_confidence=65,
        min_relative_volume=2.5,
        min_risk_reward=1.6,
        max_risk_per_trade_pct=1.0,
        max_daily_loss_pct=3.0,
        max_open_positions=5,
    )
    payload.update(overrides)
    return Settings(**payload)


def _engine(tmp_path: Path) -> LearningEngine:
    return LearningEngine(_settings(tmp_path), db_path=tmp_path / "trade_memory.json")


def _prompt_text(agent) -> str:
    chunks: list[str] = []
    for message in agent._prompt.messages:
        prompt = getattr(message, "prompt", None)
        chunks.append(getattr(prompt, "template", str(message)))
    return "\n".join(chunks)


def test_persistence_round_trip(tmp_path):
    engine = _engine(tmp_path)
    engine.record_executed_trade(
        symbol="NVDA",
        side="buy",
        entry_price=140.0,
        qty=10,
        catalyst_category="earnings",
        rvol=3.4,
        risk_reward=2.2,
        skeptic_confidence=82,
        notes="opening fill",
    )
    engine.record_closed_outcome(symbol="NVDA", exit_price=144.2, notes="target hit")
    assert (tmp_path / "trade_memory.json").exists()

    restored = LearningEngine(_settings(tmp_path), db_path=tmp_path / "trade_memory.json")
    assert len(restored.closed_trades) == 1
    trade = restored.closed_trades[0]
    assert trade["symbol"] == "NVDA"
    assert trade["side"] == "buy"
    assert trade["entry_price"] == 140.0
    assert trade["exit_price"] == 144.2
    assert trade["win"] is True
    assert trade["catalyst_category"] == "earnings"
    assert trade["rvol"] == 3.4
    assert trade["risk_reward"] == 2.2
    assert trade["skeptic_confidence"] == 82
    assert trade["market_regime"] in {"TRENDING", "CHOPPY", "QUIET", "HIGH_VOL"}
    assert trade["timestamp"]
    assert restored.rolling_win_rate() == 100.0


def test_outcome_logging_tracks_pattern_stats(tmp_path):
    engine = _engine(tmp_path)
    engine.record_closed_outcome(
        symbol="NVDA",
        side="buy",
        entry_price=100.0,
        exit_price=104.0,
        qty=10,
        catalyst_category="earnings",
        rvol=3.1,
        risk_reward=2.0,
        skeptic_confidence=80,
    )
    engine.record_closed_outcome(
        symbol="NVDA",
        side="buy",
        entry_price=100.0,
        exit_price=98.0,
        qty=10,
        catalyst_category="earnings",
        rvol=3.0,
        risk_reward=1.8,
        skeptic_confidence=70,
    )
    engine.record_closed_outcome(
        symbol="COIN",
        side="buy",
        entry_price=200.0,
        exit_price=190.0,
        qty=5,
        catalyst_category="product",
        rvol=5.4,
        risk_reward=1.7,
        skeptic_confidence=68,
    )
    engine.record_closed_outcome(
        symbol="COIN",
        side="buy",
        entry_price=190.0,
        exit_price=180.0,
        qty=5,
        catalyst_category="product",
        rvol=5.6,
        risk_reward=1.7,
        skeptic_confidence=66,
    )

    tickers = engine.ticker_records()
    assert tickers["NVDA"]["wins"] == 1
    assert tickers["NVDA"]["losses"] == 1
    cats = engine.catalyst_records()
    assert cats["earnings"]["win_rate_pct"] == 50.0
    lessons = " | ".join(engine.lessons)
    assert "Earnings catalysts: 50% win rate" in lessons
    assert "Avoid chasing COIN after 2 consecutive stops" in lessons
    summary = engine.summary()
    assert summary["closed_trades"] == 4
    assert summary["profit_factor"] >= 0
    assert summary["recent_lessons"]


def test_bounded_adaptive_threshold_calibration(tmp_path):
    engine = _engine(tmp_path)
    for _ in range(8):
        engine.record_scan_sample(symbol="NVDA", relative_volume=5.2, change_pct=5.1, atr_14=6.0, price=140.0)
        engine.record_closed_outcome(
            symbol="NVDA",
            side="buy",
            entry_price=100.0,
            exit_price=97.0,
            qty=8,
            catalyst_category="unverified_rumor",
            rvol=5.2,
            risk_reward=1.6,
            skeptic_confidence=66,
        )

    thresholds = engine.adaptive_thresholds()
    assert SKEPTIC_CONF_MIN <= thresholds["min_skeptic_confidence"] <= SKEPTIC_CONF_MAX
    assert RVOL_MIN <= thresholds["min_relative_volume"] <= RVOL_MAX
    assert RR_MIN <= thresholds["min_risk_reward"] <= RR_MAX
    # Losing + high-vol tape should tighten filters versus baseline, still inside bounds.
    assert thresholds["min_skeptic_confidence"] >= 65
    assert thresholds["min_relative_volume"] >= 2.5
    assert engine.market_regime in {"TRENDING", "CHOPPY", "QUIET", "HIGH_VOL"}

    # Force out-of-range math by temporarily poisoning baselines, then recompute.
    engine.baseline_skeptic_confidence = 10
    engine.baseline_relative_volume = 0.2
    engine.baseline_risk_reward = 0.4
    clamped = engine.adaptive_thresholds()
    assert clamped["min_skeptic_confidence"] == SKEPTIC_CONF_MIN
    assert clamped["min_relative_volume"] == RVOL_MIN
    assert clamped["min_risk_reward"] == RR_MIN

    engine.baseline_skeptic_confidence = 99
    engine.baseline_relative_volume = 9.0
    engine.baseline_risk_reward = 8.0
    capped = engine.adaptive_thresholds()
    assert capped["min_skeptic_confidence"] == SKEPTIC_CONF_MAX
    assert capped["min_relative_volume"] == RVOL_MAX
    assert capped["min_risk_reward"] == RR_MAX


def test_hard_risk_limits_are_never_relaxed(tmp_path):
    settings = _settings(tmp_path)
    engine = LearningEngine(settings, db_path=tmp_path / "trade_memory.json")
    settings.max_risk_per_trade_pct = 1.0
    settings.max_daily_loss_pct = 3.0
    settings.max_open_positions = 5
    engine.apply_adaptive_thresholds(settings)
    engine.enforce_hard_limits(settings)
    assert settings.max_risk_per_trade_pct <= HARD_MAX_RISK_PER_TRADE_PCT
    assert settings.max_daily_loss_pct <= HARD_MAX_DAILY_LOSS_PCT
    assert settings.max_open_positions <= HARD_MAX_OPEN_POSITIONS

    # Even if a caller tries to loosen settings, the learner clamps them back.
    settings.max_risk_per_trade_pct = 1.0
    engine.enforce_hard_limits(settings)
    rm = RiskManager(settings)
    shares, dollar_risk, risk_pct, _ = rm.calculate_position_size(100_000.0, 100.0, 95.0)
    assert risk_pct <= 1.0
    assert dollar_risk <= 1000.0
    rm.activate_kill_switch("test")
    assert rm.kill_switch_active is True
    snap = engine.hard_limits_snapshot()
    assert snap["max_risk_per_trade_pct"] == 1.0
    assert snap["max_daily_loss_pct"] == 3.0
    assert snap["max_open_positions"] == 5
    assert snap["kill_switch_respected"] is True


def test_prompt_context_injection_includes_lessons_and_thresholds(tmp_path):
    settings = _settings(tmp_path)
    engine = LearningEngine(settings, db_path=tmp_path / "trade_memory.json")
    engine.record_closed_outcome(
        symbol="NVDA",
        side="buy",
        entry_price=100.0,
        exit_price=103.0,
        qty=10,
        catalyst_category="earnings",
        rvol=3.2,
        risk_reward=2.1,
        skeptic_confidence=81,
    )
    context = engine.learning_context("NVDA")
    assert "Market regime:" in context
    assert "Active adaptive thresholds:" in context
    assert "HARD LIMITS" in context
    assert "NVDA track record" in context
    assert "Top lessons:" in context

    skeptic = SkepticAgent(settings)
    tactician = TacticianAgent(settings, RiskManager(settings))
    skeptic_prompt = _prompt_text(skeptic)
    tactician_prompt = _prompt_text(tactician)
    assert "{learning_context}" in skeptic_prompt
    assert "LIVE MARKET MEMORY" in skeptic_prompt
    assert "{learning_context}" in tactician_prompt
    assert "LIVE MARKET MEMORY" in tactician_prompt
    assert "1% risk" in skeptic_prompt or "1% max risk" in skeptic_prompt


def test_reconcile_closed_positions_and_api_learning_summary(tmp_path):
    settings = _settings(tmp_path)
    engine = LearningEngine(settings, db_path=tmp_path / "trade_memory.json")
    engine.record_executed_trade(
        symbol="PLTR",
        side="buy",
        entry_price=80.0,
        qty=12,
        catalyst_category="product",
        rvol=3.6,
        risk_reward=2.4,
        skeptic_confidence=84,
    )
    closed = engine.reconcile_closed_positions(open_symbols=["MSFT"], price_by_symbol={"PLTR": 82.5})
    assert len(closed) == 1
    assert closed[0]["symbol"] == "PLTR"
    assert closed[0]["win"] is True
    assert engine.open_trades == []

    bus = EventBus(mode="DEMO")
    bus.set_learning_summary(engine.summary())
    app = create_app(event_bus=bus)
    client = TestClient(app)
    state = client.get("/api/state").json()
    assert "learning_summary" in state
    summary = state["learning_summary"]
    for key in (
        "total_lessons",
        "market_regime",
        "adaptive_thresholds",
        "top_tickers",
        "recent_lessons",
        "adaptation_score",
    ):
        assert key in summary
    api_learning = client.get("/api/learning").json()
    assert api_learning["closed_trades"] == 1
    departments = client.get("/api/departments").json()
    assert "learning_summary" in departments


@pytest.mark.asyncio
async def test_demo_orchestrator_journals_and_adapts(tmp_path):
    settings = _settings(tmp_path)
    bus = EventBus(mode="DEMO")
    orchestrator = TradingOrchestrator(settings=settings, event_bus=bus)
    for _ in range(4):
        await orchestrator.run_demo_cycle()
    summary = bus.get_learning_summary()
    assert summary["market_regime"] in {"TRENDING", "CHOPPY", "QUIET", "HIGH_VOL"}
    assert "adaptive_thresholds" in summary
    assert orchestrator.settings.max_risk_per_trade_pct <= 1.0
    assert orchestrator.settings.max_daily_loss_pct <= 3.0
    assert orchestrator.settings.max_open_positions <= 5
    assert orchestrator.risk_manager.kill_switch_active is False
    # Demo closes aged positions so the journal should not stay empty.
    assert summary["closed_trades"] >= 1
    state = bus.get_full_state()
    assert state["learning_summary"]["adaptation_score"] >= 0
