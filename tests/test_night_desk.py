"""Night desk: paper only, probe size, desk-managed stops."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from config import Settings
from core.night_desk import MAX_NOTIONAL_PCT, NightDesk, night_signal, size_position, stock_session


def _settings(**kw):
    return Settings(**{**dict(alpaca_api_key="x", alpaca_secret_key="x"), **kw})


def _trend_bars(n=80, up=True, pullback=True):
    """A steady 5-minute trend, a three-bar dip to the 9-bar average, then a turn back."""
    s, bars, price = (1 if up else -1), [], 100.0
    for i in range(n):
        step = 0.12 * s
        if pullback and n - 4 <= i < n - 1:
            step = -0.16 * s
        if pullback and i == n - 1:
            step = 0.30 * s
        o, price = price, price + step
        bars.append({"ts": 1_800_000_000 + i * 300, "open": o, "high": max(o, price) + 0.25, "low": min(o, price) - 0.25, "close": price, "volume": 5000.0})
    return bars


def test_switch_exists_only_on_the_paper_account():
    assert _settings(alpaca_paper=True).night_trading is True
    assert _settings(alpaca_paper=False).night_trading is False
    assert _settings(alpaca_paper=True, demo_mode=True).night_trading is False
    assert _settings(alpaca_paper=True, night_paper_trading=False).night_trading is False


def test_signal_needs_a_trend_a_pullback_and_a_turn():
    plan = night_signal(_trend_bars(), asset="crypto", allow_short=False)
    assert plan and plan["direction"] == "LONG" and plan["stop"] < plan["entry"] < plan["target"]
    assert abs((plan["target"] - plan["entry"]) / (plan["entry"] - plan["stop"]) - 2.0) < 1e-9
    assert plan["risk"] >= plan["entry"] * 0.03                                    # stop never tighter than 3% on crypto (fees)
    assert night_signal(_trend_bars(pullback=False), asset="crypto", allow_short=False) is None
    assert night_signal(_trend_bars(up=False), asset="crypto", allow_short=False) is None      # crypto is long only
    assert night_signal(_trend_bars(up=False), asset="stock", allow_short=True)["direction"] == "SHORT"
    dead = [dict(b, volume=50.0) for b in _trend_bars()]
    assert night_signal(dead, asset="stock", allow_short=True) is None             # no participation, no stock trade
    assert night_signal(_trend_bars()[:30], asset="crypto", allow_short=False) is None


def test_size_is_probe_risk_capped_by_notional():
    assert size_position(100_000, 100.0, 0.2, asset="stock") == 50.0              # 5% notional cap beats $25 / $0.20
    assert size_position(100_000, 100.0, 1.0, asset="stock") == 25.0              # $25 risk / $1
    assert size_position(100_000, 100.0, 4.0, asset="stock", risk_pct=0.10) == 25.0  # a proven rule: $100 / $4
    q = size_position(100_000, 45_000.0, 1350.0, asset="crypto")
    assert 0 < q * 45_000.0 <= 100_000 * MAX_NOTIONAL_PCT / 100 and q * 1350.0 <= 100.0 + 1e-6
    assert size_position(100_000, 100.0, 0.0, asset="stock") == 0.0 and size_position(100, 45_000.0, 1350.0, asset="crypto") == 0.0      # under the $10 minimum


def test_stock_sessions_follow_the_new_york_clock():
    at = lambda d, h, m=0: stock_session(datetime(2026, 12, d, h, m, tzinfo=timezone.utc))  # noqa: E731  (EST = UTC-5)
    assert at(21, 10) == "pre" and at(21, 15) == "regular" and at(21, 22) == "after"
    assert at(22, 2) == "overnight" and at(22, 8, 59) == "overnight" and at(22, 9) == "pre"
    assert at(26, 2) == "closed" and at(26, 15) == "closed" and at(27, 20) == "closed"      # Fri 9pm ET, Saturday, Sunday afternoon
    assert at(28, 2) == "overnight"                                                           # Sunday 9pm ET


class FakeClient:
    def __init__(self):
        self.positions, self.orders, self.closed, self.cancelled = {}, [], [], []

    def get_all_positions(self):
        return list(self.positions.values())

    def get_account(self):
        return SimpleNamespace(equity="100000")

    def submit_order(self, order_data):
        self.orders.append(order_data)
        return SimpleNamespace(id=f"o{len(self.orders)}")

    def close_position(self, symbol):
        self.closed.append(symbol)
        self.positions.pop(symbol, None)

    def get_orders(self, req):
        return [SimpleNamespace(id="open1")]

    def cancel_order_by_id(self, oid):
        self.cancelled.append(oid)


def _desk(kill=False, bars=None):
    rows = []
    ledger = SimpleNamespace(record_engine_order=lambda **kw: rows.append(kw))
    client = FakeClient()
    desk = NightDesk(_settings(night_new_entries=True), trading_client=client, risk_manager=SimpleNamespace(kill_switch_active=kill), ledger=ledger)
    live = bars if bars is not None else _trend_bars()
    desk.crypto_bars = lambda: {"BTC/USD": [dict(b, ts=T0.timestamp() - (len(live) - i) * 300) for i, b in enumerate(live)]}
    desk.stock_bars = lambda symbols, session: {}
    desk._crypto_marks = lambda: {}
    return desk, client, rows


T0 = datetime(2026, 12, 26, 15, 0, 30, tzinfo=timezone.utc)      # a Saturday: only crypto is open


def _at(seconds):
    return datetime.fromtimestamp(T0.timestamp() + seconds, tz=timezone.utc)


def _pos(price, entry=None, qty="0.05"):
    return SimpleNamespace(symbol="BTCUSD", qty=qty, avg_entry_price=str(entry or price), current_price=str(price), asset_class="AssetClass.CRYPTO")


def test_crypto_trade_is_opened_then_closed_at_its_target_by_the_desk():
    desk, client, rows = _desk()
    desk.step(T0)
    assert len(client.orders) == 1 and client.orders[0].symbol == "BTC/USD" and rows[-1]["status"] == "placed"
    trade = desk.trades["BTCUSD"]
    assert trade["state"] == "pending" and desk.status["stocks"].startswith("stock market closed")
    client.positions["BTCUSD"] = _pos(trade["entry"])
    desk.step(_at(60))
    assert desk.trades["BTCUSD"]["state"] == "open" and client.closed == []
    client.positions["BTCUSD"] = _pos(trade["target"] + 0.01, entry=trade["entry"])
    desk.step(_at(120))
    assert client.closed == ["BTCUSD"] and desk.trades["BTCUSD"]["state"] == "closing"
    desk.step(_at(180))
    assert "BTCUSD" not in desk.trades and rows[-1]["status"] == "closed" and "target" in rows[-1]["note"]
    desk.step(_at(360))                                              # same bar and cooling down: no re-entry
    assert len(client.orders) == 1


def test_stop_is_enforced_by_the_desk_and_kill_switch_blocks_entries():
    desk, client, rows = _desk()
    desk.step(T0)
    trade = desk.trades["BTCUSD"]
    client.positions["BTCUSD"] = _pos(trade["entry"])
    desk.step(_at(60))
    client.positions["BTCUSD"] = _pos(trade["stop"] - 0.01, entry=trade["entry"])
    desk.step(_at(120))
    assert client.closed == ["BTCUSD"] and desk.trades["BTCUSD"]["exit_reason"] == "stop"

    killed, kclient, _ = _desk(kill=True)
    killed.step(T0)
    assert kclient.orders == [] and killed.status["crypto"] == "kill switch on"


def test_unfilled_entry_is_cancelled_and_leftover_positions_are_adopted():
    desk, client, rows = _desk()
    desk.step(T0)
    desk.step(_at(240))                                              # never filled
    assert "BTCUSD" not in desk.trades and client.cancelled == ["open1"] and rows[-1]["status"] == "unfilled"

    again, c2, rows2 = _desk(bars=[])
    c2.positions["BTCUSD"] = _pos(45_000.0)
    again.step(T0)
    t = again.trades["BTCUSD"]
    assert t["state"] == "open" and t["stop"] < 45_000.0 < t["target"] and rows2[-1]["status"] == "adopted"


def test_night_desk_is_wired_behind_its_switch():
    src = open("core/orchestrator.py").read()
    assert "if self.settings.night_trading and" in src
    assert "night_paper_trading" in open("config.py").read()


def test_live_prices_come_from_fresh_quotes_and_failures_are_quiet():
    desk, client, rows = _desk()
    import time as _t
    stamp = SimpleNamespace(timestamp=lambda: _t.time() - 3)
    desk._crypto_hist = {"BTC/USD": [{"close": 100.0 + i} for i in range(30)]}
    desk.crypto_data = SimpleNamespace(get_crypto_latest_quote=lambda req: {"BTC/USD": SimpleNamespace(bid_price=131.0, ask_price=133.0, timestamp=stamp)})
    desk._stock_last = {"NVDA": {"price": 141.5, "ts": _t.time() - 120, "session": "overnight"}, "OLD": {"price": 1.0, "ts": _t.time() - 7200, "session": "overnight"}}
    out = {r["symbol"]: r for r in desk.live_prices()}
    assert out["BTC/USD"]["price"] == 132.0 and out["BTC/USD"]["change_pct"] == round((132.0 / 106.0 - 1) * 100, 2)
    assert out["NVDA"]["session"] == "overnight" and "OLD" not in out          # stale night prices are not shown
    broken, _, _ = _desk()
    broken._crypto_hist = {"BTC/USD": []}
    broken.crypto_data = SimpleNamespace(get_crypto_latest_quote=lambda req: (_ for _ in ()).throw(RuntimeError("down")))
    assert broken.live_prices() == []


def test_closed_market_prices_are_labelled_and_the_screen_reads_the_night_feed():
    src = open("dashboard/server.py").read()
    assert '"source_badge": "LAST CLOSE"' in src and '@app.get("/api/night")' in src
    js = open("dashboard/static/engine.js").read()
    assert "last close · not trading now" in js and 'fetch("/api/night"' in js


def _range_bars(n=120, lo=100.0, hi=110.0):
    """Price swings between a floor and a ceiling, ending with a test of the floor and a strong turn up."""
    bars, price, step = [], 105.0, -0.5
    for i in range(n):
        if price + step < lo or price + step > hi:
            step = -step
        o, price = price, price + step
        bars.append({"ts": 1_800_000_000 + i * 900, "open": o, "high": max(o, price) + 0.05, "low": min(o, price) - 0.05, "close": price, "volume": 5000.0})
    return bars


def test_levels_are_found_at_the_floor_and_ceiling_without_looking_ahead():
    from core.night_desk import find_levels
    bars = _range_bars()
    prices = [lv["price"] for lv in find_levels(bars)]
    assert any(abs(p - 100.0) < 0.6 for p in prices) and any(abs(p - 110.0) < 0.6 for p in prices)
    spike = bars + [dict(bars[-1], high=200.0)]
    assert max(lv["price"] for lv in find_levels(spike)) < 120                      # the newest bars cannot make a level


def test_chart_setup_puts_the_stop_beyond_the_level_and_the_target_ahead():
    from core.night_desk import chart_signal
    bars = _range_bars()
    hit = None
    for i in range(70, len(bars)):
        plan, see, levels = chart_signal(bars[: i + 1][-100:], bars[: i + 1], asset="stock", allow_short=False)
        if plan and plan["kind"] == "bounce":
            hit = plan
            break
    assert hit and hit["direction"] == "LONG" and hit["stop"] < 100.0 < hit["entry"] < hit["target"] <= 110.6
    assert (hit["target"] - hit["entry"]) / hit["risk"] >= 1.5
    plan, see, _ = chart_signal(bars[:20], bars[:20], asset="crypto", allow_short=False)
    assert plan is None and "waiting" in see


def test_the_screen_gets_candles_levels_and_the_open_trade():
    desk, client, rows = _desk()
    desk.step(T0)
    desk._crypto_fast = {"BTC/USD": _trend_bars()}
    chart = next(c for c in desk.chart_data() if c["symbol"] == "BTC/USD")
    assert len(chart["candles"]) == 72 and chart["trade"]["stop"] < chart["trade"]["entry"] < chart["trade"]["target"]
    assert chart["see"] and 'data-v="charts"' in open("dashboard/static/engine.js").read()


def test_restart_restores_the_original_stop_and_target_from_the_entry_order():
    desk, client, rows = _desk()
    desk.step(T0)
    tag = client.orders[0].client_order_id
    assert tag.startswith("night_") and len(tag) <= 128
    after, c2, rows2 = _desk(bars=[])
    c2.positions["BTCUSD"] = _pos(45_000.0)
    c2.get_orders = lambda req: [SimpleNamespace(id="x", client_order_id="night_43000_49500_72_1", side="OrderSide.BUY", filled_at="t")]
    after.step(T0)
    t = after.trades["BTCUSD"]
    assert (t["stop"], t["target"], t["hold_hours"]) == (43000.0, 49500.0, 72.0) and "restored" in rows2[-1]["note"]
    bad, c3, _ = _desk(bars=[])                                      # a plan that makes no sense for this entry is ignored
    c3.positions["BTCUSD"] = _pos(45_000.0)
    c3.get_orders = lambda req: [SimpleNamespace(id="x", client_order_id="night_46000_49500_72_1", side="buy", filled_at="t")]
    bad.step(T0)
    assert bad.trades["BTCUSD"]["stop"] < 45_000.0


def _wave_bars(n, frame, seed):
    import math as _m, random
    rnd, bars, price = random.Random(seed), [], 100.0
    for i in range(n):
        o, price = price, max(5.0, price * (1 + 0.004 * _m.sin(i / 9.0) + rnd.gauss(0, 0.004)))
        bars.append({"ts": 1_700_000_000 + i * frame * 60, "open": o, "high": max(o, price) * 1.002, "low": min(o, price) * 0.998, "close": price, "volume": 1000.0})
    return bars


def test_crypto_search_scores_three_periods_and_never_locks_on_training_alone():
    from core import crypto_study as cs
    hourly = _wave_bars(1200, 60, 1)
    sigs = cs.collect_signals("BTC/USD", hourly, hourly, 60)
    assert sigs and all(len(s["results"]) == len(cs.STOPS) * len(cs.TARGETS) * len(cs.HOLDS_H) for s in sigs)
    assert all(r >= -1.0 - 0.005 / 0.015 - 1e-9 for s in sigs for r, _ in s["results"].values())      # worst case: a stop plus fees
    out = cs.evaluate(sigs)
    assert out["tested"] == len(cs.FRAMES) * len(cs.KINDS) * len(cs.TRENDS) * len(cs.STOPS) * len(cs.TARGETS) * len(cs.HOLDS_H)
    for r in out["locked"]:
        assert r["train"]["mean_r"] >= cs.MIN_EDGE_R and r["check"]["mean_r"] >= cs.MIN_EDGE_R and r["check"]["n"] >= cs.MIN_CHECK_TRADES
    winners = [dict(s, results={k: ((0.5, s["ts"] + 60) if s["ts"] < sigs[len(sigs) * 6 // 10]["ts"] else (-0.5, s["ts"] + 60)) for k in s["results"]}) for s in sigs]
    assert cs.evaluate(winners)["locked"] == []                       # great in training, bad afterwards: rejected


def test_a_locked_rule_sets_the_stop_target_and_size_and_unproven_rules_stay_small():
    desk, client, rows = _desk()
    rule = {"frame": 15, "kind": "any", "trend": "any", "stop_pct": 0.05, "target_r": 3.0, "hold_h": 72, "proven": False}
    desk.crypto_study = {"status": "done", "locked": [rule]}
    desk._crypto_hist = {"BTC/USD": _trend_bars()}
    desk.step(T0)
    t = desk.trades["BTCUSD"]
    assert abs((t["entry"] - t["stop"]) / t["entry"] - 0.05) < 1e-6 and abs(t["rr"] - 3.0) < 1e-6 and t["hold_hours"] == 72
    assert t["qty"] * (t["entry"] - t["stop"]) <= 25.0 + 1e-6 and "searched rule" in rows[-1]["note"]
    rule["proven"] = True
    big, _, _ = _desk()
    big.crypto_study, big._crypto_hist = {"status": "done", "locked": [rule]}, {"BTC/USD": _trend_bars()}
    big.step(T0)
    assert 99.0 < big.trades["BTCUSD"]["qty"] * (big.trades["BTCUSD"]["entry"] - big.trades["BTCUSD"]["stop"]) <= 100.0 + 1e-6


def test_end_of_day_close_out_leaves_crypto_alone():
    from core.broker import AlpacaPaperBroker
    closed, cancelled = [], []
    client = SimpleNamespace(
        get_orders=lambda req: [SimpleNamespace(id="s1", symbol="NVDA", asset_class="us_equity"), SimpleNamespace(id="c1", symbol="BTC/USD", asset_class="crypto")],
        cancel_order_by_id=cancelled.append,
        get_all_positions=lambda: [SimpleNamespace(symbol="NVDA", asset_class="AssetClass.US_EQUITY"), SimpleNamespace(symbol="SOLUSD", asset_class="AssetClass.CRYPTO")],
        close_position=closed.append)
    broker = AlpacaPaperBroker.__new__(AlpacaPaperBroker)
    broker._client = client
    assert broker.flatten_all(keep_crypto=True) == {"positions": 1, "errors": 0} and closed == ["NVDA"] and cancelled == ["s1"]


def test_hand_written_setups_are_paused_by_default_but_open_trades_are_still_managed():
    assert _settings().night_new_entries is False
    desk, client, rows = _desk()
    desk.entries_enabled = False
    desk.step(T0)
    assert client.orders == [] and "paused" in desk.charts["BTC/USD"]["see"]
    c = FakeClient()
    c.positions["QQQ"] = SimpleNamespace(symbol="QQQ", qty="10", avg_entry_price="600", current_price="600", asset_class="us_equity")
    other = NightDesk(_settings(), trading_client=c, risk_manager=SimpleNamespace(kill_switch_active=False), ledger=SimpleNamespace(record_engine_order=lambda **kw: None))
    other.crypto_bars, other.stock_bars = (lambda: {}), (lambda symbols, session: {})
    other.step(T0)
    assert "QQQ" not in other.trades                                  # a dip-desk fund is never taken over by the night desk


def test_live_charts_follow_the_latest_quote_minute_by_minute():
    import time as _t
    desk, client, rows = _desk()
    base = _t.time() // 60 * 60 - 120
    desk._minute = (_t.time(), {"BTC/USD": [[base - 60, 100.0, 101.0, 99.0, 100.5], [base, 100.5, 100.8, 100.2, 100.6]]})
    desk._prices = (_t.time(), [{"symbol": "BTC/USD", "asset": "crypto", "price": 101.2, "ts": base + 20}])
    chart = next(c for c in desk.chart_data(live=True) if c["symbol"] == "BTC/USD")
    assert chart["frame"] == 1 and len(chart["candles"]) == 2 and chart["candles"][-1][2:] == [101.2, 100.2, 101.2]    # same minute: candle stretches
    desk._prices = (_t.time(), [{"symbol": "BTC/USD", "asset": "crypto", "price": 100.1, "ts": base + 75}])
    chart = next(c for c in desk.chart_data(live=True) if c["symbol"] == "BTC/USD")
    assert len(chart["candles"]) == 3 and chart["candles"][-1] == [base + 60, 100.6, 100.6, 100.1, 100.1]              # new minute: new candle
    assert desk._minute[1]["BTC/USD"][-1][4] == 100.6                                                                   # the stored bars are not altered
    assert next(c for c in desk.chart_data() if c["symbol"] == "BTC/USD")["frame"] == 15


def test_stops_use_the_live_quote_not_the_brokers_stale_position_price():
    desk, client, rows = _desk()
    desk.step(T0)
    trade = desk.trades["BTCUSD"]
    client.positions["BTCUSD"] = _pos(trade["entry"])
    desk.step(_at(60))
    desk._crypto_marks = lambda: {"BTCUSD": trade["stop"] - 0.01}        # quote is through the stop; the position price is not
    desk.step(_at(120))
    assert client.closed == ["BTCUSD"] and desk.trades["BTCUSD"]["exit_reason"] == "stop"


def test_correlations_are_display_numbers_from_hourly_closes():
    from core.night_desk import NightDesk

    desk = NightDesk.__new__(NightDesk)
    base = [100 + (i % 7) * 1.5 - (i % 3) for i in range(60)]
    mk = lambda f: [{"ts": i * 3600.0, "open": f(v), "high": f(v) + 1, "low": f(v) - 1, "close": f(v), "volume": 1.0} for i, v in enumerate(base)]
    desk._crypto_hist = {"BTC/USD": mk(lambda v: v), "ETH/USD": mk(lambda v: v * 2), "SOL/USD": mk(lambda v: 300 - v), "DOGE/USD": mk(lambda v: v)[:5]}
    out = desk.correlations()
    assert out["symbols"] == ["BTC/USD", "ETH/USD", "SOL/USD"]                    # too little history: left out
    m = out["matrix"]
    assert m[0][0] == 1.0 and m[0][1] == 1.0 and m[0][2] < -0.9 and m[1][0] == m[0][1]
    assert {r["symbol"] for r in out["ranges"]} == set(out["symbols"]) and all(r["low"] <= r["last"] <= r["high"] for r in out["ranges"])
    desk._crypto_hist = {}
    assert desk.correlations() == {"symbols": [], "hours": 72, "matrix": [], "ranges": []}
