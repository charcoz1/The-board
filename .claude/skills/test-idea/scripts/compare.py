#!/usr/bin/env python3
"""Group the mutator's tested variations by one dimension and compare their results.

    python3 compare.py trend
    python3 compare.py window --strategy VWAP_RECLAIM
    BOARD_URL=http://127.0.0.1:8000 python3 compare.py direction

Only variations with at least --min-train training trades are counted (default 150).
"""
import json
import os
import sys
import urllib.request

BASE = os.environ.get("BOARD_URL", "https://the-board-production-22952572.up.railway.app").rstrip("/")
DIMS = ("trend", "direction", "window", "min_rvol", "clean_only", "target_r", "stop_mult", "strategy_id")


def arg(flag, default=None):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default


def main():
    dim = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else None
    if dim not in DIMS:
        sys.exit(f"usage: compare.py <{'|'.join(DIMS)}> [--strategy ID] [--min-train N]")
    strategy, min_train = arg("--strategy"), int(arg("--min-train", "150"))
    with urllib.request.urlopen(BASE + "/api/playbook/mutations", timeout=30) as resp:
        data = json.load(resp)
    if data.get("status") != "done":
        sys.exit(f"mutator status is {data.get('status')}: no results to compare yet")
    rows = [c for c in data["candidates"] if c["train"]["trades"] >= min_train and (not strategy or c["strategy_id"] == strategy)]
    p = data.get("periods", {})
    print(f"{len(rows)} of {data['tested']} variations have {min_train}+ training trades" + (f" (strategy {strategy})" if strategy else ""))
    print(f"train {p.get('train')}  check {p.get('check')}  sealed {p.get('sealed')}")
    print(f"\n{dim:<22}{'variations':>11}{'train R':>10}{'check R':>10}{'sealed R':>10}{'kept':>6}{'sealed>0':>10}")
    groups = {}
    for c in rows:
        groups.setdefault(str(c.get(dim)), []).append(c)
    avg = lambda cs, k: sum(c[k]["expectancy_r"] for c in cs) / len(cs)  # noqa: E731
    for key in sorted(groups):
        cs = groups[key]
        kept = [c for c in cs if c["status"] != "killed"]
        print(f"{key:<22}{len(cs):>11}{avg(cs, 'train'):>+10.3f}{avg(cs, 'check'):>+10.3f}{avg(cs, 'sealed'):>+10.3f}{len(kept):>6}{sum(1 for c in cs if c['sealed']['expectancy_r'] > 0):>10}")
    print("\nR = average profit per trade in units of the amount risked, after costs. Averages across")
    print("variations, not trades. A gap between groups in train that vanishes in sealed is noise.")


if __name__ == "__main__":
    main()
