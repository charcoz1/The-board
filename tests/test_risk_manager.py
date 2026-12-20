"""Tests for deterministic RiskManager: 1% sizing math, daily circuit breaker, max positions, cooldown."""

from datetime import datetime, timedelta, timezone

from config import Settings
from core.risk_manager import RiskManager
from models.schemas import AccountSnapshot, PositionSnapshot, TradePlan


def _make_settings(**overrides) -> Settings:
    defaults = dict(
        demo_mode=True,
        max_risk_per_trade_pct=1.0,
        max_daily_loss_pct=3.0,
        max_open_positions=5,
        max_single_position_pct=20.0,
        ticker_cooldown_minutes=45,
        min_risk_reward=1.6,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _make_account(
    equity: float = 100_000.0,
    day_pnl_pct: float = 0.0,
    open_symbols: list[str] | None = None,
) -> AccountSnapshot:
    positions = [
        PositionSnapshot(
            symbol=s,
            qty=10,
            side="long",
            avg_entry_price=100.0,
            current_price=101.0,
            unrealized_pl=10.0,
            unrealized_plpc=1.0,
        )
        for s in (open_symbols or [])
    ]
    return AccountSnapshot(
        equity=equity,
        cash=equity,
        buying_power=equity * 2,
        day_pnl=equity * (day_pnl_pct / 100.0),
        day_pnl_pct=day_pnl_pct,
        daily_risk_used_pct=abs(min(0.0, day_pnl_pct)),
        open_positions=positions,
        market_open=True,
        market_session="REGULAR",
    )


def _make_plan(
    rm: RiskManager,
    equity: float = 100_000.0,
    symbol: str = "NVDA",
    entry: float = 100.0,
    stop: float = 98.0,
    target: float = 105.0,
) -> TradePlan:
    shares, dollar_risk, risk_pct, notional = rm.calculate_position_size(equity, entry, stop)
    risk_ps = abs(entry - stop)
    rew_ps = abs(target - entry)
    return TradePlan(
        symbol=symbol,
        direction="LONG",
        entry_price=entry,
        stop_loss=stop,
        take_profit=target,
        risk_per_share=risk_ps,
        reward_per_share=rew_ps,
        risk_reward_ratio=round(rew_ps / risk_ps, 2),
        position_size=shares,
        dollar_risk=dollar_risk,
        risk_pct_of_equity=risk_pct,
        notional_value=notional,
        setup_type="breakout",
        tactician_notes="Test plan",
    )


def test_position_sizing_strictly_caps_at_1_percent_equity():
    rm = RiskManager(_make_settings())
    # Equity = $100,000, max 1% risk = $1,000, stop distance = $5 -> 200 shares ($20k notional = 20% cap)
    shares, dollar_risk, risk_pct, notional = rm.calculate_position_size(
        equity=100_000.0, entry_price=100.0, stop_loss=95.0
    )
    assert shares == 200
    assert dollar_risk == 1000.0
    assert risk_pct <= 1.0
    assert notional == 20_000.0


def test_position_sizing_respects_notional_cap_with_tight_stop():
    rm = RiskManager(_make_settings(max_single_position_pct=20.0))
    # Very tight $0.50 stop would allow 2,000 shares by risk, but 20% notional ($20,000) caps at 200 shares
    shares, dollar_risk, risk_pct, notional = rm.calculate_position_size(
        equity=100_000.0, entry_price=100.0, stop_loss=99.5
    )
    assert shares == 200
    assert notional <= 20_000.0
    assert risk_pct <= 1.0


def test_daily_loss_circuit_breaker_blocks_trades():
    rm = RiskManager(_make_settings(max_daily_loss_pct=3.0))
    account = _make_account(day_pnl_pct=-3.25)
    plan = _make_plan(rm)
    res = rm.evaluate_trade(plan, account)
    assert res.approved is False
    assert any("circuit breaker" in r.lower() for r in res.reasons)


def test_max_open_positions_enforced():
    rm = RiskManager(_make_settings(max_open_positions=5))
    account = _make_account(open_symbols=["AAPL", "MSFT", "META", "AMZN", "AMD"])
    plan = _make_plan(rm, symbol="NVDA")
    res = rm.evaluate_trade(plan, account)
    assert res.approved is False
    assert any("max open positions" in r.lower() for r in res.reasons)


def test_ticker_cooldown_blocks_reentry_until_expired():
    rm = RiskManager(_make_settings(ticker_cooldown_minutes=45))
    t0 = datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc)
    rm.record_trade_timestamp("NVDA", when=t0)
    account = _make_account()
    plan = _make_plan(rm, symbol="NVDA")

    # 20 minutes later -> still blocked
    res_blocked = rm.evaluate_trade(plan, account, now=t0 + timedelta(minutes=20))
    assert res_blocked.approved is False
    assert any("cooldown" in r.lower() for r in res_blocked.reasons)

    # 46 minutes later -> allowed
    res_ok = rm.evaluate_trade(plan, account, now=t0 + timedelta(minutes=46))
    assert res_ok.approved is True


def test_kill_switch_blocks_all_trades():
    rm = RiskManager(_make_settings())
    rm.activate_kill_switch("emergency")
    account = _make_account()
    plan = _make_plan(rm)
    res = rm.evaluate_trade(plan, account)
    assert res.approved is False
    assert res.kill_switch_active is True
