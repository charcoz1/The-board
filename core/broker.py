"""Alpaca Paper Trading broker client with bracket orders and tenacity retry/backoff."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from config import Settings
from models.schemas import (
    AccountSnapshot,
    CandleBar,
    OrderExecutionResult,
    PositionSnapshot,
    SkepticVerdict,
    TradePlan,
)

logger = logging.getLogger("trading_desk.broker")


class AlpacaPaperBroker:
    """Wraps alpaca-py TradingClient(paper=True) for account, clock, and bracket orders."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        if not settings.demo_mode and settings.alpaca_configured:
            from alpaca.trading.client import TradingClient

            if not settings.alpaca_paper:
                logger.warning("ALPACA_PAPER is False — be certain you intend live trading!")
            self._client = TradingClient(
                api_key=settings.alpaca_api_key,
                secret_key=settings.alpaca_secret_key,
                paper=settings.alpaca_paper,
            )

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    def get_account_snapshot(self) -> AccountSnapshot:
        """Fetch live Alpaca paper account equity, P&L, positions, and market clock."""
        if not self._client:
            raise RuntimeError("Alpaca broker client is not initialized (missing keys or demo mode)")

        acct = self._client.get_account()
        clock = self._client.get_clock()
        raw_positions = self._client.get_all_positions()

        equity = float(acct.equity)
        last_equity = float(acct.last_equity) if acct.last_equity else equity
        day_pnl = round(equity - last_equity, 2)
        day_pnl_pct = round((day_pnl / last_equity) * 100.0, 2) if last_equity > 0 else 0.0

        positions: list[PositionSnapshot] = []
        for p in raw_positions:
            qty = float(p.qty)
            positions.append(
                PositionSnapshot(
                    symbol=str(p.symbol),
                    qty=abs(qty),
                    side="long" if qty >= 0 else "short",
                    avg_entry_price=float(p.avg_entry_price),
                    current_price=float(p.current_price),
                    unrealized_pl=float(p.unrealized_pl),
                    unrealized_plpc=round(float(p.unrealized_plpc) * 100.0, 2),
                )
            )

        session = "REGULAR" if clock.is_open else "CLOSED"
        return AccountSnapshot(
            minutes_to_close=minutes_until(getattr(clock, "next_close", None)) if clock.is_open else None,
            equity=round(equity, 2),
            cash=round(float(acct.cash), 2),
            buying_power=round(float(acct.buying_power), 2),
            day_pnl=day_pnl,
            day_pnl_pct=day_pnl_pct,
            daily_risk_used_pct=round(abs(min(0.0, day_pnl_pct)), 2),
            open_positions=positions,
            market_open=bool(clock.is_open),
            market_session=session,
            updated_at=datetime.now(timezone.utc),
        )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    def submit_bracket_order(
        self,
        plan: TradePlan,
        verdict: SkepticVerdict,
    ) -> OrderExecutionResult:
        """Submit an Alpaca bracket order ONLY when Skeptic explicitly outputs BUY or SELL."""
        # Hard enforcement: only Skeptic BUY or SELL can ever reach the broker.
        if verdict.command == "SKIP" or verdict.guardrail_override:
            return OrderExecutionResult(
                executed=False,
                symbol=plan.symbol,
                status="blocked_by_skeptic",
                error="Order blocked: Skeptic did not authorize BUY/SELL.",
            )

        if not self._client:
            return OrderExecutionResult(
                executed=False,
                symbol=plan.symbol,
                status="broker_not_connected",
                error="Alpaca TradingClient is not connected.",
            )

        try:
            clock = self._client.get_clock()
        except Exception as exc:
            logger.warning("Market clock unavailable; refusing equity order: %s", exc)
            return OrderExecutionResult(
                executed=False,
                symbol=plan.symbol,
                status="market_clock_unavailable",
                error="US equity market clock unavailable; order not submitted.",
            )
        if not bool(getattr(clock, "is_open", False)):
            logger.info("Blocked %s %s — US equity market is CLOSED", verdict.command, plan.symbol)
            return OrderExecutionResult(
                executed=False,
                symbol=plan.symbol,
                status="market_closed",
                error="US equity market is closed; order not submitted.",
            )

        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import (
            LimitOrderRequest,
            StopLossRequest,
            TakeProfitRequest,
        )

        side = OrderSide.BUY if verdict.command == "BUY" else OrderSide.SELL
        req = LimitOrderRequest(
            symbol=plan.symbol,
            qty=plan.position_size,
            side=side,
            limit_price=round(plan.entry_price, 2),
            time_in_force=TimeInForce.DAY,
            order_class=OrderClass.BRACKET,
            take_profit=TakeProfitRequest(limit_price=round(plan.take_profit, 2)),
            stop_loss=StopLossRequest(stop_price=round(plan.stop_loss, 2)),
        )

        order = self._client.submit_order(order_data=req)
        logger.info(
            "SUBMITTED ALPACA BRACKET ORDER | %s %s x%d @ %.2f | SL=%.2f TP=%.2f | id=%s",
            verdict.command,
            plan.symbol,
            plan.position_size,
            plan.entry_price,
            plan.stop_loss,
            plan.take_profit,
            order.id,
        )
        return OrderExecutionResult(
            executed=True,
            symbol=plan.symbol,
            side="buy" if verdict.command == "BUY" else "sell",
            qty=plan.position_size,
            entry_price=round(plan.entry_price, 2),
            stop_loss=round(plan.stop_loss, 2),
            take_profit=round(plan.take_profit, 2),
            order_id=str(order.id),
            status=str(order.status),
        )


    def pending_order_symbols(self) -> set[str]:
        """Symbols with a working (not yet filled or closed) order. Empty on any failure."""
        if not self._client:
            return set()
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            orders = self._client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, limit=500))
            return {str(getattr(o, "symbol", "")).upper() for o in orders or [] if getattr(o, "symbol", None)}
        except Exception as exc:
            logger.warning("Could not read working orders from the broker: %s", exc)
            return set()

    def exit_fills(self, trades: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Real exit fill (price + reason) for journaled trades whose position is gone. Never raises."""
        if not self._client or not trades:
            return {}
        out: dict[str, dict[str, Any]] = {}
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            for trade in trades:
                symbol = str(trade.get("market") or trade.get("symbol") or "").upper()
                if not symbol:
                    continue
                opened_at = None
                try:
                    opened_at = datetime.fromisoformat(str(trade.get("timestamp_utc")).replace("Z", "+00:00"))
                    if opened_at.tzinfo is None:
                        opened_at = opened_at.replace(tzinfo=timezone.utc)
                except (TypeError, ValueError):
                    opened_at = None
                orders = self._client.get_orders(
                    GetOrdersRequest(
                        status=QueryOrderStatus.CLOSED,
                        symbols=[symbol],
                        after=(opened_at - timedelta(minutes=5)) if opened_at else None,
                        nested=True,
                        limit=50,
                    )
                )
                fill = pick_exit_fill(orders, str(trade.get("side") or "BUY"), opened_at)
                if fill:
                    out[symbol] = fill
                elif not entry_filled(orders, str(trade.get("side") or "BUY"), opened_at):
                    # The entry limit order expired or was cancelled without filling: no real trade happened.
                    entry = float(trade.get("entry_price") or 0.0)
                    if entry > 0:
                        out[symbol] = {"price": entry, "reason": "unfilled", "filled_at": None}
        except Exception as exc:
            logger.warning("Could not read exit fills from the broker (using last seen price): %s", exc)
        return out

    def flatten_all(self, keep_crypto: bool = False, keep_symbols: Any = ()) -> dict[str, int]:
        """End-of-day flatten: cancel every working order, then market-close every position.

        Day trades never ride overnight; an overnight gap can blow straight through a stop
        and turn a planned 1R loss into several R.
        """
        if not self._client:
            return {"positions": 0, "errors": 0}
        keep = {str(s).upper() for s in keep_symbols or ()}
        if keep_crypto or keep:
            # Crypto belongs to the night desk and `keep_symbols` to the dip desk (held overnight on purpose).
            closed = errors = 0
            try:
                from alpaca.trading.enums import QueryOrderStatus
                from alpaca.trading.requests import GetOrdersRequest

                is_crypto = lambda x: (keep_crypto and ("crypto" in str(getattr(x, "asset_class", "")).lower() or "/" in str(getattr(x, "symbol", "")))) or str(getattr(x, "symbol", "")).upper() in keep  # noqa: E731
                for order in self._client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN)) or []:
                    if not is_crypto(order):
                        self._client.cancel_order_by_id(order.id)
                for pos in self._client.get_all_positions() or []:
                    if is_crypto(pos):
                        continue
                    try:
                        self._client.close_position(pos.symbol)
                        closed += 1
                    except Exception as exc:
                        errors += 1
                        logger.error("EOD flatten of %s failed: %s", pos.symbol, exc)
            except Exception as exc:
                logger.error("EOD flatten failed: %s", exc)
                return {"positions": closed, "errors": errors + 1}
            logger.warning("EOD FLATTEN (stocks only) | closed %d position(s) | errors=%d", closed, errors)
            return {"positions": closed, "errors": errors}
        try:
            responses = self._client.close_all_positions(cancel_orders=True) or []
        except Exception as exc:
            logger.error("EOD flatten failed: %s", exc)
            return {"positions": 0, "errors": 1}
        errors = sum(1 for r in responses if int(getattr(r, "status", 200) or 200) >= 400)
        logger.warning("EOD FLATTEN | closed %d position(s) | errors=%d", len(responses), errors)
        return {"positions": len(responses), "errors": errors}


def _flatten_orders(orders: Any) -> list[Any]:
    out: list[Any] = []
    for order in orders or []:
        out.append(order)
        out.extend(_flatten_orders(getattr(order, "legs", None)))
    return out


def pick_exit_fill(orders: Any, entry_side: str, opened_at: datetime | None) -> dict[str, Any] | None:
    """The most recent FILLED order that closes a position opened on `entry_side`.

    Bracket children tell us why it closed: a limit leg is the target, a stop leg is the stop.
    A plain market order (end-of-day flatten or a manual close) carries no reason.
    """
    closing_side = "sell" if str(entry_side).upper() in ("BUY", "LONG") else "buy"
    best = None
    for order in _flatten_orders(orders):
        filled_at, price = getattr(order, "filled_at", None), getattr(order, "filled_avg_price", None)
        side = str(getattr(getattr(order, "side", None), "value", getattr(order, "side", ""))).lower()
        if not filled_at or price in (None, "") or side != closing_side:
            continue
        if opened_at and filled_at <= opened_at:
            continue
        if best is None or filled_at > best[0]:
            kind = str(getattr(getattr(order, "order_type", None), "value", getattr(order, "order_type", ""))).lower()
            reason = "target" if kind == "limit" else ("stop" if kind.startswith("stop") else None)
            best = (filled_at, {"price": float(price), "reason": reason, "filled_at": filled_at.isoformat()})
    return best[1] if best else None


def entry_filled(orders: Any, entry_side: str, opened_at: datetime | None) -> bool:
    """True when some order on the entry side filled after the trade was journaled."""
    want = "buy" if str(entry_side).upper() in ("BUY", "LONG") else "sell"
    for order in _flatten_orders(orders):
        side = str(getattr(getattr(order, "side", None), "value", getattr(order, "side", ""))).lower()
        filled_at = getattr(order, "filled_at", None)
        if side == want and filled_at and (not opened_at or filled_at > opened_at - timedelta(minutes=5)):
            return True
    return False


def minutes_until(when: object) -> float | None:
    """Minutes from now until a datetime (Alpaca clock timestamps are tz-aware)."""
    if not isinstance(when, datetime):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return round((when - datetime.now(timezone.utc)).total_seconds() / 60.0, 2)


class AlpacaMarketDataClient:
    """Lightweight Alpaca market-data helper for dashboard screens (bars + snapshots)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        if settings.alpaca_configured:
            from alpaca.data.historical import StockHistoricalDataClient

            self._client = StockHistoricalDataClient(
                api_key=settings.alpaca_api_key,
                secret_key=settings.alpaca_secret_key,
            )

    @property
    def is_available(self) -> bool:
        return self._client is not None

    def fetch_recent_bars(self, symbol: str, limit: int = 40, minutes: int = 15) -> list[CandleBar]:
        """Fetch recent OHLCV bars. Returns [] on any failure so callers can fall back."""
        if not self._client:
            return []
        from datetime import timedelta

        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        feed = DataFeed.SIP if self.settings.alpaca_data_feed == "sip" else DataFeed.IEX
        now = datetime.now(timezone.utc)
        # Weekends / holidays: look back far enough to still capture the last session.
        lookback_days = 28 if int(minutes) >= 60 else 10
        start = now - timedelta(days=lookback_days)
        alpaca_tf = TimeFrame.Hour if int(minutes) >= 60 else TimeFrame(int(minutes), TimeFrameUnit.Minute)
        try:
            bars = self._client.get_stock_bars(
                StockBarsRequest(
                    symbol_or_symbols=symbol,
                    timeframe=alpaca_tf,
                    start=start,
                    end=now,
                    feed=feed,
                )
            )
            items = list(bars.data.get(symbol, []) or [])[-max(limit * 3, limit) :]
            out = []
            for b in items:
                ts = b.timestamp
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                ts_i = int(ts.timestamp())
                out.append(
                    CandleBar(
                        time=ts.astimezone(timezone.utc).strftime("%H:%M"),
                        open=round(float(b.open), 2),
                        high=round(float(b.high), 2),
                        low=round(float(b.low), 2),
                        close=round(float(b.close), 2),
                        volume=int(b.volume),
                        ts=ts_i,
                    )
                )
            return out
        except Exception as exc:
            logger.debug("Alpaca bars fetch failed for %s: %s", symbol, exc)
            return []

    def fetch_snapshots(self, symbols: list[str]) -> dict[str, dict[str, float]]:
        """Return latest price / prev-close snapshots keyed by symbol. Empty on failure."""
        if not self._client or not symbols:
            return {}
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockSnapshotRequest

        feed = DataFeed.SIP if self.settings.alpaca_data_feed == "sip" else DataFeed.IEX
        try:
            snaps = self._client.get_stock_snapshot(
                StockSnapshotRequest(symbol_or_symbols=symbols, feed=feed)
            )
        except Exception as exc:
            logger.debug("Alpaca snapshot fetch failed: %s", exc)
            return {}

        out: dict[str, dict[str, float]] = {}
        for symbol in symbols:
            snap = snaps.get(symbol) if hasattr(snaps, "get") else None
            if snap is None and isinstance(snaps, dict):
                snap = snaps.get(symbol)
            if snap is None:
                continue
            latest = getattr(snap, "latest_trade", None) or getattr(snap, "minute_bar", None)
            daily = getattr(snap, "daily_bar", None)
            prev = getattr(snap, "previous_daily_bar", None)
            price = None
            if latest is not None:
                price = getattr(latest, "price", None) or getattr(latest, "close", None)
            if price is None and daily is not None:
                price = getattr(daily, "close", None)
            prev_close = getattr(prev, "close", None) if prev is not None else None
            if price is None:
                continue
            price_f = float(price)
            prev_f = float(prev_close) if prev_close else price_f
            change_pct = ((price_f - prev_f) / prev_f * 100.0) if prev_f else 0.0
            volume = float(getattr(daily, "volume", 0) or 0) if daily is not None else 0.0
            out[symbol] = {
                "price": round(price_f, 2),
                "prev_close": round(prev_f, 2),
                "change_pct": round(change_pct, 2),
                "volume": volume,
            }
        return out

