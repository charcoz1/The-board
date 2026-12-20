"""Closed US equity session: Elijah idle label and broker order gate."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from config import Settings
from core.broker import AlpacaPaperBroker
from core.event_bus import EventBus
from core.live_desks import build_chief_book
from dashboard.server import create_app
from models.schemas import SkepticVerdict, TradePlan


def _plan() -> TradePlan:
    return TradePlan(
        symbol="NVDA",
        direction="LONG",
        entry_price=140.0,
        stop_loss=136.0,
        take_profit=148.8,
        risk_per_share=4.0,
        reward_per_share=8.8,
        risk_reward_ratio=2.2,
        position_size=10,
        dollar_risk=40.0,
        risk_pct_of_equity=0.04,
        notional_value=1400.0,
        setup_type="breakout",
        tactician_notes="Closed-market gate",
    )


def _buy() -> SkepticVerdict:
    return SkepticVerdict(
        symbol="NVDA",
        command="BUY",
        confidence=80,
        flaws_identified=[],
        reasoning="Would buy if the cash session were open.",
    )


def test_chief_card_idle_when_market_closed_and_flat():
    chief = build_chief_book(
        account={
            "equity": 100000,
            "day_pnl": 0,
            "open_positions": [],
            "market_open": False,
            "market_session": "CLOSED",
        },
        pipeline={
            "plan": {"symbol": "NVDA", "position_size": 24, "entry_price": 141.2},
            "verdict": {"command": "BUY", "confidence": 82},
            "execution": {"executed": True},
        },
        decisions=[
            {
                "plan": {"symbol": "NVDA", "position_size": 24},
                "verdict": {"command": "BUY", "confidence": 82},
            }
        ],
        size={"symbol": "NVDA", "shares": 24},
        vet={"verdict": "APPROVE", "summary": "VET: 6/6 PASS"},
    )
    ticket = chief["ticket"]
    blob = " ".join(
        [
            str(ticket.get("side") or ""),
            str(ticket.get("ticker") or ""),
            str(ticket.get("status") or ""),
            str(ticket.get("label") or ""),
            str(chief.get("summary") or ""),
        ]
    )
    assert ticket["status"] == "CLOSED · IDLE"
    assert ticket["side"] == "IDLE"
    assert "BUY NVDA" not in blob
    assert "BUY" not in blob
    assert "SELL" not in blob
    assert chief["summary"] == "CLOSED · IDLE"


def test_chief_api_state_does_not_show_buy_nvda_when_closed_flat():
    bus = EventBus(mode="DEMO")
    bus.account.market_open = False
    bus.account.market_session = "CLOSED"
    bus.account.open_positions = []
    app = create_app(event_bus=bus)
    client = TestClient(app)
    payload = client.get("/api/live-desks").json()
    ticket = payload["chief"]["ticket"]
    metric = f"{ticket.get('side') or ''} {ticket.get('ticker') or ''} {ticket.get('status') or ''} {payload['chief'].get('summary') or ''}"
    assert "BUY NVDA" not in metric
    assert ticket["status"] == "CLOSED · IDLE"
    assert ticket["side"] == "IDLE"
    assert payload["chief"]["summary"] == "CLOSED · IDLE"


def test_broker_blocks_equity_orders_when_market_closed():
    broker = AlpacaPaperBroker(Settings(demo_mode=True, alpaca_api_key="", alpaca_secret_key=""))
    broker._client = SimpleNamespace(
        get_clock=lambda: SimpleNamespace(is_open=False),
        submit_order=lambda order_data: (_ for _ in ()).throw(AssertionError("order submitted while closed")),
    )
    result = broker.submit_bracket_order(_plan(), _buy())
    assert result.executed is False
    assert result.status == "market_closed"


def test_layout_uses_unified_workstations_and_skyline():
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    js = client.get("/static/floor.js").text
    html = client.get("/").text
    assert "?v=14" in html
    assert "function drawWorkstation" in js
    assert "drawSkyline" in js
    assert "SKYLINE" in js
    assert "KEY LEVELS" in js
    assert "GIANT WALL SCREEN" in js
    assert "drawMeetingRoom" in js
    assert "CLOSED · IDLE" in js
    assert "function drawNewsDesk" not in js
    for name in ("CRAY", "ALEX", "AJ", "AIDEN", "TIM", "ELIJAH"):
        assert name in js or name.title() in js or name.capitalize() in js
    assert "size: { x: 78, y: 348" in js
    assert "news: { x: 500, y: 348" in js
    assert "social: { x: 922, y: 348" in js
    assert "chart: { x: 78, y: 598" in js
    assert "vet: { x: 500, y: 598" in js
    assert "chief: { x: 922, y: 598" in js
