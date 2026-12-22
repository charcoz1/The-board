"""Pixel-art command room assets, wick rendering, and zoom scroll preservation."""

from fastapi.testclient import TestClient

from core.event_bus import EventBus
from core.features import bars_from_any
from core.live_desks import _normalize_bar
from dashboard.server import create_app

ART_FILES = (
    "command-room-bg.jpg",
    "cockpit-01-scout.jpg",
    "cockpit-02-news.jpg",
    "cockpit-03-sentiment.jpg",
    "cockpit-04-charts.jpg",
    "cockpit-05-risk.jpg",
    "cockpit-06-decision.jpg",
)


def test_pixel_art_assets_are_served():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    html = client.get("/").text
    assert "/static/art/command-room-bg.jpg?v=44" in html
    for name in ART_FILES:
        resp = client.get(f"/static/art/{name}")
        assert resp.status_code == 200, name
        assert resp.headers.get("content-type", "").startswith("image/")
        assert len(resp.content) > 1000
        assert "no-cache" in resp.headers.get("cache-control", "")


def test_ohlc_aliases_keep_high_low_distinct_from_open_close():
    bar = _normalize_bar({"o": 10, "h": 12.5, "l": 9.25, "c": 11, "v": 100})
    assert bar["open"] == 10
    assert bar["high"] == 12.5
    assert bar["low"] == 9.25
    assert bar["close"] == 11
    converted = bars_from_any([{"open": 10, "high": 12.5, "low": 9.25, "close": 11}])[0]
    assert converted["high"] != converted["open"]
    assert converted["low"] != converted["close"]


def test_floor_js_draws_full_wicks_and_preserves_zoom_scroll():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    js = client.get("/static/floor.js").text
    html = client.get("/").text
    css = client.get("/static/styles.css").text
    assert "readOhlc" in js
    assert "src.high" in js and "src.h" in js
    assert "src.low" in js and "src.l" in js
    assert "0.10" in js
    assert "#4dffb8" in js and "#ff6b81" in js
    assert "Math.floor" in js and "+ 0.5" in js
    assert "padTop" in js and "padBottom" in js and "padRight" in js
    assert "2 * dpr" in js
    assert "scrollTop" in js
    assert "zoomBody.innerHTML" in js
    assert "renderZoom(zoomDesk, false)" in js
    assert "aj-chart-png" not in js
    assert html.count('id="chart-main"') == 0
    assert "aspect-ratio: 16 / 9" in css
    assert "left: 28.60%" in css
    assert "top: 12.07%" in css
    assert "width: 42.79%" in css
    assert "height: 26.56%" in css
    assert "background-size: 100% 100%" in css
    assert "background-size: cover" not in css
    assert "getBoundingClientRect" in js
    assert "flex: 1 1 0" in css
    assert "cockpit-04-charts.jpg" in js
    assert "cockpit-05-risk.jpg" in js
    assert "cockpit-06-decision.jpg" in js
    assert "width: 100%" in css and "height: 100%" in css
    assert "max-width: none" in css
    assert "blob-jiggle" in css
    assert "transform-origin: center bottom" in css
    assert "pixel-blob" in js
    for blob in (
        "room-scout.png",
        "room-news.png",
        "room-sentiment.png",
        "room-charts.png",
        "room-risk.png",
        "room-decision.png",
        "cockpit-01-scout.png",
        "cockpit-06-decision.png",
    ):
        resp = client.get(f"/static/art/blobs/{blob}")
        assert resp.status_code == 200, blob
        assert resp.headers.get("content-type", "").startswith("image/")
