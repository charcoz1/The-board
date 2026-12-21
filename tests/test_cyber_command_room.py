"""Cyber-pixel command room cache-bust, 6-bot dock, and zoomed station markup."""

from fastapi.testclient import TestClient

from core.event_bus import EventBus
from dashboard.server import create_app


def test_cyber_command_room_v13_dock_and_zoom_markup():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    html = client.get("/").text
    js = client.get("/static/floor.js").text
    css = client.get("/static/styles.css").text

    assert "?v=25" in html
    assert "/static/styles.css?v=25" in html
    assert "/static/app.js?v=25" in html
    assert "/static/floor.js?v=25" in html
    assert 'id="bot-dock"' in html
    for label in ("01 · SCOUT", "02 · NEWS", "03 · SENTIMENT", "04 · CHARTS", "05 · RISK", "06 · DECISION"):
        assert label in html
    for crew in ("Aiden", "Cray", "Alex", "AJ", "Tim", "Elijah"):
        assert crew in html
    assert "BALANCE · TOTAL MONEY" in html
    assert "Open Learning Lab" in html
    assert "Stats Engine" in html
    assert "Trade Journal" in html
    assert "Weekly Review" in html
    assert "Version Control" in html
    assert "Guardrails" in html
    assert "Prompts &amp; Models" in html
    assert "Reflections" in html
    assert "SIMULATE TRADE" in html
    assert "KILL SWITCH" in html
    assert "REDUCED MOTION" in html

    assert "#050a14" in css
    assert "#18f27a" in css
    assert "#22d3ee" in css
    assert "bot-dock" in css
    assert "image-rendering: pixelated" in css

    assert "01 · SCOUT" in js
    assert "MARKET SCANNER" in js
    assert "SENTIMENT GAUGE" in js
    assert "what_i_see" in js
    assert "RESISTANCE" in js
    assert "SUPPORT" in js
    assert "MAX DAILY LOSS: 3%" in js
    assert "MAX POSITION SIZE: 1%" in js
    assert "BUY" in js and "WAIT" in js and "SKIP" in js
    assert "similar_trades_banner" in js
    assert "ERROR" in js
    assert "/api/charts/" in js
