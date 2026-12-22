"""Live activity feed: one plain-language line every time a bot or desk does something.

Read-only for the screen. Nothing here feeds back into trading: bots and desks call `ACTIVITY.log`
(a cheap in-memory append) and a server loop calls `observe` to pick up what the six day bots
publish on the event bus. Lines live in memory only, so a deploy starts the feed fresh.
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

ACTORS = {
    "aiden": ("Aiden", "Scout"), "cray": ("Cray", "News"), "alex": ("Alex", "Sentiment"), "aj": ("AJ", "Charts"),
    "tim": ("Tim", "Risk"), "elijah": ("Elijah", "Decision"), "momentum": ("Momentum desk", "QQQ intraday"),
    "dip": ("Dip desk", "45 funds"), "night": ("Night desk", "Crypto"), "engine": ("Alpha Engine", "Survivors"),
    "research": ("Research", "Back-tests"), "system": ("System", "Desk"),
}
BOT_FOR_AGENT = {"volume_scanner": "aiden", "news_catalyst": "cray", "tactician": "aj", "skeptic": "elijah"}
ORDER_ACTOR = {"night crypto": "night", "night stock": "night", "dip desk": "dip", "momentum": "momentum"}


class ActivityLog:
    def __init__(self, size: int = 800) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=size)
        self._last: dict[str, str] = {}
        self._seen_decisions: deque[str] = deque(maxlen=400)
        self._next_id = 1
        self._lock = threading.Lock()

    def log(self, actor: str, text: str, *, kind: str = "think", symbol: str | None = None, key: str | None = None) -> bool:
        """Append a line. A line identical to the previous one for the same `key` is dropped (no heartbeat spam)."""
        text = " ".join(str(text or "").split())[:420]
        if not text or actor not in ACTORS:
            return False
        with self._lock:
            key = key or actor
            if self._last.get(key) == text:
                return False
            self._last[key] = text
            self._items.append({"id": self._next_id, "ts": datetime.now(timezone.utc).isoformat(), "actor": actor,
                                "name": ACTORS[actor][0], "role": ACTORS[actor][1], "kind": kind, "symbol": symbol, "text": text})
            self._next_id += 1
        return True

    def since(self, after: int = 0, limit: int = 300) -> dict[str, Any]:
        with self._lock:
            items = [i for i in self._items if i["id"] > after][-limit:]
            latest: dict[str, dict[str, Any]] = {}
            for i in self._items:
                latest[i["actor"]] = i
            return {"items": items, "last": self._next_id - 1, "latest": latest,
                    "actors": {k: {"name": v[0], "role": v[1]} for k, v in ACTORS.items()}}

    def order(self, row: dict[str, Any]) -> None:
        """Every paper order any desk records also lands in the feed."""
        name = str(row.get("name") or "")
        actor = ORDER_ACTOR.get(name.lower(), "engine")
        status, side, symbol = str(row.get("status") or ""), str(row.get("side") or "").upper(), str(row.get("symbol") or "").upper()
        price = float(row.get("entry") or 0)
        head = {"placed": f"ORDER PLACED: {side} {symbol} near ${price:,.4g}", "closed": f"TRADE CLOSED: {symbol}",
                "rejected": f"ORDER REJECTED: {side} {symbol}", "blocked": f"ORDER BLOCKED: {side} {symbol}",
                "adopted": f"Picked {symbol} back up after a restart", "unfilled": f"Order for {symbol} did not fill",
                "exit_failed": f"COULD NOT CLOSE {symbol}"}.get(status, f"{status} {side} {symbol}")
        stop = float(row.get("stop") or 0)
        note = str(row.get("note") or "")
        self.log(actor, f"{head}{f' · stop ${stop:,.4g}' if stop and status == 'placed' else ''}{' · ' + note if note else ''}",
                 kind="order", symbol=symbol, key=f"order:{actor}:{symbol}:{status}:{note}")

    def observe(self, bus: Any, cycle: dict[str, Any] | None = None) -> None:
        """Pick up what the six day bots published since the last look. Never raises."""
        try:
            for name, agent in (getattr(bus, "agents", None) or {}).items():
                actor, summary = BOT_FOR_AGENT.get(str(name)), getattr(agent, "last_summary", None)
                if actor and summary:
                    sym = getattr(agent, "active_symbol", None)
                    self.log(actor, f"{sym + ': ' if sym and sym not in summary else ''}{summary}", symbol=sym, key=f"agent:{name}")
            outputs = ((cycle or {}).get("agents") or {})
            for actor in ("cray", "alex", "aj"):                 # what they are reading right now (observations, not orders)
                out = (outputs.get(actor) or {}).get("output") or {}
                if (outputs.get(actor) or {}).get("status") == "ERROR":
                    self.log(actor, "ERROR: my last answer was not valid, so it was thrown away", kind="error", key=f"cog:{actor}")
                    continue
                tkr = str(out.get("ticker") or "")
                text = {"cray": f"Reading {tkr} news: \"{str(out.get('headline') or '')[:110]}\" · sentiment {out.get('sentiment')} · impact {out.get('impact')}" if out.get("headline") else "",
                        "alex": f"{tkr} crowd: {out.get('reason')}" if out.get("reason") else "",
                        "aj": f"Chart read: {out.get('what_i_see')}" if out.get("what_i_see") else ""}[actor]
                if text:
                    self.log(actor, text, symbol=tkr or None, key=f"cog:{actor}")
            for rec in list(getattr(bus, "decisions", None) or [])[:12][::-1]:
                rid = str(getattr(rec, "id", ""))
                if not rid or rid in self._seen_decisions:
                    continue
                self._seen_decisions.append(rid)
                sym, a, p, v, r, c = rec.symbol, rec.anomaly, rec.plan, rec.verdict, rec.risk_check, rec.catalyst
                self.log("aiden", f"Spotted {sym}: volume {a.relative_volume:.1f}x normal, {a.change_pct:+.1f}% today at ${a.price:,.2f}", symbol=sym, key=f"d:{rid}:a")
                self.log("cray", f"{sym} news: {c.catalyst_summary[:170]} ({'verified' if c.is_verified_catalyst else 'not verified'})", symbol=sym, key=f"d:{rid}:c")
                self.log("aj", f"{sym} plan: {p.direction} at ${p.entry_price:,.2f}, stop ${p.stop_loss:,.2f}, target ${p.take_profit:,.2f} ({p.risk_reward_ratio:.1f} to 1) · {p.setup_type}", symbol=sym, key=f"d:{rid}:p")
                self.log("tim", f"{sym} risk check: {'approved' if r.approved else 'BLOCKED'}{' · ' + '; '.join(r.reasons)[:160] if r.reasons else ''}", symbol=sym, key=f"d:{rid}:r")
                self.log("elijah", f"{v.command} {sym} ({v.confidence}% sure): {v.reasoning[:240]}", kind="decision", symbol=sym, key=f"d:{rid}:v")
                ex = rec.execution
                if ex is not None and (ex.executed or ex.error):
                    self.log("elijah", f"ORDER PLACED: {str(ex.side or '').upper()} {ex.qty} {sym}" if ex.executed else f"Order for {sym} failed: {str(ex.error)[:160]}",
                             kind="order", symbol=sym, key=f"d:{rid}:x")
        except Exception:                                     # the feed must never disturb the desk
            return


ACTIVITY = ActivityLog()
