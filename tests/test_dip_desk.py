"""Dip desk: paper only, one fixed rule, positions survive the end-of-day close-out."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from config import Settings
from core.dip_desk import MAX_POSITIONS, UNIVERSE, DipDesk, evaluate, rsi, size, trading_days_between

DAY = 86400
ACT = datetime(2026, 12, 22, 20, 52, tzinfo=timezone.utc)          # Tuesday 3:52 PM in New York


def _settings(**kw):
    return Settings(**{**dict(alpaca_api_key="x", alpaca_secret_key="x"), **kw})


def _bars(tail, n=260, last_ts=None):
    """A slow uptrend, then `tail` closes; the last bar is stamped today (New York)."""
    closes = [100.0 + i * 0.1 for i in range(n - len(tail))] + list(tail)
    end = (last_ts or ACT.timestamp()) - 3600
    return [{"ts": end - (len(closes) - 1 - i) * DAY, "open": c + 0.4, "high": c + 0.5, "low": c - 0.1, "close": c, "volume": 1e6} for i, c in enumerate(closes)]


DIP = [125.0, 124.0, 123.0, 122.0]            # three down closes, still far above the 200-day average
CALM = [125.0, 125.5, 126.0, 126.5]


def test_switch_exists_only_on_the_paper_account():
    assert _settings(alpaca_paper=True).dip_trading is True
    assert _settings(alpaca_paper=False).dip_trading is False
    assert _settings(alpaca_paper=True, demo_mode=True).dip_trading is False
    assert _settings(alpaca_paper=True, dip_paper_trading=False).dip_trading is False


def test_rule_buys_a_dip_only_above_the_long_average():
    assert rsi([1, 2, 3, 4]) == 100.0 and rsi([4, 3, 2, 1]) == 0.0
    r = evaluate(_bars(DIP))
    assert r["buy"] and r["rsi"] < 20 and r["range_pos"] < 0.30 and r["above_trend"] and not r["exit"]
    strong_close = _bars(DIP)
    strong_close[-1]["low"] = 118.0                                   # same dip, but it closed well off the day's low
    assert not evaluate(strong_close)["buy"]
    assert not evaluate(_bars(CALM))["buy"] and evaluate(_bars(CALM))["exit"]
    crash = evaluate(_bars([90.0, 88.0, 86.0, 84.0]))
    assert crash["rsi"] < 20 and not crash["above_trend"] and not crash["buy"]
    assert evaluate(_bars(DIP)[:150]) is None


def test_size_risks_half_a_percent_and_caps_the_position():
    qty, stop = size(100_000, 100.0, 2.0)                       # stop $6 away: $500 / $6
    assert (qty, stop) == (83, 94.0)
    qty, _ = size(100_000, 100.0, 0.2)                          # tight stop: capped at 10% of the account
    assert qty == 100
    assert size(100_000, 100.0, 0.0) == (0, 0.0)
    from datetime import date
    assert trading_days_between(date(2026, 12, 18), date(2026, 12, 22)) == 2      # Friday to Tuesday


class FakeClient:
    def __init__(self, open_market=True):
        self.positions, self.orders, self.closed, self.cancelled, self.past, self.open_market = {}, [], [], [], [], open_market

    def get_all_positions(self):
        return list(self.positions.values())

    def get_account(self):
        return SimpleNamespace(equity="100000")

    def get_clock(self):
        return SimpleNamespace(is_open=self.open_market)

    def submit_order(self, order_data):
        self.orders.append(order_data)
        return SimpleNamespace(id=f"o{len(self.orders)}")

    def get_orders(self, req):
        return self.past if "closed" in str(req.status).lower() else [SimpleNamespace(id="stop1")]

    def cancel_order_by_id(self, oid):
        self.cancelled.append(oid)

    def close_position(self, symbol):
        self.closed.append(symbol)
        self.positions.pop(symbol, None)


def _desk(tails, kill=False, client=None):
    rows = []
    client = client or FakeClient()
    desk = DipDesk(_settings(), trading_client=client, risk_manager=SimpleNamespace(kill_switch_active=kill),
                   ledger=SimpleNamespace(record_engine_order=lambda **kw: rows.append(kw)),
                   fetch=lambda s: _bars(tails.get(s, CALM)))
    return desk, client, rows


def _pos(symbol, qty, entry):
    return SimpleNamespace(symbol=symbol, qty=str(qty), avg_entry_price=str(entry))


def test_buys_once_a_day_in_the_window_with_a_stop_attached():
    desk, client, rows = _desk({"QQQ": DIP, "XLE": DIP})
    desk.step(datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc))        # 1 PM: watching only
    assert client.orders == [] and len(desk.table) == len(UNIVERSE) == 45
    desk.step(ACT)
    assert sorted(o.symbol for o in client.orders) == ["QQQ", "XLE"] and set(desk.owned) == {"QQQ", "XLE"}
    order = client.orders[0]
    assert order.stop_loss.stop_price < 122.0 and order.client_order_id.startswith("dip_") and "oto" in str(order.order_class).lower()
    assert order.qty * (122.0 - order.stop_loss.stop_price) <= 500.0 + 1e-6 and rows[-1]["status"] == "placed"
    desk.step(ACT)                                                       # same day: never twice
    assert len(client.orders) == 2


def test_never_more_than_ten_funds_and_the_kill_switch_blocks_buys():
    desk, client, _ = _desk({s: DIP for s in UNIVERSE})
    desk.step(ACT)
    assert len(client.orders) == MAX_POSITIONS
    killed, kclient, _ = _desk({s: DIP for s in UNIVERSE}, kill=True)
    killed.step(ACT)
    assert kclient.orders == [] and "kill switch" in killed.status["note"]
    shut, sclient, _ = _desk({s: DIP for s in UNIVERSE}, client=FakeClient(open_market=False))
    shut.step(ACT)
    assert sclient.orders == []                                          # a market holiday


def test_stale_prices_are_not_traded():
    client = FakeClient()
    desk = DipDesk(_settings(), trading_client=client, risk_manager=SimpleNamespace(kill_switch_active=False),
                   ledger=SimpleNamespace(record_engine_order=lambda **kw: None), fetch=lambda s: _bars(DIP, last_ts=ACT.timestamp() - 2 * DAY))
    desk.step(ACT)
    assert client.orders == [] and all(r["state"] == "no fresh price today" for r in desk.table)


def test_sells_on_the_bounce_and_notices_a_stop_out():
    desk, client, rows = _desk({})
    desk.owned = {"QQQ": {"entry": 120.0, "qty": 50, "stop": 114.0, "opened": "2026-12-18", "needs_stop": False},
                  "XLE": {"entry": 80.0, "qty": 60, "stop": 76.0, "opened": "2026-12-21", "needs_stop": False}}
    desk._recovered = True
    client.positions["QQQ"] = _pos("QQQ", 50, 120.0)                     # XLE is gone: its stop was hit
    desk.step(ACT)
    assert client.closed == ["QQQ"] and client.cancelled == ["stop1"] and desk.owned == {}
    notes = [r["note"] for r in rows if r["status"] == "closed"]
    assert any("stop hit" in n for n in notes) and any("5-day average" in n for n in notes)


def test_restart_finds_its_own_positions_and_ignores_the_day_desks():
    client = FakeClient()
    client.positions = {"QQQ": _pos("QQQ", 20, 600.0), "SPY": _pos("SPY", 10, 700.0)}
    client.past = [SimpleNamespace(symbol="QQQ", side="OrderSide.BUY", filled_at="t", client_order_id="dip_571.25_20261218_1"),
                   SimpleNamespace(symbol="SPY", side="OrderSide.BUY", filled_at="t", client_order_id="abc")]
    desk, _, rows = _desk({"QQQ": DIP, "SPY": DIP}, client=client)
    desk.step(datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc))
    assert set(desk.owned) == {"QQQ"} and desk.owned["QQQ"]["stop"] == 571.25 and desk.owned["QQQ"]["opened"] == "2026-12-18"


def test_close_out_keeps_dip_desk_funds_and_the_desk_is_wired_behind_its_switch():
    from core.broker import AlpacaPaperBroker
    closed, cancelled = [], []
    broker = AlpacaPaperBroker.__new__(AlpacaPaperBroker)
    broker._client = SimpleNamespace(
        get_orders=lambda req: [SimpleNamespace(id="s1", symbol="NVDA", asset_class="us_equity"), SimpleNamespace(id="d1", symbol="QQQ", asset_class="us_equity")],
        cancel_order_by_id=cancelled.append,
        get_all_positions=lambda: [SimpleNamespace(symbol="NVDA", asset_class="us_equity"), SimpleNamespace(symbol="QQQ", asset_class="us_equity")],
        close_position=closed.append)
    assert broker.flatten_all(False, {"QQQ"}) == {"positions": 1, "errors": 0} and closed == ["NVDA"] and cancelled == ["s1"]
    src = open("core/orchestrator.py").read()
    assert "if self.settings.dip_trading and" in src and "set(self.dip_desk.owned)" in src
    assert 'data-v="dip"' in open("dashboard/static/engine.js").read()


def test_momentum_study_scores_three_periods_and_places_no_orders():
    import math, random
    from core import momentum_study as ms
    rnd, bars, price, ts = random.Random(3), [], 100.0, 1_750_000_000 - 1_750_000_000 % 86400 + 13 * 3600 + 1800     # 9:30 New York (summer)
    for day in range(200):
        base = ts + day * 86400
        drift = rnd.choice((-1, 1)) * 0.0006
        for k in range(78):
            o, price = price, price * (1 + drift + rnd.gauss(0, 0.0004))
            bars.append({"ts": base + k * 300, "open": o, "high": max(o, price) * 1.0002, "low": min(o, price) * 0.9998, "close": price, "volume": 1000.0})
    out = ms.run(lambda s: bars, symbols=("QQQ",))
    assert out["status"] == "done" and out["tested"] == len(ms.VARIATIONS)
    best = out["symbols"][0]["variations"][0]
    assert best["train"]["days"] + best["check"]["days"] + best["sealed"]["days"] == out["symbols"][0]["days"] - ms.LOOKBACK_DAYS
    assert best["kept"] and best["train"]["pct_per_day"] > 0            # days that trend all day: momentum pays
    assert ms.run(lambda s: bars[:500], symbols=("QQQ",))["symbols"][0]["status"] == "not enough history"
    assert "submit_order" not in open("core/momentum_study.py").read()


def test_check_stops_reads_the_broker_and_changes_nothing():
    """The dashboard shows whether each held fund really has a stop resting at the broker."""
    desk, client, _ = _desk({})
    desk.owned = {"XBI": {"entry": 155.46, "qty": 47.0, "stop": 144.93, "opened": "2026-12-22", "needs_stop": False},
                  "IBB": {"entry": 219.28, "qty": 41.0, "stop": 207.14, "opened": "2026-12-22", "needs_stop": False}}
    assert [p["stop_at_broker"] for p in desk.snapshot()["open"]] == [None, None]            # not checked yet: shown as unknown
    client.get_orders = lambda req: [SimpleNamespace(symbol="XBI", side="OrderSide.SELL", stop_price="144.93"),
                                     SimpleNamespace(symbol="IBB", side="OrderSide.SELL", stop_price=None)]   # a plain sell is not a stop
    assert desk.check_stops() == {"XBI": 144.93, "IBB": None}
    assert {p["symbol"]: p["stop_at_broker"] for p in desk.snapshot()["open"]} == {"XBI": True, "IBB": False}
    assert client.orders == [] and client.cancelled == [] and client.closed == []           # read-only

    def boom(req):
        raise RuntimeError("broker down")
    client.get_orders = boom
    desk.check_stops(max_age=0)
    assert [p["stop_at_broker"] for p in desk.snapshot()["open"]] == [None, None]            # a failed check is unknown, never "fine"
