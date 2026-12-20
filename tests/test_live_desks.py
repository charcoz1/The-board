"""Live desks endpoint, parsers, technical math, sizing, vetting, and chief book."""

from fastapi.testclient import TestClient

from config import Settings
from core.event_bus import EventBus
from core.live_desks import (
    LiveDesksService,
    atr_14,
    build_chief_book,
    compute_position_size,
    compute_risk_meter,
    evaluate_vet_checklist,
    extract_key_lines,
    parse_reddit_listing,
    parse_rss_items,
    parse_stocktwits_stream,
    parse_yahoo_chart,
    risk_meter_color,
    score_sentiment,
    technical_levels,
    vwap_series,
)
from dashboard.server import create_app

YAHOO_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
  <title>NVDA earnings beat lifts guidance after revenue surge</title>
  <description>Management raised full-year guidance following a revenue surge and analyst upgrade.</description>
  <link>https://example.com/nvda-earnings</link>
  <pubDate>Sun, 20 Dec 2026 07:03:26 +0000</pubDate>
</item>
<item>
  <title>Fed speakers flag CPI risk into the open</title>
  <description>Macro traders watch CPI and Fed commentary for a breakout or plunge.</description>
  <link>https://example.com/fed-cpi</link>
  <pubDate>Sun, 20 Dec 2026 06:03:26 +0000</pubDate>
