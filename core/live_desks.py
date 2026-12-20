"""Crash-safe live data aggregator for the six pixel-art trading-floor desks.

Fetches real, keyless public market/news/social data (plus Alpaca when keys exist)
with short timeouts, per-source caching, and clean error handling so startup,
Railway, --demo, and pytest never crash if a remote source is down.
"""

from __future__ import annotations

import html
import logging
import math
import re
import time
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote_plus

import httpx

from config import Settings
from core.broker import AlpacaMarketDataClient
from core.live_prices import fetch_btc_quote, fetch_symbol_quote, format_et, market_session_label
from models.schemas import CandleBar

logger = logging.getLogger("trading_desk.live_desks")

YAHOO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
REDDIT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HTTP_TIMEOUT = 5.0
NEWS_TTL = 45.0
SOCIAL_TTL = 30.0
CHART_TTL = 20.0

ARTICLE_JUNK = (
    "skip to navigation",
    "skip to main content",
    "advertisement",
    "remove ads",
    "member login",
    "search for a company",
    "loading... loading",
    "enable javascript",
    "cookie policy",
    "top 10 stocks to buy",
)
CATALYST_TERMS = (
    "earnings",
    "guidance",
    "upgrade",
    "downgrade",
    "cpi",
    "fed",
    "fomc",
    "revenue",
    "breakout",
    "surge",
    "plunge",
    "fda",
    "merger",
    "acquisition",
    "buyback",
    "dividend",
    "inflation",
    "rate cut",
    "rate hike",
)
POSITIVE_WORDS = (
    "surge",
    "soar",
    "beat",
    "upgrade",
    "rally",
    "breakout",
    "record",
    "growth",
    "bullish",
    "jump",
    "gain",
    "profit",
    "optimistic",
    "raise",
    "strong",
    "outperform",
)
NEGATIVE_WORDS = (
    "plunge",
    "miss",
    "downgrade",
    "cut",
    "lawsuit",
    "probe",
    "bearish",
    "slump",
    "drop",
    "warning",
    "dilution",
    "offering",
    "fraud",
    "recall",
    "weak",
    "loss",
    "fall",
    "selloff",
    "crash",
)
TICKER_RE = re.compile(r"\$?\b([A-Z]{1,5})\b")
HTML_TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
CASHTAG_RE = re.compile(r"\$([A-Za-z]{1,5})\b")

CHART_SPECS = (
    {"id": "btc", "symbol": "BTC-USD", "interval": "1m", "range": "1d", "label": "BTC-USD 1m"},
    {"id": "nq", "symbol": "NQ=F", "fallback": "QQQ", "interval": "5m", "range": "5d", "label": "NQ / QQQ 5m"},
    {"id": "gold", "symbol": "GC=F", "fallback": "GLD", "interval": "15m", "range": "5d", "label": "GOLD / GLD 15m"},
)
WATCHLIST_CYCLE = ("NVDA", "TSLA", "AMD", "AAPL")
SOCIAL_SYMBOLS = ("NVDA", "TSLA", "AMD", "AAPL", "MSFT")
REDDIT_FEEDS = (
    ("wallstreetbets", "hot"),
    ("stocks", "hot"),
    ("daytrading", "new"),
    ("investing", "hot"),
)
NEWS_SYMBOLS = ("NVDA", "TSLA", "AMD", "AAPL", "MSFT")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return default
        return number
    except (TypeError, ValueError):
        return default


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = HTML_TAG_RE.sub(" ", str(raw))
    text = html.unescape(text)
    return WS_RE.sub(" ", text).strip()


def parse_rss_datetime(value: str | None) -> str:
    if not value:
        return ""
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            return str(value)


def extract_key_lines(text: str, limit: int = 6) -> list[str]:
    blob = strip_html(text)
    if not blob:
        return []
    parts = re.split(r"(?<=[.!?])\s+|\n+", blob)
    hits: list[str] = []
    for part in parts:
        sentence = part.strip()
        if len(sentence) < 12:
            continue
        lower = sentence.lower()
        if any(junk in lower for junk in ARTICLE_JUNK):
            continue
        if any(term in lower for term in CATALYST_TERMS):
            hits.append(sentence[:280])
        if len(hits) >= limit:
            break
    if not hits and blob and not any(junk in blob.lower() for junk in ARTICLE_JUNK):
        hits.append(blob[:220])
    return hits


def score_sentiment(texts: list[str]) -> int:
    pos = 0
    neg = 0
    for text in texts:
        lower = (text or "").lower()
        pos += sum(1 for w in POSITIVE_WORDS if w in lower)
        neg += sum(1 for w in NEGATIVE_WORDS if w in lower)
    total = pos + neg
    if total <= 0:
        return 0
    return int(max(-100, min(100, round((pos - neg) / total * 100))))


def match_tickers(text: str, universe: list[str] | tuple[str, ...] | None = None) -> list[str]:
    found: list[str] = []
    universe_set = {s.upper() for s in (universe or NEWS_SYMBOLS)}
    for match in CASHTAG_RE.findall(text or ""):
        sym = match.upper()
        if sym not in found:
            found.append(sym)
    for match in TICKER_RE.findall((text or "").upper()):
        if match in universe_set and match not in found:
            found.append(match)
    return found


