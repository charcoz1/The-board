"""Deterministic technical/contextual features computed in Python before any LLM call.

Code does 100% of the arithmetic. Agents only interpret the labeled feature block.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Literal

from core.trade_journal import session_from_timestamp

Trend = Literal["UP", "DOWN", "CHOP"]
SessionName = Literal["Asia", "London", "NY"]


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _closes(bars: list[dict[str, Any]]) -> list[float]:
    return [_f(b.get("close")) for b in bars if _f(b.get("close")) > 0]


def _sma(values: list[float], window: int) -> float:
    if not values:
        return 0.0
    sample = values[-window:] if window > 0 else values
    return sum(sample) / max(1, len(sample))


def classify_trend(bars: list[dict[str, Any]] | None) -> Trend:
    """Classify UP / DOWN / CHOP from close vs SMA and recent slope."""
    closes = _closes(list(bars or []))
    if len(closes) < 5:
        return "CHOP"
    last = closes[-1]
    short = _sma(closes, 5)
    long = _sma(closes, min(20, len(closes)))
    slope = closes[-1] - closes[-5]
    band = max(abs(long) * 0.0015, 1e-9)
    if last > long + band and short >= long and slope > 0:
        return "UP"
    if last < long - band and short <= long and slope < 0:
        return "DOWN"
    return "CHOP"


def atr_14(bars: list[dict[str, Any]]) -> float:
    if len(bars) < 2:
        return 0.0
    trs: list[float] = []
    prev_close = _f(bars[0].get("close"))
    for bar in bars[1:]:
        high = _f(bar.get("high"))
        low = _f(bar.get("low"))
        close = _f(bar.get("close"))
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(max(tr, 0.0))
        prev_close = close
    window = trs[-14:] if trs else [0.0]
    return round(sum(window) / max(1, len(window)), 4)


def rsi_14(bars: list[dict[str, Any]]) -> float:
    closes = _closes(bars)
    if len(closes) < 15:
        return 50.0
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains[:14]) / 14.0
    avg_loss = sum(losses[:14]) / 14.0
    for i in range(14, len(gains)):
        avg_gain = (avg_gain * 13.0 + gains[i]) / 14.0
        avg_loss = (avg_loss * 13.0 + losses[i]) / 14.0
    if avg_loss <= 1e-12:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def vwap_last(bars: list[dict[str, Any]]) -> float:
    cum_pv = 0.0
    cum_vol = 0.0
    last_typical = 0.0
    for bar in bars:
        typical = (_f(bar.get("high")) + _f(bar.get("low")) + _f(bar.get("close"))) / 3.0
        vol = max(0.0, _f(bar.get("volume")))
        if vol <= 0:
            vol = 1.0
        cum_pv += typical * vol
        cum_vol += vol
        last_typical = typical
    if cum_vol <= 0:
        return round(last_typical, 4)
    return round(cum_pv / cum_vol, 4)


def volume_vs_20bar_avg(bars: list[dict[str, Any]]) -> float:
    if not bars:
        return 0.0
    volumes = [max(0.0, _f(b.get("volume"))) for b in bars]
    last = volumes[-1]
    window = volumes[-20:] if len(volumes) >= 2 else volumes
    # Prefer the prior 20 bars when available so the current print is compared to history.
    if len(volumes) > 20:
        window = volumes[-21:-1]
    elif len(volumes) > 1:
        window = volumes[:-1]
    avg = sum(window) / max(1, len(window))
    if avg <= 0:
        return 0.0
    return round(last / avg, 2)


def _swing_points(bars: list[dict[str, Any]], kind: str, lookback: int = 2) -> list[float]:
    values: list[float] = []
    key = "low" if kind == "low" else "high"
    if len(bars) < lookback * 2 + 1:
        return values
    for i in range(lookback, len(bars) - lookback):
        pivot = _f(bars[i].get(key))
        window = [_f(bars[j].get(key)) for j in range(i - lookback, i + lookback + 1)]
        if kind == "low" and pivot <= min(window):
            values.append(pivot)
        elif kind == "high" and pivot >= max(window):
            values.append(pivot)
    return values


def recent_swings(bars: list[dict[str, Any]]) -> tuple[float, float]:
    if not bars:
        return 0.0, 0.0
    highs = [_f(b.get("high")) for b in bars]
    lows = [_f(b.get("low")) for b in bars]
    swing_highs = _swing_points(bars, "high")
    swing_lows = _swing_points(bars, "low")
    recent_high = swing_highs[-1] if swing_highs else max(highs)
    recent_low = swing_lows[-1] if swing_lows else min(lows)
    return round(recent_high, 4), round(recent_low, 4)


def support_resistance(bars: list[dict[str, Any]]) -> tuple[float, float]:
    if not bars:
        return 0.0, 0.0
    lows = [_f(b.get("low")) for b in bars]
    highs = [_f(b.get("high")) for b in bars]
    swing_lows = _swing_points(bars, "low")
    swing_highs = _swing_points(bars, "high")
    support = sorted(swing_lows[-5:])[len(swing_lows[-5:]) // 2] if swing_lows else min(lows)
    resistance = sorted(swing_highs[-5:])[len(swing_highs[-5:]) // 2] if swing_highs else max(highs)
    return round(support, 4), round(resistance, 4)


def session_name(now: datetime | None = None) -> SessionName:
    label = session_from_timestamp(now or datetime.now(timezone.utc))
    if label in {"Asia", "London", "NY"}:
        return label  # type: ignore[return-value]
    return "NY"


def _pct(numer: float, denom: float) -> float:
    if abs(denom) < 1e-12:
        return 0.0
    return round((numer / denom) * 100.0, 2)


def compute_features(
    bars: list[dict[str, Any]] | None = None,
    *,
    bars_5m: list[dict[str, Any]] | None = None,
    bars_15m: list[dict[str, Any]] | None = None,
    bars_1h: list[dict[str, Any]] | None = None,
    minutes_to_next_news: int | None = None,
    now: datetime | None = None,
    ticker: str | None = None,
) -> dict[str, Any]:
    """Compute every LLM-facing feature from OHLCV bars. Never asks a model to do math."""
    primary = list(bars_5m or bars or bars_15m or bars_1h or [])
    series_5m = list(bars_5m or primary)
    series_15m = list(bars_15m or primary)
    series_1h = list(bars_1h or primary)
    last = _f(primary[-1].get("close")) if primary else 0.0
    support, resistance = support_resistance(primary)
    swing_high, swing_low = recent_swings(primary)
    atr = atr_14(primary)
    vwap = vwap_last(primary) if primary else 0.0
    features = {
        "ticker": (ticker or "").upper() or None,
        "last": round(last, 4),
        "trend_5m": classify_trend(series_5m),
        "trend_15m": classify_trend(series_15m),
        "trend_1h": classify_trend(series_1h),
        "dist_to_support_pct": _pct(support - last, last) if last else 0.0,
        "dist_to_resistance_pct": _pct(resistance - last, last) if last else 0.0,
        "atr_14": atr,
        "atr_pct": _pct(atr, last) if last else 0.0,
        "volume_vs_20bar_avg": volume_vs_20bar_avg(primary),
        "price_vs_vwap_pct": _pct(last - vwap, vwap) if vwap else 0.0,
        "rsi_14": rsi_14(primary),
        "recent_swing_high": swing_high,
        "recent_swing_low": swing_low,
        "support": support,
        "resistance": resistance,
        "vwap": vwap,
        "session": session_name(now),
        "minutes_to_next_news": None if minutes_to_next_news is None else int(minutes_to_next_news),
    }
    features["feature_block"] = format_feature_block(features)
    return features


def format_feature_block(features: dict[str, Any]) -> str:
    """Return a crisp labeled block so the LLM only interprets pre-computed numbers."""
    news = features.get("minutes_to_next_news")
    news_label = "null" if news is None else str(int(news))
    vwap_pct = _f(features.get("price_vs_vwap_pct"))
    support_pct = _f(features.get("dist_to_support_pct"))
    resist_pct = _f(features.get("dist_to_resistance_pct"))
    vol = _f(features.get("volume_vs_20bar_avg"))
    rsi = _f(features.get("rsi_14"))
    atr = _f(features.get("atr_14"))
    swing_high = _f(features.get("recent_swing_high"))
    swing_low = _f(features.get("recent_swing_low"))
    return (
        f"Trend 5m: {features.get('trend_5m') or 'CHOP'}, "
        f"Trend 15m: {features.get('trend_15m') or 'CHOP'}, "
        f"Trend 1h: {features.get('trend_1h') or 'CHOP'}, "
        f"Price vs VWAP: {vwap_pct:+.1f}%, "
        f"Volume: {vol:.1f}x avg, "
        f"RSI(14): {rsi:.1f}, "
        f"Dist to Support: {support_pct:+.1f}%, "
        f"Dist to Resistance: {resist_pct:+.1f}%, "
        f"ATR(14): {atr:.2f}, "
        f"Swing High/Low: {swing_high:.2f} / {swing_low:.2f}, "
        f"Session: {features.get('session') or 'NY'}, "
        f"Minutes to Next News: {news_label}"
    )


def bars_from_any(raw: Iterable[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw or []:
        if hasattr(item, "model_dump"):
            item = item.model_dump(mode="json")
        if not isinstance(item, dict):
            continue
        open_px = _f(item.get("open") if item.get("open") not in (None, "") else item.get("o"))
        high_px = _f(item.get("high") if item.get("high") not in (None, "") else item.get("h"))
        low_px = _f(item.get("low") if item.get("low") not in (None, "") else item.get("l"))
        close_px = _f(item.get("close") if item.get("close") not in (None, "") else item.get("c"))
        if high_px <= 0:
            high_px = max(open_px, close_px)
        if low_px <= 0:
            low_px = min(open_px, close_px)
        high_px = max(high_px, open_px, close_px)
        if low_px > 0:
            low_px = min(low_px, open_px, close_px)
        row = {
            "time": str(item.get("time") or ""),
            "open": open_px,
            "high": high_px,
            "low": low_px,
            "close": close_px,
            "volume": int(_f(item.get("volume") if item.get("volume") not in (None, "") else item.get("v"))),
        }
        if item.get("ts") not in (None, ""):
            try:
                row["ts"] = int(item.get("ts"))
            except (TypeError, ValueError):
                pass
        out.append(row)
    return out
