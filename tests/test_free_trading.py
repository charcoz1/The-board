"""Owner paper-test switch: limits off on paper, impossible with real money."""

from __future__ import annotations

from config import Settings
from core.risk_manager import RiskManager
from models.schemas import AccountSnapshot, PositionSnapshot, TradePlan


def _settings(**kw):
    base = dict(openai_api_key="x", alpaca_api_key="x", alpaca_secret_key="x", paper_free_trading=True)
    base.update(kw)
    return Settings(**base)


def _plan(rr=1.0, size=10):
    return TradePlan(
        symbol="NVDA", direction="LONG", entry_price=100.0, stop_loss=99.0, take_profit=100.0 + rr,
        risk_per_share=1.0, reward_per_share=rr, risk_reward_ratio=rr, position_size=size,
        dollar_risk=float(size), risk_pct_of_equity=min(1.0, size / 1000.0), notional_value=size * 100.0,
        tactician_notes="test plan for the switch",
    )


def _account(n_open=12, day_pnl_pct=-4.0, mtc=5.0):
    positions = [
        PositionSnapshot(symbol=f"S{i}", qty=1, side="long", avg_entry_price=10, current_price=10,
                         unrealized_pl=0, unrealized_plpc=0)
        for i in range(n_open)
    ]
    return AccountSnapshot(equity=100_000, cash=50_000, buying_power=100_000, day_pnl=day_pnl_pct * 1000,
                           day_pnl_pct=day_pnl_pct, open_positions=positions, market_open=True, minutes_to_close=mtc)


def test_switch_is_on_for_paper_and_impossible_with_real_money():
    assert _settings(alpaca_paper=True).free_trading is True
    assert _settings(alpaca_paper=False).free_trading is False
    assert _settings(alpaca_paper=True, paper_free_trading=False).free_trading is False


def test_paper_test_mode_lifts_count_and_quality_limits():
    rm = RiskManager(_settings())
    rm.record_trade_timestamp("NVDA")  # would be a cooldown hit
    res = rm.evaluate_trade(_plan(rr=1.0), _account())
    assert res.approved, res.reasons


def test_same_trade_is_blocked_with_the_switch_off_or_real_money():
    for settings in (_settings(paper_free_trading=False), _settings(alpaca_paper=False)):
        rm = RiskManager(settings)
        rm.record_trade_timestamp("NVDA")
        res = rm.evaluate_trade(_plan(rr=1.0), _account())
        text = " ".join(res.reasons).lower()
        assert not res.approved
        for expected in ("circuit breaker", "max open positions", "cooldown", "risk/reward", "closing bell"):
            assert expected in text


def test_kill_switch_and_sizing_still_apply_in_test_mode():
    rm = RiskManager(_settings())
    rm.activate_kill_switch("test")
    assert not rm.evaluate_trade(_plan(), _account()).approved
    rm.deactivate_kill_switch()
    oversized = rm.evaluate_trade(_plan(size=5000), _account(n_open=0, day_pnl_pct=0, mtc=200))
    assert not oversized.approved and any("1.00% equity cap" in r for r in oversized.reasons)
    shares, _, risk_pct, _ = rm.calculate_position_size(100_000, 100.0, 99.0)
    assert shares > 0 and risk_pct <= 1.0
