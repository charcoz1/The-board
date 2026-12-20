"""Integration tests for full demo pipeline cycle and FastAPI /api/state & /api/health."""

import pytest
from fastapi.testclient import TestClient

from config import Settings
from core.event_bus import EventBus
from core.orchestrator import TradingOrchestrator
from dashboard.server import create_app


@pytest.mark.asyncio
async def test_full_demo_pipeline_and_api_state():
    settings = Settings(demo_mode=True, llm_api_key="")
    bus = EventBus(mode="DEMO")
    orchestrator = TradingOrchestrator(settings=settings, event_bus=bus)

    # Run two full 4-agent demo cycles (NVDA verified BUY + SMCI unverified rumor SKIP)
    rec1 = await orchestrator.run_demo_cycle()
    rec2 = await orchestrator.run_demo_cycle()

    assert rec1.symbol == "NVDA"
    assert rec1.plan.risk_pct_of_equity <= 1.0
    assert rec1.verdict.command in ("BUY", "SELL", "SKIP")

    assert rec2.symbol == "SMCI"
    # SMCI has unverified rumor + 4.65% VWAP extension -> strict Skeptic must SKIP
    assert rec2.verdict.command == "SKIP"
    assert rec2.execution is not None and rec2.execution.executed is False

    # Verify FastAPI REST endpoints reflect live telemetry
    app = create_app(event_bus=bus, orchestrator=orchestrator)
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["mode"] == "DEMO"

    state_resp = client.get("/api/state")
    assert state_resp.status_code == 200
    payload = state_resp.json()
    assert payload["mode"] == "DEMO"
    assert len(payload["decisions"]) == 2
    assert len(payload["volume_feed"]) == 2
    assert set(payload["agents"].keys()) == {
        "volume_scanner",
        "news_catalyst",
        "tactician",
        "skeptic",
    }
    assert "department_health" in payload
    assert "earnings" in payload
    assert "learning_summary" in payload
    assert payload["learning_summary"]["market_regime"] in {"TRENDING", "CHOPPY", "QUIET", "HIGH_VOL"}
    assert payload["department_health"]["departments"]["skeptic"]["health_pct"] >= 0
    assert payload["runtime"]["scan_cycles"] >= 2

    # Verify kill switch toggle endpoint
    ks = client.post("/api/kill-switch", json={"active": True})
    assert ks.status_code == 200
    assert ks.json()["kill_switch"] is True
    assert orchestrator.risk_manager.kill_switch_active is True

    index = client.get("/")
    assert index.status_code == 200
    assert "no-cache" in index.headers.get("cache-control", "")
    assert "must-revalidate" in index.headers.get("cache-control", "")
    html = index.text
    assert "/static/styles.css?v=5" in html
    assert "/static/app.js?v=5" in html
    assert "/static/city.js?v=5" in html
    assert "ADAPTIVE BRAIN" in html
    assert 'aria-live="polite"' in html
    assert "ORBITAL CORE" not in html
    assert "orbital-canvas" not in html
    assert "view-city-btn" not in html
    assert "view-orbital-btn" not in html
    assert "CITY HQ" in html or "City HQ" in html
    assert "SIMULATE TRADE" in html
    assert "SKEPTIC DECISION" in html

    for asset in ("/static/styles.css", "/static/app.js", "/static/city.js"):
        asset_resp = client.get(asset)
        assert asset_resp.status_code == 200
        cache = asset_resp.headers.get("cache-control", "")
        assert "no-cache" in cache
        assert "must-revalidate" in cache
