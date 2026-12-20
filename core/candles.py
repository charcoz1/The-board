"""Timeframe-aware OHLCV bars for the command-room wall chart and 04 CHARTS.

Fetches Alpaca 1Min/5Min/15Min/1Hour bars when keys exist, then Yahoo public
chart intervals, then aggregates finer bars, and finally emits distinct
timeframe-scaled fallback candles so 1m / 5m / 15m / 1h never collapse into
the same series. High/low wicks are preserved end-to-end.
"""

from __future__ import annotations

import hashlib
import logging
import math
import random
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from config import Settings
from core.broker import AlpacaMarketDataClient
from core.live_desks import parse_yahoo_chart

logger = logging.getLogger("trading_desk.candles")

VALID_TIMEFRAMES = ("1m", "5m", "15m", "1h")
TF_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}
YAHOO_INTERVAL = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "60m"}
YAHOO_RANGE = {"1m": "5d", "5m": "5d", "15m": "1mo", "1h": "3mo"}
ALPACA_LABEL = {"1m": "1Min", "5m": "5Min", "15m": "15Min", "1h": "1Hour"}
BAR_LIMIT = {"1m": 78, "5m": 60, "15m": 52, "1h": 48}
YAHOO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
HTTP_TIMEOUT = 5.0
ET = ZoneInfo("America/New_York")
RTH_OPEN = (9, 30)
RTH_CLOSE = (16, 0)


def normalize_timeframe(value: str | None) -> str:
    raw = str(value or "5m").strip().lower().replace(" ", "")
    aliases = {
        "1": "1m",
        "1min": "1m",
        "1minute": "1m",
        "5": "5m",
        "5min": "5m",
        "15": "15m",
        "15min": "15m",
        "60m": "1h",
        "60min": "1h",
        "1hour": "1h",
        "1hr": "1h",
        "60": "1h",
    }
    tf = aliases.get(raw, raw)
    if tf not in VALID_TIMEFRAMES:
        raise ValueError("timeframe must be 1m, 5m, 15m, or 1h")
    return tf


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return default
        return number
    except (TypeError, ValueError):
        return default


def sanitize_bar(bar: dict[str, Any] | None) -> dict[str, Any] | None:
    src = bar or {}
    open_px = _safe_float(src.get("open") if src.get("open") not in (None, "") else src.get("o"))
    close_px = _safe_float(src.get("close") if src.get("close") not in (None, "") else src.get("c"))
    high_raw = src.get("high") if src.get("high") not in (None, "") else src.get("h")
    low_raw = src.get("low") if src.get("low") not in (None, "") else src.get("l")
    high_px = _safe_float(high_raw, default=float("nan"))
    low_px = _safe_float(low_raw, default=float("nan"))
    if open_px <= 0 and close_px <= 0:
        return None
    if open_px <= 0:
        open_px = close_px
    if close_px <= 0:
        close_px = open_px
    if not math.isfinite(high_px) or high_px <= 0:
        high_px = max(open_px, close_px)
    if not math.isfinite(low_px) or low_px <= 0:
        low_px = min(open_px, close_px)
    high_px = max(high_px, open_px, close_px)
    low_px = min(low_px, open_px, close_px)
    ts = src.get("ts")
    try:
        ts_i = int(ts) if ts not in (None, "") else 0
    except (TypeError, ValueError):
        ts_i = 0
    time_label = str(src.get("time") or "")
    if not time_label and ts_i:
        time_label = datetime.fromtimestamp(ts_i, tz=timezone.utc).strftime("%H:%M")
    return {
        "time": time_label,
        "ts": ts_i,
        "open": round(open_px, 4),
        "high": round(high_px, 4),
        "low": round(low_px, 4),
        "close": round(close_px, 4),
        "volume": int(max(0, _safe_float(src.get("volume") if src.get("volume") not in (None, "") else src.get("v")))),
        "o": round(open_px, 4),
        "h": round(high_px, 4),
        "l": round(low_px, 4),
        "c": round(close_px, 4),
        "v": int(max(0, _safe_float(src.get("volume") if src.get("volume") not in (None, "") else src.get("v")))),
    }


