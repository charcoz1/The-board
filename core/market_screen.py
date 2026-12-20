"""Real-data market snapshot service for the pixel-art trading floor screens.

Fetches live/recent OHLCV bars and watchlist quotes from Alpaca when keys exist,
then Yahoo Finance public chart/spark endpoints, then Stooq, and finally clearly
flagged demo candles. Startup and tests never crash if every remote source fails.
"""

from __future__ import annotations

import logging
import math
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import httpx

from config import Settings
from core.broker import AlpacaMarketDataClient
from core.demo_feed import DEMO_SCENARIOS, DemoMarketFeed
from core.live_prices import format_et, utc_now
from models.schemas import CandleBar

logger = logging.getLogger("trading_desk.market_screen")

YAHOO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DEFAULT_ACTIVE = "NVDA"
BAR_LIMIT = 40
TAPE_EXTRAS = ("QQQ", "SPY")
HTTP_TIMEOUT = 6.0


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return default
        return number
    except (TypeError, ValueError):
        return default


def _bars_to_dicts(bars: list[CandleBar]) -> list[dict[str, Any]]:
    return [b.model_dump(mode="json") for b in bars]


def _rvol_from_bars(bars: list[CandleBar]) -> float:
    if len(bars) < 4:
        return 1.0
    vols = [max(1, int(b.volume)) for b in bars]
    recent = sum(vols[-3:]) / 3.0
    baseline = sum(vols[:-3]) / max(1, len(vols) - 3)
    if baseline <= 0:
        return 1.0
    return round(max(0.1, recent / baseline), 2)


def _atr_from_bars(bars: list[CandleBar]) -> float:
    if len(bars) < 2:
        return 1.0
    ranges = [max(0.01, float(b.high) - float(b.low)) for b in bars[-14:]]
    return round(sum(ranges) / len(ranges), 2)


def _change_from_bars(bars: list[CandleBar], prev_close: float | None = None) -> tuple[float, float]:
    if not bars:
        return 0.0, 0.0
    price = float(bars[-1].close)
    base = float(prev_close) if prev_close else float(bars[0].open)
    change = ((price - base) / base * 100.0) if base else 0.0
    return round(price, 2), round(change, 2)


