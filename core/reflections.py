"""Two-level reflection: per-trade short-term memory and EOD mid-term memory."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from core.agent_schemas import SEATS
from core.sqlite_store import SqliteStore


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _won(trade: dict[str, Any]) -> bool:
    return float(trade.get("result_dollars") or 0.0) > 0 or float(trade.get("result_r") or 0.0) > 0


class ReflectionStore:
    def __init__(self, db_path: str) -> None:
        self.store = SqliteStore(db_path)
        self._init_schema()

    def _init_schema(self) -> None:
        self.store.executescript(
            """
            CREATE TABLE IF NOT EXISTS reflections_short_term (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                was_correct INTEGER NOT NULL,
                note TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reflections_mid_term (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                as_of_date TEXT NOT NULL,
                summary TEXT NOT NULL,
                patterns_json TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );
            """
        )

    def record_quick(
        self,
        *,
        trade_id: str,
        agent: str,
        was_correct: bool,
        note: str,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        row = {
            "trade_id": str(trade_id),
            "agent": str(agent),
            "was_correct": 1 if was_correct else 0,
            "note": str(note),
            "timestamp": timestamp or utc_now_iso(),
        }
        self.store.execute(
            """
            INSERT INTO reflections_short_term (trade_id, agent, was_correct, note, timestamp)
            VALUES (:trade_id, :agent, :was_correct, :note, :timestamp)
            """,
            row,
        )
        stored = self.store.fetchone(
            "SELECT * FROM reflections_short_term WHERE trade_id = ? AND agent = ? ORDER BY id DESC LIMIT 1",
            (row["trade_id"], row["agent"]),
        )
        return stored or row

    def recent_for_agent(self, agent: str, limit: int = 5) -> list[dict[str, Any]]:
        rows = self.store.fetchall(
            """
            SELECT * FROM reflections_short_term
            WHERE agent = ?
            ORDER BY id DESC LIMIT ?
            """,
            (agent, int(limit)),
        )
        for row in rows:
            row["was_correct"] = bool(row.get("was_correct"))
        return rows

    def list_short(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.store.fetchall(
            "SELECT * FROM reflections_short_term ORDER BY id DESC LIMIT ?",
            (int(limit),),
        )
        for row in rows:
            row["was_correct"] = bool(row.get("was_correct"))
        return rows

    def record_deep(self, *, as_of_date: str, summary: str, patterns: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "as_of_date": as_of_date,
            "summary": summary,
            "patterns_json": json.dumps(patterns),
            "timestamp": utc_now_iso(),
        }
        self.store.execute(
            """
            INSERT INTO reflections_mid_term (as_of_date, summary, patterns_json, timestamp)
            VALUES (:as_of_date, :summary, :patterns_json, :timestamp)
            """,
            payload,
        )
        stored = self.store.fetchone(
            "SELECT * FROM reflections_mid_term ORDER BY id DESC LIMIT 1"
        )
        return self._decode_mid(stored or payload)

    def latest_deep(self) -> dict[str, Any] | None:
        row = self.store.fetchone("SELECT * FROM reflections_mid_term ORDER BY id DESC LIMIT 1")
        return self._decode_mid(row) if row else None

    def list_deep(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.store.fetchall(
            "SELECT * FROM reflections_mid_term ORDER BY id DESC LIMIT ?",
            (int(limit),),
        )
        return [self._decode_mid(r) for r in rows]

    def _decode_mid(self, row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        try:
            out["patterns"] = json.loads(out.get("patterns_json") or "{}")
        except json.JSONDecodeError:
            out["patterns"] = {}
        return out


def quick_reflect_trade(trade: dict[str, Any], outputs: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Each involved agent checks its entry signal against the closed-trade outcome."""
    outputs = outputs or {}
    won = _won(trade)
    side = str(trade.get("side") or "BUY").upper()
    bullish_trade = side == "BUY"
    reflections: list[dict[str, Any]] = []
    trade_id = str(trade.get("trade_id") or "")

    cray = outputs.get("cray") or {}
    cray_sent = int(cray.get("sentiment") or trade.get("news_sentiment_score") or 0)
    cray_bull = cray_sent >= 0
    cray_ok = cray_bull == bullish_trade if won else cray_bull != bullish_trade or not won
    # Read is correct when the directional lean matched a winner, or faded a loser.
    cray_correct = (cray_bull == bullish_trade and won) or (cray_bull != bullish_trade and not won) or (
        cray_sent == 0 and not won
    )
    reflections.append(
        {
            "trade_id": trade_id,
            "agent": "cray",
            "was_correct": bool(cray_correct),
            "note": f"Was my read correct? news sentiment {cray_sent:+d} vs {'win' if won else 'loss'}",
        }
    )

    alex = outputs.get("alex") or {}
    bias = str(alex.get("crowd_bias") or "neutral")
    alex_bull = bias == "bullish" or float(trade.get("social_score") or 0) > 0
    alex_correct = (alex_bull == bullish_trade and won) or (not won and not alex_bull)
    reflections.append(
        {
            "trade_id": trade_id,
            "agent": "alex",
            "was_correct": bool(alex_correct),
            "note": f"Was my read correct? crowd_bias={bias} vs {'win' if won else 'loss'}",
        }
    )

    aj = outputs.get("aj") or {}
    direction = str(aj.get("direction") or ("long" if bullish_trade else "short"))
    aj_aligned = (direction == "long" and bullish_trade) or (direction == "short" and not bullish_trade)
    aj_correct = (aj_aligned and won) or ((not aj_aligned or direction == "neutral") and not won)
    reflections.append(
        {
            "trade_id": trade_id,
            "agent": "aj",
            "was_correct": bool(aj_correct),
            "note": f"Was my read correct? direction={direction} what_i_see={aj.get('what_i_see') or 'n/a'}",
        }
    )

    aiden = outputs.get("aiden") or {}
    risk_pct = float(aiden.get("risk_pct") or 1.0)
    aiden_correct = risk_pct <= 1.0 + 1e-9
    reflections.append(
        {
            "trade_id": trade_id,
            "agent": "aiden",
            "was_correct": bool(aiden_correct),
            "note": f"Was my read correct? risk_pct={risk_pct:.2f} stayed within 1% rail",
        }
    )

    tim = outputs.get("tim") or {}
    verdict = str(tim.get("verdict") or ("approve" if float(trade.get("vet_score") or 0) >= 60 else "reject"))
    tim_correct = (verdict == "approve" and won) or (verdict == "reject" and not won)
    reflections.append(
        {
            "trade_id": trade_id,
            "agent": "tim",
            "was_correct": bool(tim_correct),
            "note": f"Was my read correct? verdict={verdict} vs {'win' if won else 'loss'}",
        }
    )

    elijah = outputs.get("elijah") or {}
    decision = str(elijah.get("decision") or ("buy" if bullish_trade else "sell"))
    acted = decision in {"buy", "sell"}
    elijah_correct = (acted and won) or ((not acted) and not won)
    reflections.append(
        {
            "trade_id": trade_id,
            "agent": "elijah",
            "was_correct": bool(elijah_correct),
            "note": f"Was my read correct? decision={decision} vs {'win' if won else 'loss'}",
        }
    )
    _ = cray_ok  # kept for readability of the news lean
    return reflections


def deep_reflect_day(trades: list[dict[str, Any]], short_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Elijah reviews the day's closed trades for cross-agent patterns."""
    closed = [t for t in trades if str(t.get("status") or "closed") == "closed" or t.get("result_r") is not None]
    wins = [t for t in closed if _won(t)]
    losses = [t for t in closed if not _won(t)]
    sessions: dict[str, dict[str, int]] = {}
    for trade in closed:
        sess = str(trade.get("session") or "NY")
        bucket = sessions.setdefault(sess, {"wins": 0, "losses": 0})
        if _won(trade):
            bucket["wins"] += 1
        else:
            bucket["losses"] += 1
    agent_hits: dict[str, dict[str, int]] = {seat: {"correct": 0, "total": 0} for seat in SEATS}
    for row in short_rows or []:
        agent = str(row.get("agent") or "")
        if agent not in agent_hits:
            continue
        agent_hits[agent]["total"] += 1
        if row.get("was_correct"):
            agent_hits[agent]["correct"] += 1
    news_agree_wins = sum(1 for t in wins if int(t.get("news_agreed") or 0) == 1)
    news_agree_losses = sum(1 for t in losses if int(t.get("news_agreed") or 0) == 1)
    patterns = {
        "closed_trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "sessions": sessions,
        "agent_hits": agent_hits,
        "news_agreed_on_winners": news_agree_wins,
        "news_agreed_on_losers": news_agree_losses,
        "blind_spots": [
            f"{sess} session {vals['losses']} losses / {vals['wins']} wins"
            for sess, vals in sessions.items()
            if vals["losses"] > vals["wins"]
        ],
    }
    summary = (
        f"EOD deep reflection: {len(closed)} closed trades, {len(wins)}W {len(losses)}L. "
        f"News agreed on {news_agree_wins} winners and {news_agree_losses} losers. "
        + (
            "Blind spots: " + "; ".join(patterns["blind_spots"])
            if patterns["blind_spots"]
            else "No session blind spot with more losses than wins."
        )
    )
    return {"summary": summary, "patterns": patterns, "as_of_date": datetime.now(timezone.utc).date().isoformat()}
