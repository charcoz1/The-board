#!/usr/bin/env python3
"""Read-only status brief of the live desk. Standard library only.

    python3 brief.py            # readable brief
    python3 brief.py --json     # raw data
    BOARD_URL=http://127.0.0.1:8000 python3 brief.py    # against the local demo
"""
import json
import os
import sys
import urllib.request

BASE = os.environ.get("BOARD_URL", "https://the-board-production-22952572.up.railway.app").rstrip("/")


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=25) as resp:
            return json.load(resp)
    except Exception as exc:  # each endpoint fails on its own
        return {"_error": str(exc)}


def main():
    health, state, mut, quant, learn = (get(p) for p in ("/api/health", "/api/state", "/api/playbook/mutations", "/api/quant", "/api/learning"))
    if "--json" in sys.argv:
        print(json.dumps({"health": health, "runtime": state.get("runtime"), "account": state.get("account"),
                          "mutations": {k: v for k, v in mut.items() if k != "candidates"},
                          "locked": [c for c in mut.get("candidates", []) if c.get("status") == "locked"],
                          "quant": {k: quant.get(k) for k in ("status", "breadth", "volatility", "positioning", "sizing", "updated_at")},
                          "learning": learn}, indent=1, default=str))
        return
    warn = []
    print(f"DESK  {BASE}")
    if "_error" in health:
        print(f"  UNREACHABLE: {health['_error']}")
        sys.exit(1)
    print(f"  health {health.get('status')} | mode {health.get('mode')} | kill switch {'ON' if health.get('kill_switch') else 'off'} | market {str(health.get('market_session')).lower()}")
    if health.get("mode") != "PAPER":
        warn.append("mode is not PAPER")
    if health.get("kill_switch"):
        warn.append("kill switch is ON: nothing will trade")
    acct, rt = state.get("account") or {}, state.get("runtime") or {}
    pos = acct.get("open_positions") or []
    print(f"  equity ${acct.get('equity', 0):,.0f} | today {acct.get('day_pnl', 0):+,.0f} ({acct.get('day_pnl_pct', 0):+.2f}%) | {len(pos)} open | test mode {'on' if rt.get('free_trading') else 'off'}")
    for p in pos[:10]:
        print(f"    {p.get('symbol'):6s} {str(p.get('side')):5s} {p.get('qty')} P&L {float(p.get('unrealized_pl') or 0):+,.0f}")
    print(f"  journal trades: {learn.get('journal_trade_count', '?')} | pending proposals: {learn.get('pending_proposals', '?')} | paused for drift: {learn.get('drift_paused', '?')}")

    study = mut.get("study") or {}
    print("ENGINE")
    print(f"  study: {study.get('status')} ({len(study.get('symbols') or [])}/{study.get('symbols_total')} stocks, {study.get('from')} to {study.get('to')}) | mutator: {mut.get('status')} | paper orders {'ON' if mut.get('engine_trading') else 'OFF'}")
    locked = sorted((c for c in mut.get("candidates", []) if c.get("status") == "locked"), key=lambda c: c.get("slot", 99))
    print(f"  tested {mut.get('tested', 0)} | survivors {len(locked)} | held up on sealed data {mut.get('sealed_pass', 0)}")
    sizing = {s["id"]: s for s in quant.get("sizing") or []}
    for c in locked:
        s = sizing.get(c["id"], {})
        print(f"    #{c['id']:<4d}{c['name']:15s} train {c['train']['expectancy_r']:+.2f}R  check {c['check']['expectancy_r']:+.2f}R  sealed {c['sealed']['expectancy_r']:+.2f}R ({c['sealed']['trades']})  risks {s.get('engine_risk_pct', '?')}%{' probe' if s.get('probe') else ''}")
        print(f"         {c['label']}")
    if mut.get("status") != "done":
        warn.append("mutator has no results yet (recent deploy?): no engine orders until it finishes")
    orders = mut.get("orders") or []
    counts = {}
    for o in orders:
        counts[o["status"]] = counts.get(o["status"], 0) + 1
    print(f"  recent engine orders: {counts or 'none'}")
    for o in orders[:8]:
        print(f"    {o['ts'][:16]} {o['status']:8s} {o['side']:4s} {o['symbol']:6s} x{o['qty']} @ {o['entry']:.2f}  survivor #{o['candidate_id']}  {o.get('note') or ''}"[:150])

    print("MARKET")
    v, b = quant.get("volatility") or {}, quant.get("breadth") or {}
    if quant.get("status") == "done":
        print(f"  trend breadth: {b.get('up')} up, {b.get('down')} down of {b.get('total')} | VIX {v.get('vix')} ({v.get('level')}), ratio to 3-month {v.get('ratio')}")
        for name, p in (quant.get("positioning") or {}).items():
            if p:
                print(f"  {name} ({p['date']}): asset managers {p['asset_managers_net_pct']:+.1f}% (percentile {p['asset_managers_percentile']}), hedge funds {p['leveraged_funds_net_pct']:+.1f}% (percentile {p['leveraged_funds_percentile']})")
    else:
        print(f"  research report: {quant.get('status', quant.get('_error'))}")
    print("ATTENTION" if warn else "NOTHING NEEDS ATTENTION")
    for w in warn:
        print(f"  ! {w}")


if __name__ == "__main__":
    main()
