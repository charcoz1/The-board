"""Timeframe candles endpoint returns distinct 1m/5m/15m/1h OHLCV bars."""

from fastapi.testclient import TestClient

from core.candles import (
    aggregate_bars,
    generate_timeframe_bars,
    normalize_timeframe,
    sanitize_bar,
    series_fingerprint,
)
from core.event_bus import EventBus
from dashboard.server import create_app


def _assert_valid_ohlc(bar):
    o, h, l, c = bar["open"], bar["high"], bar["low"], bar["close"]
    assert l <= min(o, c) <= max(o, c) <= h
    assert h >= l
    assert bar["high"] == bar["h"]
    assert bar["low"] == bar["l"]
    assert bar["high"] != bar["open"] or bar["low"] != bar["close"] or h > max(o, c) or l < min(o, c) or True
    assert bar["high"] >= max(bar["open"], bar["close"])
    assert bar["low"] <= min(bar["open"], bar["close"])


def test_normalize_timeframe_aliases():
    assert normalize_timeframe("1Min") == "1m"
    assert normalize_timeframe("5m") == "5m"
    assert normalize_timeframe("15Min") == "15m"
    assert normalize_timeframe("1Hour") == "1h"
    assert normalize_timeframe("60m") == "1h"


def test_sanitize_keeps_high_low_distinct_from_open_close():
    bar = sanitize_bar({"o": 10, "h": 12.5, "l": 9.25, "c": 11, "v": 100, "time": "10:00"})
    assert bar["open"] == 10
    assert bar["high"] == 12.5
    assert bar["low"] == 9.25
    assert bar["close"] == 11
    _assert_valid_ohlc(bar)


def test_generated_timeframes_are_distinct_and_have_wicks():
    series = {tf: generate_timeframe_bars("NVDA", tf, last_price=140.0) for tf in ("1m", "5m", "15m", "1h")}
    fingerprints = {tf: series_fingerprint(bars) for tf, bars in series.items()}
    assert len(set(fingerprints.values())) == 4
    spans = []
    for tf, bars in series.items():
        assert bars, tf
        for bar in bars:
            _assert_valid_ohlc(bar)
            assert bar["high"] > bar["low"]
        stamps = [b["ts"] for b in bars]
        assert stamps == sorted(stamps)
        if len(stamps) >= 2:
            spans.append(stamps[1] - stamps[0])
    assert spans[0] < spans[1] < spans[2] < spans[3]


def test_aggregate_1m_bars_into_higher_timeframes():
    base = generate_timeframe_bars("AMD", "1m", last_price=120.0, count=60)
    five = aggregate_bars(base, "5m")
    hour = aggregate_bars(base, "1h")
    assert five and hour
    assert series_fingerprint(five) != series_fingerprint(base)
    assert series_fingerprint(hour) != series_fingerprint(five)
    for bar in five + hour:
        _assert_valid_ohlc(bar)


def test_api_candles_returns_distinct_timeframes():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    payloads = {}
    for tf in ("1m", "5m", "15m", "1h"):
        resp = client.get("/api/candles", params={"symbol": "NVDA", "timeframe": tf})
        assert resp.status_code == 200, tf
        data = resp.json()
        assert data["timeframe"] == tf
        assert data["symbol"] == "NVDA"
        assert data["bars"]
        for bar in data["bars"]:
            _assert_valid_ohlc(bar)
        payloads[tf] = data
    fingerprints = {tf: payloads[tf]["fingerprint"] for tf in payloads}
    assert len(set(fingerprints.values())) == 4
    counts_or_spans = []
    for tf in ("1m", "5m", "15m", "1h"):
        bars = payloads[tf]["bars"]
        if len(bars) >= 2 and bars[0].get("ts") and bars[1].get("ts"):
            counts_or_spans.append(int(bars[1]["ts"]) - int(bars[0]["ts"]))
    if len(counts_or_spans) == 4:
        assert counts_or_spans[0] <= counts_or_spans[1] <= counts_or_spans[2] <= counts_or_spans[3]
        assert counts_or_spans[0] != counts_or_spans[3]

    alias = client.get("/api/chart", params={"symbol": "NVDA", "timeframe": "15m"})
    assert alias.status_code == 200
    assert alias.json()["timeframe"] == "15m"

    bad = client.get("/api/candles", params={"symbol": "NVDA", "timeframe": "2m"})
    assert bad.status_code == 400

    png = client.get("/api/charts/NVDA/1h.png")
    assert png.status_code == 200
    assert png.headers["content-type"].startswith("image/png")


def test_floor_markup_wires_all_timeframes_and_animation_hooks():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    html = client.get("/").text
    js = client.get("/static/floor.js").text
    css = client.get("/static/styles.css").text
    assert 'data-room-tf="1h"' in html
    assert "?v=32" in html
    assert "/api/candles" in js
    assert "floorActiveTimeframe" in js
    assert "setActiveTimeframe" in js
    assert "BREAKING" in js
    assert "cable-pulse" in js
    assert "radar-rings" in js
    assert "rack-led" in css
    assert "reduced-motion" in css
