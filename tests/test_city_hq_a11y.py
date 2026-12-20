"""City HQ cache-busting, landmark inspector, and accessibility markup."""

from core.event_bus import EventBus
from dashboard.server import create_app
from fastapi.testclient import TestClient


def test_city_hq_assets_are_cache_busted_v5_and_accessible():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    index = client.get("/")
    assert index.status_code == 200
    assert "no-cache" in index.headers.get("cache-control", "")
    assert "must-revalidate" in index.headers.get("cache-control", "")
    html = index.text
    assert "/static/styles.css?v=5" in html
    assert "/static/app.js?v=5" in html
    assert "/static/city.js?v=5" in html
    assert "?v=4" not in html
    assert 'role="region"' in html
    assert 'aria-live="polite"' in html
    assert "ADAPTIVE BRAIN" in html
    assert "MEMORY VAULT" in html
    assert "BULL &amp; BEAR" in html or "BULL & BEAR" in html
    assert "REDUCED MOTION" in html
    assert 'id="city-inspector"' in html
    assert 'id="city-canvas"' in html
    assert "aria-label" in html
    assert "Skip to City HQ map" in html

    css = client.get("/static/styles.css").text
    assert ":focus-visible" in css
    assert "prefers-reduced-motion" in css

    js = client.get("/static/city.js").text
    assert "AI MEMORY VAULT" in js
    assert "BULL & BEAR PLAZA" in js
    assert "CYBER RAIN" in js
    assert "inspectLandmark" in js
    assert "Escape" in js

    for asset in ("/static/styles.css", "/static/app.js", "/static/city.js"):
        asset_resp = client.get(asset)
        assert asset_resp.status_code == 200
        cache = asset_resp.headers.get("cache-control", "")
        assert "no-cache" in cache
        assert "must-revalidate" in cache
