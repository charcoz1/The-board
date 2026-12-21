"""History study: replay the playbook's strategies over years of 5-minute bars.

The live shadow ledger learns a handful of signals a week. This module asks the same
question of the past: on every 5-minute bar of every session, did a playbook strategy
match, which known failure modes ("traps") were present, and what happened next?

Honest limits (shown to the owner in the UI):
* Price and volume only. Spread and news are not in the bars, so the spread trap and the
  catalyst strategy cannot be replayed.
* Entry at the signal bar's close; stop is checked before target inside a bar (worst case);
  a flat cost per trade is charged; anything still open is closed before the bell.
* The most recent 12 months are held back as a CHECK period. A pattern that only works in
  the older STUDY period is a fitted pattern, not an edge.
* The past does not guarantee the future. Nothing here changes a live rule.
"""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable

from core.quant import trend_sign
from core.playbook import NY_TZ, PLAYBOOK, TARGET_R, match_playbook, signal_risk

SESSION_START_MIN = 9 * 60 + 30
SESSION_END_MIN = 16 * 60
LAST_ENTRY_MSO = 370          # no new signals in the final 20 minutes
FLAT_MSO = 380                # everything is closed 10 minutes before the bell
COST_PCT = 0.0003             # round-trip cost charged per trade (3 basis points of price)
RESIGNAL_BARS = 6             # 30 minutes between signals of the same strategy on a symbol
MIN_PRIOR_DAYS = 15
CHECK_DAYS = 365
# Exit grid the strategy mutator explores: every signal is resolved once per (target, stop) pair.
GRID_TARGETS = (1.0, 1.5, 2.0, 3.0)      # reward, in multiples of the amount risked
GRID_STOPS = (1.0, 1.5, 2.5)             # stop distance, in multiples of the 5-minute average range
GRID = tuple((t, m) for t in GRID_TARGETS for m in GRID_STOPS)
BASE_STOP_MULT = 1.5
UNTESTABLE = {"CATALYST_GAP_GO": "Needs news history, which price bars do not contain."}
UNTESTABLE_TRAPS = {"wide_spread", "news_driven", "dilution", "stale_news"}


