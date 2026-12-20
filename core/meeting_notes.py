"""Read-only team-meeting note log.

Meetings never apply learning proposals or change trading rules. Pending
proposals are copied into the note so Eli can review them; approval still
requires the existing Learning Lab endpoints.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clip(value: Any, n: int = 180) -> str:
    text = str(value or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def build_meeting_note(
    *,
    live_desks: dict[str, Any] | None = None,
    learning_stats: dict[str, Any] | None = None,
    weekly_report: dict[str, Any] | None = None,
    recent_trades: list[dict[str, Any]] | None = None,
    pending_proposals: list[dict[str, Any]] | None = None,
    shared: dict[str, Any] | None = None,
    trigger: str = "manual",
) -> dict[str, Any]:
    """Assemble a structured Meeting Note from real desk + learning snapshots."""
    desks = live_desks or {}
    stats = learning_stats or {}
    weekly = weekly_report or {}
    trades = list(recent_trades or [])
    pending = list(pending_proposals if pending_proposals is not None else weekly.get("pending_proposals") or [])
    news = desks.get("news") or {}
    social = desks.get("social") or {}
    chart = desks.get("chart") or {}
    size = desks.get("size") or {}
    vet = desks.get("vet") or {}
    chief = desks.get("chief") or {}
    headline = ((news.get("headlines") or [{}])[0]) or {}
    mention = ((social.get("mentions") or [{}])[0]) or {}
    monitor = ((chart.get("monitors") or [{}])[0]) or {}
    levels = monitor.get("levels") or monitor
    meter = size.get("risk_meter") or {}
    ticket = chief.get("ticket") or {}
    last_trade = trades[0] if trades else {}

    speeches = {
        "Cray": _clip(headline.get("title") or news.get("summary") or "No live headline yet"),
        "Alex": _clip(
            f"${mention.get('symbol')} chatter {float(mention.get('spike') or 1):.1f}x"
            if mention.get("symbol")
            else (social.get("summary") or "Social feed standing by")
        ),
        "AJ": _clip(
            f"{monitor.get('symbol') or 'CHART'} S {float(levels.get('support') or 0):.2f} "
            f"R {float(levels.get('resistance') or 0):.2f} VWAP {float(levels.get('vwap') or 0):.2f}"
        ),
        "Aiden": _clip(
            f"Risk used {float(meter.get('value') or 0):.0f}% · "
            f"daily buffer {max(0.0, 3.0 - float(meter.get('drawdown_pct') or 0)):.2f}%"
        ),
        "Tim": _clip(vet.get("summary") or vet.get("verdict") or "Vet checklist pending"),
        "Elijah": _clip(
            f"Last ticket {(ticket.get('status') or 'IDLE')} {ticket.get('ticker') or ''} · "
            f"{(chief.get('summary') or 'Desk standing by')}"
        ),
    }
    if shared:
        for key, value in shared.items():
            if value:
                speeches[str(key)] = _clip(value)

    return {
        "kind": "Meeting Note",
        "created_at": _utc_now_iso(),
        "trigger": trigger,
        "auto_applied": False,
        "rules_applied": False,
        "requires_eli_approval": True,
        "speeches": speeches,
        "shared_data": {
            "headline": headline.get("title"),
            "social_symbol": mention.get("symbol"),
            "chart_symbol": monitor.get("symbol"),
            "support": levels.get("support"),
            "resistance": levels.get("resistance"),
            "vwap": levels.get("vwap"),
            "risk_meter": meter.get("value"),
            "vet_verdict": vet.get("verdict"),
            "chief_ticket": ticket,
            "last_trade": last_trade,
            "learning_stats": {
                "closed_trades": stats.get("closed_trades") or stats.get("journal_trades"),
                "win_rate_pct": stats.get("win_rate_pct") or stats.get("rolling_win_rate_pct"),
                "active_version": stats.get("active_strategy_version") or stats.get("active_version"),
            },
        },
        "pending_proposals": pending,
        "proposal_note": (
            "PROPOSED rule changes remain pending_approval. "
            "Meetings never apply a rule change; Eli must approve explicitly."
        ),
    }


class MeetingNoteLog:
    """In-memory meeting-note store. Read/append only."""

    def __init__(self) -> None:
        self._notes: list[dict[str, Any]] = []

    def append(self, note: dict[str, Any]) -> dict[str, Any]:
        stored = dict(note)
        stored["auto_applied"] = False
        stored["rules_applied"] = False
        stored["requires_eli_approval"] = True
        self._notes.append(stored)
        if len(self._notes) > 80:
            self._notes = self._notes[-80:]
        return stored

    def list_notes(self) -> list[dict[str, Any]]:
        return list(self._notes)