class MarketScreenService:
    """Cached watchlist quotes + active-symbol candles for every trading-floor monitor."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.alpaca = AlpacaMarketDataClient(self.settings)
        self._demo = DemoMarketFeed()
        self.active_symbol = DEFAULT_ACTIVE
        self.user_locked_symbol = False
        self._snapshot: dict[str, Any] = self._seed_snapshot()
        self._last_refresh_ok = False

    def watchlist(self) -> list[str]:
        symbols = list(self.settings.watchlist_symbols)
        for extra in TAPE_EXTRAS:
            if extra not in symbols:
                symbols.append(extra)
        if DEFAULT_ACTIVE not in symbols:
            symbols.insert(0, DEFAULT_ACTIVE)
        return symbols

    def set_active_symbol(self, symbol: str | None, lock: bool = False) -> str:
        cleaned = (symbol or DEFAULT_ACTIVE).strip().upper()
        if not cleaned:
            cleaned = DEFAULT_ACTIVE
        self.active_symbol = cleaned
        if lock:
            self.user_locked_symbol = True
        self._snapshot["active_symbol"] = cleaned
        return cleaned

    def maybe_follow_pipeline(self, symbol: str | None) -> None:
        if self.user_locked_symbol:
            return
        if symbol:
            self.set_active_symbol(symbol, lock=False)

    def get_snapshot(self) -> dict[str, Any]:
        return dict(self._snapshot)

    def _seed_snapshot(self) -> dict[str, Any]:
        """Always-available flagged fallback so screens are never blank."""
        tickers: list[dict[str, Any]] = []
        bars_by_symbol: dict[str, list[dict[str, Any]]] = {}
        scenario_by_sym = {str(s["symbol"]): s for s in DEMO_SCENARIOS}
        for symbol in self.watchlist():
            raw = scenario_by_sym.get(symbol)
            price = float(raw["base_price"]) if raw else 100.0 + (sum(ord(c) for c in symbol) % 80)
            change = float(raw["change_pct"]) if raw else 0.4
            atr = float(raw["atr"]) if raw else 2.0
            bars = self._demo.generate_candles(price, atr, change, count=BAR_LIMIT)
            bars_by_symbol[symbol] = _bars_to_dicts(bars)
            last_price, last_chg = _change_from_bars(bars)
            tickers.append(
                {
                    "symbol": symbol,
                    "price": last_price,
                    "change_pct": last_chg if raw else change,
                    "prev_close": round(price / (1.0 + change / 100.0), 2),
                    "volume": int(bars[-1].volume) if bars else 0,
                    "rvol": float(raw["rvol"]) if raw else _rvol_from_bars(bars),
                    "source": "demo",
                    "source_badge": "OFFLINE / STALE",
                    "price_timestamp": format_et(),
                    "live": False,
                    "stale": True,
                }
            )
        active = self.active_symbol if self.active_symbol in bars_by_symbol else DEFAULT_ACTIVE
        return {
            "source": "demo",
            "source_label": "OFFLINE / STALE",
            "real_data": False,
            "price_timestamp": format_et(),
            "interval": "15Min",
            "active_symbol": active,
            "updated_at": _utc_now_iso(),
            "tickers": tickers,
            "bars": bars_by_symbol,
            "active_bars": bars_by_symbol.get(active, []),
            "headlines": [],
            "notes": "Seeded fallback candles until a live market-data source responds.",
        }

    async def refresh(self, preferred_symbol: str | None = None) -> dict[str, Any]:
        if preferred_symbol and not self.user_locked_symbol:
            self.set_active_symbol(preferred_symbol, lock=False)
        symbols = self.watchlist()
        active = self.active_symbol or DEFAULT_ACTIVE
        if active not in symbols:
            symbols = [active] + symbols

        snapshot = None
        try:
            snapshot = await self._refresh_alpaca(symbols, active)
        except Exception as exc:
            logger.debug("Alpaca market screen refresh failed: %s", exc)
        if snapshot is None:
            try:
                snapshot = await self._refresh_yahoo(symbols, active)
            except Exception as exc:
                logger.debug("Yahoo market screen refresh failed: %s", exc)
        if snapshot is None:
            try:
                snapshot = await self._refresh_stooq(symbols, active)
            except Exception as exc:
                logger.debug("Stooq market screen refresh failed: %s", exc)
        if snapshot is None:
            snapshot = self._seed_snapshot()
            snapshot["notes"] = "All live market-data sources failed; showing flagged demo candles."

        try:
            snapshot["headlines"] = await self._fetch_headlines(active)
        except Exception as exc:
            logger.debug("Headline fetch failed for %s: %s", active, exc)
            snapshot.setdefault("headlines", [])

        snapshot["active_symbol"] = active
        snapshot["updated_at"] = _utc_now_iso()
        snapshot["active_bars"] = list((snapshot.get("bars") or {}).get(active) or snapshot.get("active_bars") or [])
        self._snapshot = snapshot
        self._last_refresh_ok = bool(snapshot.get("real_data"))
        return self.get_snapshot()

    async def ensure_symbol_bars(self, symbol: str) -> dict[str, Any]:
        symbol = self.set_active_symbol(symbol, lock=True)
        bars = (self._snapshot.get("bars") or {}).get(symbol)
        if bars and self._snapshot.get("real_data"):
            self._snapshot["active_symbol"] = symbol
            self._snapshot["active_bars"] = bars
            return self.get_snapshot()
        return await self.refresh()

    async def _refresh_alpaca(self, symbols: list[str], active: str) -> dict[str, Any] | None:
        if not self.alpaca.is_available:
            return None
        snaps = await _to_thread(self.alpaca.fetch_snapshots, symbols)
        active_bars = await _to_thread(self.alpaca.fetch_recent_bars, active, BAR_LIMIT, 15)
        if not snaps and not active_bars:
            return None

        bars_by_symbol: dict[str, list[dict[str, Any]]] = dict(self._snapshot.get("bars") or {})
        if active_bars:
            bars_by_symbol[active] = _bars_to_dicts(active_bars)

        # Fill watchlist charts so every desk monitor has real candles.
        for symbol in symbols[:12]:
            if symbol == active:
                continue
            extra = await _to_thread(self.alpaca.fetch_recent_bars, symbol, BAR_LIMIT, 15)
            if extra:
                bars_by_symbol[symbol] = _bars_to_dicts(extra)

        tickers = []
        for symbol in symbols:
            snap = snaps.get(symbol) or {}
            bars = [CandleBar(**b) for b in bars_by_symbol.get(symbol, [])]
            price = _safe_float(snap.get("price"))
            change = _safe_float(snap.get("change_pct"))
            prev = _safe_float(snap.get("prev_close"))
            if (not price) and bars:
                price, change = _change_from_bars(bars, prev or None)
            if not price:
                continue
            tickers.append(
                {
                    "symbol": symbol,
                    "price": round(price, 2),
                    "change_pct": round(change, 2),
                    "prev_close": round(prev or price, 2),
                    "volume": int(_safe_float(snap.get("volume"))),
                    "rvol": _rvol_from_bars(bars) if bars else 1.0,
                    "source": "alpaca",
                    "source_badge": "ALPACA LIVE",
                    "price_timestamp": format_et(utc_now()),
                    "live": True,
                    "stale": False,
                }
            )
        if not tickers:
            return None
        if active not in bars_by_symbol and active_bars:
            bars_by_symbol[active] = _bars_to_dicts(active_bars)
        return {
            "source": "alpaca",
            "source_label": "REAL DATA",
            "real_data": True,
            "interval": "15Min",
            "active_symbol": active,
            "tickers": tickers,
            "bars": bars_by_symbol,
            "active_bars": bars_by_symbol.get(active, []),
            "headlines": [],
            "notes": "Alpaca market data",
        }

    async def _refresh_yahoo(self, symbols: list[str], active: str) -> dict[str, Any] | None:
        headers = {"User-Agent": YAHOO_UA, "Accept": "application/json"}
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=headers, follow_redirects=True) as client:
            spark = await self._yahoo_spark(client, symbols)
            chart_symbols = [active] + [s for s in symbols if s != active][:11]
            bars_by_symbol: dict[str, list[dict[str, Any]]] = dict(self._snapshot.get("bars") or {})
            for symbol in chart_symbols:
                bars = await self._yahoo_chart_bars(client, symbol)
                if bars:
                    bars_by_symbol[symbol] = _bars_to_dicts(bars)

        if not spark and active not in bars_by_symbol:
            return None

        tickers = []
        for symbol in symbols:
            quote = spark.get(symbol) or {}
            bars = [CandleBar(**b) for b in bars_by_symbol.get(symbol, [])]
            price = _safe_float(quote.get("price"))
            change = _safe_float(quote.get("change_pct"))
            prev = _safe_float(quote.get("prev_close"))
            if (not price) and bars:
                price, change = _change_from_bars(bars, prev or None)
            if not price:
                continue
            tickers.append(
                {
                    "symbol": symbol,
                    "price": round(price, 2),
                    "change_pct": round(change, 2),
                    "prev_close": round(prev or price, 2),
                    "volume": int(bars[-1].volume) if bars else 0,
                    "rvol": _rvol_from_bars(bars) if bars else 1.0,
                    "source": "yahoo",
                    "source_badge": "YAHOO LIVE",
                    "price_timestamp": format_et(utc_now()),
                    "live": True,
                    "stale": False,
                }
            )
        if not tickers:
            return None
        # Top volume mover fallback if active has no bars.
        if not bars_by_symbol.get(active):
            mover = max(tickers, key=lambda t: abs(float(t.get("change_pct") or 0.0)))
            active = str(mover["symbol"])
        return {
            "source": "yahoo",
            "source_label": "REAL DATA",
            "real_data": True,
            "interval": "15Min",
            "active_symbol": active,
            "tickers": tickers,
            "bars": bars_by_symbol,
            "active_bars": bars_by_symbol.get(active, []),
            "headlines": [],
            "notes": "Yahoo Finance public chart/spark data",
        }

    async def _yahoo_spark(self, client: httpx.AsyncClient, symbols: list[str]) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        # Spark accepts comma-separated symbols; chunk to keep URLs small.
        for i in range(0, len(symbols), 12):
            chunk = symbols[i : i + 12]
            url = "https://query1.finance.yahoo.com/v8/finance/spark"
            resp = await client.get(url, params={"symbols": ",".join(chunk), "range": "1d", "interval": "15m"})
            if resp.status_code != 200:
                continue
            payload = resp.json()
            if not isinstance(payload, dict):
                continue
            for symbol in chunk:
                row = payload.get(symbol) or {}
                price = _safe_float(row.get("fulldayPrice"))
                closes = row.get("close") or []
                if not price and closes:
                    price = _safe_float(closes[-1])
                prev = _safe_float(row.get("previousClose") or row.get("chartPreviousClose"))
                change = _safe_float(row.get("fulldayChangePercent"))
                if not change and price and prev:
                    change = (price - prev) / prev * 100.0
                if price:
                    out[symbol] = {
                        "price": round(price, 2),
                        "prev_close": round(prev or price, 2),
                        "change_pct": round(change, 2),
                    }
        return out

    async def _yahoo_chart_bars(self, client: httpx.AsyncClient, symbol: str) -> list[CandleBar]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        resp = await client.get(url, params={"interval": "15m", "range": "5d", "includePrePost": "false"})
        if resp.status_code != 200:
            return []
        payload = resp.json()
        result = ((payload.get("chart") or {}).get("result") or [None])[0]
        if not result:
            return []
        timestamps = result.get("timestamp") or []
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        opens = quote.get("open") or []
        highs = quote.get("high") or []
        lows = quote.get("low") or []
        closes = quote.get("close") or []
        volumes = quote.get("volume") or []
        bars: list[CandleBar] = []
        for i, ts in enumerate(timestamps):
            o = opens[i] if i < len(opens) else None
            h = highs[i] if i < len(highs) else None
            l = lows[i] if i < len(lows) else None
            c = closes[i] if i < len(closes) else None
            v = volumes[i] if i < len(volumes) else 0
            if None in (o, h, l, c):
                continue
            bars.append(
                CandleBar(
                    time=datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%H:%M"),
                    open=round(float(o), 2),
                    high=round(float(h), 2),
                    low=round(float(l), 2),
                    close=round(float(c), 2),
                    volume=int(v or 0),
                )
            )
        return bars[-BAR_LIMIT:]

    async def _refresh_stooq(self, symbols: list[str], active: str) -> dict[str, Any] | None:
        headers = {"User-Agent": YAHOO_UA}
        bars_by_symbol: dict[str, list[dict[str, Any]]] = {}
        tickers: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=headers, follow_redirects=True) as client:
            for symbol in [active] + [s for s in symbols if s != active][:7]:
                bars = await self._stooq_daily_bars(client, symbol)
                if bars:
                    bars_by_symbol[symbol] = _bars_to_dicts(bars)
                    price, change = _change_from_bars(bars)
                    tickers.append(
                        {
                            "symbol": symbol,
                            "price": price,
                            "change_pct": change,
                            "prev_close": round(float(bars[0].open), 2),
                            "volume": int(bars[-1].volume),
                            "rvol": _rvol_from_bars(bars),
                            "source": "stooq",
                            "source_badge": "STOOQ DELAYED",
                            "price_timestamp": format_et(utc_now()),
                            "live": True,
                            "stale": False,
                        }
                    )
        if not tickers:
            return None
        return {
            "source": "stooq",
            "source_label": "REAL DATA",
            "real_data": True,
            "interval": "1Day",
            "active_symbol": active if active in bars_by_symbol else tickers[0]["symbol"],
            "tickers": tickers,
            "bars": bars_by_symbol,
            "active_bars": bars_by_symbol.get(active) or bars_by_symbol.get(tickers[0]["symbol"], []),
            "headlines": [],
            "notes": "Stooq public daily candles",
        }

    async def _stooq_daily_bars(self, client: httpx.AsyncClient, symbol: str) -> list[CandleBar]:
        url = "https://stooq.com/q/d/l/"
        resp = await client.get(url, params={"s": f"{symbol.lower()}.us", "i": "d"})
        if resp.status_code != 200 or "Date,Open" not in resp.text[:80]:
            return []
        lines = [ln.strip() for ln in resp.text.splitlines() if ln.strip()]
        bars: list[CandleBar] = []
        for line in lines[1:]:
            parts = line.split(",")
            if len(parts) < 6:
                continue
            try:
                bars.append(
                    CandleBar(
                        time=parts[0][5:],
                        open=round(float(parts[1]), 2),
                        high=round(float(parts[2]), 2),
                        low=round(float(parts[3]), 2),
                        close=round(float(parts[4]), 2),
                        volume=int(float(parts[5])),
                    )
                )
            except ValueError:
                continue
        return bars[-BAR_LIMIT:]

    async def _fetch_headlines(self, symbol: str) -> list[str]:
        headers = {"User-Agent": YAHOO_UA}
        url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={symbol}&region=US&lang=en-US"
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=headers, follow_redirects=True) as client:
            resp = await client.get(url)
        if resp.status_code != 200:
            return []
        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError:
            return []
        headlines: list[str] = []
        for item in root.findall(".//item")[:6]:
            title = (item.findtext("title") or "").strip()
            if title:
                headlines.append(title)
        return headlines


async def _to_thread(fn, *args):
    import asyncio

    return await asyncio.to_thread(fn, *args)


def build_desk_telemetry(snapshot: dict[str, Any], bus_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Bind each specialist desk to real symbols, bars, and pipeline/learning telemetry."""
    bus_state = bus_state or {}
    tickers = list(snapshot.get("tickers") or [])
    bars_map = snapshot.get("bars") or {}
    active = str(snapshot.get("active_symbol") or DEFAULT_ACTIVE)
    pipeline = bus_state.get("active_pipeline") or {}
    agents = bus_state.get("agents") or {}
    learning = bus_state.get("learning_summary") or {}
    account = bus_state.get("account") or {}
    decisions = bus_state.get("decisions") or []
    volume_feed = bus_state.get("volume_feed") or []

    def ticker_row(symbol: str) -> dict[str, Any]:
        for row in tickers:
            if str(row.get("symbol")) == symbol:
                return row
        return {"symbol": symbol, "price": 0.0, "change_pct": 0.0, "rvol": 1.0}

    scan_sym = (
        (agents.get("volume_scanner") or {}).get("active_symbol")
        or (volume_feed[0].get("symbol") if volume_feed else None)
        or active
    )
    news_sym = (agents.get("news_catalyst") or {}).get("active_symbol") or pipeline.get("symbol") or active
    size_sym = (agents.get("tactician") or {}).get("active_symbol") or pipeline.get("symbol") or active
    chief_sym = (agents.get("skeptic") or {}).get("active_symbol") or pipeline.get("symbol") or active
    brain_sym = active

    scan_bars = bars_map.get(scan_sym) or snapshot.get("active_bars") or []
    news_bars = bars_map.get(news_sym) or snapshot.get("active_bars") or []
    size_bars = bars_map.get(size_sym) or snapshot.get("active_bars") or []
    active_bars = bars_map.get(active) or snapshot.get("active_bars") or []

    anomaly = pipeline.get("anomaly") or (volume_feed[0] if volume_feed else {}) or {}
    catalyst = pipeline.get("catalyst") or {}
    plan = pipeline.get("plan") or {}
    verdict = pipeline.get("verdict") or {}
    last_decision = decisions[0] if decisions else {}

    equity = _safe_float(account.get("equity"), 100_000.0)
    scan_row = ticker_row(str(scan_sym))
    news_row = ticker_row(str(news_sym))
    size_row = ticker_row(str(size_sym))
    active_row = ticker_row(active)

    headlines = list(catalyst.get("top_headlines") or snapshot.get("headlines") or [])
    sentiment = _safe_float(catalyst.get("sentiment_score"), 0.0)
    if not sentiment:
        sentiment = max(-1.0, min(1.0, _safe_float(news_row.get("change_pct")) / 8.0))

    size_bars_models = [CandleBar(**b) if isinstance(b, dict) else b for b in size_bars]
    atr = _safe_float(anomaly.get("atr_14"), _atr_from_bars(size_bars_models) if size_bars_models else 1.0)
    entry = _safe_float(plan.get("entry_price"), _safe_float(size_row.get("price"), _safe_float(active_row.get("price"))))
    stop = _safe_float(plan.get("stop_loss"), round(entry - atr, 2) if entry else 0.0)
    take = _safe_float(plan.get("take_profit"), round(entry + atr * 2.0, 2) if entry else 0.0)
    risk_per_share = abs(entry - stop) if entry and stop else atr
    dollar_risk = round(equity * 0.01, 2)
    shares = int(plan.get("position_size") or (dollar_risk / risk_per_share if risk_per_share else 0))
    rr = _safe_float(plan.get("risk_reward_ratio"), (abs(take - entry) / risk_per_share) if risk_per_share else 0.0)

    top_tickers = learning.get("top_tickers") or []
    win_rate = _safe_float(learning.get("rolling_win_rate_pct"), _safe_float((bus_state.get("stats") or {}).get("win_rate_pct")))

    return {
        "scan": {
            "role": "SCAN",
            "symbol": scan_sym,
            "price": scan_row.get("price"),
            "change_pct": scan_row.get("change_pct"),
            "rvol": _safe_float(anomaly.get("relative_volume"), _safe_float(scan_row.get("rvol"), 1.0)),
            "flow": anomaly.get("order_flow_bias") or "NEUTRAL",
            "bars": scan_bars,
            "summary": (agents.get("volume_scanner") or {}).get("last_summary")
            or f"{scan_sym} RVOL {scan_row.get('rvol', 1.0)}x",
        },
        "news": {
            "role": "NEWS",
            "symbol": news_sym,
            "price": news_row.get("price"),
            "change_pct": news_row.get("change_pct"),
            "sentiment": sentiment,
            "headlines": headlines[:4],
            "verified": bool(catalyst.get("is_verified_catalyst")),
            "bars": news_bars,
            "summary": (agents.get("news_catalyst") or {}).get("last_summary")
            or (headlines[0] if headlines else f"Watching {news_sym} headlines"),
        },
        "size": {
            "role": "SIZE",
            "symbol": size_sym,
            "price": size_row.get("price"),
            "entry": entry,
            "stop_loss": stop,
            "take_profit": take,
            "atr": atr,
            "risk_pct": 1.0,
            "dollar_risk": dollar_risk,
            "shares": shares,
            "risk_reward": round(rr, 2),
            "bars": size_bars,
            "summary": (agents.get("tactician") or {}).get("last_summary")
            or f"1% risk ${dollar_risk:.0f} · {shares} sh · R:R {rr:.2f}",
        },
        "brain": {
            "role": "BRAIN",
            "symbol": brain_sym,
            "price": ticker_row(str(brain_sym)).get("price"),
            "change_pct": ticker_row(str(brain_sym)).get("change_pct"),
            "regime": learning.get("market_regime") or "QUIET",
            "win_rate_pct": win_rate,
            "lessons": list(learning.get("recent_lessons") or [])[:4],
            "top_tickers": top_tickers,
            "adaptation_score": int(learning.get("adaptation_score") or 0),
            "bars": bars_map.get(brain_sym) or snapshot.get("active_bars") or [],
            "summary": f"Regime {learning.get('market_regime') or 'QUIET'} · win {win_rate:.1f}%",
        },
        "chief": {
            "role": "CHIEF",
            "symbol": chief_sym,
            "command": verdict.get("command") or (last_decision.get("verdict") or {}).get("command"),
            "confidence": verdict.get("confidence") or (last_decision.get("verdict") or {}).get("confidence"),
            "reasoning": verdict.get("reasoning")
            or (last_decision.get("verdict") or {}).get("reasoning")
            or (agents.get("skeptic") or {}).get("last_summary"),
            "summary": (agents.get("skeptic") or {}).get("last_summary") or f"Vetting {chief_sym}",
        },
        "big_screen": {
            "symbol": active,
            "price": active_row.get("price"),
            "change_pct": active_row.get("change_pct"),
            "bars": active_bars,
            "interval": snapshot.get("interval") or "15Min",
            "source_label": snapshot.get("source_label") or "REAL DATA",
            "source_badge": active_row.get("source_badge") or snapshot.get("source_label"),
            "price_timestamp": active_row.get("price_timestamp") or snapshot.get("price_timestamp") or format_et(),
            "live": bool(active_row.get("live", snapshot.get("real_data"))),
            "stale": bool(active_row.get("stale", not snapshot.get("real_data"))),
        },
    }
