"""Pixel-art trading floor cache-busting, inspector, and accessibility markup."""

from core.event_bus import EventBus
from dashboard.server import create_app
from fastapi.testclient import TestClient


def test_pixel_floor_assets_are_cache_busted_v12_and_accessible():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    index = client.get("/")
    assert index.status_code == 200
    assert "no-cache" in index.headers.get("cache-control", "")
    assert "must-revalidate" in index.headers.get("cache-control", "")
    html = index.text
    assert "/static/styles.css?v=42" in html
    assert "/static/app.js?v=42" in html
    assert "/static/floor.js?v=42" in html
    assert "?v=16\"" not in html
    assert "?v=15\"" not in html
    assert "?v=14\"" not in html
    assert "?v=13\"" not in html
    assert "?v=12\"" not in html
    assert "?v=11\"" not in html
    assert "?v=10\"" not in html
    assert "?v=9\"" not in html
    assert "?v=8\"" not in html
    assert "?v=7\"" not in html
    assert "?v=6\"" not in html
    assert "?v=5\"" not in html
    assert "?v=4\"" not in html
    assert 'aria-live="polite"' in html
    assert "AI TRADING DESK" in html
    assert "BALANCE · TOTAL MONEY" in html
    assert "STRUCTURED LEARNING SYSTEM" in html
    assert "Open Learning Lab" in html
    assert "Download Journal CSV" in html
    assert "REDUCED MOTION" in html
    assert 'id="review-inspector"' in html
    assert 'id="command-room-stage"' in html
    assert 'id="floor-canvas"' in html
    assert 'id="desk-zoom"' in html
    assert "SIMULATE TRADE" in html
    assert "Search watchlist or click a stock to put on the Big Screen" in html
    assert "CITY HQ" not in html
    assert "city-canvas" not in html

    css = client.get("/static/styles.css").text
    assert ":focus-visible" in css
    assert "prefers-reduced-motion" in css
    assert "image-rendering: pixelated" in css
    assert "ticker-tape" in css
    assert "desk-zoom" in css

    js = client.get("/static/floor.js").text
    assert "NEWS" in js
    assert "SOCIAL" in js
    assert "CHART" in js
    assert "SIZE" in js
    assert "VET" in js
    assert "CHIEF" in js
    for name in ("Cray", "Alex", "AJ", "Aiden", "Tim", "Elijah"):
        assert name in js
        assert name.upper() in html or name in html
    assert "Escape" in js
    assert "GIANT WALL SCREEN" in js or "ACTIVE SETUP" in js
    assert "3700" in js
    assert "2900" in js
    assert "5300" in js
    assert "/static/art/command-room-bg.jpg?v=42" in html

    for asset in ("/static/styles.css", "/static/app.js", "/static/floor.js"):
        asset_resp = client.get(asset)
        assert asset_resp.status_code == 200
        cache = asset_resp.headers.get("cache-control", "")
        assert "no-cache" in cache
        assert "must-revalidate" in cache
