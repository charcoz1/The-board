"""Alpha engine paper orders: paper account only, still behind the hard risk gate."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from config import Settings
from core.mutator import live_survivor
from core.orchestrator import TradingOrchestrator
from core.playbook import PlaybookTracker
from core.risk_manager import RiskManager
from core.trade_journal import MODES
from models.schemas import AccountSnapshot, OrderExecutionResult


def _settings(**kw):
    base = dict(openai_api_key="x", alpaca_api_key="x", alpaca_secret_key="x")
    base.update(kw)
    return Settings(**base)


CAND = {"id": 55, "slot": 1, "status": "locked", "strategy_id": "SWEEP_REVERSAL", "name": "Sweep reversal",
        "label": "shorts only", "direction": "SHORT", "window": "any", "min_rvol": 1.5, "clean_only": False,
        "target_r": 3.0, "stop_mult": 2.5, "trend": "any",
        "sealed": {"win_rate": 55.0, "profit_factor": 1.5, "trades": 80}}
MUT = {"candidates": [CAND, dict(CAND, id=9, status="killed", direction="LONG")]}


def _match(direction="SHORT", sid="SWEEP_REVERSAL", traps=()):
    return SimpleNamespace(strategy_id=sid, direction=direction, traps=list(traps))


def test_switch_exists_only_on_the_paper_account():
    assert _settings(alpaca_paper=True).engine_trading is True
    assert _settings(alpaca_paper=False).engine_trading is False
    assert _settings(alpaca_paper=True, demo_mode=True).engine_trading is False
    assert _settings(alpaca_paper=True, engine_paper_trading=False).engine_trading is False
    assert "paper_engine" in MODES


def test_only_locked_survivors_whose_filters_fit_can_trade():
    assert live_survivor(MUT, _match(), minutes_since_open=200, rvol=2.0)["id"] == 55
    assert live_survivor(MUT, _match("LONG"), minutes_since_open=200, rvol=2.0) is None      # killed variation
    assert live_survivor(MUT, _match(), minutes_since_open=200, rvol=1.0) is None            # volume too low
    assert live_survivor(MUT, _match(sid="ORB_IN_PLAY"), minutes_since_open=20, rvol=3.0) is None
    assert live_survivor(None, _match(), minutes_since_open=200, rvol=2.0) is None


def _desk(tmp_path, *, kill=False, mut=None, pending=()):
    settings = _settings(alpaca_paper=True)
    tracker = PlaybookTracker(tmp_path / "pb.db")
    tracker.save_mutations(mut or MUT)
    risk = RiskManager(settings)
    if kill:
        risk.activate_kill_switch("test")
    sent, journal = [], []
    account = AccountSnapshot(equity=100_000, cash=100_000, buying_power=200_000, day_pnl=0, day_pnl_pct=0,
                              open_positions=[], market_open=True, minutes_to_close=200)

    def submit(plan, verdict):
        sent.append((plan, verdict))
        return OrderExecutionResult(executed=True, symbol=plan.symbol, side="sell", qty=plan.position_size,
                                    entry_price=plan.entry_price, stop_loss=plan.stop_loss, take_profit=plan.take_profit,
                                    order_id="T-1", status="accepted")

    desk = SimpleNamespace(
        settings=settings, playbook=tracker, risk_manager=risk, _engine_cache=None, _engine_cache_at=0.0, _engine_last={},
        broker=SimpleNamespace(get_account_snapshot=lambda: account, submit_bracket_order=submit, pending_order_symbols=lambda: set(pending)),
        learning=SimpleNamespace(record_executed_trade=lambda **kw: journal.append(kw)),
        cognition=SimpleNamespace(prompt_versions=lambda: {}), _quant_trend=lambda sym: 0,
    )
    anomaly = SimpleNamespace(symbol="NVDA", price=100.0, atr_14=4.0, relative_volume=2.0, change_pct=1.0,
                              order_flow_bias="neutral", vwap_deviation_pct=0.5)
    ctx = {"rvol": 2.0, "bars": [{"high": 100.2, "low": 99.8, "close": 100.0} for _ in range(20)]}
    return desk, anomaly, ctx, sent, journal, tracker


def test_survivor_places_a_sized_paper_bracket_order(tmp_path):
    desk, anomaly, ctx, sent, journal, tracker = _desk(tmp_path)
    asyncio.run(TradingOrchestrator._engine_trade(desk, anomaly, ctx, [_match()], 200))
    assert len(sent) == 1
    plan, verdict = sent[0]
    assert plan.direction == "SHORT" and verdict.command == "SELL"
    assert plan.stop_loss == 101.0 and plan.take_profit == 97.0        # 0.4 range x 2.5 = $1 risk; 3R target
    assert plan.dollar_risk <= 1000.0 and plan.risk_pct_of_equity <= 1.0   # 1% cap
    assert journal[0]["mode"] == "paper_engine" and journal[0]["setup_name"]
    assert tracker.engine_orders()[0]["status"] == "placed"
    # same survivor + symbol is not re-sent inside 30 minutes
    asyncio.run(TradingOrchestrator._engine_trade(desk, anomaly, ctx, [_match()], 205))
    assert len(sent) == 1


def test_survivor_without_a_proven_edge_trades_probe_size_only(tmp_path):
    weak = {"candidates": [dict(CAND, sealed={"win_rate": 38.0, "profit_factor": 0.7, "trades": 80})]}
    desk, anomaly, ctx, sent, journal, tracker = _desk(tmp_path, mut=weak)
    asyncio.run(TradingOrchestrator._engine_trade(desk, anomaly, ctx, [_match()], 200))
    plan = sent[0][0]
    assert 0 < plan.dollar_risk <= 100.0 and plan.risk_pct_of_equity <= 0.1001      # 0.10% of $100k


def test_kill_switch_blocks_engine_orders(tmp_path):
    desk, anomaly, ctx, sent, journal, tracker = _desk(tmp_path, kill=True)
    asyncio.run(TradingOrchestrator._engine_trade(desk, anomaly, ctx, [_match()], 200))
    assert sent == [] and journal == []
    row = tracker.engine_orders()[0]
    assert row["status"] == "blocked" and "kill switch" in row["note"].lower()


def test_engine_orders_are_gated_in_the_orchestrator():
    src = open("core/orchestrator.py").read()
    assert "if not is_demo and self.settings.engine_trading:" in src


def test_engine_does_not_stack_on_a_stock_with_a_working_order(tmp_path):
    desk, anomaly, ctx, sent, journal, tracker = _desk(tmp_path, pending=("NVDA",))
    asyncio.run(TradingOrchestrator._engine_trade(desk, anomaly, ctx, [_match()], 200))
    assert sent == [] and "already working" in tracker.engine_orders()[0]["note"]
