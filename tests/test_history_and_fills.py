"""History study, real exit fills, and test-mode trade labels."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from core.broker import pick_exit_fill
from core.history_study import _sessions, history_lessons, run_study, study_symbol, summarize
from core.playbook import PLAYBOOK, PlaybookTracker, signal_risk
from core.trade_journal import MODES

NY = ZoneInfo("America/New_York")


def _days(n_days=30, start=datetime(2026, 3, 2, tzinfo=NY)):
    """Synthetic sessions: a slow up-drift with a volume burst and breakout every third day."""
    bars, price, day = [], 100.0, start
    made = 0
    while made < n_days:
        if day.weekday() < 5:
            burst = made % 3 == 0
            for k in range(78):
                ts = (day.replace(hour=9, minute=30) + timedelta(minutes=5 * k)).timestamp()
                step = (0.35 if burst and 2 <= k < 20 else 0.02) * (1 if k % 4 else -1 if not burst else 1)
                o = price
                price = max(5.0, price + step)
                bars.append({"ts": ts, "open": o, "high": max(o, price) + 0.05, "low": min(o, price) - 0.05,
                             "close": price, "volume": 9000 if burst and k < 20 else 1000})
            made += 1
        day += timedelta(days=1)
    return bars


def test_sessions_keep_only_regular_new_york_hours():
    bars = _days(2)
    pre = dict(bars[0], ts=bars[0]["ts"] - 3600)   # 08:30 ET pre-market bar
    sessions = _sessions([pre] + bars)
    assert len(sessions) == 2 and len(sessions[0][1]) == 78
    assert sessions[0][1][0]["time"] == "09:30" and sessions[0][1][0]["mso"] == 5


def test_study_replays_signals_with_bounded_results():
    signals = study_symbol("TEST", _days(30))
    assert signals, "burst days should produce at least one opening-range signal"
    for s in signals:
        assert -1.2 <= s["result_r"] <= 2.0 and s["exit"] in ("stop", "target", "time")
        assert s["bucket"] in ("first_hour", "midday", "last_2_hours")
    assert any(s["strategy_id"] == "ORB_IN_PLAY" for s in signals)
    # no look-ahead: the first 15 sessions are warm-up only
    assert min(s["day"] for s in signals) > "2026-03-20"


def test_summary_splits_study_and_check_and_marks_untestable():
    signals = study_symbol("TEST", _days(30))
    summary = summarize(signals, now=datetime(2026, 4, 10, tzinfo=timezone.utc))
    assert summary["CATALYST_GAP_GO"]["testable"] is False
    orb = summary["ORB_IN_PLAY"]
    assert orb["all"]["trades"] == orb["study"]["trades"] + orb["check"]["trades"]
    assert orb["check"]["trades"] == orb["all"]["trades"]          # everything is inside the last year
    assert "wide_spread" not in orb["traps"]                       # spread is not in price bars
    assert isinstance(history_lessons(summary, min_trades=1), list)


def test_run_study_saves_progress_and_reports_failures(tmp_path):
    tracker = PlaybookTracker(tmp_path / "pb.db")
    data = {"GOOD": _days(30), "EMPTY": []}
    out = run_study(["GOOD", "EMPTY"], lambda s: data[s], on_progress=tracker.save_history, throttle=False)
    assert out["status"] == "done" and out["symbols"] == ["GOOD"] and out["failed"] == ["EMPTY"]
    tracker.save_history(out)
    snap = tracker.snapshot()
    assert snap["history"]["signals"] == out["signals"]
    assert set(snap["history"]["strategies"]) == {s.id for s in PLAYBOOK}


def test_signal_risk_uses_intraday_range_with_a_floor():
    bars = [{"high": 100.2, "low": 99.8, "close": 100.0} for _ in range(20)]
    assert abs(signal_risk(bars, 100.0) - 0.6) < 1e-9          # 1.5 x 0.40 average range
    assert signal_risk([], 100.0, daily_atr=0.0) == 0.25        # floor: 0.25% of price
    assert signal_risk([], 100.0, daily_atr=4.0) == 1.0         # a quarter of the daily ATR


def _order(side, kind, price, minutes, legs=None):
    return SimpleNamespace(side=SimpleNamespace(value=side), order_type=SimpleNamespace(value=kind),
                           filled_avg_price=price, legs=legs or [],
                           filled_at=None if minutes is None else datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes))


def test_exit_fill_comes_from_the_filled_bracket_leg():
    opened = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
    bracket = _order("buy", "market", "100.00", 1, legs=[_order("sell", "limit", "102.10", 40), _order("sell", "stop", None, None)])
    fill = pick_exit_fill([bracket], "BUY", opened)
    assert fill["price"] == 102.10 and fill["reason"] == "target"

    stopped = _order("buy", "market", "100.00", 1, legs=[_order("sell", "limit", None, None), _order("sell", "stop", "98.95", 12)])
    assert pick_exit_fill([stopped], "BUY", opened) == {"price": 98.95, "reason": "stop", "filled_at": stopped.legs[1].filled_at.isoformat()}

    flatten = _order("sell", "market", "100.40", 300)
    assert pick_exit_fill([bracket, flatten], "BUY", opened)["reason"] is None      # latest fill wins
    assert pick_exit_fill([_order("buy", "market", "100", 1)], "BUY", opened) is None  # the entry is not an exit
    short = _order("sell", "market", "50", 1, legs=[_order("buy", "stop", "51", 9)])
    assert pick_exit_fill([short], "SELL", opened)["reason"] == "stop"


def test_test_mode_trades_are_labelled_separately():
    assert "paper_test" in MODES
    src = open("core/orchestrator.py").read()
    assert 'mode="paper_test" if self.settings.free_trading' in src


def _broker(orders_closed, orders_open=()):
    from core.broker import AlpacaPaperBroker

    broker = AlpacaPaperBroker.__new__(AlpacaPaperBroker)

    def get_orders(req):
        return list(orders_open) if "open" in str(req.status).lower() else list(orders_closed)

    broker._client = SimpleNamespace(get_orders=get_orders)
    return broker


TRADE = {"market": "NVDA", "side": "BUY", "entry_price": 100.0, "timestamp_utc": "2026-12-21T15:00:00+00:00"}


def test_an_entry_order_that_never_filled_is_labelled_unfilled_not_a_trade():
    from core.trade_journal import EXIT_REASONS

    never = _order("buy", "limit", None, None, legs=[_order("sell", "limit", None, None), _order("sell", "stop", None, None)])
    out = _broker([never]).exit_fills([TRADE])
    assert out["NVDA"] == {"price": 100.0, "reason": "unfilled", "filled_at": None} and "unfilled" in EXIT_REASONS
    # filled entry, exit not found yet: say nothing, the price fallback applies as before
    filled = _order("buy", "limit", "100.00", 1, legs=[_order("sell", "limit", None, None), _order("sell", "stop", None, None)])
    assert _broker([filled]).exit_fills([TRADE]) == {}


def test_working_orders_are_listed_and_failures_are_safe():
    working = SimpleNamespace(symbol="nvda")
    assert _broker([], [working]).pending_order_symbols() == {"NVDA"}
    broken = _broker([])
    broken._client = SimpleNamespace(get_orders=lambda req: (_ for _ in ()).throw(RuntimeError("down")))
    assert broken.pending_order_symbols() == set() and broken.exit_fills([TRADE]) == {}


def test_reconcile_and_bots_respect_working_orders():
    src = open("core/orchestrator.py").read()
    assert "held |= waiting" in src and "+ sorted(waiting)" in src
    assert 'status="skipped_order_pending"' in src
