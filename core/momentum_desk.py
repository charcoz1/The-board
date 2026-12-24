"""Momentum desk: the "noise area" intraday momentum method on QQQ, long and short. PAPER ONLY.

Evidence: `core/momentum_study.py` replays the method on 3 years of 5-minute bars after every
deploy. On QQQ the plain version (band x1.0, no VWAP rule, both directions) made money in TRAIN,
CHECK and SEALED (about +0.04%, +0.01% and +0.08% per day, under one trade a day). It failed on
SPY, IWM and DIA, and it was 1 pass out of 32 variations, so this is a candidate with a thin
edge, traded small. The desk trades only while the latest study still keeps that variation.

Every 30 minutes from 10:00 to 15:30 New York time:
  above the noise area  -> be long      below it -> be short      back inside -> be flat
Always flat by 15:45. Position is 30% of the account with a protective stop 1.5% away resting
at the broker (about 0.45% of the account at risk, under the owner's 1% limit).
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from core.activity import ACTIVITY
from core.history_study import _sessions
from core.momentum_study import LOOKBACK_DAYS
from core.playbook import NY_TZ

logger = logging.getLogger("momentum_desk")

SYMBOL = "QQQ"
VARIATION = {"mult": 1.0, "vwap": False, "shorts": True}
NOTIONAL_PCT = 30.0
STOP_PCT = 1.5
FIRST_CHECK, LAST_CHECK, FLAT_BY = 10 * 60, 15 * 60 + 30, 15 * 60 + 45      # minutes of the New York day
OPEN_MIN = 9 * 60 + 30


def noise_area(sessions: list[list[dict[str, Any]]], today: list[dict[str, Any]], mso: int) -> tuple[float, float] | None:
    """Upper and lower edge of the noise area at `mso` minutes after the open."""
    if len(sessions) < LOOKBACK_DAYS or not today:
        return None
    moves = [abs(r["close"] / past[0]["open"] - 1.0) for past in sessions[-LOOKBACK_DAYS:] for r in past if r["mso"] == mso]
    if len(moves) < LOOKBACK_DAYS // 2:
        return None
    sigma, day_open, prev_close = VARIATION["mult"] * sum(moves) / len(moves), today[0]["open"], sessions[-1][-1]["close"]
    return max(day_open, prev_close) * (1 + sigma), min(day_open, prev_close) * (1 - sigma)


def today_rows(bars: list[dict[str, Any]], day: str) -> list[dict[str, Any]]:
    """Today's regular-hours bars so far. (`_sessions` skips days with few bars, which is every morning.)"""
    rows = []
    for b in bars:
        ny = datetime.fromtimestamp(float(b["ts"]), tz=timezone.utc).astimezone(NY_TZ)
        minute = ny.hour * 60 + ny.minute
        if ny.date().isoformat() == day and OPEN_MIN <= minute < 16 * 60:
            rows.append({"open": float(b["open"]), "close": float(b["close"]), "mso": minute - OPEN_MIN + 5})
    return sorted(rows, key=lambda r: r["mso"])


def study_allows(study: dict[str, Any] | None) -> bool:
    """True only while the latest study keeps this desk's exact variation on this desk's fund."""
    for sym in (study or {}).get("symbols") or []:
        if sym.get("symbol") == SYMBOL:
            return any(v.get("kept") and all(v.get(k) == VARIATION[k] for k in VARIATION) for v in sym.get("variations") or [])
    return False