def parse_rss_items(xml_text: str, source: str, default_symbol: str | None = None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not xml_text or "<" not in xml_text:
        return items
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    for node in root.findall(".//item"):
        title = strip_html(node.findtext("title"))
        if not title:
            continue
        description = strip_html(node.findtext("description") or node.findtext("summary") or "")
        link = (node.findtext("link") or "").strip()
        published = parse_rss_datetime(node.findtext("pubDate") or node.findtext("published"))
        blob = f"{title}. {description}"
        tickers = match_tickers(blob)
        symbol = default_symbol or (tickers[0] if tickers else "")
        items.append(
            {
                "title": title[:240],
                "excerpt": description[:600],
                "url": link,
                "source": source,
                "published": published,
                "symbol": symbol,
                "tickers": tickers,
                "key_lines": extract_key_lines(blob),
            }
        )
    # Atom fallback (Reddit RSS)
    if not items:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for node in root.findall(".//atom:entry", ns) or root.findall(".//{http://www.w3.org/2005/Atom}entry"):
            title = strip_html(node.findtext("{http://www.w3.org/2005/Atom}title") or node.findtext("title"))
            if not title:
                continue
            summary = strip_html(
                node.findtext("{http://www.w3.org/2005/Atom}content")
                or node.findtext("{http://www.w3.org/2005/Atom}summary")
                or ""
            )
            link_el = node.find("{http://www.w3.org/2005/Atom}link")
            link = ""
            if link_el is not None:
                link = link_el.get("href") or (link_el.text or "")
            published = parse_rss_datetime(
                node.findtext("{http://www.w3.org/2005/Atom}updated")
                or node.findtext("{http://www.w3.org/2005/Atom}published")
            )
            items.append(
                {
                    "title": title[:240],
                    "excerpt": summary[:600],
                    "url": link,
                    "source": source,
                    "published": published,
                    "symbol": default_symbol or "",
                    "tickers": match_tickers(f"{title} {summary}"),
                    "key_lines": extract_key_lines(f"{title}. {summary}"),
                }
            )
    return items


def parse_stocktwits_stream(payload: dict[str, Any], symbol: str) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    for msg in payload.get("messages") or []:
        body = strip_html(msg.get("body") or "")
        if not body:
            continue
        user = msg.get("user") or {}
        handle = str(user.get("username") or user.get("name") or "unknown")
        symbols = []
        for row in msg.get("symbols") or []:
            sym = str(row.get("symbol") or "").upper()
            if sym:
                symbols.append(sym)
        cashtags = [c.upper() for c in CASHTAG_RE.findall(body)]
        for extra in symbols:
            if extra not in cashtags:
                cashtags.append(extra)
        if symbol.upper() not in cashtags:
            cashtags.insert(0, symbol.upper())
        posts.append(
            {
                "source": "stocktwits",
                "source_label": "Stocktwits",
                "handle": handle,
                "text": body[:400],
                "cashtags": cashtags[:6],
                "created_at": str(msg.get("created_at") or ""),
                "likes": int(safe_float((msg.get("likes") or {}).get("total"), 0)),
                "url": f"https://stocktwits.com/{handle}/message/{msg.get('id')}" if msg.get("id") else "",
                "symbol": symbol.upper(),
            }
        )
    return posts


def parse_reddit_listing(payload: dict[str, Any], subreddit: str, universe: list[str]) -> list[dict[str, Any]]:
    threads: list[dict[str, Any]] = []
    children = ((payload.get("data") or {}).get("children") or []) if isinstance(payload, dict) else []
    for child in children:
        data = child.get("data") if isinstance(child, dict) else None
        if not isinstance(data, dict):
            continue
        title = strip_html(data.get("title") or "")
        if not title or data.get("stickied"):
            continue
        body = strip_html(data.get("selftext") or "")
        tickers = match_tickers(f"{title} {body}", universe)
        created = data.get("created_utc")
        created_iso = ""
        try:
            if created:
                created_iso = datetime.fromtimestamp(float(created), tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OSError):
            created_iso = ""
        permalink = str(data.get("permalink") or "")
        threads.append(
            {
                "source": "reddit",
                "subreddit": str(data.get("subreddit") or subreddit),
                "title": title[:240],
                "upvotes": int(safe_float(data.get("ups") or data.get("score"), 0)),
                "comments": int(safe_float(data.get("num_comments"), 0)),
                "tickers": tickers,
                "created_at": created_iso,
                "url": f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink,
                "author": str(data.get("author") or ""),
            }
        )
    return threads


def parse_yahoo_chart(payload: dict[str, Any], limit: int = 60) -> list[dict[str, Any]]:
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
    bars: list[dict[str, Any]] = []
    for i, ts in enumerate(timestamps):
        o = opens[i] if i < len(opens) else None
        h = highs[i] if i < len(highs) else None
        l = lows[i] if i < len(lows) else None
        c = closes[i] if i < len(closes) else None
        v = volumes[i] if i < len(volumes) else 0
        if None in (o, h, l, c):
            continue
        bars.append(
            {
                "time": datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%H:%M"),
                "ts": int(ts),
                "open": round(float(o), 4),
                "high": round(float(h), 4),
                "low": round(float(l), 4),
                "close": round(float(c), 4),
                "volume": int(v or 0),
            }
        )
    return bars[-limit:]


def atr_14(bars: list[dict[str, Any]]) -> float:
    if len(bars) < 2:
        return 0.0
    trs: list[float] = []
    prev_close = safe_float(bars[0].get("close"))
    for bar in bars[1:]:
        high = safe_float(bar.get("high"))
        low = safe_float(bar.get("low"))
        close = safe_float(bar.get("close"))
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(max(tr, 0.0))
        prev_close = close
    window = trs[-14:] if trs else [0.0]
    return round(sum(window) / max(1, len(window)), 4)


def vwap_series(bars: list[dict[str, Any]]) -> list[float]:
    cum_pv = 0.0
    cum_vol = 0.0
    out: list[float] = []
    for bar in bars:
        typical = (safe_float(bar.get("high")) + safe_float(bar.get("low")) + safe_float(bar.get("close"))) / 3.0
        vol = max(0.0, safe_float(bar.get("volume")))
        if vol <= 0:
            vol = 1.0
        cum_pv += typical * vol
        cum_vol += vol
        out.append(round(cum_pv / cum_vol, 4) if cum_vol else typical)
    return out


def _swing_points(bars: list[dict[str, Any]], kind: str, lookback: int = 2) -> list[float]:
    values: list[float] = []
    key = "low" if kind == "low" else "high"
    for i in range(lookback, len(bars) - lookback):
        pivot = safe_float(bars[i].get(key))
        window = [safe_float(bars[j].get(key)) for j in range(i - lookback, i + lookback + 1)]
        if kind == "low" and pivot <= min(window):
            values.append(pivot)
        elif kind == "high" and pivot >= max(window):
            values.append(pivot)
    return values


def _cluster_level(values: list[float], fallback: float) -> float:
    if not values:
        return round(fallback, 4)
    recent = values[-5:]
    recent_sorted = sorted(recent)
    mid = recent_sorted[len(recent_sorted) // 2]
    return round(mid, 4)


def technical_levels(bars: list[dict[str, Any]]) -> dict[str, Any]:
    if not bars:
        return {
            "support": 0.0,
            "resistance": 0.0,
            "vwap": 0.0,
            "vwap_series": [],
            "breakout": False,
            "retest": False,
            "last": 0.0,
        }
    lows = [safe_float(b.get("low")) for b in bars]
    highs = [safe_float(b.get("high")) for b in bars]
    last = safe_float(bars[-1].get("close"))
    support = _cluster_level(_swing_points(bars, "low"), min(lows))
    resistance = _cluster_level(_swing_points(bars, "high"), max(highs))
    series = vwap_series(bars)
    vwap = series[-1] if series else last
    breakout = bool(resistance and last > resistance * 1.0005)
    retest = False
    if len(bars) >= 4 and resistance:
        prev_close = safe_float(bars[-3].get("close"))
        if prev_close > resistance and abs(last - resistance) / resistance <= 0.004:
            retest = True
        if prev_close < support and abs(last - support) / max(support, 1e-9) <= 0.004:
            retest = True
    return {
        "support": support,
        "resistance": resistance,
        "vwap": round(vwap, 4),
        "vwap_series": series,
        "breakout": breakout,
        "retest": retest,
        "last": round(last, 4),
    }


def risk_meter_color(value: float) -> str:
    if value < 35:
        return "green"
    if value <= 70:
        return "yellow"
    return "red"


def compute_position_size(
    balance: float,
    atr: float,
    price: float,
    symbol: str,
    risk_pct: float = 1.0,
) -> dict[str, Any]:
    stop_dist = round(max(atr, 0.0) * 1.5, 4)
    risk_dollars = round(max(balance, 0.0) * (min(risk_pct, 1.0) / 100.0), 2)
    raw_size = (risk_dollars / stop_dist) if stop_dist > 0 else 0.0
    crypto = symbol.upper() in {"BTC-USD", "BTC", "ETH-USD", "ETH"} or "-" in symbol
    if crypto:
        size = round(raw_size, 4)
        size_label = f"{size:.4f} {symbol.split('-')[0]}"
        shares = size
    else:
        shares = int(math.floor(raw_size)) if raw_size > 0 else 0
        if price > 0 and balance > 0:
            max_by_notional = int(math.floor((balance * 0.20) / price))
            shares = max(0, min(shares, max_by_notional))
        size = shares
        size_label = f"{shares} sh {symbol}"
    stop = round(price - stop_dist, 4) if price else 0.0
    target = round(price + stop_dist * 2.0, 4) if price else 0.0
    rr = round((abs(target - price) / stop_dist), 2) if stop_dist else 0.0
    return {
        "stop_dist": stop_dist,
        "risk_dollars": risk_dollars,
        "size": size,
        "shares": shares if not crypto else size,
        "size_label": size_label,
        "stop": stop,
        "target": target,
        "risk_reward": rr,
        "crypto": crypto,
    }


def compute_risk_meter(
    equity: float,
    day_pnl_pct: float,
    positions: list[dict[str, Any]],
    max_positions: int = 5,
    max_daily_loss_pct: float = 3.0,
) -> dict[str, Any]:
    equity = max(safe_float(equity), 1.0)
    exposure = 0.0
    unrealized = 0.0
    for pos in positions:
        qty = abs(safe_float(pos.get("qty")))
        px = safe_float(pos.get("current_price") or pos.get("avg_entry_price"))
        exposure += qty * px
        unrealized += safe_float(pos.get("unrealized_pl"))
    exposure_pct = round(exposure / equity * 100.0, 2)
    drawdown_pct = abs(min(0.0, safe_float(day_pnl_pct)))
    dd_load = round((drawdown_pct / max(max_daily_loss_pct, 0.01)) * 100.0, 2)
    pos_load = round((len(positions) / max(max_positions, 1)) * 100.0, 2)
    value = round(min(100.0, max(exposure_pct, dd_load, pos_load)), 2)
    return {
        "value": value,
        "color": risk_meter_color(value),
        "exposure_pct": exposure_pct,
        "drawdown_pct": round(drawdown_pct, 2),
        "position_load_pct": pos_load,
        "open_positions": len(positions),
        "unrealized_pl": round(unrealized, 2),
    }


def evaluate_vet_checklist(
    *,
    symbol: str,
    chart: dict[str, Any],
    news: dict[str, Any],
    social: dict[str, Any],
    size: dict[str, Any],
    account: dict[str, Any],
    learning: dict[str, Any],
    min_rr: float = 1.6,
    max_positions: int = 5,
    max_daily_loss_pct: float = 3.0,
) -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    monitors = list(chart.get("monitors") or []) + list(chart.get("cycle") or [])
    if chart.get("candidate"):
        monitors = [chart.get("candidate")] + monitors
    primary = next((m for m in monitors if str(m.get("symbol") or "").upper() == str(symbol).upper()), None)
    if primary is None:
        primary = next((m for m in monitors if m.get("bars")), monitors[0] if monitors else {})
    last = safe_float(primary.get("last") or (primary.get("levels") or {}).get("last"))
    vwap = safe_float((primary.get("levels") or {}).get("vwap") or primary.get("vwap"))
    breakout = bool((primary.get("levels") or {}).get("breakout") or primary.get("breakout"))
    structure_ok = bool(primary.get("bars")) and (breakout or (last and vwap and last >= vwap))
    items.append(
        {
            "id": 1,
            "label": "Volume / Chart structure",
            "status": "pass" if structure_ok else ("pending" if not primary.get("bars") else "fail"),
            "observed": f"{primary.get('symbol') or symbol} last {last:.2f} vs VWAP {vwap:.2f}"
            + (" · BREAKOUT" if breakout else ""),
            "reason": "Price holding VWAP or printing a resistance breakout"
            if structure_ok
            else "No confirmed VWAP hold or breakout on live candles",
        }
    )

    headlines = news.get("headlines") or []
    sentiment_rows = news.get("sentiment") or []
    sent = 0
    for row in sentiment_rows:
        if str(row.get("symbol")) == symbol:
            sent = int(row.get("score") or 0)
            break
    key_hit = any((h.get("key_lines") or []) for h in headlines[:8])
    news_ok = bool(headlines) and (key_hit or sent >= 0)
    items.append(
        {
            "id": 2,
            "label": "News catalyst & macro clear",
            "status": "pass" if news_ok else ("pending" if not headlines else "fail"),
            "observed": f"{len(headlines)} live headlines · {symbol} sentiment {sent:+d}",
            "reason": (headlines[0].get("title") if headlines else "Waiting on live headlines")[:160],
        }
    )

    mentions = social.get("mentions") or []
    spike = 1.0
    count = 0
    for row in mentions:
        if str(row.get("symbol")) == symbol:
            spike = safe_float(row.get("spike"), 1.0)
            count = int(row.get("count") or 0)
            break
    posts = social.get("posts") or []
    social_ok = bool(posts) and (spike >= 1.0 or count > 0)
    items.append(
        {
            "id": 3,
            "label": "Social momentum aligned",
            "status": "pass" if social_ok else ("pending" if social.get("source") in {"pending", "degraded"} and not posts else "fail"),
            "observed": f"{count} mentions · spike {spike:.2f}x · {len(posts)} live posts",
            "reason": "Live cashtag chatter present" if social_ok else "Social stream quiet or unavailable",
        }
    )

    rr = safe_float(size.get("risk_reward"))
    stop_dist = safe_float(size.get("stop_dist"))
    size_ok = stop_dist > 0 and rr >= min_rr and safe_float(size.get("size")) > 0
    items.append(
        {
            "id": 4,
            "label": "ATR Stop & R:R ≥ threshold",
            "status": "pass" if size_ok else ("pending" if stop_dist <= 0 else "fail"),
            "observed": f"ATR stop {stop_dist:.4f} · R:R {rr:.2f} · {size.get('size_label') or ''}",
            "reason": f"R:R {rr:.2f} vs min {min_rr:.2f} with 1.5×ATR stop",
        }
    )

    day_pnl_pct = safe_float(account.get("day_pnl_pct"))
    open_positions = account.get("open_positions") or []
    rails_ok = abs(min(0.0, day_pnl_pct)) < max_daily_loss_pct and len(open_positions) < max_positions
    items.append(
        {
            "id": 5,
            "label": "Daily drawdown / max positions rail",
            "status": "pass" if rails_ok else "fail",
            "observed": f"day {day_pnl_pct:.2f}% · {len(open_positions)}/{max_positions} positions",
            "reason": "Hard rails clear" if rails_ok else "Daily loss or max-position rail is blocking",
        }
    )

    win_rate = safe_float(learning.get("rolling_win_rate_pct"))
    closed = int(learning.get("closed_trades") or 0)
    top = learning.get("top_tickers") or []
    ticker_edge = None
    for row in top:
        if str(row.get("symbol") or "").upper() == symbol:
            ticker_edge = row
            break
    min_sample = int(learning.get("min_sample_size") or 50)
    if closed < min_sample:
        edge_status = "pending"
        edge_reason = f"{closed} / {min_sample} trades — NOT ENOUGH DATA"
        observed = f"{closed} / {min_sample} trades — NOT ENOUGH DATA"
    else:
        edge_ok = win_rate >= 45.0 or (ticker_edge and safe_float(ticker_edge.get("win_rate_pct")) >= 50.0)
        edge_status = "pass" if edge_ok else "fail"
        observed = f"win {win_rate:.1f}% · {closed} closed"
        if ticker_edge:
            observed += f" · {symbol} {safe_float(ticker_edge.get('win_rate_pct')):.0f}%"
        edge_reason = "Historical edge meets desk threshold" if edge_ok else "Historical edge below desk threshold"
    items.append(
        {
            "id": 6,
            "label": "Learning Engine historical edge",
            "status": edge_status,
            "observed": observed,
            "reason": edge_reason,
        }
    )

    passed = sum(1 for it in items if it["status"] == "pass")
    failed = sum(1 for it in items if it["status"] == "fail")
    pending = sum(1 for it in items if it["status"] == "pending")
    if pending and not failed and passed < 5:
        verdict = "PENDING"
    elif passed >= 5 and failed == 0:
        verdict = "APPROVE"
    elif passed >= 5 and failed <= 1 and items[4]["status"] == "pass":
        verdict = "APPROVE"
    else:
        verdict = "SKIP"
    return {
        "symbol": symbol,
        "items": items,
        "pass_count": passed,
        "fail_count": failed,
        "pending_count": pending,
        "total": len(items),
        "verdict": verdict,
        "summary": f"VET: {passed}/{len(items)} PASS",
    }


def us_equity_market_closed(account: dict[str, Any] | None = None) -> bool:
    """True when the US cash equity session is closed.

    Demo snapshots may still carry DEMO_* labels; the real ET clock decides
    whether Elijah should look idle after hours.
    """
    account = account or {}
    session = str(account.get("market_session") or "").upper()
    if session in {"CLOSED", "STANDBY"}:
        return True
    if session.startswith("DEMO"):
        return market_session_label() == "CLOSED"
    if "market_open" in account and not bool(account.get("market_open")):
        return True
    if session in {"OPEN", "REGULAR", "DEMO_LIVE", "DEMO_SIM"}:
        return False
    return market_session_label() == "CLOSED"


def idle_closed_ticket() -> dict[str, Any]:
    return {
        "ticker": "",
        "side": "IDLE",
        "qty": 0,
        "entry": 0.0,
        "stop": 0.0,
        "target": 0.0,
        "status": "CLOSED · IDLE",
        "confidence": None,
        "label": "CLOSED · IDLE",
    }


def build_chief_book(
    *,
    account: dict[str, Any],
    pipeline: dict[str, Any],
    decisions: list[dict[str, Any]],
    size: dict[str, Any],
    vet: dict[str, Any],
) -> dict[str, Any]:
    plan = pipeline.get("plan") or {}
    verdict = pipeline.get("verdict") or {}
    last = decisions[0] if decisions else {}
    last_plan = last.get("plan") or {}
    last_verdict = last.get("verdict") or {}
    execution = pipeline.get("execution") or last.get("execution") or {}
    open_positions = list(account.get("open_positions") or [])
    closed_flat = us_equity_market_closed(account) and not open_positions
    symbol = (
        plan.get("symbol")
        or last_plan.get("symbol")
        or pipeline.get("symbol")
        or size.get("symbol")
        or "NVDA"
    )
    side = (
        verdict.get("command")
        or last_verdict.get("command")
        or ("BUY" if vet.get("verdict") == "APPROVE" else "SKIP")
    )
    qty = plan.get("position_size") or last_plan.get("position_size") or size.get("shares") or 0
    entry = safe_float(plan.get("entry_price") or last_plan.get("entry_price") or size.get("entry"))
    stop = safe_float(plan.get("stop_loss") or last_plan.get("stop_loss") or size.get("stop"))
    target = safe_float(plan.get("take_profit") or last_plan.get("take_profit") or size.get("target"))
    status = "STANDING BY"
    if execution.get("executed"):
        status = "FILLED"
    elif side in {"BUY", "SELL"}:
        status = "WORKING"
    elif vet.get("verdict") == "APPROVE":
        status = "CANDIDATE"
    elif side == "SKIP":
        status = "SKIP"
    ticket = {
        "ticker": symbol,
        "side": side,
        "qty": qty,
        "entry": round(entry, 4),
        "stop": round(stop, 4),
        "target": round(target, 4),
        "status": status,
        "confidence": verdict.get("confidence") or last_verdict.get("confidence"),
        "label": f"{side} {symbol}".strip(),
    }
    if closed_flat:
        ticket = idle_closed_ticket()
    positions = []
    unrealized = 0.0
    for pos in account.get("open_positions") or []:
        row = {
            "symbol": pos.get("symbol"),
            "qty": pos.get("qty"),
            "side": pos.get("side") or "long",
            "avg_entry_price": pos.get("avg_entry_price"),
            "current_price": pos.get("current_price"),
            "unrealized_pl": pos.get("unrealized_pl"),
            "unrealized_plpc": pos.get("unrealized_plpc"),
        }
        unrealized += safe_float(pos.get("unrealized_pl"))
        positions.append(row)
    realized = safe_float(account.get("realized_pl") or account.get("day_pnl"))
    # Demo/paper books expose day_pnl; treat closed-day remainder as realized when no field exists.
    day_pnl = safe_float(account.get("day_pnl"))
    if not account.get("realized_pl"):
        realized = round(day_pnl - unrealized, 2)
    return {
        "ticket": ticket,
        "positions": positions,
        "pnl": {
            "unrealized": round(unrealized, 2),
            "realized": round(realized, 2),
            "day": round(day_pnl, 2),
            "equity": safe_float(account.get("equity"), 100000.0),
        },
        "summary": (
            "CLOSED · IDLE"
            if ticket.get("status") == "CLOSED · IDLE"
            else (
                f"{ticket['side']} {ticket['ticker']}".strip()
                if ticket.get("side") in {"BUY", "SELL", "SKIP"}
                else f"{ticket['status']} {ticket['ticker']}".strip()
            )
        ),
        "market_closed": bool(closed_flat or us_equity_market_closed(account)),
    }


class LiveDesksService:
    """Background-refreshable snapshot for NEWS/SOCIAL/CHART/SIZE/VET/CHIEF desks."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.alpaca = AlpacaMarketDataClient(self.settings)
        self._cache: dict[str, dict[str, Any]] = {}
        self._mention_history: dict[str, deque[int]] = defaultdict(lambda: deque(maxlen=12))
        self._snapshot: dict[str, Any] = self._seed_snapshot()
        self._article_cursor = 0
        self._gold_cycle = 0

    def watchlist(self) -> list[str]:
        symbols = list(self.settings.watchlist_symbols)
        for extra in WATCHLIST_CYCLE:
            if extra not in symbols:
                symbols.append(extra)
        return symbols

    def get_snapshot(self) -> dict[str, Any]:
        return dict(self._snapshot)

    def _seed_snapshot(self) -> dict[str, Any]:
        empty_chart = {
            "monitors": [
                {
                    "id": spec["id"],
                    "symbol": spec["symbol"],
                    "interval": spec["interval"],
                    "label": spec["label"],
                    "bars": [],
                    "levels": technical_levels([]),
                    "source": "pending",
                }
                for spec in CHART_SPECS
            ],
            "cycle": [],
            "source": "pending",
        }
        news = {"headlines": [], "article": {}, "sentiment": [], "source": "pending"}
        social = {"posts": [], "reddit": [], "mentions": [], "source": "pending", "reddit_source": "pending"}
        size = {
            "symbol": "NVDA",
            "balance": 100000.0,
            "atr": 0.0,
            "stop_dist": 0.0,
            "risk_dollars": 1000.0,
            "size": 0,
            "size_label": "—",
            "entry": 0.0,
            "stop": 0.0,
            "target": 0.0,
            "risk_reward": 0.0,
            "risk_meter": compute_risk_meter(100000.0, 0.0, []),
            "steps": [],
            "source": "pending",
        }
        vet = evaluate_vet_checklist(
            symbol="NVDA",
            chart=empty_chart,
            news=news,
            social=social,
            size=size,
            account={"day_pnl_pct": 0.0, "open_positions": []},
            learning={},
        )
        chief = build_chief_book(account={"equity": 100000.0, "open_positions": [], "day_pnl": 0.0}, pipeline={}, decisions=[], size=size, vet=vet)
        return {
            "updated_at": utc_now_iso(),
            "news": news,
            "social": social,
            "chart": empty_chart,
            "size": size,
            "vet": vet,
            "chief": chief,
            "source_flags": {
                "news": "pending",
                "social": "pending",
                "reddit": "pending",
                "chart": "pending",
            },
        }

    def _cached(self, key: str, ttl: float) -> Any | None:
        row = self._cache.get(key)
        if not row:
            return None
        if time.time() - float(row.get("ts") or 0) <= ttl:
            return row.get("data")
        return None

    def _stale(self, key: str) -> Any | None:
        row = self._cache.get(key)
        return None if not row else row.get("data")

    def _store(self, key: str, data: Any) -> None:
        self._cache[key] = {"ts": time.time(), "data": data}

    async def refresh(
        self,
        bus_state: dict[str, Any] | None = None,
        market_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        bus_state = bus_state or {}
        market_snapshot = market_snapshot or {}
        try:
            news = await self._refresh_news()
        except Exception as exc:
            logger.warning("Live news refresh failed: %s", exc)
            news = self._stale("news") or self._snapshot.get("news") or {"headlines": [], "source": "degraded"}
            news = dict(news)
            news["source"] = "cached" if news.get("headlines") else "degraded"
        try:
            social = await self._refresh_social()
        except Exception as exc:
            logger.warning("Live social refresh failed: %s", exc)
            social = self._stale("social") or self._snapshot.get("social") or {"posts": [], "reddit": [], "source": "degraded"}
            social = dict(social)
            social["source"] = "cached" if social.get("posts") else "degraded"
        try:
            chart = await self._refresh_charts(market_snapshot)
        except Exception as exc:
            logger.warning("Live chart refresh failed: %s", exc)
            chart = self._stale("chart") or self._snapshot.get("chart") or {"monitors": [], "source": "degraded"}
            chart = dict(chart)
            chart["source"] = "cached" if chart.get("monitors") else "degraded"

        account = bus_state.get("account") or {}
        pipeline = bus_state.get("active_pipeline") or {}
        decisions = bus_state.get("decisions") or []
        learning = bus_state.get("learning_summary") or {}
        candidate = (
            pipeline.get("symbol")
            or (market_snapshot.get("active_symbol") if market_snapshot else None)
            or "NVDA"
        )
        size = self._build_size(str(candidate), chart, market_snapshot, account)
        vet = evaluate_vet_checklist(
            symbol=str(candidate),
            chart=chart,
            news=news,
            social=social,
            size=size,
            account=account or {"day_pnl_pct": 0.0, "open_positions": []},
            learning=learning,
            min_rr=float(self.settings.min_risk_reward),
            max_positions=int(self.settings.max_open_positions),
            max_daily_loss_pct=float(self.settings.max_daily_loss_pct),
        )
        chief = build_chief_book(
            account=account or {"equity": 100000.0, "open_positions": [], "day_pnl": 0.0},
            pipeline=pipeline,
            decisions=decisions,
            size=size,
            vet=vet,
        )
        snapshot = {
            "updated_at": utc_now_iso(),
            "news": news,
            "social": social,
            "chart": chart,
            "size": size,
            "vet": vet,
            "chief": chief,
            "source_flags": {
                "news": news.get("source") or "degraded",
                "social": social.get("source") or "degraded",
                "reddit": social.get("reddit_source") or "degraded",
                "chart": chart.get("source") or "degraded",
            },
        }
        self._snapshot = snapshot
        return self.get_snapshot()

    async def _refresh_news(self) -> dict[str, Any]:
        cached = self._cached("news", NEWS_TTL)
        if cached:
            return cached
        headlines: list[dict[str, Any]] = []
        sources_ok: list[str] = []
        headers = {"User-Agent": YAHOO_UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"}
        timeout = httpx.Timeout(HTTP_TIMEOUT)
        async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
            if self.settings.alpaca_configured:
                try:
                    alpaca_items = await self._fetch_alpaca_news(client)
                    if alpaca_items:
                        headlines.extend(alpaca_items)
                        sources_ok.append("alpaca")
                except Exception as exc:
                    logger.debug("Alpaca news failed: %s", exc)
            for symbol in NEWS_SYMBOLS:
                try:
                    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={symbol}&region=US&lang=en-US"
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        parsed = parse_rss_items(resp.text, "Yahoo Finance RSS", symbol)
                        if parsed:
                            headlines.extend(parsed[:5])
                            if "yahoo" not in sources_ok:
                                sources_ok.append("yahoo")
                except Exception as exc:
                    logger.debug("Yahoo RSS failed for %s: %s", symbol, exc)
            queries = [f"{s} stock" for s in NEWS_SYMBOLS[:3]] + ["CPI OR Fed OR FOMC stock market"]
            for query in queries:
                try:
                    url = (
                        "https://news.google.com/rss/search?q="
                        + quote_plus(query)
                        + "&hl=en-US&gl=US&ceid=US:en"
                    )
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        parsed = parse_rss_items(resp.text, "Google News RSS")
                        if parsed:
                            headlines.extend(parsed[:4])
                            if "google" not in sources_ok:
                                sources_ok.append("google")
                except Exception as exc:
                    logger.debug("Google News RSS failed for %s: %s", query, exc)

            headlines = _dedupe_headlines(headlines)
            article = await self._pick_article(client, headlines)

        sentiment = []
        universe = list(dict.fromkeys(list(NEWS_SYMBOLS) + self.watchlist()[:8]))
        for symbol in universe:
            related = [
                f"{h.get('title', '')} {h.get('excerpt', '')}"
                for h in headlines
                if symbol in (h.get("tickers") or []) or h.get("symbol") == symbol or symbol in str(h.get("title") or "").upper()
            ]
            sentiment.append(
                {
                    "symbol": symbol,
                    "score": score_sentiment(related or [h.get("title", "") for h in headlines[:6]]),
                    "headline_count": len(related),
                }
            )

        if headlines:
            source = "live"
        else:
            stale = self._stale("news")
            if stale and stale.get("headlines"):
                stale = dict(stale)
                stale["source"] = "cached"
                return stale
            source = "degraded"
        payload = {
            "headlines": headlines[:24],
            "article": article,
            "sentiment": sentiment,
            "source": source,
            "sources_ok": sources_ok,
            "updated_at": utc_now_iso(),
        }
        if headlines:
            self._store("news", payload)
        return payload

    async def _fetch_alpaca_news(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        resp = await client.get(
            "https://data.alpaca.markets/v1beta1/news",
            params={"symbols": ",".join(NEWS_SYMBOLS), "limit": 12, "sort": "desc"},
            headers={
                "APCA-API-KEY-ID": self.settings.alpaca_api_key,
                "APCA-API-SECRET-KEY": self.settings.alpaca_secret_key,
            },
        )
        if resp.status_code != 200:
            return []
        items = []
        for row in resp.json().get("news") or []:
            title = strip_html(row.get("headline") or "")
            if not title:
                continue
            excerpt = strip_html(row.get("summary") or "")
            symbols = [str(s).upper() for s in (row.get("symbols") or [])]
            items.append(
                {
                    "title": title[:240],
                    "excerpt": excerpt[:600],
                    "url": row.get("url") or "",
                    "source": row.get("source") or "Alpaca News",
                    "published": row.get("created_at") or "",
                    "symbol": symbols[0] if symbols else "",
                    "tickers": symbols,
                    "key_lines": extract_key_lines(f"{title}. {excerpt}"),
                }
            )
        return items

    async def _pick_article(self, client: httpx.AsyncClient, headlines: list[dict[str, Any]]) -> dict[str, Any]:
        if not headlines:
            return {}
        self._article_cursor = (self._article_cursor + 1) % len(headlines)
        chosen = headlines[self._article_cursor]
        excerpt = chosen.get("excerpt") or ""
        body = excerpt or chosen.get("title") or ""
        url = chosen.get("url") or ""
        if url.startswith("http"):
            try:
                resp = await client.get(url, timeout=HTTP_TIMEOUT)
                if resp.status_code == 200 and "html" in (resp.headers.get("content-type") or "html"):
                    extracted = _extract_article_text(resp.text)
                    if _usable_article_text(extracted):
                        # Keep the RSS excerpt up front so the reader never opens on site chrome.
                        body = (excerpt + "\n\n" + extracted).strip() if excerpt else extracted
            except Exception as exc:
                logger.debug("Article fetch failed: %s", exc)
        if not _usable_article_text(body):
            body = excerpt or chosen.get("title") or ""
        body = body[:2400]
        return {
            "title": chosen.get("title"),
            "url": url,
            "source": chosen.get("source"),
            "symbol": chosen.get("symbol"),
            "published": chosen.get("published"),
            "body": body,
            "key_lines": extract_key_lines(f"{chosen.get('title', '')}. {body}", limit=8),
        }

    def _posts_from_rss(self, xml_text: str, source: str, source_label: str) -> list[dict[str, Any]]:
        posts = []
        for item in parse_rss_items(xml_text, source)[:10]:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            posts.append(
                {
                    "source": source,
                    "source_label": source_label,
                    "handle": source_label,
                    "text": title[:400],
                    "cashtags": [t for t in (item.get("tickers") or [])][:6],
                    "created_at": item.get("published") or "",
                    "likes": 0,
                    "url": item.get("url") or "",
                    "symbol": item.get("symbol") or "",
                }
            )
        return posts

    def _threads_from_rss(self, xml_text: str, source: str, subreddit: str) -> list[dict[str, Any]]:
        threads = []
        for item in parse_rss_items(xml_text, source)[:8]:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            threads.append(
                {
                    "source": source,
                    "source_label": source,
                    "subreddit": subreddit,
                    "title": title[:240],
                    "upvotes": 0,
                    "comments": 0,
                    "tickers": item.get("tickers") or [],
                    "created_at": item.get("published") or "",
                    "url": item.get("url") or "",
                    "author": "",
                }
            )
        return threads

    async def _refresh_social(self) -> dict[str, Any]:
        cached = self._cached("social", SOCIAL_TTL)
        if cached:
            return cached
        posts: list[dict[str, Any]] = []
        reddit: list[dict[str, Any]] = []
        social_source = "degraded"
        reddit_source = "degraded"
        timeout = httpx.Timeout(HTTP_TIMEOUT)
        headers_json = {"User-Agent": YAHOO_UA, "Accept": "application/json"}
        headers_rss = {"User-Agent": YAHOO_UA, "Accept": "application/rss+xml, application/xml, text/xml"}
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            for symbol in SOCIAL_SYMBOLS:
                try:
                    resp = await client.get(
                        f"https://api.stocktwits.com/api/2/streams/symbol/{symbol}.json",
                        headers=headers_json,
                    )
                    if resp.status_code == 200:
                        parsed = parse_stocktwits_stream(resp.json(), symbol)
                        posts.extend(parsed[:8])
                        social_source = "Stocktwits"
                    elif resp.status_code in {429, 403}:
                        logger.debug("Stocktwits limited for %s: %s", symbol, resp.status_code)
                except Exception as exc:
                    logger.debug("Stocktwits fetch failed for %s: %s", symbol, exc)
            if not posts:
                fallback_feeds = (
                    ("https://seekingalpha.com/feed.xml", "seekingalpha", "Seeking Alpha"),
                    ("https://feeds.finance.yahoo.com/rss/2.0/headline?s=NVDA,TSLA,AMD&region=US&lang=en-US", "yahoo", "Yahoo Finance"),
                    ("https://hn.algolia.com/api/v1/search?query=stock%20market&tags=story&hitsPerPage=8", "hackernews", "Hacker News"),
                )
                for url, source, label in fallback_feeds:
                    try:
                        resp = await client.get(url, headers=headers_rss if "rss" in url or "feed" in url or "headline" in url else headers_json)
                        if resp.status_code != 200:
                            continue
                        if "algolia" in url:
                            for hit in (resp.json().get("hits") or [])[:8]:
                                title = str(hit.get("title") or "").strip()
                                if not title:
                                    continue
                                posts.append(
                                    {
                                        "source": "hackernews",
                                        "source_label": "Hacker News",
                                        "handle": str(hit.get("author") or "hn"),
                                        "text": title[:400],
                                        "cashtags": match_tickers(title, self.watchlist()),
                                        "created_at": str(hit.get("created_at") or ""),
                                        "likes": int(hit.get("points") or 0),
                                        "url": str(hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"),
                                        "symbol": "",
                                    }
                                )
                        else:
                            posts.extend(self._posts_from_rss(resp.text, source, label))
                        if posts:
                            social_source = label
                            break
                    except Exception as exc:
                        logger.debug("Social fallback %s failed: %s", label, exc)

            reddit_headers = {"User-Agent": REDDIT_UA, "Accept": "application/json"}
            universe = self.watchlist()
            for sub, sort in REDDIT_FEEDS:
                fetched = False
                try:
                    resp = await client.get(
                        f"https://www.reddit.com/r/{sub}/{sort}.json",
                        params={"limit": 8, "raw_json": 1},
                        headers=reddit_headers,
                    )
                    if resp.status_code == 200:
                        parsed = parse_reddit_listing(resp.json(), sub, universe)
                        if parsed:
                            reddit.extend(parsed[:6])
                            reddit_source = "Reddit"
                            fetched = True
                except Exception as exc:
                    logger.debug("Reddit JSON failed for r/%s: %s", sub, exc)
                if not fetched:
                    for rss_url in (
                        f"https://www.reddit.com/r/{sub}/{sort}.rss",
                        f"https://www.reddit.com/r/{sub}/.rss",
                    ):
                        try:
                            rss = await client.get(rss_url, headers=headers_rss)
                            if rss.status_code == 200 and "<" in rss.text[:40]:
                                items = self._threads_from_rss(rss.text, "Reddit RSS", sub)
                                if items:
                                    reddit.extend(items[:6])
                                    reddit_source = "Reddit RSS"
                                    fetched = True
                                    break
                        except Exception as exc:
                            logger.debug("Reddit RSS failed for r/%s: %s", sub, exc)
            if not reddit:
                community_feeds = (
                    (
                        "https://news.google.com/rss/search?q=site:reddit.com/r/wallstreetbets+OR+site:reddit.com/r/stocks&hl=en-US&gl=US&ceid=US:en",
                        "Google News / Reddit",
                        "wallstreetbets",
                    ),
                    (
                        "https://hn.algolia.com/api/v1/search?query=wallstreetbets%20OR%20stocks&tags=story&hitsPerPage=8",
                        "Hacker News",
                        "community",
                    ),
                    (
                        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=SPY&region=US&lang=en-US",
                        "Yahoo Finance community",
                        "yahoo",
                    ),
                )
                for url, label, sub in community_feeds:
                    try:
                        resp = await client.get(url, headers=headers_rss if "rss" in url or "headline" in url else headers_json)
                        if resp.status_code != 200:
                            continue
                        if "algolia" in url:
                            for hit in (resp.json().get("hits") or [])[:8]:
                                title = str(hit.get("title") or "").strip()
                                if title:
                                    reddit.append(
                                        {
                                            "source": "hackernews",
                                            "source_label": "Hacker News",
                                            "subreddit": sub,
                                            "title": title[:240],
                                            "upvotes": int(hit.get("points") or 0),
                                            "comments": int(hit.get("num_comments") or 0),
                                            "tickers": match_tickers(title, universe),
                                            "created_at": str(hit.get("created_at") or ""),
                                            "url": str(hit.get("url") or ""),
                                            "author": str(hit.get("author") or ""),
                                        }
                                    )
                        else:
                            reddit.extend(self._threads_from_rss(resp.text, label, sub))
                        if reddit:
                            reddit_source = label
                            break
                    except Exception as exc:
                        logger.debug("Community fallback %s failed: %s", label, exc)

        if not posts:
            stale = self._stale("social")
            if stale and stale.get("posts"):
                posts = list(stale.get("posts") or [])
                social_source = "cached"
        if not reddit:
            stale = self._stale("social")
            if stale and stale.get("reddit"):
                reddit = list(stale.get("reddit") or [])
                reddit_source = "cached"

        mentions = self._compute_mentions(posts, reddit)
        if not mentions:
            mentions = [
                {
                    "symbol": symbol,
                    "count": 0,
                    "baseline": 1.0,
                    "spike": 1.0,
                    "bars": [0, 0, 0, 0],
                }
                for symbol in SOCIAL_SYMBOLS
            ]
        payload = {
            "posts": posts[:40],
            "reddit": reddit[:24],
            "mentions": mentions,
            "source": social_source if posts else "offline",
            "reddit_source": reddit_source if reddit else "offline",
            "updated_at": utc_now_iso(),
        }
        if posts or reddit:
            self._store("social", payload)
        return payload

    def _compute_mentions(self, posts: list[dict[str, Any]], reddit: list[dict[str, Any]]) -> list[dict[str, Any]]:
        counts: dict[str, int] = defaultdict(int)
        for post in posts:
            for tag in post.get("cashtags") or []:
                counts[str(tag).upper()] += 1
            for tag in match_tickers(post.get("text") or "", self.watchlist()):
                counts[tag] += 1
        for thread in reddit:
            blob = f"{thread.get('title', '')} {' '.join(thread.get('tickers') or [])}"
            tags = thread.get("tickers") or match_tickers(blob, self.watchlist())
            if not tags:
                counts["_MARKET"] += 1
            for tag in tags:
                counts[str(tag).upper()] += 1
        rows = []
        symbols = list(dict.fromkeys(list(SOCIAL_SYMBOLS) + [s for s, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:8]]))
        for symbol in symbols:
            count = int(counts.get(symbol, 0))
            hist = self._mention_history[symbol]
            baseline = (sum(hist) / len(hist)) if hist else float(max(count, 1))
            hist.append(count)
            spike = round(count / baseline, 2) if baseline else 1.0
            bars = list(hist)
            rows.append(
                {
                    "symbol": symbol,
                    "count": count,
                    "baseline": round(baseline, 2),
                    "spike": spike,
                    "bars": bars,
                }
            )
        rows.sort(key=lambda r: (-safe_float(r.get("spike")), -int(r.get("count") or 0)))
        return rows[:10]

    async def _refresh_charts(self, market_snapshot: dict[str, Any]) -> dict[str, Any]:
        cached = self._cached("chart", CHART_TTL)
        if cached:
            return cached
        monitors: list[dict[str, Any]] = []
        cycle: list[dict[str, Any]] = []
        source = "degraded"
        timeout = httpx.Timeout(HTTP_TIMEOUT)
        headers = {"User-Agent": YAHOO_UA, "Accept": "application/json"}
        async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
            for spec in CHART_SPECS:
                monitor = await self._load_chart_monitor(client, spec, market_snapshot)
                monitors.append(monitor)
                if monitor.get("bars"):
                    source = "live" if monitor.get("source") in {"yahoo", "alpaca", "live"} else monitor.get("source") or source
            self._gold_cycle = (self._gold_cycle + 1) % len(WATCHLIST_CYCLE)
            cycle_symbol = WATCHLIST_CYCLE[self._gold_cycle]
            cycle_spec = {
                "id": "cycle",
                "symbol": cycle_symbol,
                "interval": "15m",
                "range": "5d",
                "label": f"{cycle_symbol} 15m",
            }
            cycle_monitor = await self._load_chart_monitor(client, cycle_spec, market_snapshot)
            cycle.append(cycle_monitor)
            # Keep gold monitor cycling through watchlist names while retaining GOLD as default label.
            if monitors and cycle_monitor.get("bars") and self._gold_cycle % 2 == 1:
                gold = dict(monitors[-1])
                gold["cycle_overlay"] = cycle_monitor
                monitors[-1] = gold
            candidate_symbol = str((market_snapshot or {}).get("active_symbol") or "NVDA")
            candidate_bars = [_normalize_bar(b) for b in ((market_snapshot or {}).get("bars") or {}).get(candidate_symbol) or (market_snapshot or {}).get("active_bars") or []][-60:]
            if not candidate_bars:
                candidate_bars = await self._yahoo_chart(client, candidate_symbol, "15m", "5d")

        if not any(m.get("bars") for m in monitors):
            stale = self._stale("chart")
            if stale and any((m.get("bars") for m in stale.get("monitors") or [])):
                stale = dict(stale)
                stale["source"] = "cached"
                return stale
            # Fall back to market-screen bars if present, still computing real levels.
            bars_map = (market_snapshot or {}).get("bars") or {}
            rebuilt = []
            fallback_syms = [("btc", "BTC-USD", "1m"), ("nq", "QQQ", "5m"), ("gold", "GLD", "15m")]
            for ident, symbol, interval in fallback_syms:
                raw = bars_map.get(symbol) or (market_snapshot or {}).get("active_bars") or []
                bars = [_normalize_bar(b) for b in raw][-60:]
                levels = technical_levels(bars)
                rebuilt.append(
                    {
                        "id": ident,
                        "symbol": symbol,
                        "interval": interval,
                        "label": f"{symbol} {interval}",
                        "bars": bars,
                        "levels": levels,
                        "source": "cached" if bars else "degraded",
                        **levels,
                    }
                )
            monitors = rebuilt
            source = "cached" if any(m.get("bars") for m in monitors) else "degraded"

        candidate_symbol = str((market_snapshot or {}).get("active_symbol") or "NVDA")
        if "candidate_bars" not in locals():
            candidate_bars = [_normalize_bar(b) for b in ((market_snapshot or {}).get("bars") or {}).get(candidate_symbol) or (market_snapshot or {}).get("active_bars") or []][-60:]
        candidate_levels = technical_levels(candidate_bars)
        candidate = {
            "id": "candidate",
            "symbol": candidate_symbol,
            "interval": "15m",
            "label": f"{candidate_symbol} 15m",
            "bars": candidate_bars,
            "levels": candidate_levels,
            "source": "live" if candidate_bars else "degraded",
            **candidate_levels,
        }
        payload = {
            "monitors": monitors,
            "cycle": cycle,
            "candidate": candidate,
            "source": source if any(m.get("bars") for m in monitors) else "degraded",
            "updated_at": utc_now_iso(),
        }
        if any(m.get("bars") for m in monitors):
            self._store("chart", payload)
        return payload

    async def _load_chart_monitor(
        self,
        client: httpx.AsyncClient,
        spec: dict[str, Any],
        market_snapshot: dict[str, Any],
    ) -> dict[str, Any]:
        symbol = spec["symbol"]
        bars: list[dict[str, Any]] = []
        source = "degraded"
        quote: dict[str, Any] = {}
        if str(symbol).upper() in {"BTC-USD", "BTC"}:
            quote = await fetch_btc_quote(client)
            if quote.get("bars"):
                bars = [_normalize_bar(b) for b in quote.get("bars") or []]
                source = str(quote.get("source") or "coinbase")
        # Alpaca stocks only (no crypto/futures).
        if not bars and self.alpaca.is_available and symbol.isalpha():
            try:
                minutes = {"1m": 1, "5m": 5, "15m": 15}.get(spec["interval"], 15)
                alpaca_bars = await _to_thread(self.alpaca.fetch_recent_bars, symbol, 60, minutes)
                if alpaca_bars:
                    bars = [_normalize_bar(b.model_dump(mode="json") if isinstance(b, CandleBar) else b) for b in alpaca_bars]
                    source = "alpaca"
            except Exception as exc:
                logger.debug("Alpaca chart bars failed for %s: %s", symbol, exc)
        if not bars:
            quote = await fetch_symbol_quote(symbol, client)
            if quote.get("bars"):
                bars = [_normalize_bar(b) for b in quote.get("bars") or []]
                source = str(quote.get("source") or "yahoo")
            elif not bars:
                bars = await self._yahoo_chart(client, symbol, spec["interval"], spec.get("range") or "5d")
                if bars:
                    source = "yahoo"
                    quote = {
                        "price": bars[-1]["close"],
                        "source_badge": "YAHOO LIVE",
                        "price_timestamp": format_et(),
                        "live": True,
                        "stale": False,
                    }
        if not bars and spec.get("fallback"):
            bars = await self._yahoo_chart(client, spec["fallback"], spec["interval"], spec.get("range") or "5d")
            if bars:
                symbol = spec["fallback"]
                source = "yahoo"
        if not bars:
            raw = ((market_snapshot or {}).get("bars") or {}).get(symbol) or []
            bars = [_normalize_bar(b) for b in raw][-60:]
            if bars and (market_snapshot or {}).get("real_data"):
                source = "cached"
            elif bars:
                source = "offline"
                bars = []
        levels = technical_levels(bars)
        label = spec.get("label") or f"{symbol} {spec['interval']}"
        if spec.get("fallback") and symbol == spec.get("fallback"):
            label = f"{symbol} {spec['interval']}"
        last = quote.get("price") if quote.get("price") else (levels.get("last") if bars else None)
        live_ok = bool(bars) and source not in {"offline", "demo", "degraded"} and not bool(quote.get("stale"))
        return {
            "id": spec["id"],
            "symbol": symbol,
            "interval": spec["interval"],
            "label": label,
            "bars": bars,
            "levels": levels,
            **levels,
            "source": source if live_ok else "offline",
            "source_badge": ("OFFLINE / STALE" if not live_ok else (quote.get("source_badge") or "LIVE")),
            "price_timestamp": quote.get("price_timestamp") or format_et(),
            "live": live_ok,
            "stale": not live_ok,
            "last": last if last is not None else 0.0,
        }

    async def _yahoo_chart(self, client: httpx.AsyncClient, symbol: str, interval: str, range_: str) -> list[dict[str, Any]]:
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
            resp = await client.get(url, params={"interval": interval, "range": range_, "includePrePost": "false"})
            if resp.status_code != 200:
                return []
            return parse_yahoo_chart(resp.json(), limit=60)
        except Exception as exc:
            logger.debug("Yahoo chart failed for %s %s: %s", symbol, interval, exc)
            return []

    def _build_size(
        self,
        symbol: str,
        chart: dict[str, Any],
        market_snapshot: dict[str, Any],
        account: dict[str, Any],
    ) -> dict[str, Any]:
        balance = safe_float(account.get("equity"), 100000.0)
        bars = []
        price = 0.0
        monitors = chart.get("monitors") or []
        for mon in monitors:
            if str(mon.get("symbol")) == symbol and mon.get("bars"):
                bars = mon.get("bars") or []
                break
        if not bars:
            raw = ((market_snapshot or {}).get("bars") or {}).get(symbol) or (market_snapshot or {}).get("active_bars") or []
            bars = [_normalize_bar(b) for b in raw]
        if not bars:
            # Prefer NVDA/watchlist candles from market screen, else first live chart.
            for mon in monitors:
                if mon.get("bars"):
                    bars = mon["bars"]
                    if symbol in {"NVDA", ""}:
                        symbol = str(mon.get("symbol") or symbol)
                    break
        if bars:
            price = safe_float(bars[-1].get("close"))
        if not price:
            for row in (market_snapshot or {}).get("tickers") or []:
                if str(row.get("symbol")) == symbol:
                    price = safe_float(row.get("price"))
                    break
        atr = atr_14(bars) if bars else 0.0
        sized = compute_position_size(balance, atr, price, symbol)
        meter = compute_risk_meter(
            balance,
            safe_float(account.get("day_pnl_pct")),
            list(account.get("open_positions") or []),
            max_positions=int(self.settings.max_open_positions),
            max_daily_loss_pct=float(self.settings.max_daily_loss_pct),
        )
        steps = [
            {"label": "BALANCE", "value": f"${balance:,.2f}"},
            {"label": "ATR(14)", "value": f"{atr:.4f}"},
            {"label": "STOP DIST", "value": f"{sized['stop_dist']:.4f}"},
            {"label": "RISK 1%", "value": f"${sized['risk_dollars']:,.2f}"},
            {"label": "SIZE", "value": sized["size_label"]},
        ]
        return {
            "symbol": symbol,
            "balance": round(balance, 2),
            "atr": atr,
            "stop_dist": sized["stop_dist"],
            "risk_dollars": sized["risk_dollars"],
            "size": sized["size"],
            "shares": sized["shares"],
            "size_label": sized["size_label"],
            "entry": round(price, 4),
            "stop": sized["stop"],
            "target": sized["target"],
            "risk_reward": sized["risk_reward"],
            "risk_meter": meter,
            "steps": steps,
            "source": "live" if bars else "degraded",
        }


def _ohlc_value(bar: dict[str, Any], long_key: str, short_key: str) -> float:
    if bar.get(long_key) not in (None, ""):
        return safe_float(bar.get(long_key))
    return safe_float(bar.get(short_key))


def _normalize_bar(bar: Any) -> dict[str, Any]:
    if isinstance(bar, CandleBar):
        bar = bar.model_dump(mode="json")
    bar = bar or {}
    open_px = _ohlc_value(bar, "open", "o")
    high_px = _ohlc_value(bar, "high", "h")
    low_px = _ohlc_value(bar, "low", "l")
    close_px = _ohlc_value(bar, "close", "c")
    if high_px <= 0:
        high_px = max(open_px, close_px)
    if low_px <= 0:
        low_px = min(open_px, close_px) if min(open_px, close_px) > 0 else low_px
    high_px = max(high_px, open_px, close_px)
    low_px = min(low_px, open_px, close_px) if low_px > 0 else min(open_px, close_px)
    out = {
        "time": str(bar.get("time") or ""),
        "open": open_px,
        "high": high_px,
        "low": low_px,
        "close": close_px,
        "volume": int(safe_float(bar.get("volume") if bar.get("volume") not in (None, "") else bar.get("v"))),
    }
    if bar.get("ts") not in (None, ""):
        try:
            out["ts"] = int(bar.get("ts"))
        except (TypeError, ValueError):
            pass
    return out


def _dedupe_headlines(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        key = str(item.get("title") or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    out.sort(key=lambda h: str(h.get("published") or ""), reverse=True)
    return out


def _extract_article_text(raw_html: str) -> str:
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw_html or "")
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    paragraphs = re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw_html or "")
    if paragraphs:
        joined = " ".join(strip_html(p) for p in paragraphs if len(strip_html(p)) > 40)
        if len(joined) > 80:
            return joined[:2400]
    text = strip_html(text)
    return text[:2400]


def _usable_article_text(text: str) -> bool:
    blob = (text or "").lower()
    if len(blob) < 80:
        return False
    return not any(token in blob for token in ARTICLE_JUNK)


async def _to_thread(fn, *args):
    import asyncio

    return await asyncio.to_thread(fn, *args)
