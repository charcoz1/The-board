"""Run the history study on free 60-day 5-minute data (no API keys). For local checking only.

    .venv/bin/python scripts/history_study_local.py NVDA TSLA AMD
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.history_study import run_study  # noqa: E402


def fetch(symbol: str) -> list[dict]:
    req = urllib.request.Request(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range=60d",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        res = json.load(resp)["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return [
        {"ts": t, "open": o, "high": h, "low": l, "close": c, "volume": v}
        for t, o, h, l, c, v in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"])
        if None not in (o, h, l, c)
    ]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    from core.mutator import evaluate
    box = {}
    out = run_study(args or ["NVDA", "TSLA", "AMD"], fetch, throttle=False, on_signals=lambda s: box.update(m=evaluate(s, sample_scale=0.15 if "--save-demo" in sys.argv else 1.0)))
    m = box.get("m") or {}
    print("MUTATOR:", {k: m.get(k) for k in ("status", "tested", "locked", "kept", "killed", "sealed_pass", "periods")})
    print("  reasons:", m.get("kill_reasons"))
    for r in [c for c in m.get("candidates", []) if c["status"] == "locked"]:
        print(f"  LOCKED #{r['id']:03d} {r['name']} | {r['label']} | train {r['train']['trades']} {r['train']['expectancy_r']:+.3f} check {r['check']['trades']} {r['check']['expectancy_r']:+.3f} sealed {r['sealed']['trades']} {r['sealed']['expectancy_r']:+.3f}")
    if "--save-demo" in sys.argv:
        from core.playbook import PlaybookTracker
        out["years"] = 0.2
        tracker = PlaybookTracker(Path(__file__).resolve().parents[1] / "data" / "playbook_demo.db", demo=True)
        tracker.save_history(out)
        if m:
            tracker.save_mutations(m)
    print(out["status"], out["symbols"], out["from"], "->", out["to"], "|", out["signals"], "signals in", out["seconds"], "s")
    for sid, st in out["strategies"].items():
        if not st.get("testable"):
            print(f"{sid:16s} not testable: {st['why']}")
            continue
        a, c, t = st["all"], st["clean"], st["trapped"]
        print(f"{sid:16s} all {a['trades']:4d} {a['win_rate']:5.1f}% {a['expectancy_r']:+.3f}R pf {a['profit_factor']:.2f} | clean {c['trades']:4d} {c['expectancy_r']:+.3f}R | trapped {t['trades']:4d} {t['expectancy_r']:+.3f}R")
        print("   time:", {k: (v["trades"], v["expectancy_r"]) for k, v in st["by_time"].items()}, "dir:", {k: (v["trades"], v["expectancy_r"]) for k, v in st["by_direction"].items()})
    for l in out["lessons"]:
        print(" *", l["text"], f"({l['trades']} trades)")
