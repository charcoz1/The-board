"""Verified live price fetchers with explicit timestamps and offline/stale flags.

Never silently presents mock/demo numbers as live market prices.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger("trading_desk.live_prices")

YAHOO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HTTP_TIMEOUT = 6.0
ET = ZoneInfo("America/New_York")
CRYPTO_SYMBOLS = {"BTC-USD", "BTC", "ETH-USD", "ETH", "XBTUSD"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_et(when: datetime | None = None) -> str:
    dt = when or utc_now()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(ET)
    hour = local.strftime("%I").lstrip("0") or "12"
    return f"{hour}:{local.strftime('%M:%S %p')} ET"


def market_session_label(when: datetime | None = None) -> str:
    dt = (when or utc_now()).astimezone(ET)
    if dt.weekday() >= 5:
        return "CLOSED"
    minutes = dt.hour * 60 + dt.minute
    if 4 * 60 <= minutes < 9 * 60 + 30:
        return "PRE-MARKET"
    if 9 * 60 + 30 <= minutes < 16 * 60:
        return "OPEN"
    if 16 * 60 <= minutes < 20 * 60:
        return "AFTER HOURS"
    return "CLOSED"


def offline_quote(symbol: str, reason: str = "live fetch failed") -> dict[str, Any]:
    return {
        "symbol": symbol,
        "price": None,
        "change_pct": None,
        "source": "offline",
        "source_badge": "OFFLINE / STALE",
        "price_timestamp": format_et(),
        "price_timestamp_iso": utc_now().isoformat(),
        "live": False,
        "stale": True,
        "notes": reason,
        "bars": [],
    }


def _bars_from_coinbase(rows: list[Any]) -> list[dict[str, Any]]:
    bars = []
    for row in rows or []:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        ts, low, high, open_, close, volume = row[:6]
        bars.append(
            {
                "time": datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%H:%M"),
                "open": float(open_),
                "high": float(high),
                "low": float(low),
                "close": float(close),
                "volume": int(float(volume or 0)),
            }
        )
    bars.sort(key=lambda b: b["time"])
    return bars[-60:]


def _bars_from_kraken(payload: dict[str, Any]) -> list[dict[str, Any]]:
    result = payload.get("result") or {}
    rows = []
    for key, value in result.items():
        if key == "last":
            continue
        if isinstance(value, list):
            rows = value
            break
    bars = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            continue
        bars.append(
            {
                "time": datetime.fromtimestamp(int(row[0]), tz=timezone.utc).strftime("%H:%M"),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": int(float(row[6] or 0)),
            }
        )
    return bars[-60:]


def _bars_from_yahoo(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], float | None, str | None]:
    result = ((payload.get("chart") or {}).get("result") or [None])[0]
    if not result:
        return [], None, None
    meta = result.get("meta") or {}
    price = meta.get("regularMarketPrice") or meta.get("postMarketPrice")
    ts = meta.get("regularMarketTime")
    iso = datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat() if ts else None
    timestamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    bars = []
    for i, stamp in enumerate(timestamps):
        o = (quote.get("open") or [None])[i] if i < len(quote.get("open") or []) else None
        h = (quote.get("high") or [None])[i] if i < len(quote.get("high") or []) else None
        l = (quote.get("low") or [None])[i] if i < len(quote.get("low") or []) else None
        c = (quote.get("close") or [None])[i] if i < len(quote.get("close") or []) else None
        v = (quote.get("volume") or [0])[i] if i < len(quote.get("volume") or []) else 0
        if None in (o, h, l, c):
            continue
        bars.append(
            {
                "time": datetime.fromtimestamp(int(stamp), tz=timezone.utc).strftime("%H:%M"),
                "open": round(float(o), 4),
                "high": round(float(h), 4),
                "low": round(float(l), 4),
                "close": round(float(c), 4),
                "volume": int(v or 0),
            }
        )
    last = float(price) if price else (bars[-1]["close"] if bars else None)
    return bars[-60:], last, iso


async def fetch_btc_quote(client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    own = client is None
    client = client or httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True)
    headers = {"User-Agent": YAHOO_UA, "Accept": "application/json"}
    try:
        try:
            ticker = await client.get("https://api.exchange.coinbase.com/products/BTC-USD/ticker", headers=headers)
            candles = await client.get(
                "https://api.exchange.coinbase.com/products/BTC-USD/candles",
                params={"granularity": 60},
                headers=headers,
            )
            if ticker.status_code == 200:
                payload = ticker.json()
                price = float(payload.get("price") or 0.0)
                bars = _bars_from_coinbase(candles.json() if candles.status_code == 200 else [])
                stamp = payload.get("time")
                when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")) if stamp else utc_now()
                if price > 0:
                    return {
                        "symbol": "BTC-USD",
                        "price": round(price, 2),
                        "change_pct": _change_from_bars(bars),
                        "source": "coinbase",
                        "source_badge": "COINBASE LIVE",
                        "price_timestamp": format_et(when),
                        "price_timestamp_iso": when.isoformat(),
                        "live": True,
                        "stale": False,
                        "bars": bars,
                    }
        except Exception as exc:
            logger.debug("Coinbase BTC fetch failed: %s", exc)
        try:
            kraken = await client.get("https://api.kraken.com/0/public/OHLC", params={"pair": "XBTUSD", "interval": 1}, headers=headers)
            tick = await client.get("https://api.kraken.com/0/public/Ticker", params={"pair": "XBTUSD"}, headers=headers)
            if tick.status_code == 200:
                result = (tick.json().get("result") or {})
                row = next(iter(result.values()), {}) if result else {}
                price = float(((row.get("c") or ["0"])[0]) or 0.0)
                bars = _bars_from_kraken(kraken.json() if kraken.status_code == 200 else {})
                if price > 0:
                    when = utc_now()
                    return {
                        "symbol": "BTC-USD",
                        "price": round(price, 2),
                        "change_pct": _change_from_bars(bars),
                        "source": "kraken",
                        "source_badge": "KRAKEN LIVE",
                        "price_timestamp": format_et(when),
                        "price_timestamp_iso": when.isoformat(),
                        "live": True,
                        "stale": False,
                        "bars": bars,
                    }
        except Exception as exc:
            logger.debug("Kraken BTC fetch failed: %s", exc)
        yahoo = await fetch_yahoo_quote(client, "BTC-USD", interval="1m", range_="1d")
        if yahoo.get("live"):
            return yahoo
        return offline_quote("BTC-USD", "Coinbase, Kraken, and Yahoo BTC feeds failed")
    finally:
        if own:
            await client.aclose()


def _change_from_bars(bars: list[dict[str, Any]]) -> float:
    if len(bars) < 2:
        return 0.0
    first = float(bars[0].get("open") or bars[0].get("close") or 0.0)
    last = float(bars[-1].get("close") or 0.0)
    if not first:
        return 0.0
    return round((last - first) / first * 100.0, 2)


async def fetch_yahoo_quote(
    client: httpx.AsyncClient,
    symbol: str,
    interval: str = "15m",
    range_: str = "5d",
) -> dict[str, Any]:
    try:
        resp = await client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={"interval": interval, "range": range_, "includePrePost": "true"},
            headers={"User-Agent": YAHOO_UA, "Accept": "application/json"},
        )
        if resp.status_code != 200:
            return offline_quote(symbol, f"Yahoo HTTP {resp.status_code}")
        bars, price, iso = _bars_from_yahoo(resp.json())
        if not price:
            return offline_quote(symbol, "Yahoo returned no price")
        when = datetime.fromisoformat(iso) if iso else utc_now()
        age = (utc_now() - when).total_seconds()
        stale = age > 15 * 60 and symbol.upper() not in CRYPTO_SYMBOLS
        return {
            "symbol": symbol,
            "price": round(float(price), 4),
            "change_pct": _change_from_bars(bars),
            "source": "yahoo",
            "source_badge": "YAHOO LIVE" if not stale else "OFFLINE / STALE",
            "price_timestamp": format_et(when),
            "price_timestamp_iso": when.isoformat(),
            "live": not stale,
            "stale": stale,
            "bars": bars,
        }
    except Exception as exc:
        logger.debug("Yahoo quote failed for %s: %s", symbol, exc)
        return offline_quote(symbol, str(exc))


async def fetch_stooq_quote(client: httpx.AsyncClient, symbol: str) -> dict[str, Any]:
    try:
        resp = await client.get(
            "https://stooq.com/q/d/l/",
            params={"s": f"{symbol.lower()}.us", "i": "d"},
            headers={"User-Agent": YAHOO_UA},
        )
        if resp.status_code != 200 or "Date,Open" not in resp.text[:80]:
            return offline_quote(symbol, "Stooq unavailable")
        lines = [ln.strip() for ln in resp.text.splitlines() if ln.strip()]
        bars = []
        for line in lines[1:]:
            parts = line.split(",")
            if len(parts) < 6:
                continue
            bars.append(
                {
                    "time": parts[0],
                    "open": float(parts[1]),
                    "high": float(parts[2]),
                    "low": float(parts[3]),
                    "close": float(parts[4]),
                    "volume": int(float(parts[5])),
                }
            )
        if not bars:
            return offline_quote(symbol, "Stooq empty")
        last = bars[-1]
        when = utc_now()
        return {
            "symbol": symbol,
            "price": round(float(last["close"]), 4),
            "change_pct": _change_from_bars(bars[-5:]),
            "source": "stooq",
            "source_badge": "STOOQ DELAYED",
            "price_timestamp": format_et(when),
            "price_timestamp_iso": when.isoformat(),
            "live": True,
            "stale": False,
            "bars": bars[-60:],
        }
    except Exception as exc:
        return offline_quote(symbol, str(exc))


async def fetch_symbol_quote(symbol: str, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    symbol = str(symbol or "").upper()
    own = client is None
    client = client or httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True)
    try:
        if symbol in CRYPTO_SYMBOLS or symbol.endswith("-USD"):
            if symbol in {"BTC", "XBTUSD"}:
                symbol = "BTC-USD"
            return await fetch_btc_quote(client)
        yahoo_symbol = {"NQ": "NQ=F", "GOLD": "GC=F"}.get(symbol, symbol)
        quote = await fetch_yahoo_quote(client, yahoo_symbol)
        if quote.get("live") or quote.get("price"):
            quote["symbol"] = symbol if symbol == yahoo_symbol else quote["symbol"]
            return quote
        if yahoo_symbol in {"NQ=F", "GC=F"}:
            fallback = "QQQ" if yahoo_symbol == "NQ=F" else "GLD"
            quote = await fetch_yahoo_quote(client, fallback)
            if quote.get("price"):
                return quote
        stooq = await fetch_stooq_quote(client, symbol.replace("=F", ""))
        if stooq.get("price"):
            return stooq
        return offline_quote(symbol)
    finally:
        if own:
            await client.aclose()
