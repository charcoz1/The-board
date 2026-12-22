"""Structured journal, stats, weekly proposals, shadow promotion, rollback, and guardrails."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from agents.skeptic import SkepticAgent
from agents.tactician import TacticianAgent
from config import Settings
from core.event_bus import EventBus
from core.guardrails import (
    HARD_MAX_DAILY_LOSS_PCT,
    HARD_MAX_RISK_PER_TRADE_PCT,
    MIN_SAMPLE_SIZE,
    PromotionGateError,
    RiskGuardrailViolation,
)
from core.learning_engine import LearningEngine
from core.orchestrator import TradingOrchestrator
from core.risk_manager import RiskManager
from core.stats_engine import compute_stats
from core.trade_journal import APPROVED_SETUPS, UnapprovedSetupError, compute_results
from dashboard.server import create_app
from fastapi.testclient import TestClient
import pytest


def _settings(tmp_path: Path, **overrides) -> Settings:
    payload = dict(
        demo_mode=True,
        llm_api_key="",
        journal_db_path=str(tmp_path / "trade_journal.db"),
        journal_csv_path=str(tmp_path / "trade_journal.csv"),
        learning_db_path=str(tmp_path / "trade_journal.db"),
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
    return LearningEngine(_settings(tmp_path), db_path=tmp_path / "trade_journal.db")


def _prompt_text(agent) -> str:
    chunks: list[str] = []
    for message in agent._prompt.messages:
        prompt = getattr(message, "prompt", None)
        chunks.append(getattr(prompt, "template", str(message)))
    return "\n".join(chunks)


def _trade_payload(**overrides):
    payload = dict(
        trade_id=overrides.pop("trade_id", None),
        timestamp_utc=overrides.pop("timestamp_utc", datetime.now(timezone.utc).isoformat()),
        mode="paper",
        market="NVDA",
        timeframe="5m",
        setup_name="VOLUME_SURGE_BREAKOUT",
        strategy_version="v1.0",
        side="BUY",
        entry_price=100.0,
        stop_price=98.0,
        target_price=104.0,
        exit_price=104.0,
        exit_reason="target",
        fees=1.0,
        slippage=0.5,
        trend_direction="up",
        atr_volatility=2.0,
        volume_vs_avg=3.2,
        session="NY",
        minutes_to_major_news=12,
        news_sentiment_score=40,
        social_score=20,
        vet_score=80,
        chief_confidence=78,
        qty=10,
        news_agreed=True,
        social_agreed=True,
        vet_agreed=True,
        chief_agreed=True,
    )
    payload.update(overrides)
    if payload["trade_id"] is None:
        payload.pop("trade_id")
    return payload


def _seed(engine: LearningEngine, n: int, *, winner: bool = True, **overrides) -> None:
    start = datetime(2026, 1, 1, 15, 0, tzinfo=timezone.utc)
    for i in range(n):
        win = winner if not isinstance(winner, list) else winner[i]
        payload = _trade_payload(
            trade_id=f"t-{overrides.get('setup_name', 'VOLUME_SURGE_BREAKOUT')}-{i}-{win}",
            timestamp_utc=(start + timedelta(minutes=i)).isoformat(),
            exit_price=104.0 if win else 97.5,
            exit_reason="target" if win else "stop",
            **{k: v for k, v in overrides.items() if k != "setup_name"},
        )
        if "setup_name" in overrides:
            payload["setup_name"] = overrides["setup_name"]
            payload["trade_id"] = f"t-{overrides['setup_name']}-{i}-{int(win)}"
        engine.record_closed_trade(payload)


def test_journal_rejects_unapproved_setup_and_bad_exit_reason(tmp_path):
    engine = _engine(tmp_path)
    with pytest.raises(UnapprovedSetupError):
        engine.record_closed_trade(_trade_payload(setup_name="MADE_UP_SETUP"))
    with pytest.raises(Exception):
        engine.record_closed_trade(_trade_payload(exit_reason="yolo"))
    assert "ORB_BREAKOUT" in APPROVED_SETUPS


def test_journal_computes_net_r_and_dollars_and_writes_sqlite_csv(tmp_path):
    engine = _engine(tmp_path)
    row = engine.record_closed_trade(_trade_payload(fees=1.0, slippage=0.5, qty=10, exit_price=104.0))
    expected_r, expected_d = compute_results(
        side="BUY", entry_price=100.0, stop_price=98.0, exit_price=104.0, qty=10, fees=1.0, slippage=0.5
    )
    assert row["result_r"] == expected_r
    assert row["result_dollars"] == expected_d
    # Gross $40 minus $1.50 costs = $38.50; risk $20 => 1.925R
    assert row["result_dollars"] == 38.5
    assert row["result_r"] == 1.925
    assert (tmp_path / "trade_journal.db").exists()
    csv_text = (tmp_path / "trade_journal.csv").read_text(encoding="utf-8")
    assert "trade_id" in csv_text
    assert "VOLUME_SURGE_BREAKOUT" in csv_text
    restored = LearningEngine(_settings(tmp_path), db_path=tmp_path / "trade_journal.db")
    assert restored.summary()["closed_trades"] == 1


def test_stats_engine_metrics_across_buckets(tmp_path):
    engine = _engine(tmp_path)
    _seed(engine, 3, winner=True, market="NVDA", session="NY")
    _seed(engine, 2, winner=False, market="QQQ", session="London", setup_name="VWAP_RECLAIM")
    stats = engine.stats()
    assert stats["overall"]["trades"] == 5
    assert stats["setups"]["VOLUME_SURGE_BREAKOUT"]["win_rate"] == 100.0
    assert stats["markets"]["QQQ"]["win_rate"] == 0.0
    assert "NY" in stats["sessions"]
    assert "High Volume" in stats["conditions"]
    assert "NEWS" in stats["agents"]
    overall = stats["overall"]
    for key in ("win_rate", "avg_r", "expectancy", "profit_factor", "max_drawdown_r", "longest_losing_streak"):
        assert key in overall
    # Direct formula check on a tiny handmade book
    handmade = compute_stats(
        [
            {**_trade_payload(trade_id="a"), "status": "closed", "result_r": 2.0, "result_dollars": 40.0, "shadow": 0},
            {**_trade_payload(trade_id="b"), "status": "closed", "result_r": -1.0, "result_dollars": -20.0, "shadow": 0},
        ]
    )
    assert handmade["overall"]["win_rate"] == 50.0
    assert handmade["overall"]["expectancy"] == 0.5
    assert handmade["overall"]["profit_factor"] == 2.0
    assert handmade["overall"]["longest_losing_streak"] == 1


def test_min_sample_and_split_half_rules(tmp_path):
    engine = _engine(tmp_path)
    _seed(engine, 49, winner=True)
    bucket = engine.stats()["setups"]["VOLUME_SURGE_BREAKOUT"]
    assert bucket["trades"] == 49
    assert bucket["sample_status"] == "NOT ENOUGH DATA"
    assert "NOT ENOUGH DATA" in bucket["sample_label"]
    assert bucket["eligible"] is False

    engine.record_closed_trade(_trade_payload(trade_id="fiftieth", exit_price=104.0, exit_reason="target"))
    bucket = engine.stats()["setups"]["VOLUME_SURGE_BREAKOUT"]
    assert bucket["trades"] == 50
    assert bucket["sample_status"] != "NOT ENOUGH DATA"

    mixed = _engine(tmp_path / "mixed")
    (tmp_path / "mixed").mkdir(exist_ok=True)
    mixed = LearningEngine(_settings(tmp_path), db_path=tmp_path / "mixed.db")
    flags = [True] * 25 + [False] * 25
    start = datetime(2026, 2, 1, tzinfo=timezone.utc)
    for i, win in enumerate(flags):
        mixed.record_closed_trade(
            _trade_payload(
                trade_id=f"mix-{i}",
                timestamp_utc=(start + timedelta(minutes=i)).isoformat(),
                exit_price=104.0 if win else 97.5,
                exit_reason="target" if win else "stop",
            )
        )
    split_bucket = mixed.stats()["setups"]["VOLUME_SURGE_BREAKOUT"]
    assert split_bucket["trades"] == 50
    assert split_bucket["split_half_passed"] is False
    assert split_bucket["sample_status"] == "INCONSISTENT ACROSS HALVES"


def test_weekly_review_never_auto_applies_and_losing_streak_guard(tmp_path):
    engine = _engine(tmp_path)
    _seed(engine, 12, winner=False)
    report = engine.generate_weekly_report()
    assert report["auto_applied"] is False
    assert report["ranking_status"] == "NOT ENOUGH DATA (need 50+ trades)"
    assert report["proposals"] == []
    assert report["losing_streak_guard"]["blocked"] is True
    assert engine.active_rules()["min_relative_volume"] == 2.5

    strong = LearningEngine(_settings(tmp_path), db_path=tmp_path / "weekly50.db")
    _seed(strong, 50, winner=False, setup_name="RANGE_BREAKOUT")
    report50 = strong.generate_weekly_report()
    assert report50["auto_applied"] is False
    pending = strong.list_proposals("pending_approval")
    assert pending
    assert all(p["status"] == "pending_approval" for p in pending)
    # Active rules unchanged until explicit approval.
    assert strong.active_rules()["blocked_setups"] == []


def test_approval_backtest_shadow_and_promotion_gates(tmp_path):
    engine = _engine(tmp_path)
    _seed(engine, 50, winner=False, setup_name="RANGE_BREAKOUT")
    _seed(engine, 20, winner=True, setup_name="VOLUME_SURGE_BREAKOUT")
    engine.generate_weekly_report()
    proposal = engine.list_proposals("pending_approval")[0]
    approved = engine.approve_proposal(proposal["proposal_id"])
    assert approved["backtest"]["passed"] in {True, False}
    assert "backtest_expectancy" in approved["backtest"]
    candidate = approved["candidate_version"]
    assert candidate.endswith("-candidate")
    with pytest.raises(PromotionGateError):
        engine.promote_version(candidate)

    # Seed 50 shadow trades that beat the active book on expectancy and drawdown.
    start = datetime(2026, 3, 1, tzinfo=timezone.utc)
    for i in range(50):
        engine.record_closed_trade(
            _trade_payload(
                trade_id=f"shadow-{i}",
                timestamp_utc=(start + timedelta(minutes=i)).isoformat(),
                strategy_version=candidate,
                shadow=True,
                setup_name="VOLUME_SURGE_BREAKOUT",
                exit_price=104.0,
                exit_reason="target",
            )
        )
    gates = engine.promotion_gates(candidate)
    assert gates["passed"] is True, gates["reasons"]
    promoted = engine.promote_version(candidate)
    assert promoted["active_version"].startswith("v1.")
    assert engine.active_version() == promoted["active_version"]


def test_version_changelog_and_rollback(tmp_path):
    engine = _engine(tmp_path)
    assert engine.active_version() == "v1.0"
    # Manually insert an archived prior version path via rollback after promoting a synthetic active version.
    with engine.journal.connect() as conn:
        conn.execute(
            "INSERT INTO strategy_versions(version, rules_json, status, created_at) VALUES (?, ?, 'archived', ?)",
            ("v0.9", '{"min_skeptic_confidence": 60, "min_relative_volume": 2.0, "min_risk_reward": 1.5, "blocked_setups": [], "allowed_sessions": ["Asia","London","NY"], "require_trend": false, "min_volume_vs_avg": 2.0}', datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    result = engine.rollback_version("v0.9")
    assert result["active_version"] == "v0.9"
    log = engine.changelog()
    assert any(entry["status"] == "rolled_back" for entry in log)
    engine.rollback_version("v1.0")
    assert engine.active_version() == "v1.0"


def test_immutable_risk_guardrails_and_drift_pause(tmp_path):
    engine = _engine(tmp_path)
    with pytest.raises(RiskGuardrailViolation):
        engine.attempt_rule_or_risk_change({"key": "max_risk_per_trade_pct", "proposed_value": 2.0}, source="bot")
    with pytest.raises(RiskGuardrailViolation):
        engine._store_proposal(
            {
                "proposal_id": "bad",
                "title": "loosen risk",
                "exact_rule_change": {"key": "max_daily_loss_pct", "current_value": 3.0, "proposed_value": 5.0},
                "supporting_data": {},
                "sample_size": 50,
                "expected_impact": {},
            }
        )
    settings = _settings(tmp_path)
    engine.apply_active_rules(settings)
    engine.enforce_hard_limits(settings)
    assert settings.max_risk_per_trade_pct <= HARD_MAX_RISK_PER_TRADE_PCT
    assert settings.max_daily_loss_pct <= HARD_MAX_DAILY_LOSS_PCT

    # Paper baseline winners, then live losers that drift > 0.4R.
    paper = LearningEngine(_settings(tmp_path), db_path=tmp_path / "drift.db")
    _seed(paper, 12, winner=True, mode="paper")
    start = datetime(2026, 4, 1, tzinfo=timezone.utc)
    for i in range(12):
        paper.record_closed_trade(
            _trade_payload(
                trade_id=f"live-{i}",
                timestamp_utc=(start + timedelta(minutes=i)).isoformat(),
                mode="live",
                exit_price=97.0,
                exit_reason="stop",
            )
        )
    drift = paper.evaluate_drift()
    assert drift["drift_paused"] is True
    assert paper.drift_paused is True
    paper.resume_from_drift()
    assert paper.drift_paused is False


def test_learning_api_csv_and_dashboard_cache_bust(tmp_path):
    settings = _settings(tmp_path)
    engine = LearningEngine(settings, db_path=tmp_path / "trade_journal.db")
    engine.record_closed_trade(_trade_payload())
    bus = EventBus(mode="DEMO")
    bus.set_learning_summary(engine.summary())
    app = create_app(event_bus=bus)
    client = TestClient(app)
    stats = client.get("/api/learning/stats").json()
    assert "setups" in stats and "conditions" in stats
    csv_resp = client.get("/api/learning/journal.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers.get("content-type", "")
    html = client.get("/").text
    assert "/static/styles.css?v=41" in html
    assert "Open Learning Lab" in html
    assert "Download Journal CSV" in html
    lab = client.get("/api/learning/lab").json()
    assert "stats" in lab and "guardrails" in lab


def test_prompt_context_is_read_only_and_hard_limits_remain(tmp_path):
    settings = _settings(tmp_path)
    engine = LearningEngine(settings, db_path=tmp_path / "trade_journal.db")
    context = engine.learning_context("NVDA")
    assert "NEVER change their own rules" in context
    assert "HARD LIMITS" in context
    skeptic = SkepticAgent(settings)
    tactician = TacticianAgent(settings, RiskManager(settings))
    assert "{learning_context}" in _prompt_text(skeptic)
    assert "{learning_context}" in _prompt_text(tactician)
    assert "LIVE MARKET MEMORY" not in _prompt_text(skeptic)


@pytest.mark.asyncio
async def test_demo_orchestrator_journals_without_self_tuning(tmp_path):
    settings = _settings(tmp_path)
    bus = EventBus(mode="DEMO")
    orchestrator = TradingOrchestrator(settings=settings, event_bus=bus)
    baseline_conf = orchestrator.settings.min_skeptic_confidence
    baseline_rvol = orchestrator.settings.min_relative_volume
    baseline_rr = orchestrator.settings.min_risk_reward
    for _ in range(4):
        await orchestrator.run_demo_cycle()
    summary = bus.get_learning_summary()
    assert summary["auto_adjust"] is False
    assert summary["closed_trades"] >= 1
    assert orchestrator.settings.min_skeptic_confidence == baseline_conf
    assert orchestrator.settings.min_relative_volume == baseline_rvol
    assert orchestrator.settings.min_risk_reward == baseline_rr
    assert orchestrator.settings.max_risk_per_trade_pct <= 1.0
    journal = orchestrator.learning.journal.list_trades(closed_only=True, include_shadow=False)
    assert journal
    assert journal[0]["setup_name"] in APPROVED_SETUPS
    assert journal[0]["exit_reason"] in {"stop", "target", "trailing", "manual", "time"}
