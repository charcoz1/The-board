"""Agent 1: Volume Scanner Agent.

Scans liquid US equities via Alpaca Market Data API for unusual volume spikes
(RVOL > 2.5x), VWAP deviation, and order flow imbalance (bid/ask size ratio &
aggressive trade flow), combining deterministic pre-filtering with an LLM pass
to score anomaly quality and reject low-quality noise.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from agents.llm import build_chat_llm
from config import Settings
from models.schemas import CandleBar, OrderFlowBias, VolumeAnomaly

logger = logging.getLogger("trading_desk.agent.volume_scanner")


class _ScannerLLMReview(BaseModel):
    anomaly_score: int = Field(..., ge=0, le=100, description="Quality of the volume/flow anomaly")
    order_flow_bias: OrderFlowBias
    keep_candidate: bool = Field(..., description="False if obvious noise, wide spread, or low-quality spike")
    scanner_summary: str = Field(..., min_length=8, max_length=350)


class VolumeScannerAgent:
    """Agent 1: Quantitative pre-filter + LLM anomaly scorer over Alpaca market data."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._data_client = None
        if not settings.demo_mode and settings.alpaca_configured:
            from alpaca.data.historical import StockHistoricalDataClient

            self._data_client = StockHistoricalDataClient(
                api_key=settings.alpaca_api_key,
                secret_key=settings.alpaca_secret_key,
            )

        self._prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are the Volume Scanner Agent on an institutional US equities desk. "
                    "Evaluate raw quantitative volume, VWAP, spread, and order-flow metrics. "
                    "Score the anomaly from 0 to 100, identify order-flow bias (BULLISH, BEARISH, NEUTRAL), "
                    "and filter out illiquid noise or erratic low-conviction prints. Be concise and factual.",
                ),
                (
                    "human",
                    "Ticker: {symbol}\n"
                    "Last Price: ${price:.2f} ({change_pct:+.2f}% intraday)\n"
                    "Current Volume: {current_volume:,} | Avg Volume: {avg_volume:,} | RVOL: {relative_volume:.2f}x\n"
                    "VWAP: ${vwap:.2f} | VWAP Deviation: {vwap_deviation_pct:+.2f}%\n"
                    "Bid/Ask Spread: {bid_ask_spread_pct:.3f}% | Bid/Ask Size Ratio: {bid_ask_size_ratio:.2f}\n"
                    "ATR(14): ${atr_14:.2f}\n"
                    "Return structured anomaly assessment.",
                ),
            ]
        )

    async def scan_universe(self, symbols: list[str] | None = None) -> list[VolumeAnomaly]:
        """Scan the configured US stock universe and return ranked VolumeAnomaly candidates."""
        target_symbols = symbols or self.settings.watchlist_symbols
        if not self._data_client:
            logger.warning("Alpaca StockHistoricalDataClient not initialized; returning empty scan.")
            return []

        raw_candidates = self._fetch_quant_candidates(target_symbols)
        if not raw_candidates:
            return []

        results: list[VolumeAnomaly] = []
        for raw in raw_candidates:
            scored = await self._score_with_llm(raw)
            if scored is not None:
                results.append(scored)

        results.sort(key=lambda x: (x.anomaly_score, x.relative_volume), reverse=True)
        return results

    def _fetch_quant_candidates(self, symbols: list[str]) -> list[dict[str, Any]]:
        """Deterministic pre-filter using Alpaca snapshots & historical bars."""
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest, StockSnapshotRequest
        from alpaca.data.timeframe import TimeFrame

        feed = DataFeed.SIP if self.settings.alpaca_data_feed == "sip" else DataFeed.IEX
        candidates: list[dict[str, Any]] = []

        try:
            snapshots = self._data_client.get_stock_snapshot(
                StockSnapshotRequest(symbol_or_symbols=symbols, feed=feed)
            )
        except Exception as exc:
            logger.error("Failed to fetch Alpaca snapshots: %s", exc)
            return []

        now = datetime.now(timezone.utc)
        start_daily = now - timedelta(days=30)
        try:
            daily_bars = self._data_client.get_stock_bars(
                StockBarsRequest(
                    symbol_or_symbols=symbols,
                    timeframe=TimeFrame.Day,
                    start=start_daily,
                    end=now,
                    feed=feed,
                )
            )
            bars_by_sym = daily_bars.data
        except Exception as exc:
            logger.error("Failed to fetch Alpaca daily bars: %s", exc)
            bars_by_sym = {}

        for sym in symbols:
            snap = snapshots.get(sym)
            if not snap or not snap.daily_bar or not snap.latest_trade:
                continue

            price = float(snap.latest_trade.price)
            if price < self.settings.min_price:
                continue

            daily_bar = snap.daily_bar
            current_vol = int(daily_bar.volume or 0)
            prev_close = float(snap.previous_daily_bar.close) if snap.previous_daily_bar else float(daily_bar.open)
            change_pct = ((price - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0
            vwap = float(daily_bar.vwap) if getattr(daily_bar, "vwap", None) else price
            vwap_dev_pct = ((price - vwap) / vwap * 100.0) if vwap > 0 else 0.0

            # Compute 20-day average volume & 14-day ATR from historical bars
            hist = bars_by_sym.get(sym, [])
            if len(hist) >= 5:
                avg_vol = max(1, int(sum(int(b.volume) for b in hist[-20:]) / min(len(hist), 20)))
                trs = []
                for idx in range(1, min(len(hist), 15)):
                    h = float(hist[-idx].high)
                    l = float(hist[-idx].low)
                    pc = float(hist[-idx - 1].close)
                    trs.append(max(h - l, abs(h - pc), abs(l - pc)))
                atr_14 = max(0.05, sum(trs) / len(trs)) if trs else max(0.05, price * 0.02)
            else:
                avg_vol = max(1, current_vol)
                atr_14 = max(0.05, price * 0.02)

            rvol = current_vol / avg_vol
            rvol_floor = min(1.0, self.settings.min_relative_volume) if self.settings.free_trading else self.settings.min_relative_volume
            if rvol < rvol_floor:
                continue

            # Spread & order flow imbalance from latest quote
            bid_px = float(snap.latest_quote.bid_price) if snap.latest_quote else price
            ask_px = float(snap.latest_quote.ask_price) if snap.latest_quote else price
            bid_sz = float(snap.latest_quote.bid_size) if snap.latest_quote else 1.0
            ask_sz = float(snap.latest_quote.ask_size) if snap.latest_quote else 1.0
            spread_pct = ((ask_px - bid_px) / price * 100.0) if (price > 0 and ask_px >= bid_px) else 0.05
            if spread_pct > self.settings.max_spread_pct:
                continue

            size_ratio = round(bid_sz / max(ask_sz, 1.0), 2)

            candidates.append(
                {
                    "symbol": sym,
                    "price": round(price, 2),
                    "change_pct": round(change_pct, 2),
                    "current_volume": current_vol,
                    "avg_volume": avg_vol,
                    "relative_volume": round(rvol, 2),
                    "vwap": round(vwap, 2),
                    "vwap_deviation_pct": round(vwap_dev_pct, 2),
                    "bid_ask_spread_pct": round(spread_pct, 3),
                    "bid_ask_size_ratio": size_ratio,
                    "atr_14": round(atr_14, 2),
                }
            )

        return candidates

    async def _score_with_llm(self, raw: dict[str, Any]) -> VolumeAnomaly | None:
        """Use LLM to score anomaly quality; fall back to deterministic scoring on LLM failure."""
        try:
            if self.settings.llm_configured:
                llm = build_chat_llm(self.settings, role="volume_scanner")
                chain = self._prompt | llm.with_structured_output(_ScannerLLMReview)
                review: _ScannerLLMReview = await chain.ainvoke(raw)
                if not review.keep_candidate:
                    logger.info("Volume Scanner LLM filtered out %s: %s", raw["symbol"], review.scanner_summary)
                    return None
                return VolumeAnomaly(
                    **raw,
                    order_flow_bias=review.order_flow_bias,
                    anomaly_score=review.anomaly_score,
                    scanner_summary=review.scanner_summary,
                )
        except Exception as exc:
            logger.warning("Volume Scanner LLM scoring failed for %s (%s); using quant fallback.", raw["symbol"], exc)

        # Deterministic fallback
        bias: OrderFlowBias = (
            "BULLISH"
            if raw["vwap_deviation_pct"] > 0.3 and raw["bid_ask_size_ratio"] >= 1.15
            else "BEARISH"
            if raw["vwap_deviation_pct"] < -0.3 and raw["bid_ask_size_ratio"] <= 0.85
            else "NEUTRAL"
        )
        score = min(98, int(55 + min(raw["relative_volume"], 8.0) * 5))
        return VolumeAnomaly(
            **raw,
            order_flow_bias=bias,
            anomaly_score=score,
            scanner_summary=(
                f"{raw['relative_volume']:.1f}x RVOL spike at ${raw['price']:.2f} "
                f"({raw['vwap_deviation_pct']:+.2f}% vs VWAP, bid/ask ratio {raw['bid_ask_size_ratio']:.2f})."
            ),
        )

    def fetch_history_bars(self, symbol: str, years: int = 3) -> list[dict[str, Any]]:
        """Split-adjusted 5-minute bars going back `years` (research only; one year per request)."""
        if not self._data_client:
            return []
        from alpaca.data.enums import Adjustment, DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        end = datetime.now(timezone.utc) - timedelta(minutes=20)
        rows: list[dict[str, Any]] = []
        for back in range(years, 0, -1):
            chunk_start, chunk_end = end - timedelta(days=365 * back), end - timedelta(days=365 * (back - 1))
            bars = None
            # Full-market history first (delayed data is allowed on the free plan), then IEX.
            for feed in (DataFeed.SIP, DataFeed.IEX):
                try:
                    bars = self._data_client.get_stock_bars(
                        StockBarsRequest(
                            symbol_or_symbols=symbol,
                            timeframe=TimeFrame(5, TimeFrameUnit.Minute),
                            start=chunk_start,
                            end=chunk_end,
                            adjustment=Adjustment.SPLIT,
                            feed=feed,
                        )
                    )
                    break
                except Exception as exc:
                    logger.debug("History bars %s via %s failed: %s", symbol, feed, exc)
            for b in (bars.data.get(symbol, []) if bars else []):
                rows.append(
                    {"ts": b.timestamp.timestamp(), "open": float(b.open), "high": float(b.high),
                     "low": float(b.low), "close": float(b.close), "volume": float(b.volume)}
                )
        return rows

    def fetch_latest_prices(self, symbols: list[str]) -> dict[str, float]:
        """Latest trade price per symbol (used to mark shadow playbook signals). Never raises."""
        symbols = sorted({s.upper() for s in symbols if s})
        if not self._data_client or not symbols:
            return {}
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockLatestTradeRequest

        feed = DataFeed.SIP if self.settings.alpaca_data_feed == "sip" else DataFeed.IEX
        try:
            trades = self._data_client.get_stock_latest_trade(
                StockLatestTradeRequest(symbol_or_symbols=symbols, feed=feed)
            )
            return {sym: float(t.price) for sym, t in trades.items() if t and float(t.price) > 0}
        except Exception as exc:
            logger.debug("Could not fetch latest prices for playbook marks: %s", exc)
            return {}

    def fetch_intraday_candles(self, symbol: str, limit: int = 45) -> list[CandleBar]:
        """Fetch recent 5-minute intraday candles for the dashboard Market Tape."""
        if not self._data_client:
            return []
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        feed = DataFeed.SIP if self.settings.alpaca_data_feed == "sip" else DataFeed.IEX
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=8)
        try:
            bars = self._data_client.get_stock_bars(
                StockBarsRequest(
                    symbol_or_symbols=symbol,
                    timeframe=TimeFrame(5, TimeFrameUnit.Minute),
                    start=start,
                    end=now,
                    feed=feed,
                )
            )
            items = bars.data.get(symbol, [])[-limit:]
            return [
                CandleBar(
                    time=b.timestamp.strftime("%H:%M"),
                    open=round(float(b.open), 2),
                    high=round(float(b.high), 2),
                    low=round(float(b.low), 2),
                    close=round(float(b.close), 2),
                    volume=int(b.volume),
                )
                for b in items
            ]
        except Exception as exc:
            logger.debug("Could not fetch intraday candles for %s: %s", symbol, exc)
            return []
