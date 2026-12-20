"""Market screen endpoint, real-data fallbacks, and desk telemetry binding."""

import pytest
from fastapi.testclient import TestClient

from config import Settings
from core.event_bus import EventBus
from core.market_screen import MarketScreenService, build_desk_telemetry
from dashboard.server import create_app


def test_market_screen_endpoint_returns_bars_and_desk_bindings():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    resp = client.get("/api/market-screen")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["active_symbol"]
    assert payload["tickers"]
    assert payload["active_bars"]
    bar = payload["active_bars"][0]
    for key in ("open", "high", "low", "close", "volume"):
        assert key in bar
    assert payload["source"] in {"alpaca", "yahoo", "stooq", "demo"}
    assert "source_label" in payload
    desks = payload["desks"]
    for role in ("scan", "news", "size", "brain", "chief", "big_screen"):
        assert role in desks
    assert desks["scan"]["bars"]
    assert desks["size"]["risk_pct"] == 1.0
    assert desks["big_screen"]["bars"]

    focused = client.get("/api/market-screen", params={"symbol": "TSLA"})
    assert focused.status_code == 200
    assert focused.json()["active_symbol"] == "TSLA"

    posted = client.post("/api/market-screen/focus", json={"symbol": "AMD"})
    assert posted.status_code == 200
    assert posted.json()["active_symbol"] == "AMD"


@pytest.mark.asyncio
async def test_market_screen_falls_back_when_live_sources_fail(monkeypatch):
    service = MarketScreenService(Settings(demo_mode=True, alpaca_api_key="", alpaca_secret_key=""))

    async def boom(*_args, **_kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(service, "_refresh_alpaca", boom)
    monkeypatch.setattr(service, "_refresh_yahoo", boom)
    monkeypatch.setattr(service, "_refresh_stooq", boom)
    snapshot = await service.refresh()
    assert snapshot["source"] == "demo"
    assert snapshot["real_data"] is False
    assert snapshot["source_label"] == "OFFLINE / STALE"
    assert snapshot["real_data"] is False
    assert snapshot["active_bars"]
    assert snapshot["tickers"]


def test_desk_telemetry_uses_pipeline_and_learning():
    bus = EventBus(mode="DEMO")
    service = MarketScreenService(Settings(demo_mode=True))
    snapshot = service.get_snapshot()
    bus.active_pipeline = {
        "symbol": "NVDA",
        "stage": "SKEPTIC_VERDICT",
        "anomaly": {"symbol": "NVDA", "relative_volume": 4.2, "atr_14": 3.1, "order_flow_bias": "BULLISH"},
        "catalyst": {
            "top_headlines": ["NVDA hyperscaler order expansion"],
            "sentiment_score": 0.82,
            "is_verified_catalyst": True,
        },
        "plan": {
            "entry_price": 141.2,
            "stop_loss": 138.1,
            "take_profit": 147.4,
            "position_size": 32,
            "risk_reward_ratio": 2.0,
        },
        "verdict": {"command": "BUY", "confidence": 84, "reasoning": "Aligned catalyst and RVOL."},
    }
    bus.learning_summary["market_regime"] = "TRENDING"
    bus.learning_summary["recent_lessons"] = ["Keep Skeptic veto armed"]
    desks = build_desk_telemetry(snapshot, bus.get_full_state())
    assert desks["scan"]["rvol"] == 4.2
    assert desks["news"]["headlines"][0].startswith("NVDA")
    assert desks["size"]["shares"] == 32
    assert desks["chief"]["command"] == "BUY"
    assert desks["brain"]["regime"] == "TRENDING"
    assert desks["brain"]["price"] is not None
