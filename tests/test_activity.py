"""Live activity feed: plain lines, no heartbeat spam, never in the way of trading."""

from __future__ import annotations

from types import SimpleNamespace

from core.activity import ACTORS, ActivityLog


def test_lines_are_kept_in_order_and_repeats_are_dropped():
    log = ActivityLog(size=5)
    assert log.log("aiden", "Scanning 40 stocks") and not log.log("aiden", "Scanning 40 stocks")      # same line again: dropped
    assert log.log("aiden", "NVDA volume 2.1x") and log.log("aiden", "Scanning 40 stocks")              # changed, then changed back: kept
    assert not log.log("nobody", "x") and not log.log("tim", "   ")
    out = log.since(0)
    assert [i["id"] for i in out["items"]] == [1, 2, 3] and out["last"] == 3 and out["latest"]["aiden"]["text"] == "Scanning 40 stocks"
    assert log.since(2)["items"][0]["id"] == 3 and set(out["actors"]) == set(ACTORS)
    for n in range(10):
        log.log("tim", f"check {n}")
    assert len(log.since(0)["items"]) == 5                                                              # bounded memory


def test_every_recorded_order_reaches_the_feed_under_the_right_desk():
    log = ActivityLog()
    log.order(dict(name="Momentum", status="placed", side="sell", symbol="QQQ", entry=677.2, stop=687.36, note="below the noise area"))
    log.order(dict(name="Dip desk", status="closed", side="sell", symbol="XLE", entry=60.5, stop=57.0, note="closed above its 5-day average"))
    log.order(dict(name="ORB shorts", status="rejected", side="sell", symbol="NVDA", entry=141.0, stop=142.0, note="insufficient buying power"))
    items = log.since(0)["items"]
    assert [i["actor"] for i in items] == ["momentum", "dip", "engine"] and all(i["kind"] == "order" for i in items)
    assert "ORDER PLACED: SELL QQQ" in items[0]["text"] and "stop $687.4" in items[0]["text"] and "REJECTED" in items[2]["text"]


def test_bus_is_observed_without_ever_raising():
    log = ActivityLog()
    bus = SimpleNamespace(agents={"volume_scanner": SimpleNamespace(last_summary="Scanning 40 stocks", active_symbol=None),
                                  "skeptic": SimpleNamespace(last_summary="Reviewing the plan", active_symbol="NVDA")}, decisions=[])
    cycle = {"agents": {"cray": {"status": "OK", "output": {"ticker": "NVDA", "headline": "Chip demand rises", "sentiment": 67, "impact": "high"}},
                        "alex": {"status": "ERROR", "output": {}}, "aj": {"status": "OK", "output": {"ticker": "NVDA", "what_i_see": "NVDA UP on 5m"}}}}
    log.observe(bus, cycle)
    log.observe(bus, cycle)                                                                             # nothing changed: nothing added
    by = {i["actor"]: i for i in log.since(0)["items"]}
    assert len(log.since(0)["items"]) == 5 and by["elijah"]["text"].startswith("NVDA: Reviewing") and "Chip demand" in by["cray"]["text"]
    assert by["alex"]["kind"] == "error" and "NVDA UP" in by["aj"]["text"]
    log.observe(object(), {"agents": "broken"})                                                         # bad input: silently ignored
    log.observe(None, None)


def test_feed_is_wired_into_the_api_the_ledger_and_the_screen():
    assert '@app.get("/api/activity")' in open("dashboard/server.py").read()
    assert "ACTIVITY.order(row)" in open("core/playbook.py").read()
    js = open("dashboard/static/engine.js").read()
    assert 'data-v="feed"' in js and "/api/activity?after=" in js and "RIGHT NOW" in js