class MomentumDesk:
    def __init__(self, settings: Any, *, trading_client: Any, risk_manager: Any, ledger: Any, data_client: Any = None,
                 study: Callable[[], dict[str, Any] | None] = lambda: None, fetch: Callable[[], list[dict[str, Any]]] | None = None) -> None:
        self.settings, self.client, self.risk_manager, self.ledger = settings, trading_client, risk_manager, ledger
        self.data_client, self._study, self._fetch = data_client, study, fetch
        self.side = 0                                   # +1 long, -1 short, 0 flat (only positions this desk opened)
        self.entry = 0.0
        self.status: dict[str, Any] = {"note": "waiting for the 3-year test to finish", "last_check": "", "upper": None, "lower": None, "price": None}
        self._slot: tuple[str, int] | None = None
        self._recovered = False

    # -- data -----------------------------------------------------------
    def fetch(self) -> list[dict[str, Any]]:
        if self._fetch is not None:
            return self._fetch()
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        res = self.data_client.get_stock_bars(StockBarsRequest(
            symbol_or_symbols=SYMBOL, timeframe=TimeFrame(5, TimeFrameUnit.Minute), feed=DataFeed.IEX,
            start=datetime.now(timezone.utc) - timedelta(days=30)))
        return [{"ts": b.timestamp.timestamp(), "open": b.open, "high": b.high, "low": b.low, "close": b.close, "volume": b.volume}
                for b in res.data.get(SYMBOL, [])]

    def chart_feed(self, days: int = 100) -> dict[str, Any]:
        """Read-only: real QQQ 5-minute bars plus the latest trade, for the chart screen. Older days refresh
        every 10 minutes, today's bars every 5 seconds. Places no orders and changes nothing."""
        import time as _time
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest, StockLatestTradeRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        now, cache = _time.time(), self.__dict__.setdefault("_chart", {"hist": [], "hist_at": 0.0, "out": None, "out_at": 0.0})
        if cache["out"] is not None and now - cache["out_at"] < 5:
            return cache["out"]
        row = lambda b: {"t": int(b.timestamp.timestamp()), "o": float(b.open), "h": float(b.high), "l": float(b.low), "c": float(b.close), "v": float(b.volume)}
        frame = TimeFrame(5, TimeFrameUnit.Minute)
        midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        if not cache["hist"] or now - cache["hist_at"] > 600:
            res = self.data_client.get_stock_bars(StockBarsRequest(symbol_or_symbols=SYMBOL, timeframe=frame, feed=DataFeed.IEX, start=midnight - timedelta(days=days), end=midnight))
            cache["hist"], cache["hist_at"] = [row(b) for b in res.data.get(SYMBOL, [])], now
        res = self.data_client.get_stock_bars(StockBarsRequest(symbol_or_symbols=SYMBOL, timeframe=frame, feed=DataFeed.IEX, start=midnight))
        today = [row(b) for b in res.data.get(SYMBOL, [])]
        last: dict[str, Any] | None = None
        try:
            t = self.data_client.get_stock_latest_trade(StockLatestTradeRequest(symbol_or_symbols=SYMBOL, feed=DataFeed.IEX))[SYMBOL]
            last = {"t": t.timestamp.timestamp(), "p": float(t.price)}
        except Exception as exc:
            logger.warning("latest QQQ trade unavailable: %s", exc)
        cache["out"], cache["out_at"] = {"symbol": SYMBOL, "source": "alpaca-iex", "as_of": now, "bars": cache["hist"] + today, "last": last}, now
        return cache["out"]

    # -- broker ---------------------------------------------------------
    def _record(self, side: str, qty: float, price: float, stop: float, status: str, note: str) -> None:
        try:
            self.ledger.record_engine_order(candidate_id=0, name="Momentum", symbol=SYMBOL, side=side, qty=int(qty), entry=price, stop=stop, target=0.0, status=status, note=note)
        except Exception as exc:
            logger.warning("momentum ledger write failed: %s", exc)

    def _position(self) -> Any:
        return next((p for p in self.client.get_all_positions() or [] if str(p.symbol).upper() == SYMBOL), None)

    def _recover(self, pos: Any) -> None:
        if pos is None:
            return
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            for order in self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.CLOSED, symbols=[SYMBOL], limit=20)) or []:
                if getattr(order, "filled_at", None):
                    if str(getattr(order, "client_order_id", "") or "").startswith("mom_"):
                        self.side, self.entry = (1 if float(pos.qty) > 0 else -1), float(pos.avg_entry_price)
                    return                               # only the most recent filled order decides
        except Exception as exc:
            logger.debug("momentum recover failed: %s", exc)

    def _enter(self, side: int, price: float, note: str) -> None:
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest, StopLossRequest

        qty = int(math.floor(float(self.client.get_account().equity) * NOTIONAL_PCT / 100.0 / price))
        stop = round(price * (1 - side * STOP_PCT / 100.0), 2)
        word = "buy" if side > 0 else "sell"
        if qty < 1:
            return
        try:
            self.client.submit_order(order_data=MarketOrderRequest(
                symbol=SYMBOL, qty=qty, side=OrderSide.BUY if side > 0 else OrderSide.SELL, time_in_force=TimeInForce.DAY,
                order_class=OrderClass.OTO, stop_loss=StopLossRequest(stop_price=stop), client_order_id=f"mom_{int(time.time())}"))
            self.side, self.entry = side, price
            self._record(word, qty, price, stop, "placed", note)
        except Exception as exc:
            self._record(word, qty, price, stop, "rejected", str(exc)[:220])

    def _exit(self, price: float, reason: str) -> None:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        word = "sell" if self.side > 0 else "buy"
        try:
            for order in self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[SYMBOL])) or []:
                self.client.cancel_order_by_id(order.id)
            pos = self._position()
            qty = abs(float(pos.qty)) if pos is not None else 0.0
            if pos is not None:
                self.client.close_position(SYMBOL)
            self._record(word, qty, self.entry, 0.0, "closed", f"{reason} near {price:.2f} · about {(price - self.entry) * self.side * qty:+.0f}$")
            self.side = 0
        except Exception as exc:
            self._record(word, 0, self.entry, 0.0, "exit_failed", str(exc)[:220])

    # -- one pass -------------------------------------------------------
    def step(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        ny = now.astimezone(NY_TZ)
        minute = ny.hour * 60 + ny.minute
        if ny.weekday() >= 5 or minute < FIRST_CHECK or minute > 16 * 60:
            return
        if minute >= FLAT_BY:
            if self.side:
                self._exit(float(getattr(self._position(), "current_price", 0) or self.entry), "end of day")
            return
        slot = (ny.date().isoformat(), minute // 30)
        if minute % 30 > 4 or slot == self._slot or minute > LAST_CHECK:
            return
        self._slot = slot
        if not bool(getattr(self.client.get_clock(), "is_open", False)):
            self.status["note"] = "market closed today"
            return
        pos = self._position()
        if not self._recovered:
            self._recover(pos)
            self._recovered = True
        if self.side and pos is None:                    # the protective stop (or something else) closed it
            self._record("sell" if self.side > 0 else "buy", 0, self.entry, 0.0, "closed", "position gone: protective stop hit")
            self.side = 0
        bars, day = self.fetch(), ny.date().isoformat()
        target_mso = minute // 30 * 30 - OPEN_MIN
        today, past = today_rows(bars, day), [rows for d, rows in _sessions(bars) if d < day]
        if not today or today[0]["mso"] > 10:
            self.status["note"] = "no bars for today yet"
            return
        done = [r for r in today if r["mso"] <= target_mso]
        area = noise_area(past, today, target_mso)
        if area is None or not done or done[-1]["mso"] < target_mso - 5:
            self.status["note"] = "not enough fresh price history"
            return
        (upper, lower), price = area, done[-1]["close"]
        self.status.update(upper=round(upper, 2), lower=round(lower, 2), price=round(price, 2), last_check=ny.strftime("%H:%M"))
        if self.side > 0 and price < upper:
            self._exit(price, "back inside the noise area")
        elif self.side < 0 and price > lower:
            self._exit(price, "back inside the noise area")
        if self.side:
            self.status["note"] = f"holding {'long' if self.side > 0 else 'short'}"
            ACTIVITY.log("momentum", f"{ny.strftime('%H:%M')} check: QQQ ${price:,.2f} is still {'above' if self.side > 0 else 'below'} the noise area (${lower:,.2f} to ${upper:,.2f}): staying {'long' if self.side > 0 else 'short'}", symbol=SYMBOL)
            return
        if pos is not None and self._position() is not None:
            self.status["note"] = "another desk holds QQQ: standing aside"
            return
        if not study_allows(self._study()):
            self.status["note"] = "not trading: the 3-year test does not currently keep this method on QQQ"
            ACTIVITY.log("momentum", f"{ny.strftime('%H:%M')} check: QQQ ${price:,.2f} · not trading, the 3-year test is not finished or no longer passes", symbol=SYMBOL)
            return
        if self.risk_manager.kill_switch_active:
            self.status["note"] = "kill switch on"
            return
        if price > upper:
            self._enter(1, price, f"above the noise area ({upper:.2f}) at {ny.strftime('%H:%M')}")
        elif price < lower:
            self._enter(-1, price, f"below the noise area ({lower:.2f}) at {ny.strftime('%H:%M')}")
        self.status["note"] = f"holding {'long' if self.side > 0 else 'short'}" if self.side else "inside the noise area: flat"
        ACTIVITY.log("momentum", f"{ny.strftime('%H:%M')} check: QQQ ${price:,.2f} · noise area ${lower:,.2f} to ${upper:,.2f} · {self.status['note']}", symbol=SYMBOL)

    def snapshot(self) -> dict[str, Any]:
        return {"enabled": True, "symbol": SYMBOL, "side": self.side, "entry": self.entry if self.side else 0.0, "allowed": study_allows(self._study()), **self.status}

    async def run(self, stop_event: asyncio.Event) -> None:
        logger.warning("MOMENTUM DESK ON (paper account only): %s, every 30 minutes, flat by 15:45", SYMBOL)
        while not stop_event.is_set():
            try:
                await asyncio.to_thread(self.step)
            except Exception as exc:
                logger.warning("momentum desk pass failed: %s", exc)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=45)
            except asyncio.TimeoutError:
                pass
