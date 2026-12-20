"""Deterministic department health and update-needed telemetry for City HQ.

Health percentages are derived only from live EventBus runtime metrics so the
dashboard can show what, if anything, needs tuning without guessing.
"""

from __future__ import annotations

from typing import Any


def clamp_pct(value: float) -> int:
    """Clamp a numeric score into an integer 0–100 percentage."""
    return int(max(0, min(100, round(value))))


def _status_label(health_pct: int) -> str:
    update_needed = 100 - health_pct
    if update_needed <= 0:
        return "100% Optimal"
    return f"{update_needed}% Needs Tuning"


def _dept(
    department_id: str,
    label: str,
    health: float,
    note: str,
    metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    health_pct = clamp_pct(health)
    return {
        "id": department_id,
        "label": label,
        "health_pct": health_pct,
        "update_needed_pct": 100 - health_pct,
        "status_label": _status_label(health_pct),
        "note": note,
        "metrics": metrics or {},
    }


def _avg(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def compute_earnings(bus: Any) -> dict[str, Any]:
    """Summarize realized desk P&L from the live account snapshot and decisions."""
    account = bus.account
    starting = float(getattr(bus, "starting_equity", 100_000.0) or 100_000.0)
    equity = float(account.equity)
    total_pnl = round(equity - starting, 2)
    executed = 0
    for record in bus.decisions:
        execution = getattr(record, "execution", None)
        if execution is not None and getattr(execution, "executed", False):
            executed += 1
    stats = bus.stats or {}
    executed = max(executed, int(stats.get("executed_count", 0) or 0))
    return {
        "starting_equity": round(starting, 2),
        "current_equity": round(equity, 2),
        "total_pnl": total_pnl,
        "total_pnl_pct": round((total_pnl / starting) * 100.0, 2) if starting else 0.0,
        "day_pnl": round(float(account.day_pnl), 2),
        "day_pnl_pct": round(float(account.day_pnl_pct), 2),
        "win_rate_pct": round(float(stats.get("win_rate_pct", 0.0) or 0.0), 1),
        "executed_trades": executed,
        "wins": int(stats.get("wins", 0) or 0),
        "losses": int(stats.get("losses", 0) or 0),
    }


def compute_department_health(bus: Any) -> dict[str, Any]:
    """Return health / update-needed telemetry for Scanner, Catalyst, Tactician, Skeptic."""
    runtime = getattr(bus, "runtime", {}) or {}
    stats = bus.stats or {}
    account = bus.account
    agents = bus.agents or {}
    decisions = list(bus.decisions or [])
    volume_feed = list(bus.volume_feed or [])

    mode = str(getattr(bus, "mode", "DEMO") or "DEMO")
    market_open = bool(account.market_open) or mode == "DEMO"
    broker_connected = bool(runtime.get("broker_connected", mode == "DEMO"))
    min_rvol = float(runtime.get("min_relative_volume", 2.5) or 2.5)
    min_conf = int(runtime.get("min_skeptic_confidence", 65) or 65)
    min_rr = float(runtime.get("min_risk_reward", 1.6) or 1.6)

    scan_cycles = int(runtime.get("scan_cycles", 0) or 0)
    scan_hits = int(runtime.get("scan_hits", 0) or 0)
    zero_streak = int(runtime.get("zero_anomaly_streak", 0) or 0)
    catalyst_reads = int(runtime.get("catalyst_reads", 0) or 0)
    catalyst_verified = int(runtime.get("catalyst_verified", 0) or 0)
    catalyst_errors = int(runtime.get("catalyst_errors", 0) or 0)

    scanner_agent = agents.get("volume_scanner")
    catalyst_agent = agents.get("news_catalyst")
    tactician_agent = agents.get("tactician")
    skeptic_agent = agents.get("skeptic")

    # --- Volume Scanner ---
    scanner_health = 100.0
    scanner_note = f"Healthy — {min_rvol:.1f}x RVOL filter catching clean spikes"
    hit_rate = (scan_hits / scan_cycles) if scan_cycles else 0.0
    avg_score = _avg([float(v.anomaly_score) for v in volume_feed]) if volume_feed else 0.0
    avg_rvol = _avg([float(v.relative_volume) for v in volume_feed]) if volume_feed else 0.0

    if not broker_connected:
        scanner_health -= 28
        scanner_note = "Broker/API disconnected — check Alpaca market-data credentials"
    elif getattr(scanner_agent, "state", "") == "ERROR":
        scanner_health -= 42
        scanner_note = "Scanner error — inspect the market-data feed and retry"
    elif not market_open:
        scanner_health = 100
        scanner_note = "Market closed — standing by for US open"
    elif zero_streak >= 3:
        scanner_health -= min(36, zero_streak * 6)
        scanner_note = f"Zero-anomaly streak ({zero_streak}) — review the {min_rvol:.1f}x RVOL filter"
    elif scan_cycles >= 4 and hit_rate < 0.15:
        scanner_health -= 18
        scanner_note = f"Low scan hit rate ({hit_rate:.0%}) — RVOL filter may be too tight"
    elif volume_feed and avg_score < 65:
        scanner_health -= 14
        scanner_note = "Anomaly quality drifting low — tighten scanner review"
    elif scan_cycles == 0 and not volume_feed:
        scanner_health = 100
        scanner_note = "Standing by — collecting first scan cycles"
    elif avg_rvol:
        scanner_note = f"Healthy — {min_rvol:.1f}x RVOL filter catching clean spikes (avg {avg_rvol:.1f}x)"

    scanner = _dept(
        "volume_scanner",
        "SCANNER",
        scanner_health,
        scanner_note,
        {
            "scan_cycles": scan_cycles,
            "scan_hits": scan_hits,
            "hit_rate": round(hit_rate, 3),
            "zero_anomaly_streak": zero_streak,
            "avg_anomaly_score": round(avg_score, 1),
            "avg_rvol": round(avg_rvol, 2),
        },
    )

    # --- News & Catalyst ---
    catalyst_health = 100.0
    catalyst_note = "Healthy — verified catalysts dominating the pressroom"
    verified_rate = (catalyst_verified / catalyst_reads) if catalyst_reads else 0.0
    error_rate = (catalyst_errors / catalyst_reads) if catalyst_reads else 0.0
    rumor_count = sum(
        1
        for d in decisions
        if getattr(getattr(d, "catalyst", None), "catalyst_category", "") == "unverified_rumor"
    )
    rumor_rate = (rumor_count / len(decisions)) if decisions else 0.0

    if getattr(catalyst_agent, "state", "") == "ERROR":
        catalyst_health -= 40
        catalyst_note = "Catalyst desk error — check news API keys and fallbacks"
    elif not market_open:
        catalyst_health = 100
        catalyst_note = "Market closed — standing by for US open"
    elif catalyst_reads == 0:
        catalyst_health = 100
        catalyst_note = "Standing by — awaiting first catalyst read"
    else:
        catalyst_health -= error_rate * 40
        catalyst_health -= (1.0 - verified_rate) * 22
        catalyst_health -= rumor_rate * 16
        if error_rate >= 0.20:
            catalyst_note = f"High catalyst error rate ({error_rate:.0%}) — check news API keys / fallbacks"
        elif verified_rate < 0.50:
            catalyst_note = f"Low verification rate ({verified_rate:.0%}) — prefer primary filings over chatter"
        elif rumor_rate >= 0.30:
            catalyst_note = f"Elevated unverified rumor flow ({rumor_rate:.0%}) — keep rumor vetoes tight"
        else:
            catalyst_note = f"Healthy — verified catalyst rate {verified_rate:.0%}"

    catalyst = _dept(
        "news_catalyst",
        "CATALYST",
        catalyst_health,
        catalyst_note,
        {
            "catalyst_reads": catalyst_reads,
            "verified_rate": round(verified_rate, 3),
            "error_rate": round(error_rate, 3),
            "rumor_rate": round(rumor_rate, 3),
        },
    )

    # --- Tactician ---
    tactician_health = 100.0
    tactician_note = f"Healthy — avg R:R clears the {min_rr:.1f} target"
    avg_rr = float(stats.get("avg_rr", 0.0) or 0.0)
    plans = [d.plan for d in decisions if getattr(d, "plan", None) is not None]
    over_risk = sum(1 for p in plans if float(p.risk_pct_of_equity) > 1.0)
    zero_size = sum(1 for p in plans if int(p.position_size) <= 0)
    zero_rate = (zero_size / len(plans)) if plans else 0.0

    if getattr(tactician_agent, "state", "") == "ERROR":
        tactician_health -= 40
        tactician_note = "Tactician error — inspect ATR/VWAP inputs and risk math"
    elif not market_open:
        tactician_health = 100
        tactician_note = "Market closed — standing by for US open"
    elif not plans:
        tactician_health = 100
        tactician_note = "Standing by — awaiting first trade plan"
    else:
        if avg_rr and avg_rr < min_rr:
            gap = (min_rr - avg_rr) / min_rr
            tactician_health -= min(40.0, gap * 80.0)
            tactician_note = (
                f"Avg R:R {avg_rr:.2f} below {min_rr:.1f} target — widen take-profit or skip stretched entries"
            )
        elif avg_rr:
            tactician_note = f"Healthy — avg R:R {avg_rr:.2f} clears {min_rr:.1f} target"
        if over_risk:
            tactician_health -= 25
            tactician_note = "Risk sizing exceeded the 1% equity cap — inspect RiskManager"
        elif zero_rate >= 0.40:
            tactician_health -= 15
            tactician_note = "Frequent zero-share plans — check buying power or stop distance"

    tactician = _dept(
        "tactician",
        "TACTICIAN",
        tactician_health,
        tactician_note,
        {
            "avg_rr": round(avg_rr, 2),
            "target_rr": min_rr,
            "plans": len(plans),
            "over_risk_plans": over_risk,
            "zero_size_rate": round(zero_rate, 3),
        },
    )

    # --- President / Skeptic ---
    skeptic_health = 100.0
    skeptic_note = "Healthy — skip rate and guardrails within calibrated range"
    evaluated = int(stats.get("total_evaluated", 0) or 0)
    skip_count = int(stats.get("skip_count", 0) or 0)
    blocks = int(stats.get("guardrail_blocks", 0) or 0)
    skip_rate = (skip_count / evaluated) if evaluated else 0.0
    block_rate = (blocks / evaluated) if evaluated else 0.0

    if not broker_connected:
        skeptic_health -= 26
        skeptic_note = "API/broker connectivity down — President cannot execute"
    elif getattr(skeptic_agent, "state", "") == "ERROR":
        skeptic_health -= 40
        skeptic_note = "Skeptic desk error — inspect deliberation logs"
    elif not market_open:
        skeptic_health = 100
        skeptic_note = "Market closed — standing by for US open"
    elif evaluated == 0:
        skeptic_health = 100
        skeptic_note = "Standing by — awaiting first presidential verdict"
    elif skip_rate >= 0.80:
        skeptic_health -= min(40.0, (skip_rate - 0.50) * 80.0)
        skeptic_note = f"High skip rate ({skip_rate:.0%}) — consider lowering MIN_SKEPTIC_CONFIDENCE"
    elif skip_rate >= 0.60:
        skeptic_health -= 12
        skeptic_note = f"Elevated skip rate ({skip_rate:.0%}) — review Skeptic calibration (min conf {min_conf}%)"
    elif block_rate >= 0.25:
        skeptic_health -= 18
        skeptic_note = f"Guardrail blocks at {block_rate:.0%} — confidence or R:R gates firing often"
    else:
        skeptic_note = f"Healthy — skip rate {skip_rate:.0%}, guardrails holding"

    if getattr(bus, "kill_switch", False):
        skeptic_health = min(skeptic_health, 40)
        skeptic_note = "Kill switch is ON — no new executions until it is cleared"

    skeptic = _dept(
        "skeptic",
        "PRESIDENT",
        skeptic_health,
        skeptic_note,
        {
            "evaluated": evaluated,
            "skip_rate": round(skip_rate, 3),
            "guardrail_block_rate": round(block_rate, 3),
            "min_skeptic_confidence": min_conf,
            "broker_connected": broker_connected,
        },
    )

    departments = {
        "volume_scanner": scanner,
        "news_catalyst": catalyst,
        "tactician": tactician,
        "skeptic": skeptic,
    }
    healths = [d["health_pct"] for d in departments.values()]
    overall = clamp_pct(_avg([float(h) for h in healths]))
    return {
        "overall_health_pct": overall,
        "overall_update_needed_pct": 100 - overall,
        "departments": departments,
        "market_open": market_open,
        "broker_connected": broker_connected,
    }
