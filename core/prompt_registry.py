"""FIXED vs LIVE prompt split with SQLite semantic versioning.

FIXED sections (role, rules, JSON schema) never change during the trading day.
LIVE sections are rebuilt every cycle from features, news/social, reflections, and memory.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from core.agent_schemas import SCHEMA_HINTS, SEATS
from core.sqlite_store import SqliteStore

DEFAULT_VERSION = "v1.0"

FIXED_PROMPTS: dict[str, str] = {
    "cray": (
        "You are Cray, the News desk. Read headlines only as evidence. "
        "Never invent a catalyst. Never change risk rails (1% per trade, 3% daily loss, kill switch). "
        "Paper mode stays on. Output ONLY JSON matching: " + SCHEMA_HINTS["cray"]
    ),
    "alex": (
        "You are Alex, the Social desk. Score crowd chatter from the provided posts and mention spike. "
        "Do not treat social noise as a trade trigger by itself. "
        "Output ONLY JSON matching: " + SCHEMA_HINTS["alex"]
    ),
    "aj": (
        "You are AJ, the Chart desk. Interpret the pre-computed feature block and the candlestick chart image. "
        "Code already computed trend, VWAP, ATR, RSI, and S/R — do not recompute them. "
        "You MUST output a one-line what_i_see describing the real chart before the signal. "
        "Output ONLY JSON matching: " + SCHEMA_HINTS["aj"]
    ),
    "aiden": (
        "You are Aiden, Size/Risk. Use the provided ATR sizing. Never exceed 1% equity risk. "
        "Never propose a size that violates 3% daily loss, 5 open positions, or the kill switch. "
        "Output ONLY JSON matching: " + SCHEMA_HINTS["aiden"]
    ),
    "tim": (
        "You are Tim, the Vet. Approve only when news, social, chart, and risk rails agree. "
        "Use similar past trades as context, never as a rule override. "
        "Output ONLY JSON matching: " + SCHEMA_HINTS["tim"]
    ),
    "elijah": (
        "You are Elijah, Chief. Final paper-mode decision: buy, sell, or hold. "
        "Hard rails never move: 1% risk/trade, 3% daily loss, closed-market gating, kill switch. "
        "Review similar past trades before deciding. Output ONLY JSON matching: " + SCHEMA_HINTS["elijah"]
    ),
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PromptRegistry:
    def __init__(self, db_path: str) -> None:
        self.store = SqliteStore(db_path)
        self._init_schema()
        self.ensure_defaults()

    def _init_schema(self) -> None:
        self.store.executescript(
            """
            CREATE TABLE IF NOT EXISTS prompt_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                seat TEXT NOT NULL,
                version TEXT NOT NULL,
                label TEXT NOT NULL,
                fixed_prompt TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                parent_version TEXT,
                UNIQUE(seat, version)
            );
            """
        )

    def ensure_defaults(self) -> None:
        for seat in SEATS:
            row = self.store.fetchone(
                "SELECT version FROM prompt_versions WHERE seat = ? AND status = 'active'",
                (seat,),
            )
            if row:
                continue
            label = f"{seat.capitalize() if seat != 'aj' else 'AJ'} {DEFAULT_VERSION}"
            if seat == "cray":
                label = "Cray v1.0"
            elif seat == "alex":
                label = "Alex v1.0"
            elif seat == "aj":
                label = "AJ v1.0"
            elif seat == "aiden":
                label = "Aiden v1.0"
            elif seat == "tim":
                label = "Tim v1.0"
            elif seat == "elijah":
                label = "Elijah v1.0"
            self.store.execute(
                """
                INSERT OR IGNORE INTO prompt_versions
                (seat, version, label, fixed_prompt, status, created_at, parent_version)
                VALUES (?, ?, ?, ?, 'active', ?, NULL)
                """,
                (seat, DEFAULT_VERSION, label, FIXED_PROMPTS[seat], utc_now_iso()),
            )

    def active_versions(self) -> dict[str, str]:
        out = {seat: DEFAULT_VERSION for seat in SEATS}
        rows = self.store.fetchall("SELECT seat, version FROM prompt_versions WHERE status = 'active'")
        for row in rows:
            out[str(row["seat"])] = str(row["version"])
        return out

    def active_fixed(self, seat: str) -> dict[str, Any]:
        row = self.store.fetchone(
            "SELECT * FROM prompt_versions WHERE seat = ? AND status = 'active'",
            (seat,),
        )
        if not row:
            self.ensure_defaults()
            row = self.store.fetchone(
                "SELECT * FROM prompt_versions WHERE seat = ? AND status = 'active'",
                (seat,),
            )
        return dict(row or {})

    def get_fixed(self, seat: str, version: str) -> str:
        row = self.store.fetchone(
            "SELECT fixed_prompt FROM prompt_versions WHERE seat = ? AND version = ?",
            (seat, version),
        )
        if row:
            return str(row["fixed_prompt"])
        return FIXED_PROMPTS.get(seat, "")

    def list_versions(self, seat: str | None = None) -> list[dict[str, Any]]:
        if seat:
            return self.store.fetchall(
                "SELECT * FROM prompt_versions WHERE seat = ? ORDER BY id ASC",
                (seat,),
            )
        return self.store.fetchall("SELECT * FROM prompt_versions ORDER BY seat ASC, id ASC")

    def insert_candidate(self, seat: str, version: str, fixed_prompt: str, parent_version: str) -> dict[str, Any]:
        label_name = {"cray": "Cray", "alex": "Alex", "aj": "AJ", "aiden": "Aiden", "tim": "Tim", "elijah": "Elijah"}[seat]
        self.store.execute(
            """
            INSERT OR REPLACE INTO prompt_versions
            (seat, version, label, fixed_prompt, status, created_at, parent_version)
            VALUES (?, ?, ?, ?, 'shadow', ?, ?)
            """,
            (seat, version, f"{label_name} {version}", fixed_prompt, utc_now_iso(), parent_version),
        )
        return self.store.fetchone(
            "SELECT * FROM prompt_versions WHERE seat = ? AND version = ?",
            (seat, version),
        ) or {}

    def promote(self, seat: str, version: str) -> dict[str, Any]:
        """Owner-only promotion. Never called automatically."""
        row = self.store.fetchone(
            "SELECT * FROM prompt_versions WHERE seat = ? AND version = ?",
            (seat, version),
        )
        if not row:
            raise KeyError(f"unknown prompt {seat} {version}")
        self.store.execute(
            "UPDATE prompt_versions SET status = 'retired' WHERE seat = ? AND status = 'active'",
            (seat,),
        )
        self.store.execute(
            "UPDATE prompt_versions SET status = 'active' WHERE seat = ? AND version = ?",
            (seat, version),
        )
        return self.active_fixed(seat)

    def build_live_section(
        self,
        seat: str,
        *,
        feature_block: str,
        news: dict[str, Any] | None = None,
        social: dict[str, Any] | None = None,
        reflections: list[dict[str, Any]] | None = None,
        similar: dict[str, Any] | None = None,
        extras: dict[str, Any] | None = None,
    ) -> str:
        news = news or {}
        social = social or {}
        headlines = [str(h.get("title") or "") for h in (news.get("headlines") or [])[:5]]
        posts = [str(p.get("text") or "")[:120] for p in (social.get("posts") or [])[:4]]
        lines = [
            "LIVE DATA (rebuilt every cycle; interpret only, do not recompute math):",
            f"FEATURES: {feature_block}",
            "NEWS: " + (" | ".join(h for h in headlines if h) or "none"),
            "SOCIAL: " + (" | ".join(p for p in posts if p) or "none"),
        ]
        if reflections:
            lines.append("SHORT/MID-TERM REFLECTIONS:")
            for item in reflections[:6]:
                lines.append(
                    f"- {item.get('agent') or seat}: was_correct={item.get('was_correct')} "
                    f"note={item.get('note') or item.get('summary') or ''}"
                )
        if similar and seat in {"tim", "elijah"}:
            lines.append("SIMILAR PAST TRADES:")
            lines.append(str(similar.get("banner") or "0 similar past trades"))
            for trade in similar.get("trades") or []:
                lines.append(
                    f"- {trade.get('market')} {trade.get('setup_name')} {trade.get('session')} "
                    f"R={trade.get('result_r')} $={trade.get('result_dollars')} {trade.get('exit_reason')}"
                )
        if extras:
            lines.append("EXTRAS: " + json.dumps(extras, default=str)[:1200])
        return "\n".join(lines)

    def build_prompt(
        self,
        seat: str,
        *,
        feature_block: str,
        news: dict[str, Any] | None = None,
        social: dict[str, Any] | None = None,
        reflections: list[dict[str, Any]] | None = None,
        similar: dict[str, Any] | None = None,
        extras: dict[str, Any] | None = None,
        fixed_override: str | None = None,
        version_override: str | None = None,
    ) -> dict[str, str]:
        active = self.active_fixed(seat)
        fixed = fixed_override if fixed_override is not None else str(active.get("fixed_prompt") or FIXED_PROMPTS[seat])
        version = version_override or str(active.get("version") or DEFAULT_VERSION)
        live = self.build_live_section(
            seat,
            feature_block=feature_block,
            news=news,
            social=social,
            reflections=reflections,
            similar=similar,
            extras=extras,
        )
        combined = f"FIXED ({version}):\n{fixed}\n\nLIVE:\n{live}\n\nReturn ONLY the JSON object."
        return {"seat": seat, "version": version, "fixed": fixed, "live": live, "combined": combined}
