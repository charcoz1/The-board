"""Deterministic stats engine over the structured trade journal."""

from __future__ import annotations

from typing import Any, Callable, Iterable

from core.guardrails import MIN_SAMPLE_SIZE

HIGH_VOLUME_THRESHOLD = 2.5
NEAR_NEWS_MINUTES = 30


def _safe_div(num: float, den: float, default: float = 0.0) -> float:
    return num / den if den else default


def _closed(trades: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [t for t in trades if t.get("status") == "closed" and t.get("result_r") is not None]
    out.sort(key=lambda t: (str(t.get("timestamp_utc") or ""), str(t.get("trade_id") or "")))
    return out


def max_drawdown(trades: list[dict[str, Any]]) -> tuple[float, float]:
    equity_r = 0.0
    peak_r = 0.0
    max_dd_r = 0.0
    equity_d = 0.0
    peak_d = 0.0
    max_dd_d = 0.0
    for trade in trades:
        equity_r += float(trade.get("result_r") or 0.0)
        peak_r = max(peak_r, equity_r)
        max_dd_r = max(max_dd_r, peak_r - equity_r)
        equity_d += float(trade.get("result_dollars") or 0.0)
        peak_d = max(peak_d, equity_d)
        max_dd_d = max(max_dd_d, peak_d - equity_d)
    return round(max_dd_r, 4), round(max_dd_d, 4)


def longest_losing_streak(trades: list[dict[str, Any]]) -> int:
    longest = 0
    current = 0
    for trade in trades:
        if float(trade.get("result_dollars") or 0.0) < 0 or float(trade.get("result_r") or 0.0) < 0:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def bucket_metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    closed = _closed(trades)
    n = len(closed)
    wins = [t for t in closed if float(t.get("result_r") or 0.0) > 0]
    losses = [t for t in closed if float(t.get("result_r") or 0.0) <= 0]
    win_rate = _safe_div(len(wins), n) * 100.0
    loss_rate = _safe_div(len(losses), n)
    avg_r = _safe_div(sum(float(t.get("result_r") or 0.0) for t in closed), n)
    avg_win_r = _safe_div(sum(float(t.get("result_r") or 0.0) for t in wins), len(wins))
    avg_loss_r = _safe_div(sum(float(t.get("result_r") or 0.0) for t in losses), len(losses))
    expectancy = (win_rate / 100.0) * avg_win_r - loss_rate * abs(avg_loss_r)
    gross_profit = sum(float(t.get("result_dollars") or 0.0) for t in closed if float(t.get("result_dollars") or 0.0) > 0)
    gross_loss = abs(sum(float(t.get("result_dollars") or 0.0) for t in closed if float(t.get("result_dollars") or 0.0) < 0))
    if gross_loss <= 0:
        profit_factor = round(gross_profit, 4) if gross_profit > 0 else 0.0
    else:
        profit_factor = round(gross_profit / gross_loss, 4)
    dd_r, dd_d = max_drawdown(closed)
    return {
        "trades": n,
        "win_rate": round(win_rate, 2),
        "avg_r": round(avg_r, 4),
        "avg_win_r": round(avg_win_r, 4),
        "avg_loss_r": round(avg_loss_r, 4),
        "expectancy": round(expectancy, 4),
        "profit_factor": profit_factor,
        "max_drawdown_r": dd_r,
        "max_drawdown_dollars": dd_d,
        "max_drawdown": {"r": dd_r, "dollars": dd_d},
        "longest_losing_streak": longest_losing_streak(closed),
        "gross_profit": round(gross_profit, 4),
        "gross_loss": round(gross_loss, 4),
    }


def split_half_consistency(trades: list[dict[str, Any]], *, kind: str = "expectancy") -> dict[str, Any]:
    closed = _closed(trades)
    n = len(closed)
    if n < MIN_SAMPLE_SIZE:
        return {
            "split_half_passed": False,
            "status": "NOT ENOUGH DATA",
            "first_half": None,
            "second_half": None,
        }
    first = closed[: n // 2]
    second = closed[n // 2 :]
    first_m = bucket_metrics(first)
    second_m = bucket_metrics(second)
    if kind == "agent_delta":
        # Caller supplies already-split metrics via first/second expectancy of agreed-disagreed.
        first_sign = 1 if first_m["expectancy"] > 0 else -1 if first_m["expectancy"] < 0 else 0
        second_sign = 1 if second_m["expectancy"] > 0 else -1 if second_m["expectancy"] < 0 else 0
    else:
        first_sign = 1 if first_m["expectancy"] > 0 else -1 if first_m["expectancy"] < 0 else 0
        second_sign = 1 if second_m["expectancy"] > 0 else -1 if second_m["expectancy"] < 0 else 0
    passed = first_sign != 0 and first_sign == second_sign
    status = "CONSISTENT" if passed else "INCONSISTENT ACROSS HALVES"
    return {
        "split_half_passed": passed,
        "status": status,
        "first_half": first_m,
        "second_half": second_m,
        "first_half_n": len(first),
        "second_half_n": len(second),
    }


def annotate_bucket(name: str, trades: list[dict[str, Any]]) -> dict[str, Any]:
    metrics = bucket_metrics(trades)
    n = int(metrics["trades"])
    payload = {"name": name, **metrics}
    if n < MIN_SAMPLE_SIZE:
        payload.update(
            {
                "eligible": False,
                "sample_status": "NOT ENOUGH DATA",
                "sample_label": f"{n} / {MIN_SAMPLE_SIZE} trades — NOT ENOUGH DATA",
                "split_half_passed": False,
                "split_half_status": "NOT ENOUGH DATA",
                "verdict": "NOT ENOUGH DATA",
            }
        )
        return payload
    split = split_half_consistency(trades)
    payload.update(
        {
            "eligible": bool(split["split_half_passed"]),
            "sample_status": "OK" if split["split_half_passed"] else "INCONSISTENT ACROSS HALVES",
            "sample_label": f"{n} / {MIN_SAMPLE_SIZE} trades",
            "split_half_passed": bool(split["split_half_passed"]),
            "split_half_status": split["status"],
            "split_half": split,
            "verdict": (
                "EDGE"
                if split["split_half_passed"] and metrics["expectancy"] > 0
                else "DRAG"
                if split["split_half_passed"] and metrics["expectancy"] < 0
                else "INCONSISTENT ACROSS HALVES"
            ),
        }
    )
    return payload


def _group(trades: list[dict[str, Any]], key_fn: Callable[[dict[str, Any]], str]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for trade in trades:
        key = key_fn(trade)
        groups.setdefault(key, []).append(trade)
    return groups


def condition_labels(trade: dict[str, Any]) -> list[str]:
    labels = []
    rvol = float(trade.get("volume_vs_avg") or 0.0)
    labels.append("High Volume" if rvol >= HIGH_VOLUME_THRESHOLD else "Low Volume")
    trend = str(trade.get("trend_direction") or "chop")
    labels.append("Chop" if trend == "chop" else "Trend")
    minutes = trade.get("minutes_to_major_news")
    near = minutes is not None and abs(int(minutes)) <= NEAR_NEWS_MINUTES
    labels.append("Near News (<=30m)" if near else "Not Near News")
    return labels


def agent_agreement_flags(trade: dict[str, Any]) -> dict[str, bool]:
    side = str(trade.get("side") or "BUY").upper()
    news = float(trade.get("news_sentiment_score") or 0.0)
    social = float(trade.get("social_score") or 0.0)
    vet = float(trade.get("vet_score") or 0.0)
    chief = float(trade.get("chief_confidence") or 0.0)
    news_agreed = bool(trade.get("news_agreed")) if "news_agreed" in trade else (
        news >= 0 if side == "BUY" else news <= 0
    )
    social_agreed = bool(trade.get("social_agreed")) if "social_agreed" in trade else (
        social >= 0 if side == "BUY" else social <= 0
    )
    vet_agreed = bool(trade.get("vet_agreed")) if "vet_agreed" in trade else vet >= 50
    chief_agreed = bool(trade.get("chief_agreed")) if "chief_agreed" in trade else chief >= 65
    # SQLite stores 0/1 ints
    if isinstance(trade.get("news_agreed"), (int, bool)):
        news_agreed = bool(trade.get("news_agreed"))
    if isinstance(trade.get("social_agreed"), (int, bool)):
        social_agreed = bool(trade.get("social_agreed"))
    if isinstance(trade.get("vet_agreed"), (int, bool)):
        vet_agreed = bool(trade.get("vet_agreed"))
    if isinstance(trade.get("chief_agreed"), (int, bool)):
        chief_agreed = bool(trade.get("chief_agreed"))
    return {
        "NEWS": news_agreed,
        "SOCIAL": social_agreed,
        "VET": vet_agreed,
        "CHIEF": chief_agreed,
    }


def compute_stats(trades: list[dict[str, Any]]) -> dict[str, Any]:
    production = [t for t in trades if not int(t.get("shadow") or 0)]
    closed = _closed(production)
    overall = annotate_bucket("ALL", closed)

    setups = {
        name: annotate_bucket(name, rows)
        for name, rows in sorted(_group(closed, lambda t: str(t.get("setup_name") or "UNKNOWN")).items())
    }
    markets = {
        name: annotate_bucket(name, rows)
        for name, rows in sorted(_group(closed, lambda t: str(t.get("market") or "UNKNOWN")).items())
    }
    sessions = {
        name: annotate_bucket(name, rows)
        for name, rows in sorted(_group(closed, lambda t: str(t.get("session") or "NY")).items())
    }

    conditions: dict[str, dict[str, Any]] = {}
    for label in ("High Volume", "Low Volume", "Trend", "Chop", "Near News (<=30m)", "Not Near News"):
        rows = [t for t in closed if label in condition_labels(t)]
        conditions[label] = annotate_bucket(label, rows)

    agents: dict[str, Any] = {}
    for agent in ("NEWS", "SOCIAL", "VET", "CHIEF"):
        agreed = [t for t in closed if agent_agreement_flags(t)[agent]]
        disagreed = [t for t in closed if not agent_agreement_flags(t)[agent]]
        agreed_bucket = annotate_bucket(f"{agent} agreed", agreed)
        disagreed_bucket = annotate_bucket(f"{agent} disagreed", disagreed)
        both_ready = agreed_bucket["trades"] >= MIN_SAMPLE_SIZE and disagreed_bucket["trades"] >= MIN_SAMPLE_SIZE
        delta = None
        split_ok = False
        status = "NOT ENOUGH DATA"
        if both_ready:
            delta = round(float(agreed_bucket["expectancy"]) - float(disagreed_bucket["expectancy"]), 4)
            # Split-half on the agreed set and disagreed set independently, then require delta sign agreement.
            first_closed = closed[: len(closed) // 2]
            second_closed = closed[len(closed) // 2 :]
            def _delta(rows: list[dict[str, Any]]) -> float | None:
                a = [t for t in rows if agent_agreement_flags(t)[agent]]
                d = [t for t in rows if not agent_agreement_flags(t)[agent]]
                if not a or not d:
                    return None
                return bucket_metrics(a)["expectancy"] - bucket_metrics(d)["expectancy"]
            d1 = _delta(first_closed)
            d2 = _delta(second_closed)
            if d1 is None or d2 is None:
                status = "INCONSISTENT ACROSS HALVES"
            else:
                s1 = 1 if d1 > 0 else -1 if d1 < 0 else 0
                s2 = 1 if d2 > 0 else -1 if d2 < 0 else 0
                split_ok = s1 != 0 and s1 == s2
                status = "CONSISTENT" if split_ok else "INCONSISTENT ACROSS HALVES"
        agents[agent] = {
            "agreed": agreed_bucket,
            "disagreed": disagreed_bucket,
            "value_add_delta": delta,
            "sample_status": status if both_ready else "NOT ENOUGH DATA",
            "split_half_passed": split_ok,
            "adds_value": bool(both_ready and split_ok and (delta or 0) > 0),
            "label": (
                f"{min(agreed_bucket['trades'], disagreed_bucket['trades'])} / {MIN_SAMPLE_SIZE} trades — NOT ENOUGH DATA"
                if not both_ready
                else status
            ),
        }

    return {
        "min_sample_size": MIN_SAMPLE_SIZE,
        "overall": overall,
        "setups": setups,
        "markets": markets,
        "sessions": sessions,
        "conditions": conditions,
        "agents": agents,
        "closed_trades": len(closed),
        "open_trades": len([t for t in production if t.get("status") == "open"]),
    }
