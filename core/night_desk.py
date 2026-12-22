"""Night desk: paper trading outside regular stock hours.

Owner-enabled (the owner lifted the closed-market gate for the PAPER account only):
* Crypto, 24/7, long only (spot crypto cannot be shorted at the broker).
* Stocks in pre-market, after-hours and the overnight session, when the price feed is live.

The broker does not accept stop-loss (bracket) orders in these sessions or for crypto, so this
desk keeps every stop and target itself: it checks prices once a minute and closes the trade.
If the desk is down, nothing is watching those stops. That is why every night trade uses the
small probe size, and why this can never run with real money.

Chart-structure setups (`chart_signal`): bounces off support / resistance, breakouts through a
level, and trend pullbacks. Levels come from 1-hour swing highs and lows for crypto (entries are
timed on 15-minute bars) and from the 5-minute bars for stocks. The stop sits beyond the level,
the target is the next level. The owner asked for this so the desk trades often and can be
watched. Replayed on 60 days of real crypto prices it LOST about 0.3R per trade after fees
(about 0.5% in and out), roughly 7 trades a day; tighter stops lost more. Stocks have not been
tested on night data at all. `core/crypto_study.py` searches 432 variations of these setups
once a day; on 177 days of prices none made money after fees in both its training and check
periods. Until one does, these hand-written setups trade at a quarter of probe size.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from core.activity import ACTIVITY
from core.dip_desk import UNIVERSE as DIP_UNIVERSE
from core.playbook import NY_TZ

logger = logging.getLogger("trading_desk.night")

CRYPTO_SYMBOLS = ("BTC/USD", "ETH/USD", "SOL/USD", "AVAX/USD", "LINK/USD", "DOGE/USD")
RISK_PCT = 0.025                 # unproven hand-written setups: about $25 risk on a $100k account
PROVEN_RISK_PCT = 0.10           # a searched rule that also made money in its sealed period
MAX_NOTIONAL_PCT = 5.0        # never more than 5% of the account in one night position
MAX_POSITIONS = 5
TARGET_R = 2.0
MAX_HOLD_HOURS = {"crypto": 24.0, "stock": 8.0}
BAR_MINUTES = {"crypto": 15, "stock": 5}
COOLDOWN_SECONDS = 1800
PENDING_SECONDS = 180         # an unfilled extended-hours order is cancelled after this
STALE_BAR_MINUTES = 20
MIN_STOP_PCT = {"crypto": 0.03, "stock": 0.003}
STOCK_SCAN_SYMBOLS = 12


# ---------------------------------------------------------------- pure logic
def _ema(values: list[float], n: int) -> list[float]:
    k, out = 2.0 / (n + 1), [values[0]]
    for v in values[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def night_signal(bars: list[dict[str, float]], *, asset: str, allow_short: bool) -> dict[str, Any] | None:
    """Trend-pullback setup on completed bars (1-hour for crypto, 5-minute for stocks)."""
    if len(bars) < 60:
        return None
    closes = [b["close"] for b in bars]
    e9, e20, e50 = _ema(closes, 9), _ema(closes, 20), _ema(closes, 50)
    trs = [max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"])) for a, b in zip(bars[-15:], bars[-14:])]
    atr = sum(trs) / len(trs)
    last, prev, price = bars[-1], bars[-2], closes[-1]
    if atr <= 0 or price <= 0:
        return None
    if asset == "stock":
        avg_vol = sum(b["volume"] for b in bars[-21:-1]) / 20.0
        if last["volume"] < max(avg_vol, 1000.0):        # dead tape: no participation, no trade
            return None
    risk = max(1.5 * atr, price * MIN_STOP_PCT[asset])
    recent, recent_e9 = bars[-3:], e9[-3:]
    for sign in ((1, -1) if allow_short else (1,)):
        trend = (e20[-1] - e50[-1]) * sign > 0 and (e20[-1] - e20[-6]) * sign > 0
        touched = any((b["low"] <= e * 1.0005) if sign > 0 else (b["high"] >= e * 0.9995) for b, e in zip(recent, recent_e9))
        held = all((b["close"] - e50[-1]) * sign > 0 for b in recent)
        turned = (price - e9[-1]) * sign > 0 and (price - last["open"]) * sign > 0 and (price - prev["close"]) * sign > 0
        extended = (price - e20[-1]) * sign / atr > 2.5
        if trend and touched and held and turned and not extended:
            return {
                "direction": "LONG" if sign > 0 else "SHORT", "entry": price, "risk": risk,
                "stop": price - sign * risk, "target": price + sign * risk * TARGET_R,
                "note": f"pullback to the 9-bar average in a {'15-minute' if asset == 'crypto' else '5-minute'} {'up' if sign > 0 else 'down'}trend",
            }
    return None


def find_levels(bars: list[dict[str, float]], *, wing: int = 3, merge_pct: float = 0.006) -> list[dict[str, float]]:
    """Support / resistance from confirmed swing highs and lows, merged when within `merge_pct`.

    A swing needs `wing` lower highs (or higher lows) on BOTH sides, so the newest `wing` bars can
    never create a level: no look-ahead.
    """
    pivots: list[float] = []
    for i in range(wing, len(bars) - wing):
        window = bars[i - wing: i + wing + 1]
        if bars[i]["high"] >= max(b["high"] for b in window):
            pivots.append(bars[i]["high"])
        if bars[i]["low"] <= min(b["low"] for b in window):
            pivots.append(bars[i]["low"])
    levels: list[dict[str, float]] = []
    for p in sorted(pivots):
        if levels and p <= levels[-1]["price"] * (1 + merge_pct):
            last = levels[-1]
            last["price"] = (last["price"] * last["touches"] + p) / (last["touches"] + 1)
            last["touches"] += 1
        else:
            levels.append({"price": p, "touches": 1})
    return levels


def _rsi(closes: list[float], n: int = 14) -> float:
    gains = [max(0.0, b - a) for a, b in zip(closes[-n - 1:], closes[-n:])]
    losses = [max(0.0, a - b) for a, b in zip(closes[-n - 1:], closes[-n:])]
    return 100.0 if sum(losses) == 0 else 100.0 - 100.0 / (1.0 + sum(gains) / sum(losses))


def chart_signal(fast: list[dict[str, float]], slow: list[dict[str, float]], *, asset: str, allow_short: bool,
                 min_stop_pct: float | None = None, levels: list[dict[str, float]] | None = None) -> tuple[dict[str, Any] | None, str, list[dict[str, float]]]:
    """Chart-structure setups. Returns (plan or None, what the desk sees, the levels).

    `slow` bars define support and resistance; `fast` bars time the entry.
      bounce    price tests a level and turns back with a strong bar (momentum was washed out)
      breakout  price closes through a level it had been held by
      pullback  a dip to the 9-bar average inside a trend
    The stop goes beyond the level (never tighter than the fee-aware minimum); the target is the
    next level that pays at least 1.5 times the risk, else 2 times the risk.
    """
    if len(fast) < 60 or len(slow) < 30:
        return None, "waiting for enough price history", []
    levels = find_levels(slow) if levels is None else levels
    closes = [b["close"] for b in fast]
    last, prev, price = fast[-1], fast[-2], closes[-1]
    trs = [max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"])) for a, b in zip(fast[-15:], fast[-14:])]
    atr = sum(trs) / len(trs)
    if atr <= 0 or price <= 0:
        return None, "no price movement to measure", levels
    if asset == "stock":
        avg_vol = sum(b["volume"] for b in fast[-21:-1]) / 20.0
        if last["volume"] < max(avg_vol, 1000.0):
            return None, "too little volume to trust a move", levels
    min_risk, rsi_now, rsi_low, rsi_high = price * (MIN_STOP_PCT[asset] if min_stop_pct is None else min_stop_pct), _rsi(closes), min(_rsi(closes[:k]) for k in range(len(closes) - 3, len(closes) + 1)), max(_rsi(closes[:k]) for k in range(len(closes) - 3, len(closes) + 1))
    below = [lv["price"] for lv in levels if lv["price"] < price]
    above = [lv["price"] for lv in levels if lv["price"] > price]

    def plan(sign: int, kind: str, anchor: float, note: str) -> dict[str, Any] | None:
        risk = max(abs(price - (anchor - sign * 0.25 * atr)), min_risk)
        ahead = sorted(above if sign > 0 else below, key=lambda lv: abs(lv - price))
        target = next((lv for lv in ahead if abs(lv - price) >= 1.5 * risk), price + sign * 2.0 * risk)
        if abs(target - price) > 4.0 * risk:
            target = price + sign * 4.0 * risk
        return {"direction": "LONG" if sign > 0 else "SHORT", "kind": kind, "entry": price, "risk": risk,
                "stop": price - sign * risk, "target": target, "note": note}

    for sign in ((1, -1) if allow_short else (1,)):
        side = below if sign > 0 else above          # the levels price is standing on
        strong = (price - last["open"]) * sign > 0 and (price - prev["close"]) * sign > 0 and abs(price - last["open"]) >= 0.25 * atr
        if side:
            level = max(side) if sign > 0 else min(side)
            tested = min(b["low"] for b in fast[-3:]) <= level * 1.004 if sign > 0 else max(b["high"] for b in fast[-3:]) >= level * 0.996
            washed = rsi_low < 42 if sign > 0 else rsi_high > 58
            if tested and strong and washed:
                extreme = min(b["low"] for b in fast[-3:]) if sign > 0 else max(b["high"] for b in fast[-3:])
                word = "support" if sign > 0 else "resistance"
                return plan(sign, "bounce", min(level, extreme) if sign > 0 else max(level, extreme),
                            f"bounce off {word} {level:.6g}: tested it and turned with a strong bar"), f"{word} bounce at {level:.6g}", levels
            # breakout: the level just below (long) was above the previous three closes
            held = all((b["close"] - level) * sign <= 0 for b in fast[-4:-1])
            if held and (price - level * (1 + sign * 0.001)) * sign > 0 and strong and (price - level) * sign < 1.5 * atr:
                word = "resistance" if sign > 0 else "support"
                return plan(sign, "breakout", level, f"breakout through {word} {level:.6g} after being held by it"), f"breakout through {level:.6g}", levels
    pull = night_signal(fast, asset=asset, allow_short=allow_short)
    if pull:
        sign = 1 if pull["direction"] == "LONG" else -1
        return plan(sign, "pullback", price - sign * 1.5 * atr, pull["note"]), "trend pullback", levels
    sup, res = (max(below) if below else None), (min(above) if above else None)
    where = "between " + " and ".join(x for x in (f"support {sup:.6g}" if sup else "", f"resistance {res:.6g}" if res else "") if x) if (sup or res) else "with no clear levels nearby"
    return None, f"waiting: price is {where}, RSI {rsi_now:.0f}, no bounce, breakout or pullback yet", levels


def size_position(equity: float, price: float, risk: float, *, asset: str, risk_pct: float | None = None) -> float:
    """Units to trade: probe risk, capped by notional. Whole shares for stocks."""
    if equity <= 0 or price <= 0 or risk <= 0:
        return 0.0
    qty = min(equity * (RISK_PCT if risk_pct is None else risk_pct) / 100.0 / risk, equity * MAX_NOTIONAL_PCT / 100.0 / price)
    if asset == "stock":
        return float(math.floor(qty))
    qty = math.floor(qty * 1e6) / 1e6
    return qty if qty * price >= 10.0 else 0.0


def stock_session(now: datetime | None = None) -> str:
    """pre | regular | after | overnight | closed, by New York clock (holidays are left to the broker)."""
    ny = (now or datetime.now(timezone.utc)).astimezone(NY_TZ)
    wd, m = ny.weekday(), ny.hour * 60 + ny.minute
    if wd == 5 or (wd == 6 and m < 20 * 60) or (wd == 4 and m >= 20 * 60):
        return "closed"
    if wd == 6:
        return "overnight"
    if m < 4 * 60 or m >= 20 * 60:
        return "overnight"
    if m < 9 * 60 + 30:
        return "pre"
    if m < 16 * 60:
        return "regular"
    return "after"


def _pos_symbol(symbol: str) -> str:
    return symbol.replace("/", "").upper()


# ---------------------------------------------------------------- the desk
class NightDesk:
    def __init__(self, settings: Any, *, trading_client: Any, risk_manager: Any, ledger: Any,
                 stock_data_client: Any = None, crypto_data_client: Any = None) -> None:
        self.settings = settings
        self.client = trading_client
        self.risk_manager = risk_manager
        self.ledger = ledger
        self.stock_data = stock_data_client
        self.crypto_data = crypto_data_client
        self.trades: dict[str, dict[str, Any]] = {}     # keyed by position symbol (BTCUSD, NVDA)
        self.cooldown: dict[str, float] = {}
        self._seen_bar: dict[str, float] = {}           # last bar already judged, per symbol
        self._crypto_hist: dict[str, list[dict[str, float]]] = {}
        self._crypto_fast: dict[str, list[dict[str, float]]] = {}
        self.charts: dict[str, dict[str, Any]] = {}     # what the desk sees per symbol, for the screen
        self.crypto_study: dict[str, Any] = {"status": "not_run", "locked": []}
        self.entries_enabled = bool(getattr(settings, "night_new_entries", True))
        self._stock_last: dict[str, dict[str, float]] = {}
        self._prices: tuple[float, list[dict[str, Any]]] = (0.0, [])
        self._minute: tuple[float, dict[str, list[list[float]]]] = (0.0, {})
        self.status: dict[str, Any] = {"enabled": True, "crypto": "starting", "stocks": "starting", "closed_today": 0, "last_scan": None}
        self._adopted = False
        self._last_scan_slot = -1

    # -- data -----------------------------------------------------------
    def _bars(self, rows: Any, bar_seconds: int = 300) -> list[dict[str, float]]:
        out = [{"ts": r.timestamp.timestamp(), "open": float(r.open), "high": float(r.high), "low": float(r.low),
                "close": float(r.close), "volume": float(r.volume)} for r in rows or []]
        now = time.time()
        while out and out[-1]["ts"] + bar_seconds > now:  # drop the bar that is still forming
            out.pop()
        return out

    def crypto_bars(self) -> dict[str, list[dict[str, float]]]:
        from alpaca.data.requests import CryptoBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        if self.crypto_data is None:
            from alpaca.data.historical import CryptoHistoricalDataClient

            self.crypto_data = CryptoHistoricalDataClient()
        res = self.crypto_data.get_crypto_bars(CryptoBarsRequest(
            symbol_or_symbols=list(CRYPTO_SYMBOLS), timeframe=TimeFrame(1, TimeFrameUnit.Hour),
            start=datetime.now(timezone.utc) - timedelta(days=6)))
        self._crypto_hist = {s: self._bars(rows, 3600) for s, rows in res.data.items()}
        fast = self.crypto_data.get_crypto_bars(CryptoBarsRequest(
            symbol_or_symbols=list(CRYPTO_SYMBOLS), timeframe=TimeFrame(15, TimeFrameUnit.Minute),
            start=datetime.now(timezone.utc) - timedelta(hours=40)))
        self._crypto_fast = {s: self._bars(rows, 900) for s, rows in fast.data.items()}
        return self._crypto_fast

    def stock_bars(self, symbols: list[str], session: str) -> dict[str, list[dict[str, float]]]:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        if self.stock_data is None:
            return {}
        feeds = ("OVERNIGHT", "BOATS", "IEX") if session == "overnight" else ("IEX",)
        for name in feeds:
            feed = getattr(DataFeed, name, None)
            if feed is None:
                continue
            try:
                res = self.stock_data.get_stock_bars(StockBarsRequest(
                    symbol_or_symbols=symbols, timeframe=TimeFrame(5, TimeFrameUnit.Minute),
                    start=datetime.now(timezone.utc) - timedelta(hours=10), feed=feed))
            except Exception as exc:
                logger.debug("night stock bars via %s failed: %s", name, exc)
                continue
            out = {s: self._bars(rows) for s, rows in res.data.items()}
            fresh = {s: b for s, b in out.items() if b and time.time() - b[-1]["ts"] < (STALE_BAR_MINUTES + 5) * 60}
            if fresh:
                self._stock_last = {s: {"price": b[-1]["close"], "ts": b[-1]["ts"] + 300, "session": session} for s, b in fresh.items()}
                return fresh
        return {}

    # -- broker ---------------------------------------------------------
    def _record(self, trade: dict[str, Any], status: str, note: str = "") -> None:
        try:
            self.ledger.record_engine_order(
                candidate_id=0, name=f"Night {trade['asset']}", symbol=trade["symbol"], side="buy" if trade["direction"] == "LONG" else "sell",
                qty=max(1, int(round(trade["qty"]))) if trade["asset"] == "stock" else int(trade["qty"]), entry=trade["entry"], stop=trade["stop"],
                target=trade["target"], status=status, note=(f"qty {trade['qty']:g} · " if trade["asset"] == "crypto" else "") + note)
        except Exception as exc:
            logger.warning("night ledger write failed: %s", exc)

    def _submit_entry(self, trade: dict[str, Any], extended: bool) -> Any:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import LimitOrderRequest, MarketOrderRequest

        side = OrderSide.BUY if trade["direction"] == "LONG" else OrderSide.SELL
        if trade["asset"] == "crypto":
            # The plan rides in the order id so a restart can restore the real stop and target.
            tag = f"night_{trade['stop']:.8g}_{trade['target']:.8g}_{trade.get('hold_hours', MAX_HOLD_HOURS['crypto']):g}_{int(time.time())}"
            return self.client.submit_order(order_data=MarketOrderRequest(
                symbol=trade["symbol"], qty=trade["qty"], side=side, time_in_force=TimeInForce.GTC, client_order_id=tag))
        sign = 1 if trade["direction"] == "LONG" else -1
        return self.client.submit_order(order_data=LimitOrderRequest(
            symbol=trade["symbol"], qty=int(trade["qty"]), side=side, time_in_force=TimeInForce.DAY,
            limit_price=round(trade["entry"] * (1 + sign * 0.001), 2), extended_hours=extended))

    def _submit_exit(self, key: str, trade: dict[str, Any], price: float, session: str) -> None:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import LimitOrderRequest

        if trade["asset"] == "crypto" or session == "regular":
            self.client.close_position(key)
            return
        sign = 1 if trade["direction"] == "LONG" else -1
        self.client.submit_order(order_data=LimitOrderRequest(
            symbol=trade["symbol"], qty=int(trade["qty"]), side=OrderSide.SELL if sign > 0 else OrderSide.BUY,
            time_in_force=TimeInForce.DAY, limit_price=round(price * (1 - sign * 0.003), 2), extended_hours=True))

    def _cancel_symbol_orders(self, symbol: str) -> None:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        for order in self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol])) or []:
            try:
                self.client.cancel_order_by_id(order.id)
            except Exception as exc:
                logger.debug("night cancel failed: %s", exc)

    # -- one pass -------------------------------------------------------
    def step(self, now: datetime | None = None) -> None:
        """Manage open night trades, then look for new ones. Synchronous; run in a thread."""
        now = now or datetime.now(timezone.utc)
        session = stock_session(now)
        positions = {str(p.symbol).upper(): p for p in self.client.get_all_positions() or []}
        if not self._adopted:
            self._adopt(positions, session, now)
            self._adopted = True
        self._manage(positions, session, now)
        slot = int(now.timestamp() // 300)
        if slot != self._last_scan_slot and now.timestamp() % 300 >= 20:     # once per 5-minute bar, after it closes
            self._last_scan_slot = slot
            self._scan(positions, session, now)

    def _adopt(self, positions: dict[str, Any], session: str, now: datetime) -> None:
        """After a restart, take over night positions left in the account so their stops are watched again."""
        for key, p in positions.items():
            is_crypto = "crypto" in str(getattr(p, "asset_class", "")).lower()
            if not is_crypto and (session == "regular" or key in DIP_UNIVERSE):
                continue                                    # day-desk positions keep their bracket; dip-desk funds are not ours
            qty, entry = float(p.qty), float(p.avg_entry_price)
            sign, pct = (1 if qty >= 0 else -1), (MIN_STOP_PCT["crypto"] if is_crypto else 0.01)
            symbol = next((s for s in CRYPTO_SYMBOLS if _pos_symbol(s) == key), key)
            stop, target, hold, note = entry * (1 - sign * pct), entry * (1 + sign * pct * TARGET_R), None, "found after a restart; default stop and target applied"
            saved = self._saved_plan(symbol) if is_crypto else None
            if saved and (saved[0] - entry) * sign < 0 < (saved[1] - entry) * sign:
                stop, target, hold, note = saved[0], saved[1], saved[2], "found after a restart; original stop and target restored"
            self.trades[key] = {"symbol": symbol, "asset": "crypto" if is_crypto else "stock", "direction": "LONG" if sign > 0 else "SHORT",
                                "qty": abs(qty), "entry": entry, "stop": stop, "target": target,
                                "state": "open", "opened": now.timestamp(), "order_id": None}
            if hold:
                self.trades[key]["hold_hours"] = hold
            self._record(self.trades[key], "adopted", note)

    def _saved_plan(self, symbol: str) -> tuple[float, float, float] | None:
        """Stop, target and holding time from the entry order's id (see `_submit_entry`)."""
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            for order in self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.CLOSED, symbols=[symbol], limit=30)) or []:
                parts = str(getattr(order, "client_order_id", "") or "").split("_")
                if len(parts) == 5 and parts[0] == "night" and "buy" in str(getattr(order, "side", "")).lower() and getattr(order, "filled_at", None):
                    return float(parts[1]), float(parts[2]), float(parts[3])
        except Exception as exc:
            logger.debug("night saved-plan lookup failed: %s", exc)
        return None

    def _crypto_marks(self) -> dict[str, float]:
        """Live bid per crypto position. The broker's own position price is its last trade, which can be
        many minutes old on a quiet coin, so stops judged on it fire late."""
        try:
            from alpaca.data.requests import CryptoLatestQuoteRequest

            if self.crypto_data is None:
                from alpaca.data.historical import CryptoHistoricalDataClient

                self.crypto_data = CryptoHistoricalDataClient()
            quotes = self.crypto_data.get_crypto_latest_quote(CryptoLatestQuoteRequest(symbol_or_symbols=list(CRYPTO_SYMBOLS)))
            return {_pos_symbol(s): float(q.bid_price) for s, q in quotes.items()
                    if q.bid_price and time.time() - q.timestamp.timestamp() < 120}
        except Exception as exc:
            logger.debug("night crypto marks failed: %s", exc)
            return {}

    def _manage(self, positions: dict[str, Any], session: str, now: datetime) -> None:
        marks = self._crypto_marks() if any(t["asset"] == "crypto" and t["state"] != "pending" for t in self.trades.values()) else {}
        for key, t in list(self.trades.items()):
            pos, age = positions.get(key), now.timestamp() - t["opened"]
            if t["state"] == "pending":
                if pos is not None:
                    fill, sign = float(pos.avg_entry_price), (1 if t["direction"] == "LONG" else -1)
                    risk = abs(t["entry"] - t["stop"])
                    t.update(state="open", entry=fill, qty=abs(float(pos.qty)), stop=fill - sign * risk, target=fill + sign * risk * t.get("rr", TARGET_R))
                elif age > PENDING_SECONDS:
                    self._cancel_symbol_orders(t["symbol"])
                    self._record(t, "unfilled", "entry order did not fill; cancelled")
                    del self.trades[key]
                continue
            if pos is None:                                  # closed by us (exit filled) or by the end-of-day flatten
                self._finish(key, t, t.get("exit_price") or t["entry"], t.get("exit_reason") or "closed outside the night desk")
                continue
            price, sign = marks.get(key) or float(pos.current_price), (1 if t["direction"] == "LONG" else -1)
            if t["state"] == "closing":
                if now.timestamp() - t["closing_at"] > PENDING_SECONDS:      # exit limit did not fill: re-price it
                    self._cancel_symbol_orders(t["symbol"])
                    t["state"] = "open"
                else:
                    continue
            reason = None
            if (price - t["stop"]) * sign <= 0:
                reason = "stop"
            elif (price - t["target"]) * sign >= 0:
                reason = "target"
            elif age > t.get("hold_hours", MAX_HOLD_HOURS[t["asset"]]) * 3600:
                reason = "time"
            if reason:
                try:
                    self._submit_exit(key, t, price, session)
                    t.update(state="closing", closing_at=now.timestamp(), exit_price=price, exit_reason=reason)
                except Exception as exc:
                    logger.warning("night exit failed for %s: %s", key, exc)
                    self._record(t, "exit_failed", str(exc)[:200])

    def _finish(self, key: str, t: dict[str, Any], exit_price: float, reason: str) -> None:
        sign = 1 if t["direction"] == "LONG" else -1
        pnl = (exit_price - t["entry"]) * sign * t["qty"]
        risk = abs(t["entry"] - t["stop"]) or 1e-9
        self._record(t, "closed", f"{reason} at {exit_price:.4g} · {pnl:+.2f}$ · {(exit_price - t['entry']) * sign / risk:+.2f}R")
        self.status["closed_today"] = int(self.status.get("closed_today", 0)) + 1
        self.cooldown[key] = time.time()
        del self.trades[key]

    def _scan(self, positions: dict[str, Any], session: str, now: datetime) -> None:
        self.status["last_scan"] = now.isoformat()
        if self.risk_manager.kill_switch_active:
            self.status.update(crypto="kill switch on", stocks="kill switch on")
            return
        universes: list[tuple[str, dict[str, list[dict[str, float]]]]] = []
        try:
            universes.append(("crypto", self.crypto_bars()))
            self.status["crypto"] = "trading 24/7"
        except Exception as exc:
            self.status["crypto"] = f"no price data ({str(exc)[:80]})"
        if session in ("pre", "after", "overnight"):
            try:
                symbols = list(self.settings.watchlist_symbols)[:STOCK_SCAN_SYMBOLS]
                bars = self.stock_bars(symbols, session)
                universes.append(("stock", bars))
                self.status["stocks"] = f"{session} session · live prices for {len(bars)} of {len(symbols)} stocks" if bars else f"{session} session · no live prices on this data plan"
            except Exception as exc:
                self.status["stocks"] = f"{session} session · no price data ({str(exc)[:80]})"
        else:
            self.status["stocks"] = "regular hours: the day desk is trading" if session == "regular" else "stock market closed (weekend)"
        equity = float(self.client.get_account().equity)
        for asset, universe in universes:
            for symbol, bars in universe.items():
                key = _pos_symbol(symbol)
                if len(self.trades) >= MAX_POSITIONS:
                    return
                if not bars or now.timestamp() - bars[-1]["ts"] > (STALE_BAR_MINUTES + 2 * BAR_MINUTES[asset]) * 60:
                    continue
                if key in self.trades or key in positions:
                    self.charts.setdefault(symbol, {})["see"] = "in a trade: watching the stop and target"
                    continue
                if self._seen_bar.get(key) == bars[-1]["ts"]:
                    continue                                # this bar was already judged
                self._seen_bar[key] = bars[-1]["ts"]
                slow = (self._crypto_hist.get(symbol) or bars) if asset == "crypto" else bars
                plan, see, levels = chart_signal(bars[-100:], slow[-120:], asset=asset, allow_short=asset == "stock")
                price = bars[-1]["close"]
                near = sorted(levels, key=lambda lv: abs(lv["price"] - price))[:6]
                self.charts[symbol] = {"see": see, "asset": asset, "levels": [{"price": lv["price"], "touches": lv["touches"]} for lv in near]}
                ACTIVITY.log("night", f"{symbol.replace('/USD', '')} ${price:,.6g}: {see}" + ("" if not plan or self.entries_enabled else " · seen but not traded (paused)"), symbol=symbol, key=f"night:{symbol}")
                rule_plan = self._rule_plan(symbol, bars) if asset == "crypto" else None
                if plan and not rule_plan and not self.entries_enabled:
                    self.charts[symbol]["see"] = f"{see}: not traded (hand-written setups are paused; they lose money in replay)"
                    continue
                plan = rule_plan or plan                             # a searched rule beats the hand-written setup
                if not plan or (asset == "stock" and symbol in DIP_UNIVERSE):
                    continue
                if time.time() - self.cooldown.get(key, 0.0) < COOLDOWN_SECONDS:
                    self.charts[symbol]["see"] = see + " (cooling down after the last trade)"
                    continue
                qty = size_position(equity, plan["entry"], plan["risk"], asset=asset, risk_pct=plan.get("risk_pct"))
                trade = {"symbol": symbol, "asset": asset, "direction": plan["direction"], "qty": qty, "entry": plan["entry"],
                         "stop": plan["stop"], "target": plan["target"], "rr": abs(plan["target"] - plan["entry"]) / plan["risk"],
                         "kind": plan["kind"], "state": "pending", "opened": now.timestamp(), "order_id": None,
                         "hold_hours": plan.get("hold_h", MAX_HOLD_HOURS[asset])}
                if qty <= 0:
                    self._record(trade, "blocked", "size is zero")
                    continue
                try:
                    order = self._submit_entry(trade, extended=True)
                    trade["order_id"] = str(getattr(order, "id", ""))
                    self.trades[key] = trade
                    self._record(trade, "placed", plan["note"])
                    logger.info("NIGHT paper order: %s %s x%s", plan["direction"], symbol, qty)
                except Exception as exc:
                    self.cooldown[key] = time.time()
                    self._record(trade, "rejected", str(exc)[:220])

    def _rule_plan(self, symbol: str, bars15: list[dict[str, float]]) -> dict[str, Any] | None:
        """A plan from a rule the crypto search locked (made money after fees in training and in the check period)."""
        from core.crypto_study import hourly_trend

        hourly = self._crypto_hist.get(symbol) or []
        for rule in (self.crypto_study.get("locked") or []):
            fast = bars15 if rule["frame"] == 15 else hourly
            if len(fast) < 60 or len(hourly) < 60:
                continue
            if rule["frame"] == 60:
                if self._seen_bar.get(symbol + ":1h") == fast[-1]["ts"]:
                    continue
                self._seen_bar[symbol + ":1h"] = fast[-1]["ts"]
            raw, _, _ = chart_signal(fast[-100:], hourly[-120:], asset="crypto", allow_short=False, min_stop_pct=0.0)
            if not raw or rule["kind"] not in ("any", raw["kind"]):
                continue
            if rule["trend"] != "any" and hourly_trend([b["close"] for b in hourly[-220:]]) != rule["trend"]:
                continue
            price = raw["entry"]
            risk = max(raw["risk"], price * rule["stop_pct"])
            return {"direction": "LONG", "kind": raw["kind"], "entry": price, "risk": risk, "stop": price - risk,
                    "target": price + risk * rule["target_r"], "hold_h": rule["hold_h"],
                    "risk_pct": PROVEN_RISK_PCT if rule.get("proven") else RISK_PCT,
                    "note": f"searched rule ({rule['frame']}-min {rule['kind']}, trend {rule['trend']}, stop {rule['stop_pct'] * 100:g}%, target {rule['target_r']:g}R): {raw['note']}"}
        return None

    def run_crypto_study(self, days: int = 180) -> dict[str, Any]:
        """Replay the last `days` of real crypto prices and search for a rule that holds up. Read-only; slow; run in a thread."""
        from alpaca.data.requests import CryptoBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
        from core import crypto_study

        if self.crypto_data is None:
            from alpaca.data.historical import CryptoHistoricalDataClient

            self.crypto_data = CryptoHistoricalDataClient()
        self.crypto_study = {**self.crypto_study, "status": "running"}
        start = datetime.now(timezone.utc) - timedelta(days=days)
        frames: dict[int, dict[str, list[dict[str, float]]]] = {}
        for minutes, tf in ((15, TimeFrame(15, TimeFrameUnit.Minute)), (60, TimeFrame(1, TimeFrameUnit.Hour))):
            res = self.crypto_data.get_crypto_bars(CryptoBarsRequest(symbol_or_symbols=list(CRYPTO_SYMBOLS), timeframe=tf, start=start))
            frames[minutes] = {s: self._bars(rows, minutes * 60) for s, rows in res.data.items()}
        self.crypto_study = crypto_study.run(frames, pause=lambda: time.sleep(0.02))
        ACTIVITY.log("research", f"Crypto rule search finished: {self.crypto_study.get('tested')} variations on {self.crypto_study.get('days')} days of prices, {self.crypto_study.get('kept')} made money in both training and check", kind="research")
        logger.warning("CRYPTO SEARCH done: %s tested, %s kept, %s locked", self.crypto_study.get("tested"), self.crypto_study.get("kept"), len(self.crypto_study.get("locked") or []))
        return self.crypto_study

    async def _study_loop(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.to_thread(self.run_crypto_study)
            except Exception as exc:
                self.crypto_study = {"status": "failed", "error": str(exc)[:160], "locked": []}
                logger.warning("crypto search failed: %s", exc)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=24 * 3600)
            except asyncio.TimeoutError:
                pass

    def live_prices(self) -> list[dict[str, Any]]:
        """Prices for the screen: crypto quotes seconds old, stocks from the latest night bar. Cached 8s."""
        if time.time() - self._prices[0] < 3:
            return self._prices[1]
        rows: list[dict[str, Any]] = []
        try:
            from alpaca.data.requests import CryptoLatestQuoteRequest

            if self.crypto_data is None:
                from alpaca.data.historical import CryptoHistoricalDataClient

                self.crypto_data = CryptoHistoricalDataClient()
            if not self._crypto_hist:
                self.crypto_bars()
            quotes = self.crypto_data.get_crypto_latest_quote(CryptoLatestQuoteRequest(symbol_or_symbols=list(CRYPTO_SYMBOLS)))
            for sym in CRYPTO_SYMBOLS:
                q = quotes.get(sym)
                if q is None or not q.bid_price or not q.ask_price:
                    continue
                price, hist = (float(q.bid_price) + float(q.ask_price)) / 2.0, self._crypto_hist.get(sym) or []
                day_ago = hist[-24]["close"] if len(hist) >= 24 else 0.0
                rows.append({"symbol": sym, "asset": "crypto", "price": price, "ts": q.timestamp.timestamp(),
                             "change_pct": round((price / day_ago - 1) * 100.0, 2) if day_ago else None,
                             "spark": [round(b["close"], 6) for b in hist[-48:]] + [price]})
        except Exception as exc:
            logger.debug("night crypto quotes failed: %s", exc)
        for sym, row in self._stock_last.items():
            if time.time() - row["ts"] < 30 * 60:
                rows.append({"symbol": sym, "asset": "stock", "price": row["price"], "ts": row["ts"], "session": row["session"]})
        self._prices = (time.time(), rows)
        return rows

    def minute_candles(self) -> dict[str, list[list[float]]]:
        """One-minute candles for the last 100 minutes, refreshed every 15 seconds while someone is watching."""
        if time.time() - self._minute[0] < 15:
            return self._minute[1]
        out = self._minute[1]
        try:
            from alpaca.data.requests import CryptoBarsRequest
            from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

            if self.crypto_data is None:
                from alpaca.data.historical import CryptoHistoricalDataClient

                self.crypto_data = CryptoHistoricalDataClient()
            res = self.crypto_data.get_crypto_bars(CryptoBarsRequest(
                symbol_or_symbols=list(CRYPTO_SYMBOLS), timeframe=TimeFrame(1, TimeFrameUnit.Minute),
                start=datetime.now(timezone.utc) - timedelta(minutes=100)))
            out = {s: [[r.timestamp.timestamp(), float(r.open), float(r.high), float(r.low), float(r.close)] for r in rows] for s, rows in res.data.items()}
        except Exception as exc:
            logger.debug("night minute candles failed: %s", exc)
        self._minute = (time.time(), out)
        return out

    def chart_data(self, live: bool = False) -> list[dict[str, Any]]:
        """Candles, levels and the open trade for each crypto chart on the screen.

        With `live`, candles are one-minute bars and the newest one follows the latest quote, so the
        chart moves every few seconds. Display only: trading decisions still use completed bars.
        """
        out = []
        minute = self.minute_candles() if live else {}
        quotes = {p["symbol"]: p for p in self._prices[1] if p.get("asset") == "crypto"} if live else {}
        for sym in CRYPTO_SYMBOLS:
            bars, info = self._crypto_fast.get(sym) or [], self.charts.get(sym) or {}
            t = self.trades.get(_pos_symbol(sym))
            candles, frame = [[b["ts"], b["open"], b["high"], b["low"], b["close"]] for b in bars[-72:]], 15
            if minute.get(sym):
                candles, frame, q = [list(c) for c in minute[sym][-90:]], 1, quotes.get(sym)
                if q and q["ts"] >= candles[-1][0]:
                    slot, price = q["ts"] // 60 * 60, q["price"]
                    if slot > candles[-1][0]:
                        candles.append([slot, candles[-1][4], max(candles[-1][4], price), min(candles[-1][4], price), price])
                    else:
                        last = candles[-1]
                        last[2], last[3], last[4] = max(last[2], price), min(last[3], price), price
            out.append({"symbol": sym, "see": info.get("see", "waiting for the first scan"), "levels": info.get("levels", []),
                        "candles": candles, "frame": frame,
                        "trade": {k: t[k] for k in ("direction", "entry", "stop", "target", "state", "kind") if k in t} if t else None})
        return out

    def order_book(self, symbol: str = "BTC/USD", levels: int = 14) -> dict[str, Any]:
        """Display only: the real resting buy and sell orders nearest the price. Cached 3 seconds; empty if the feed fails."""
        cache = getattr(self, "_book", None)
        if cache and cache[0] == symbol and time.time() - cache[1] < 3:
            return cache[2]
        out: dict[str, Any] = {"symbol": symbol, "bids": [], "asks": [], "ts": None}
        try:
            from alpaca.data.historical import CryptoHistoricalDataClient
            from alpaca.data.requests import CryptoLatestOrderbookRequest

            if getattr(self, "crypto_data", None) is None:
                self.crypto_data = CryptoHistoricalDataClient()
            ob = self.crypto_data.get_crypto_latest_orderbook(CryptoLatestOrderbookRequest(symbol_or_symbols=[symbol]))[symbol]
            out = {"symbol": symbol, "ts": ob.timestamp.timestamp(),
                   "bids": [[float(b.price), float(b.size)] for b in ob.bids[:levels]], "asks": [[float(a.price), float(a.size)] for a in ob.asks[:levels]]}
        except Exception as exc:
            logger.debug("order book unavailable: %s", exc)
        self._book = (symbol, time.time(), out)
        return out

    def correlations(self, hours: int = 72) -> dict[str, Any]:
        """Display only: how closely the coins have moved together (hourly returns) and each one's 24-hour range."""
        series: dict[str, dict[float, float]] = {}
        ranges: list[dict[str, Any]] = []
        for sym in CRYPTO_SYMBOLS:
            bars = (self._crypto_hist.get(sym) or [])[-(hours + 1):]
            if len(bars) < 12:
                continue
            series[sym] = {b["ts"]: b["close"] / a["close"] - 1.0 for a, b in zip(bars, bars[1:]) if a["close"] > 0}
            day = bars[-24:]
            lo, hi, last = min(b["low"] for b in day), max(b["high"] for b in day), day[-1]["close"]
            ranges.append({"symbol": sym, "low": lo, "high": hi, "last": last, "change_pct": round((last / day[0]["open"] - 1.0) * 100, 2) if day[0]["open"] > 0 else 0.0})
        names = list(series)

        def corr(a: str, b: str) -> float | None:
            keys = sorted(set(series[a]) & set(series[b]))
            if len(keys) < 10:
                return None
            x, y = [series[a][k] for k in keys], [series[b][k] for k in keys]
            mx, my = sum(x) / len(x), sum(y) / len(y)
            sx, sy = sum((v - mx) ** 2 for v in x) ** 0.5, sum((v - my) ** 2 for v in y) ** 0.5
            return round(sum((p - mx) * (q - my) for p, q in zip(x, y)) / (sx * sy), 2) if sx > 0 and sy > 0 else None

        return {"symbols": names, "hours": hours, "matrix": [[1.0 if a == b else corr(a, b) for b in names] for a in names], "ranges": ranges}

    def snapshot(self) -> dict[str, Any]:
        return {**self.status, "session": stock_session(), "risk_usd_pct": RISK_PCT, "entries_enabled": self.entries_enabled, "study": self.crypto_study, "open": [
            {k: t[k] for k in ("symbol", "asset", "direction", "qty", "entry", "stop", "target", "state")} for t in self.trades.values()]}

    async def run(self, stop_event: asyncio.Event) -> None:
        logger.warning("NIGHT DESK ON (paper account only): crypto 24/7 and stocks outside regular hours, probe size, desk-managed stops")
        self._study_task = asyncio.create_task(self._study_loop(stop_event))
        while not stop_event.is_set():
            try:
                await asyncio.to_thread(self.step)
            except Exception as exc:
                logger.warning("night desk pass failed: %s", exc)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=60)
            except asyncio.TimeoutError:
                pass