def _sessions(bars: Iterable[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Group UTC-stamped bars into regular New York sessions, oldest first."""
    days: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b in bars:
        ts = b.get("ts")
        if not ts:
            continue
        ny = datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone(NY_TZ)
        minute = ny.hour * 60 + ny.minute
        if ny.weekday() >= 5 or minute < SESSION_START_MIN or minute >= SESSION_END_MIN:
            continue
        o, h, l, c = (float(b.get(k) or 0) for k in ("open", "high", "low", "close"))
        if min(o, h, l, c) <= 0:
            continue
        days[ny.date().isoformat()].append(
            {"open": o, "high": h, "low": l, "close": c, "volume": float(b.get("volume") or 0),
             "time": f"{ny.hour:02d}:{ny.minute:02d}", "mso": minute - SESSION_START_MIN + 5}
        )
    out = []
    for day in sorted(days):
        rows = sorted(days[day], key=lambda r: r["mso"])
        if len(rows) >= 30 and rows[0]["mso"] <= 10:   # skip broken / half-missing sessions
            out.append((day, rows))
    return out


def _time_bucket(mso: float) -> str:
    return "first_hour" if mso <= 60 else ("midday" if mso <= 270 else "last_2_hours")


def _exit_grid(rows: list[dict[str, Any]], k: int, price: float, sign: float, base_risk: float) -> list[float]:
    """Result in R for every (target, stop) pair, walking forward once. Stop is checked first."""
    unit = base_risk / BASE_STOP_MULT
    risks = [unit * m for _, m in GRID]
    stops = [price - sign * r for r in risks]
    targets = [price + sign * r * t for (t, _), r in zip(GRID, risks)]
    out: list[float | None] = [None] * len(GRID)
    pending = len(GRID)
    last_px = rows[-1]["close"]
    for j in range(k + 1, len(rows)):
        nxt = rows[j]
        if nxt["mso"] > FLAT_MSO:
            last_px = nxt["open"]
            break
        lo, hi = nxt["low"], nxt["high"]
        for i in range(len(GRID)):
            if out[i] is not None:
                continue
            if (lo <= stops[i]) if sign > 0 else (hi >= stops[i]):
                out[i] = -1.0
                pending -= 1
            elif (hi >= targets[i]) if sign > 0 else (lo <= targets[i]):
                out[i] = GRID[i][0]
                pending -= 1
        if not pending:
            break
    cost = price * COST_PCT
    return [
        round((res if res is not None else (last_px - price) * sign / risks[i]) - cost / risks[i], 3)
        for i, res in enumerate(out)
    ]


def study_symbol(symbol: str, bars: Iterable[dict[str, Any]], *, pause: Callable[[], None] | None = None) -> list[dict[str, Any]]:
    """Replay one symbol. Returns one row per simulated signal."""
    sessions = _sessions(bars)
    signals: list[dict[str, Any]] = []
    cum_profiles: list[list[float]] = []   # prior days' cumulative volume by bar index
    day_ranges: list[float] = []           # prior days' true ranges (daily ATR)
    prev_close = 0.0
    daily_closes: list[float] = []         # prior sessions only (no look-ahead)
    for day, rows in sessions:
        day_trend = trend_sign(daily_closes)
        cum, running = [], 0.0
        for r in rows:
            running += r["volume"]
            cum.append(running)
        day_high, day_low = max(r["high"] for r in rows), min(r["low"] for r in rows)
        if len(cum_profiles) >= MIN_PRIOR_DAYS and prev_close > 0:
            recent = cum_profiles[-20:]
            atr_daily = sum(day_ranges[-14:]) / len(day_ranges[-14:])
            last_signal_bar: dict[str, int] = {}
            open_until: dict[str, int] = {}
            pv = vol = 0.0
            for k, bar in enumerate(rows):
                v = bar["volume"] or 1.0
                pv += (bar["high"] + bar["low"] + bar["close"]) / 3.0 * v
                vol += v
                if k < 1 or bar["mso"] > LAST_ENTRY_MSO:
                    continue
                price, vwap = bar["close"], pv / vol
                norm = [p[k] for p in recent if len(p) > k and p[k] > 0]
                avg_cum = sum(norm) / len(norm) if norm else 0.0
                ctx = {
                    "symbol": symbol, "price": price, "anchored": True,
                    "change_pct": (price - prev_close) / prev_close * 100.0,
                    "rvol": cum[k] / avg_cum if avg_cum > 0 else 0.0,
                    "vwap": vwap, "vwap_dev_pct": (price - vwap) / vwap * 100.0,
                    "spread_pct": 0.0, "atr": atr_daily,
                    "catalyst_verified": False, "sentiment": 0.0, "dilution": False, "freshness_minutes": 9999.0,
                    "bars": rows[: k + 1], "minutes_since_open": bar["mso"],
                }
                for m in match_playbook(ctx):
                    sid = m.strategy_id
                    if sid in UNTESTABLE:
                        continue
                    if k - last_signal_bar.get(sid, -99) < RESIGNAL_BARS or k <= open_until.get(sid, -1):
                        continue
                    last_signal_bar[sid] = k
                    sign = 1.0 if m.direction == "LONG" else -1.0
                    risk = signal_risk(rows[: k + 1], price, atr_daily)
                    stop, target = price - sign * risk, price + sign * risk * TARGET_R
                    result, reason, end = None, "time", k
                    for j in range(k + 1, len(rows)):
                        nxt, end = rows[j], j
                        if nxt["mso"] > FLAT_MSO:
                            result = (nxt["open"] - price) * sign / risk
                            break
                        hit_stop = nxt["low"] <= stop if sign > 0 else nxt["high"] >= stop
                        hit_target = nxt["high"] >= target if sign > 0 else nxt["low"] <= target
                        if hit_stop:                      # worst case first
                            result, reason = -1.0, "stop"
                            break
                        if hit_target:
                            result, reason = TARGET_R, "target"
                            break
                    if result is None:
                        result = (rows[-1]["close"] - price) * sign / risk
                    open_until[sid] = end
                    signals.append(
                        {"day": day, "symbol": symbol, "strategy_id": sid, "direction": m.direction,
                         "traps": [t for t in m.traps if t not in UNTESTABLE_TRAPS],
                         "bucket": _time_bucket(bar["mso"]), "exit": reason, "rvol": round(ctx["rvol"], 2),
                         "trend": "flat" if not day_trend else ("with" if day_trend == sign else "against"),
                         "grid": _exit_grid(rows, k, price, sign, risk),
                         "result_r": round(result - price * COST_PCT / risk, 4)}
                    )
            if pause:
                pause()
        cum_profiles.append(cum)
        tr = day_high - day_low
        if prev_close > 0:
            tr = max(tr, abs(day_high - prev_close), abs(day_low - prev_close))
        day_ranges.append(tr)
        prev_close = rows[-1]["close"]
        daily_closes.append(prev_close)
    return signals


def _bucket(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    wins = sum(1 for r in rows if r["result_r"] > 0)
    gross_win = sum(r["result_r"] for r in rows if r["result_r"] > 0)
    gross_loss = -sum(r["result_r"] for r in rows if r["result_r"] <= 0)
    return {
        "trades": n,
        "wins": wins,
        "win_rate": round(wins / n * 100.0, 1) if n else 0.0,
        "expectancy_r": round(sum(r["result_r"] for r in rows) / n, 3) if n else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else 0.0,
    }


def summarize(signals: list[dict[str, Any]], *, now: datetime | None = None) -> dict[str, Any]:
    """Per-strategy tables, split into the older STUDY period and the held-back CHECK year."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=CHECK_DAYS)).date().isoformat()
    out: dict[str, Any] = {}
    for s in PLAYBOOK:
        if s.id in UNTESTABLE:
            out[s.id] = {"testable": False, "why": UNTESTABLE[s.id]}
            continue
        mine = [r for r in signals if r["strategy_id"] == s.id]
        study = [r for r in mine if r["day"] < cutoff]
        check = [r for r in mine if r["day"] >= cutoff]
        clean = [r for r in mine if not r["traps"]]
        traps = {}
        for trap_id, label in s.traps.items():
            if trap_id in UNTESTABLE_TRAPS:
                continue
            with_trap = [r for r in mine if trap_id in r["traps"]]
            traps[trap_id] = {"label": label, **_bucket(with_trap)}
        out[s.id] = {
            "testable": True,
            "all": _bucket(mine),
            "study": _bucket(study),
            "check": _bucket(check),
            "clean": _bucket(clean),
            "clean_check": _bucket([r for r in check if not r["traps"]]),
            "trapped": _bucket([r for r in mine if r["traps"]]),
            "traps": traps,
            "by_time": {b: _bucket([r for r in mine if r["bucket"] == b]) for b in ("first_hour", "midday", "last_2_hours")},
            "by_direction": {d: _bucket([r for r in mine if r["direction"] == d]) for d in ("LONG", "SHORT")},
        }
    return out


def history_lessons(summary: dict[str, Any], *, min_trades: int = 100, limit: int = 6) -> list[dict[str, Any]]:
    """The largest, best-supported differences the replay found. Plain sentences for the UI."""
    names = {s.id: s.name for s in PLAYBOOK}
    lessons: list[dict[str, Any]] = []
    for sid, st in summary.items():
        if not st.get("testable"):
            continue
        clean = st["clean"]
        for trap_id, b in st["traps"].items():
            if b["trades"] >= min_trades and clean["trades"] >= min_trades:
                delta = round(b["expectancy_r"] - clean["expectancy_r"], 3)
                lessons.append({
                    "strategy_id": sid, "kind": "trap", "trades": b["trades"], "delta_r": delta,
                    "text": f"{names[sid]}: '{b['label'].split(' — ')[0]}' averaged {b['expectancy_r']:+.2f}R "
                            f"vs {clean['expectancy_r']:+.2f}R for clean setups",
                })
        times = st["by_time"]
        ranked = sorted((b for b in times.items() if b[1]["trades"] >= min_trades), key=lambda kv: kv[1]["expectancy_r"])
        if len(ranked) >= 2:
            worst, best = ranked[0], ranked[-1]
            label = {"first_hour": "the first hour", "midday": "midday", "last_2_hours": "the last two hours"}
            lessons.append({
                "strategy_id": sid, "kind": "time", "trades": worst[1]["trades"] + best[1]["trades"],
                "delta_r": round(worst[1]["expectancy_r"] - best[1]["expectancy_r"], 3),
                "text": f"{names[sid]}: best in {label[best[0]]} ({best[1]['expectancy_r']:+.2f}R), "
                        f"worst in {label[worst[0]]} ({worst[1]['expectancy_r']:+.2f}R)",
            })
    lessons.sort(key=lambda item: item["delta_r"])
    return lessons[:limit]


def run_study(
    symbols: list[str],
    fetch: Callable[[str], list[dict[str, Any]]],
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    on_signals: Callable[[list[dict[str, Any]]], None] | None = None,
    throttle: bool = True,
) -> dict[str, Any]:
    """Replay every symbol and return the stored payload. `fetch(symbol)` returns 5-minute bars."""
    started = datetime.now(timezone.utc)
    signals: list[dict[str, Any]] = []
    done: list[str] = []
    failed: list[str] = []
    first_day, last_day, bar_count = "9999", "0000", 0
    pause = (lambda: time.sleep(0.002)) if throttle else None   # keep the live desk responsive

    def payload(status: str) -> dict[str, Any]:
        summary = summarize(signals)
        return {
            "status": status,
            "symbols": list(done), "failed": list(failed), "symbols_total": len(symbols),
            "from": first_day if done else None, "to": last_day if done else None,
            "bars": bar_count, "signals": len(signals),
            "check_days": CHECK_DAYS, "cost_pct": COST_PCT * 100.0,
            "strategies": summary,
            "lessons": history_lessons(summary),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "seconds": round((datetime.now(timezone.utc) - started).total_seconds(), 1),
        }

    for symbol in symbols:
        try:
            bars = fetch(symbol) or []
        except Exception:
            bars = []
        sessions_seen = _sessions(bars)
        if len(sessions_seen) <= MIN_PRIOR_DAYS:
            failed.append(symbol)
        else:
            signals.extend(study_symbol(symbol, bars, pause=pause))
            done.append(symbol)
            bar_count += len(bars)
            first_day, last_day = min(first_day, sessions_seen[0][0]), max(last_day, sessions_seen[-1][0])
        if on_progress:
            on_progress(payload("running"))
    final = payload("done" if done else "no_data")
    if on_signals and done:
        on_signals(signals)
    return final