def sanitize_bars(raw: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw or []:
        if hasattr(item, "model_dump"):
            item = item.model_dump(mode="json")
        if not isinstance(item, dict):
            continue
        bar = sanitize_bar(item)
        if bar:
            out.append(bar)
    return out


def _bar_ts(bar: dict[str, Any], fallback: int) -> int:
    ts = int(bar.get("ts") or 0)
    return ts if ts > 0 else fallback


def aggregate_bars(bars: list[dict[str, Any]], timeframe: str) -> list[dict[str, Any]]:
    """Roll finer OHLCV bars up into the requested timeframe."""
    tf = normalize_timeframe(timeframe)
    minutes = TF_MINUTES[tf]
    clean = sanitize_bars(bars)
    if not clean:
        return []
    if minutes <= 1:
        return clean
    bucket_sec = minutes * 60
    groups: dict[int, list[dict[str, Any]]] = {}
    order: list[int] = []
    now_ts = int(datetime.now(timezone.utc).timestamp())
    for idx, bar in enumerate(clean):
        ts = _bar_ts(bar, now_ts - (len(clean) - idx) * 60)
        key = ts - (ts % bucket_sec)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(bar)
    out: list[dict[str, Any]] = []
    for key in order:
        chunk = groups[key]
        high_px = max(b["high"] for b in chunk)
        low_px = min(b["low"] for b in chunk)
        out.append(
            sanitize_bar(
                {
                    "time": datetime.fromtimestamp(key, tz=timezone.utc).strftime("%H:%M"),
                    "ts": key,
                    "open": chunk[0]["open"],
                    "high": high_px,
                    "low": low_px,
                    "close": chunk[-1]["close"],
                    "volume": sum(int(b.get("volume") or 0) for b in chunk),
                }
            )
        )
    return [b for b in out if b]


def generate_timeframe_bars(
    symbol: str,
    timeframe: str,
    *,
    last_price: float | None = None,
    count: int | None = None,
) -> list[dict[str, Any]]:
    """Deterministic, timeframe-scaled fallback candles with real wick ranges."""
    tf = normalize_timeframe(timeframe)
    minutes = TF_MINUTES[tf]
    n = int(count or BAR_LIMIT[tf])
    seed_src = f"{symbol.upper()}|{tf}|v17".encode("utf-8")
    seed = int(hashlib.sha256(seed_src).hexdigest()[:12], 16)
    rng = random.Random(seed)
    price = float(last_price) if last_price and last_price > 0 else 80.0 + (sum(ord(c) for c in symbol.upper()) % 90)
    # Larger bars on slower timeframes so 1m / 5m / 15m / 1h visibly differ.
    atr = max(0.18, price * (0.0018 * math.sqrt(minutes) + 0.0012 * minutes / 15.0))
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    aligned = now - timedelta(minutes=now.minute % minutes)
    bars: list[dict[str, Any]] = []
    px = price * (1.0 - 0.004 * math.sqrt(minutes))
    for i in range(n):
        ts_dt = aligned - timedelta(minutes=(n - 1 - i) * minutes)
        ts = int(ts_dt.timestamp())
        drift = math.sin((i + seed % 7) / (3.2 + minutes / 8.0)) * atr * 0.35
        shock = rng.uniform(-atr, atr)
        open_px = px
        close_px = max(0.5, open_px + drift + shock * 0.55)
        wick_up = rng.uniform(atr * 0.18, atr * (0.55 + minutes / 90.0))
        wick_dn = rng.uniform(atr * 0.18, atr * (0.55 + minutes / 90.0))
        high_px = max(open_px, close_px) + wick_up
        low_px = max(0.25, min(open_px, close_px) - wick_dn)
        vol_base = 90_000 + minutes * 18_000
        bars.append(
            sanitize_bar(
                {
                    "time": ts_dt.strftime("%H:%M"),
                    "ts": ts,
                    "open": open_px,
                    "high": high_px,
                    "low": low_px,
                    "close": close_px,
                    "volume": int(vol_base * rng.uniform(0.7, 1.8) * (1.6 if i > n - 5 else 1.0)),
                }
            )
        )
        px = close_px
    # Pin the last close near the requested last price so the wall quote matches.
    if bars and last_price and last_price > 0:
        last = bars[-1]
        shift = float(last_price) - float(last["close"])
        if abs(shift) > 0:
            for bar in bars:
                bar["open"] = round(bar["open"] + shift, 4)
                bar["high"] = round(bar["high"] + shift, 4)
                bar["low"] = round(max(0.25, bar["low"] + shift), 4)
                bar["close"] = round(bar["close"] + shift, 4)
                bar["o"], bar["h"], bar["l"], bar["c"] = bar["open"], bar["high"], bar["low"], bar["close"]
    return [b for b in bars if b]


def _bar_datetime(bar: dict[str, Any]) -> datetime | None:
    ts = int(bar.get("ts") or 0)
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(ET)


def is_regular_session_bar(bar: dict[str, Any], timeframe: str) -> bool:
    """True when the bar belongs to the 9:30 AM–4:00 PM ET cash session."""
    dt = _bar_datetime(bar)
    if dt is None:
        return True
    minutes = dt.hour * 60 + dt.minute
    open_m = RTH_OPEN[0] * 60 + RTH_OPEN[1]
    close_m = RTH_CLOSE[0] * 60 + RTH_CLOSE[1]
    tf = normalize_timeframe(timeframe)
    if tf == "1h":
        # Hour bars stamped at the start of the hour: 10:00–15:00 plus 09:00 if it overlaps the open.
        return 9 * 60 <= minutes < close_m
    return open_m <= minutes < close_m


def reject_outlier_bars(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop zero/bad prints and isolated spikes that would wreck the Y-axis."""
    clean = [b for b in bars if b and b.get("close", 0) > 0 and b.get("high", 0) > 0 and b.get("low", 0) > 0]
    if len(clean) < 4:
        return clean
    closes = sorted(float(b["close"]) for b in clean)
    median = closes[len(closes) // 2]
    ranges = sorted(max(0.0, float(b["high"]) - float(b["low"])) for b in clean)
    median_range = max(ranges[len(ranges) // 2], median * 0.0004, 0.01)
    kept: list[dict[str, Any]] = []
    for bar in clean:
        close_px = float(bar["close"])
        high_px = float(bar["high"])
        low_px = float(bar["low"])
        if median > 0 and (close_px < median * 0.55 or close_px > median * 1.55):
            continue
        if (high_px - low_px) > max(median_range * 8.0, median * 0.08):
            continue
        kept.append(bar)
    return kept or clean


def prefer_regular_session(bars: list[dict[str, Any]], timeframe: str, limit: int) -> list[dict[str, Any]]:
    """Keep regular-session bars with real volume; fall back to the last cash session."""
    clean = reject_outlier_bars(sanitize_bars(bars))
    if not clean:
        return []
    rth = [b for b in clean if is_regular_session_bar(b, timeframe)]
    pool = rth if len(rth) >= min(12, max(4, limit // 3)) else clean
    # Prefer bars that actually traded; drop leftover 1-share extended-hours dust when possible.
    liquid = [b for b in pool if int(b.get("volume") or 0) >= 200]
    if len(liquid) >= min(12, max(4, limit // 3)):
        pool = liquid
    # If the newest bars are a thin after-hours tail, rewind to the last cash session.
    if pool:
        last_dt = _bar_datetime(pool[-1])
        if last_dt is not None and not is_regular_session_bar(pool[-1], timeframe) and rth:
            pool = rth
    return pool[-limit:]


def ensure_visible_wicks(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep genuine OHLC wicks; never invent a high/low inside the body."""
    out: list[dict[str, Any]] = []
    for bar in bars:
        fixed = sanitize_bar(bar)
        if not fixed:
            continue
        high_px = max(fixed["high"], fixed["open"], fixed["close"])
        low_px = min(fixed["low"], fixed["open"], fixed["close"])
        fixed["high"] = round(high_px, 4)
        fixed["low"] = round(low_px, 4)
        fixed["h"] = fixed["high"]
        fixed["l"] = fixed["low"]
        out.append(fixed)
    return out


def series_fingerprint(bars: list[dict[str, Any]]) -> str:
    clean = sanitize_bars(bars)
    payload = "|".join(
        f"{b.get('ts')}:{b['open']}:{b['high']}:{b['low']}:{b['close']}:{b['volume']}" for b in clean
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class CandleService:
    """Fetch or synthesize distinct OHLCV series for each chart timeframe."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.alpaca = AlpacaMarketDataClient(self.settings)
        self._cache: dict[tuple[str, str], dict[str, Any]] = {}

    def _cache_get(self, symbol: str, timeframe: str) -> dict[str, Any] | None:
        row = self._cache.get((symbol, timeframe))
        if not row:
            return None
        age = datetime.now(timezone.utc).timestamp() - float(row.get("_cached_at") or 0)
        if age > 12:
            return None
        return {k: v for k, v in row.items() if k != "_cached_at"}

    def _cache_put(self, symbol: str, timeframe: str, payload: dict[str, Any]) -> dict[str, Any]:
        stored = dict(payload)
        stored["_cached_at"] = datetime.now(timezone.utc).timestamp()
        self._cache[(symbol, timeframe)] = stored
        return payload

    async def get_candles(
        self,
        symbol: str,
        timeframe: str,
        *,
        last_price: float | None = None,
        seed_bars: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        tf = normalize_timeframe(timeframe)
        sym = str(symbol or "NVDA").strip().upper() or "NVDA"
        cached = self._cache_get(sym, tf)
        if cached:
            return cached

        bars: list[dict[str, Any]] = []
        source = "fallback"
        try:
            bars = await self._fetch_alpaca(sym, tf)
            if bars:
                source = "alpaca"
        except Exception as exc:
            logger.debug("Alpaca candles failed for %s %s: %s", sym, tf, exc)
        if not bars:
            try:
                bars = await self._fetch_yahoo(sym, tf)
                if bars:
                    source = "yahoo"
            except Exception as exc:
                logger.debug("Yahoo candles failed for %s %s: %s", sym, tf, exc)
        if not bars and seed_bars:
            aggregated = aggregate_bars(seed_bars, tf) if tf != "1m" else sanitize_bars(seed_bars)
            if aggregated:
                bars = aggregated[-BAR_LIMIT[tf] :]
                source = "aggregated"
        if not bars:
            bars = generate_timeframe_bars(sym, tf, last_price=last_price)
            source = "fallback"

        bars = ensure_visible_wicks(prefer_regular_session(bars, tf, BAR_LIMIT[tf]))
        payload = {
            "symbol": sym,
            "timeframe": tf,
            "interval": ALPACA_LABEL[tf],
            "minutes": TF_MINUTES[tf],
            "source": source,
            "count": len(bars),
            "bars": bars,
            "fingerprint": series_fingerprint(bars),
        }
        return self._cache_put(sym, tf, payload)

    async def _fetch_alpaca(self, symbol: str, timeframe: str) -> list[dict[str, Any]]:
        if not self.alpaca.is_available or not symbol.replace(".", "").isalpha():
            return []
        minutes = TF_MINUTES[timeframe]
        raw = await _to_thread(self.alpaca.fetch_recent_bars, symbol, max(BAR_LIMIT[timeframe] * 4, 120), minutes)
        bars = sanitize_bars(raw)
        return bars

    async def _fetch_yahoo(self, symbol: str, timeframe: str) -> list[dict[str, Any]]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        headers = {"User-Agent": YAHOO_UA, "Accept": "application/json"}
        params = {
            "interval": YAHOO_INTERVAL[timeframe],
            "range": YAHOO_RANGE[timeframe],
            "includePrePost": "false",
        }
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=headers, follow_redirects=True) as client:
            resp = await client.get(url, params=params)
            if resp.status_code != 200:
                return []
            parsed = parse_yahoo_chart(resp.json(), limit=max(BAR_LIMIT[timeframe] * 4, 160))
            return sanitize_bars(parsed)


async def _to_thread(func, *args):
    import asyncio

    return await asyncio.to_thread(func, *args)