</item>
</channel></rss>
"""

STOCKTWITS = {
    "messages": [
        {
            "id": 101,
            "body": "$NVDA looking strong into the open, watching the breakout",
            "created_at": "2026-12-20T07:46:48Z",
            "user": {"username": "chipdesk"},
            "symbols": [{"symbol": "NVDA"}],
            "likes": {"total": 4},
        }
    ]
}

REDDIT = {
    "data": {
        "children": [
            {
                "data": {
                    "title": "NVDA volume spike before CPI — anyone else watching?",
                    "selftext": "Seeing unusual chatter on $NVDA",
                    "subreddit": "wallstreetbets",
                    "ups": 420,
                    "num_comments": 88,
                    "created_utc": 1797750000,
                    "permalink": "/r/wallstreetbets/comments/abc/nvda/",
                    "author": "tape_reader",
                    "stickied": False,
                }
            }
        ]
    }
}

YAHOO_CHART = {
    "chart": {
        "result": [
            {
                "timestamp": [1700000000 + i * 60 for i in range(20)],
                "indicators": {
                    "quote": [
                        {
                            "open": [100 + i * 0.2 for i in range(20)],
                            "high": [100.6 + i * 0.2 for i in range(20)],
                            "low": [99.6 + i * 0.2 for i in range(20)],
                            "close": [100.3 + i * 0.2 for i in range(20)],
                            "volume": [1000 + i * 10 for i in range(20)],
                        }
                    ]
                },
            }
        ]
    }
}


def _sample_bars():
    bars = []
    price = 100.0
    for i in range(30):
        swing = 1.5 if i % 6 == 0 else (-1.2 if i % 6 == 3 else 0.3)
        o = price
        c = price + swing
        bars.append(
            {
                "time": f"10:{i:02d}",
                "open": o,
                "high": max(o, c) + 0.4,
                "low": min(o, c) - 0.4,
                "close": c,
                "volume": 1000 + i * 25,
            }
        )
        price = c
    return bars


def test_news_rss_parser_extracts_headlines_key_lines_and_sentiment():
    items = parse_rss_items(YAHOO_RSS, "Yahoo Finance RSS", "NVDA")
    assert len(items) == 2
    assert "earnings" in items[0]["title"].lower()
    assert items[0]["excerpt"]
    keys = extract_key_lines(items[0]["title"] + ". " + items[0]["excerpt"])
    assert any("guidance" in k.lower() or "revenue" in k.lower() or "earnings" in k.lower() for k in keys)
    score = score_sentiment([items[0]["title"], items[0]["excerpt"]])
    assert -100 <= score <= 100
    assert score > 0


def test_social_stocktwits_and_reddit_parsers():
    posts = parse_stocktwits_stream(STOCKTWITS, "NVDA")
    assert posts[0]["handle"] == "chipdesk"
    assert "NVDA" in posts[0]["cashtags"]
    assert posts[0]["created_at"].startswith("2026-12-20")
    assert posts[0]["source"] == "stocktwits"
    threads = parse_reddit_listing(REDDIT, "wallstreetbets", ["NVDA", "TSLA"])
    assert threads[0]["subreddit"] == "wallstreetbets"
    assert threads[0]["upvotes"] == 420
    assert threads[0]["comments"] == 88
    assert "NVDA" in threads[0]["tickers"]


def test_chart_support_resistance_vwap_math():
    bars = parse_yahoo_chart(YAHOO_CHART)
    assert len(bars) == 20
    series = vwap_series(bars)
    assert len(series) == len(bars)
    typical0 = (bars[0]["high"] + bars[0]["low"] + bars[0]["close"]) / 3.0
    assert abs(series[0] - typical0) < 1e-3
    levels = technical_levels(_sample_bars())
    assert levels["support"] > 0
    assert levels["resistance"] >= levels["support"]
    assert levels["vwap"] > 0
    assert len(levels["vwap_series"]) == 30
    assert atr_14(_sample_bars()) > 0


def test_size_atr_position_and_risk_meter_color():
    sized = compute_position_size(100_000, atr=2.0, price=140.0, symbol="NVDA")
    assert sized["stop_dist"] == 3.0
    assert sized["risk_dollars"] == 1000.0
    assert sized["shares"] > 0
    assert "NVDA" in sized["size_label"]
    btc = compute_position_size(100_000, atr=400.0, price=90000.0, symbol="BTC-USD")
    assert btc["crypto"] is True
    assert "BTC" in btc["size_label"]
    assert risk_meter_color(10) == "green"
    assert risk_meter_color(35) == "yellow"
    assert risk_meter_color(70) == "yellow"
    assert risk_meter_color(71) == "red"
    meter = compute_risk_meter(100_000, -0.2, [])
    assert meter["color"] == "green"
    hot = compute_risk_meter(
        100_000,
        -2.5,
        [{"qty": 100, "current_price": 800, "unrealized_pl": -200}] * 4,
    )
    assert hot["value"] >= 35
    assert hot["color"] in {"yellow", "red"}


def test_vet_checklist_and_chief_ticket():
    bars = _sample_bars()
    levels = technical_levels(bars)
    chart = {
        "monitors": [
            {
                "symbol": "NVDA",
                "bars": bars,
                "levels": levels,
                "last": levels["last"],
                "breakout": True,
            }
        ]
    }
    news = {
        "headlines": [{"title": "NVDA earnings beat", "key_lines": ["NVDA earnings beat"]}],
        "sentiment": [{"symbol": "NVDA", "score": 40}],
    }
    social = {
        "posts": [{"text": "$NVDA ripping", "cashtags": ["NVDA"]}],
        "mentions": [{"symbol": "NVDA", "count": 6, "spike": 1.8}],
        "source": "live",
    }
    size = compute_position_size(100_000, 2.0, 140.0, "NVDA")
    size.update({"risk_reward": 2.0, "size_label": "48 sh NVDA", "stop_dist": 3.0, "size": 48})
    vet = evaluate_vet_checklist(
        symbol="NVDA",
        chart=chart,
        news=news,
        social=social,
        size=size,
        account={"day_pnl_pct": 0.1, "open_positions": []},
        learning={"rolling_win_rate_pct": 0, "closed_trades": 0, "top_tickers": []},
    )
    assert len(vet["items"]) == 6
    assert all(item["status"] in {"pass", "fail", "pending"} for item in vet["items"])
    assert vet["items"][0]["observed"]
    assert vet["verdict"] in {"APPROVE", "SKIP", "PENDING"}
    chief = build_chief_book(
        account={
            "equity": 100000,
            "day_pnl": 12.5,
            "open_positions": [
                {
                    "symbol": "NVDA",
                    "qty": 10,
                    "side": "long",
                    "avg_entry_price": 140,
                    "current_price": 141,
                    "unrealized_pl": 10,
                    "unrealized_plpc": 0.7,
                }
            ],
        },
        pipeline={"plan": {"symbol": "NVDA", "position_size": 24, "entry_price": 141.2, "stop_loss": 138.1, "take_profit": 147.4}, "verdict": {"command": "BUY", "confidence": 80}},
        decisions=[],
        size=size,
        vet=vet,
    )
    assert chief["ticket"]["ticker"] == "NVDA"
    assert chief["ticket"]["qty"] == 24
    assert chief["positions"][0]["symbol"] == "NVDA"
    assert "unrealized" in chief["pnl"]
    assert "realized" in chief["pnl"]


async def test_live_desks_endpoint_and_refresh_never_crash(monkeypatch):
    app = create_app(event_bus=EventBus(mode="DEMO"))
    client = TestClient(app)
    resp = client.get("/api/live-desks")
    assert resp.status_code == 200
    payload = resp.json()
    for key in ("news", "social", "chart", "size", "vet", "chief", "source_flags"):
        assert key in payload
    assert "headlines" in payload["news"]
    assert "posts" in payload["social"]
    assert "reddit" in payload["social"]
    assert "mentions" in payload["social"]
    assert payload["chart"]["monitors"]
    assert payload["size"]["risk_meter"]["color"] in {"green", "yellow", "red"}
    assert len(payload["vet"]["items"]) == 6
    ticket = payload["chief"]["ticket"]
    assert ticket["status"] == "CLOSED · IDLE" or ticket["ticker"]

    state = client.get("/api/state").json()
    assert "live_desks" in state

    service = LiveDesksService(Settings(demo_mode=True, alpaca_api_key="", alpaca_secret_key=""))

    async def boom(*_args, **_kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(service, "_refresh_news", boom)
    monkeypatch.setattr(service, "_refresh_social", boom)
    monkeypatch.setattr(service, "_refresh_charts", boom)

    snapshot = await service.refresh()
    assert snapshot["news"]["source"] in {"cached", "degraded", "pending"}
    assert snapshot["vet"]["items"]
    assert snapshot["chief"]["ticket"]
