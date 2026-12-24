"""Dip desk: buy short-term dips in index, sector, country and bond funds, hold a few days. PAPER ONLY.

The one approach that survived testing here. On 20 years of daily prices for 45 funds, simulated
as a whole account and split by date into train / check / sealed, the rule below returned about
+3.3%, +3.2% and +4.3% a year in the three periods, with about 69% winners, roughly one trade per
trading day, a worst drop of about 14%, and 5 losing years of 21. It stayed positive with costs
four times higher and with nearby settings. A small, steady edge, not a fast one; the past does
not guarantee the future. (The first version, 17 funds and RSI under 10 alone, tested the same
way at about half the trades; this version was chosen for more activity after seeing all three
periods, so its sealed period is no longer an untouched check.)

The rule (fixed here; the desk never changes it):
  buy at the close when  RSI(3) < 20  and  the close is in the bottom 30% of the day's range
                         and the close is above its 200-day average
  sell at the close when the close is above its 5-day average, or after 10 trading days
  protective stop 3 x ATR(14) below the entry, resting at the broker
  0.5% of the account at risk per trade, at most 10% of the account in one fund, at most 10 funds

Trades once a day, a few minutes before the close. Positions are held overnight on purpose, so
the day desk's end-of-day close-out leaves this desk's funds alone.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import date, datetime, timezone
from typing import Any, Callable

from core.activity import ACTIVITY
from core.playbook import NY_TZ

logger = logging.getLogger("dip_desk")

UNIVERSE = ("SPY", "QQQ", "IWM", "DIA", "MDY", "IJR", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "SMH", "XBI", "IBB",
            "XHB", "XRT", "XME", "XOP", "KRE", "KBE", "IYR", "VNQ", "EFA", "EEM", "EWJ", "EWZ", "EWG", "EWU", "FXI", "EWT", "EWY", "EWA",
            "EWC", "TLT", "IEF", "LQD", "HYG", "GLD", "SLV", "GDX", "USO")
RSI_N, RSI_BUY = 3, 20.0
RANGE_BUY = 0.30                 # close in the bottom 30% of the day's high-low range
TREND_DAYS, EXIT_DAYS, MAX_HOLD_DAYS = 200, 5, 10
STOP_ATR = 3.0
RISK_PCT = 0.5                   # half of the owner's 1% per-trade limit
MAX_NOTIONAL_PCT = 10.0
MAX_POSITIONS = 10
ACT_FROM, ACT_UNTIL = (15, 51), (15, 58)      # New York time, after the day desk's close-out starts
REFRESH_SECONDS = 1800
BACKTEST = {"years": 20, "funds": 45, "trades": 5347, "trades_per_year": 255, "win_pct": 69, "per_year_pct": 3.4, "worst_drop_pct": 13.6,
            "losing_years": "5 of 21", "train_pct": 3.3, "check_pct": 3.2, "sealed_pct": 4.3}


def rsi(closes: list[float], n: int = RSI_N) -> float:
    gains = sum(max(0.0, b - a) for a, b in zip(closes[-n - 1:], closes[-n:]))
    losses = sum(max(0.0, a - b) for a, b in zip(closes[-n - 1:], closes[-n:]))
    return 100.0 if losses == 0 else 100.0 - 100.0 / (1.0 + gains / losses)


def evaluate(bars: list[dict[str, float]]) -> dict[str, Any] | None:
    """Today's reading for one fund from daily bars whose last bar is today. None when history is short."""
    if len(bars) < TREND_DAYS + 1:
        return None
    closes = [b["close"] for b in bars]
    close, trend, fast = closes[-1], sum(closes[-TREND_DAYS:]) / TREND_DAYS, sum(closes[-EXIT_DAYS:]) / EXIT_DAYS
    trs = [max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"])) for a, b in zip(bars[-15:], bars[-14:])]
    value, spread = rsi(closes), bars[-1]["high"] - bars[-1]["low"]
    in_range = 0.5 if spread <= 0 else (close - bars[-1]["low"]) / spread
    return {"close": close, "rsi": round(value, 1), "range_pos": round(in_range, 2), "avg200": trend, "avg5": fast, "atr": sum(trs) / len(trs),
            "above_trend": close > trend, "buy": value < RSI_BUY and in_range < RANGE_BUY and close > trend, "exit": close > fast}


def size(equity: float, close: float, atr: float) -> tuple[int, float]:
    """Whole shares and the stop price."""
    stop = close - STOP_ATR * atr
    if equity <= 0 or close <= 0 or atr <= 0 or stop <= 0:
        return 0, 0.0
    return int(math.floor(min(equity * RISK_PCT / 100.0 / (close - stop), equity * MAX_NOTIONAL_PCT / 100.0 / close))), round(stop, 2)


def trading_days_between(start: date, end: date) -> int:
    days, d = 0, start
    while d < end:
        d = date.fromordinal(d.toordinal() + 1)
        days += d.weekday() < 5
    return days


class DipDesk:
    def __init__(self, settings: Any, *, trading_client: Any, risk_manager: Any, ledger: Any,
                 fetch: Callable[[str], list[dict[str, float]]] | None = None) -> None:
        self.settings, self.client, self.risk_manager, self.ledger = settings, trading_client, risk_manager, ledger
        self._fetch = fetch
        self.owned: dict[str, dict[str, Any]] = {}       # fund -> {"entry", "qty", "stop", "opened", "needs_stop"}
        self.table: list[dict[str, Any]] = []
        self.status: dict[str, Any] = {"last_action": "", "last_refresh": 0.0, "note": "starting"}
        self._recovered = False
        self._acted_on: str | None = None

    # -- data -----------------------------------------------------------
    def fetch(self, symbol: str) -> list[dict[str, float]]:
        if self._fetch is not None:
            return self._fetch(symbol)
        from core.quant import fetch_daily

        return fetch_daily(symbol, years=2)

    def refresh(self, now: datetime, need_today: bool = False) -> dict[str, dict[str, Any]]:
        """Read every fund. With `need_today`, a fund whose latest bar is not today's is left out (stale price)."""
        today, readings, table = now.astimezone(NY_TZ).date(), {}, []
        for symbol in UNIVERSE:
            row: dict[str, Any] = {"symbol": symbol, "state": "no data"}
            try:
                bars = self.fetch(symbol)
                r = evaluate(bars)
                fresh = bool(bars) and datetime.fromtimestamp(bars[-1]["ts"], NY_TZ).date() == today
                if r and (fresh or not need_today):
                    readings[symbol] = r
                    held = symbol in self.owned
                    row.update(close=round(r["close"], 2), rsi=r["rsi"], range_pos=r["range_pos"], above_trend=r["above_trend"], fresh=fresh,
                               state=("holding: sell signal" if r["exit"] else "holding") if held else "buy signal" if r["buy"] else
                               "dip, but below its 200-day average" if r["rsi"] < RSI_BUY and r["range_pos"] < RANGE_BUY else "waiting")
                elif r:
                    row["state"] = "no fresh price today"
            except Exception as exc:
                row["state"] = f"no data ({str(exc)[:60]})"
            table.append(row)
            if self._fetch is None:
                time.sleep(0.15)
        self.table = table
        self.status["last_refresh"] = time.time()
        buys = [r["symbol"] for r in table if r["state"] == "buy signal"]
        near = sorted((r for r in table if r.get("rsi") is not None and r.get("above_trend") and r["state"] == "waiting"), key=lambda r: r["rsi"])[:3]
        closest = ", ".join("%s RSI %.0f" % (r["symbol"], r["rsi"]) for r in near)
        line = "Checked %d funds: %d buy signal%s" % (len(table), len(buys), "" if len(buys) == 1 else "s")
        if buys:
            line += " (" + ", ".join(buys) + ")"
        elif closest:
            line += " · closest: " + closest
        if self.owned:
            line += " · holding " + ", ".join(self.owned)
        ACTIVITY.log("dip", line)
        return readings

    # -- broker ---------------------------------------------------------
    def _record(self, symbol: str, side: str, qty: float, entry: float, stop: float, status: str, note: str) -> None:
        try:
            self.ledger.record_engine_order(candidate_id=0, name="Dip desk", symbol=symbol, side=side, qty=int(qty), entry=entry,
                                            stop=stop, target=0.0, status=status, note=note)
        except Exception as exc:
            logger.warning("dip ledger write failed: %s", exc)

    def _recover(self, positions: dict[str, Any]) -> None:
        """After a restart, find this desk's positions again from its own order ids."""
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            orders = self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.CLOSED, symbols=list(UNIVERSE), limit=300)) or []
        except Exception as exc:
            logger.warning("dip desk could not read past orders: %s", exc)
            return
        seen: set[str] = set()
        for order in orders:                                 # newest first
            symbol = str(getattr(order, "symbol", "")).upper()
            if symbol in seen or "buy" not in str(getattr(order, "side", "")).lower() or not getattr(order, "filled_at", None):
                continue
            seen.add(symbol)
            parts = str(getattr(order, "client_order_id", "") or "").split("_")
            if symbol in positions and len(parts) == 4 and parts[0] == "dip":
                pos = positions[symbol]
                self.owned[symbol] = {"entry": float(pos.avg_entry_price), "qty": abs(float(pos.qty)), "stop": float(parts[1]),
                                      "opened": f"{parts[2][:4]}-{parts[2][4:6]}-{parts[2][6:]}", "needs_stop": False}
                self._record(symbol, "buy", abs(float(pos.qty)), float(pos.avg_entry_price), float(parts[1]), "adopted", "found after a restart; stop kept")

    def _buy(self, symbol: str, qty: int, close: float, stop: float, today: date, note: str) -> None:
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest, StopLossRequest

        tag = f"dip_{stop:.2f}_{today.strftime('%Y%m%d')}_{int(time.time())}"
        self.owned[symbol] = {"entry": close, "qty": qty, "stop": stop, "opened": today.isoformat(), "needs_stop": False}   # owned first, so the close-out skips it
        try:
            try:
                self.client.submit_order(order_data=MarketOrderRequest(
                    symbol=symbol, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.GTC, order_class=OrderClass.OTO,
                    stop_loss=StopLossRequest(stop_price=stop), client_order_id=tag))
            except Exception as first:
                logger.warning("dip buy with attached stop refused (%s); buying plain and adding the stop after", first)
                self.client.submit_order(order_data=MarketOrderRequest(
                    symbol=symbol, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.DAY, client_order_id=tag))
                self.owned[symbol]["needs_stop"] = True
            self._record(symbol, "buy", qty, close, stop, "placed", note)
        except Exception as exc:
            del self.owned[symbol]
            self._record(symbol, "buy", qty, close, stop, "rejected", str(exc)[:220])

    def _place_missing_stops(self, positions: dict[str, Any]) -> None:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import StopOrderRequest

        for symbol, t in self.owned.items():
            if t.get("needs_stop") and symbol in positions:
                try:
                    self.client.submit_order(order_data=StopOrderRequest(
                        symbol=symbol, qty=abs(float(positions[symbol].qty)), side=OrderSide.SELL, time_in_force=TimeInForce.GTC, stop_price=t["stop"]))
                    t["needs_stop"] = False
                except Exception as exc:
                    logger.warning("dip stop for %s not placed: %s", symbol, exc)

    def _sell(self, symbol: str, close: float, reason: str) -> None:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        t = self.owned[symbol]
        try:
            for order in self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol])) or []:
                self.client.cancel_order_by_id(order.id)
            self.client.close_position(symbol)
            pnl = (close - t["entry"]) * t["qty"]
            self._record(symbol, "sell", t["qty"], t["entry"], t["stop"], "closed", f"{reason} near {close:.2f} · about {pnl:+.0f}$")
            del self.owned[symbol]
        except Exception as exc:
            self._record(symbol, "sell", t["qty"], t["entry"], t["stop"], "exit_failed", str(exc)[:220])

    # -- one pass -------------------------------------------------------
    def step(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        ny = now.astimezone(NY_TZ)
        positions = {str(p.symbol).upper(): p for p in self.client.get_all_positions() or []}
        if not self._recovered:
            self._recover(positions)
            self._recovered = True
        for symbol in [s for s, t in self.owned.items() if s not in positions and t.get("fresh_order") and time.time() - t["fresh_order"] > 600]:
            t = self.owned.pop(symbol)
            self._record(symbol, "buy", t["qty"], t["entry"], t["stop"], "unfilled", "the buy order never filled")
        for symbol in [s for s, t in self.owned.items() if s not in positions and not t.get("fresh_order")]:
            t = self.owned.pop(symbol)                        # the broker-side stop closed it
            self._record(symbol, "sell", t["qty"], t["entry"], t["stop"], "closed", f"stop hit near {t['stop']:.2f} · about {(t['stop'] - t['entry']) * t['qty']:+.0f}$")
        for symbol, t in self.owned.items():
            if symbol in positions:
                t.pop("fresh_order", None)
                t["entry"], t["qty"] = float(positions[symbol].avg_entry_price), abs(float(positions[symbol].qty))
        self._place_missing_stops(positions)
        in_window = ny.weekday() < 5 and ACT_FROM <= (ny.hour, ny.minute) <= ACT_UNTIL
        if in_window and self._acted_on != ny.date().isoformat():
            if not bool(getattr(self.client.get_clock(), "is_open", False)):
                self.status["note"] = "market closed today"
                self._acted_on = ny.date().isoformat()
                return
            self._acted_on = ny.date().isoformat()
            self._act(now, ny.date(), positions)
        elif time.time() - float(self.status.get("last_refresh") or 0.0) > REFRESH_SECONDS:
            self.refresh(now)
            self.status["note"] = "watching; it trades once a day at 3:51 PM New York time"

    def _act(self, now: datetime, today: date, positions: dict[str, Any]) -> None:
        readings = self.refresh(now, need_today=True)
        sold = bought = 0
        for symbol in list(self.owned):
            r, t = readings.get(symbol), self.owned[symbol]
            held = trading_days_between(date.fromisoformat(t["opened"]), today)
            if symbol in positions and r and (r["exit"] or held >= MAX_HOLD_DAYS):
                self._sell(symbol, r["close"], "closed above its 5-day average" if r["exit"] else f"held {held} days")
                sold += 1
        if self.risk_manager.kill_switch_active:
            self.status.update(note="kill switch on: no new buys", last_action=f"{today.isoformat()}: sold {sold}, kill switch blocked buys")
            return
        equity = float(self.client.get_account().equity)
        for symbol, r in sorted(((s, r) for s, r in readings.items() if r["buy"]), key=lambda x: x[1]["rsi"]):
            if len(self.owned) >= MAX_POSITIONS:
                break
            if symbol in self.owned or symbol in positions:
                continue                                      # never stack on a position, ours or the day desk's
            qty, stop = size(equity, r["close"], r["atr"])
            if qty < 1:
                continue
            self._buy(symbol, qty, r["close"], stop, today, f"RSI(3) {r['rsi']:.0f}, closed near the day's low, above its 200-day average · stop {stop:.2f}")
            if symbol in self.owned:
                self.owned[symbol]["fresh_order"] = time.time()
                bought += 1
        ACTIVITY.log("dip", f"3:51 PM trade window: bought {bought}, sold {sold}; {len(readings)} of {len(UNIVERSE)} funds had fresh prices", kind="decision")
        self.status.update(note="traded for today", last_action=f"{today.isoformat()}: bought {bought}, sold {sold}, {len(readings)} of {len(UNIVERSE)} funds had fresh prices")

    def check_stops(self, max_age: float = 60.0) -> dict[str, float | None]:
        """Read-only: ask the broker which held funds really have a stop order resting. Changes nothing.
        Result per fund: the resting stop price, or None when no stop order is there. Kept for the dashboard."""
        seen = self.__dict__.setdefault("_stops_seen", {"at": 0.0, "by": {}, "ok": False})
        if not self.owned:
            seen.update(at=time.time(), by={}, ok=True)
            return seen["by"]
        if time.time() - seen["at"] < max_age:
            return seen["by"]
        seen["at"] = time.time()
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            orders = self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=list(self.owned))) or []
        except Exception as exc:
            seen["ok"] = False                                      # unknown is shown as unknown, never as "fine"
            logger.warning("dip desk stop check failed: %s", exc)
            return seen["by"]
        by: dict[str, float | None] = {s: None for s in self.owned}
        for o in orders:
            symbol, price = str(getattr(o, "symbol", "")).upper(), getattr(o, "stop_price", None)
            if symbol in by and price is not None and str(getattr(o, "side", "")).lower().endswith("sell"):
                by[symbol] = float(price)
        for symbol, price in by.items():
            if price is None and seen["ok"] and seen["by"].get(symbol, 0.0) is not None:
                ACTIVITY.log("dip", f"WARNING: no stop order is resting at the broker for {symbol}", kind="error", symbol=symbol)
        seen.update(by=by, ok=True)
        return by

    def _stop_state(self, symbol: str) -> bool | None:
        seen = self.__dict__.get("_stops_seen")
        if not seen or not seen["ok"] or symbol not in seen["by"]:
            return None
        return seen["by"][symbol] is not None

    def snapshot(self) -> dict[str, Any]:
        return {"enabled": True, **self.status, "backtest": BACKTEST, "table": self.table,
                "rule": {"rsi_n": RSI_N, "rsi_buy": RSI_BUY, "range_buy": RANGE_BUY, "cap_pct": MAX_NOTIONAL_PCT, "stop_atr": STOP_ATR, "risk_pct": RISK_PCT, "max_positions": MAX_POSITIONS, "max_hold_days": MAX_HOLD_DAYS},
                "open": [{"symbol": s, **{k: t[k] for k in ("entry", "qty", "stop", "opened")}, "stop_at_broker": self._stop_state(s)} for s, t in self.owned.items()]}

    async def run(self, stop_event: asyncio.Event) -> None:
        logger.warning("DIP DESK ON (paper account only): %d funds, once a day before the close", len(UNIVERSE))
        while not stop_event.is_set():
            try:
                await asyncio.to_thread(self.step)
                await asyncio.to_thread(self.check_stops)
            except Exception as exc:
                logger.warning("dip desk pass failed: %s", exc)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=30)
            except asyncio.TimeoutError:
                pass
