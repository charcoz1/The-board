"""Momentum desk: paper only, QQQ only, trades only while the study keeps the method."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from config import Settings
from core.momentum_desk import NOTIONAL_PCT, VARIATION, MomentumDesk, study_allows

KEPT = {"symbols": [{"symbol": "QQQ", "variations": [{**VARIATION, "kept": True}]}]}
DAY0 = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc).timestamp()      # Tuesday 9:30 New York


def _settings(**kw):
    return Settings(**{**dict(alpaca_api_key="x", alpaca_secret_key="x"), **kw})


def _bars(today_drift, days=16, upto=6):
    """Flat days that wander about 0.2% by 10:00, then today moving `today_drift` per bar for `upto` bars."""
    bars, d, n = [], 0, 0
    while n < days:
        base = DAY0 + d * 86400
        d += 1
        if datetime.fromtimestamp(base, tz=timezone.utc).weekday() >= 5:
            continue
        n += 1
        last, price = n == days, 100.0
        for k in range(upto if last else 78):
            o = price
            price = price * (1 + (today_drift if last else (0.0004 if k < 5 else 0.0)))
            bars.append({"ts": base + k * 300, "open": o, "high": max(o, price), "low": min(o, price), "close": price, "volume": 1000.0})
    return bars, datetime.fromtimestamp(base + upto * 300 + 60, tz=timezone.utc)       # one minute after the half-hour mark


class FakeClient:
    def __init__(self):
        self.position, self.orders, self.closed, self.cancelled = None, [], 0, []

    def get_all_positions(self):
        return [self.position] if self.position else []

    def get_account(self):
        return SimpleNamespace(equity="100000")

    def get_clock(self):
        return SimpleNamespace(is_open=True)

    def submit_order(self, order_data):
        self.orders.append(order_data)
        qty = order_data.qty if "buy" in str(order_data.side).lower() else -order_data.qty
        self.position = SimpleNamespace(symbol="QQQ", qty=str(qty), avg_entry_price="100", current_price="100")

    def get_orders(self, req):
        return [SimpleNamespace(id="stop1")] if "open" in str(req.status).lower() else []

    def cancel_order_by_id(self, oid):
        self.cancelled.append(oid)

    def close_position(self, symbol):
        self.closed += 1
        self.position = None


def _desk(drift, study=KEPT, kill=False, upto=6):
    bars, now = _bars(drift, upto=upto)
    rows, client = [], FakeClient()
    desk = MomentumDesk(_settings(), trading_client=client, risk_manager=SimpleNamespace(kill_switch_active=kill),
                        ledger=SimpleNamespace(record_engine_order=lambda **kw: rows.append(kw)), study=lambda: study, fetch=lambda: bars)
    return desk, client, rows, now


def test_switch_exists_only_on_the_paper_account_and_needs_the_study():
    assert _settings(alpaca_paper=True).momentum_trading is True
    assert _settings(alpaca_paper=False).momentum_trading is False and _settings(demo_mode=True).momentum_trading is False
    assert study_allows(KEPT) and not study_allows(None) and not study_allows({"symbols": [{"symbol": "SPY", "variations": [{**VARIATION, "kept": True}]}]})
    assert not study_allows({"symbols": [{"symbol": "QQQ", "variations": [{**VARIATION, "vwap": True, "kept": True}]}]})


def test_goes_long_above_the_noise_area_with_a_stop_and_short_below_it():
    desk, client, rows, now = _desk(+0.002)                               # up 1.2% by 10:00 against a usual 0.2%
    desk.step(now)
    order = client.orders[0]
    assert desk.side == 1 and "buy" in str(order.side).lower() and order.stop_loss.stop_price < 101.0
    assert order.qty * 101.2 <= 100_000 * NOTIONAL_PCT / 100 and order.client_order_id.startswith("mom_") and rows[-1]["status"] == "placed"
    desk.step(now)                                                        # same half-hour: nothing more
    assert len(client.orders) == 1
    short, sclient, _, snow = _desk(-0.002)
    short.step(snow)
    assert short.side == -1 and "sell" in str(sclient.orders[0].side).lower() and sclient.orders[0].stop_loss.stop_price > 98.8


def test_stays_flat_inside_the_area_without_the_study_or_with_the_kill_switch():
    for desk, client, _, now in (_desk(+0.0001), _desk(+0.002, study={"symbols": []}), _desk(+0.002, kill=True)):
        desk.step(now)
        assert client.orders == [] and desk.side == 0
    busy, bclient, _, bnow = _desk(+0.002)
    bclient.position = SimpleNamespace(symbol="QQQ", qty="5", avg_entry_price="100", current_price="100")     # the dip desk holds QQQ
    busy.step(bnow)
    assert bclient.orders == [] and "another desk" in busy.status["note"]


def test_leaves_when_price_returns_inside_and_is_flat_by_the_end_of_the_day():
    desk, client, rows, now = _desk(+0.002)
    desk.step(now)
    calm, later = _bars(+0.0001, upto=12)                                 # by 10:30 price is back near the open
    desk._fetch = lambda: calm
    desk.step(later)
    assert desk.side == 0 and client.closed == 1 and client.cancelled == ["stop1"] and "noise area" in rows[-1]["note"]
    eod, eclient, erows, enow = _desk(+0.002)
    eod.step(enow)
    eod.step(enow.replace(hour=20, minute=46))                            # 15:46 New York
    assert eod.side == 0 and eclient.closed == 1 and "end of day" in erows[-1]["note"]


def test_desk_is_wired_behind_its_switch_and_shown_on_the_screen():
    src = open("core/orchestrator.py").read()
    assert "if self.settings.momentum_trading and" in src and "study=lambda: self.momentum_study" in src
    assert "momentumDeskLine" in open("dashboard/static/engine.js").read()


def test_status_strip_shows_every_desk_and_its_next_trade_time():
    js = open("dashboard/static/engine.js").read()
    assert 'id="en-desks"' in js and "function renderDesks" in js
    for name in ("MOMENTUM · QQQ", "DIP DESK · 45 FUNDS", "NIGHT DESK · CRYPTO", "DAY BOTS + ENGINE"):
        assert name in js


def test_chart_feed_is_read_only_and_cached():
    """The chart feed returns real bars plus the latest trade, and never touches the trading client."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from core.momentum_desk import MomentumDesk

    calls = {"bars": 0, "trade": 0}

    class Data:
        def get_stock_bars(self, req):
            calls["bars"] += 1
            bar = SimpleNamespace(timestamp=datetime(2026, 1, 5, 14, 30, tzinfo=timezone.utc), open=1.0, high=2.0, low=0.5, close=1.5, volume=10)
            return SimpleNamespace(data={"QQQ": [bar]})

        def get_stock_latest_trade(self, req):
            calls["trade"] += 1
            return {"QQQ": SimpleNamespace(timestamp=datetime(2026, 1, 5, 14, 31, tzinfo=timezone.utc), price=1.6)}

    class NoTrading:
        def __getattr__(self, name):
            raise AssertionError(f"chart feed touched the trading client: {name}")

    desk = MomentumDesk(SimpleNamespace(), trading_client=NoTrading(), risk_manager=None, ledger=None, data_client=Data())
    out = desk.chart_feed()
    assert out["source"] == "alpaca-iex" and out["last"]["p"] == 1.6
    assert out["bars"][0] == {"t": 1767623400, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 10.0} and len(out["bars"]) == 2
    assert desk.chart_feed() is out and calls == {"bars": 2, "trade": 1}          # second call within 5 seconds is served from cache
