"""Per-seat live/shadow LLM model settings. Shadow models never place trades."""

from __future__ import annotations

import os
import time
from typing import Any

from config import Settings
from core.agent_schemas import SEATS
from core.sqlite_store import SqliteStore

DEFAULT_MODEL = "gpt-6-luna"
SEAT_DEFAULT_PROVIDER = {
    "cray": "openai",
    "alex": "openai",
    "aj": "openai",
    "aiden": "anthropic",
    "tim": "anthropic",
    "elijah": "anthropic",
}


def utc_ms() -> float:
    return time.perf_counter() * 1000.0


class ModelRouter:
    def __init__(self, settings: Settings, db_path: str) -> None:
        self.settings = settings
        self.store = SqliteStore(db_path)
        self._init_schema()
        self.ensure_defaults()

    def _init_schema(self) -> None:
        self.store.executescript(
            """
            CREATE TABLE IF NOT EXISTS seat_models (
                seat TEXT PRIMARY KEY,
                live_model TEXT NOT NULL,
                shadow_model TEXT,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS shadow_model_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                seat TEXT NOT NULL,
                model TEXT NOT NULL,
                role TEXT NOT NULL,
                schema_ok INTEGER NOT NULL,
                correct INTEGER,
                latency_ms REAL NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

    def default_model(self) -> str:
        return str(self.settings.openai_model or self.settings.llm_model or DEFAULT_MODEL)

    def default_model_for_seat(self, seat: str) -> str:
        provider = SEAT_DEFAULT_PROVIDER.get(seat, "openai")
        if provider == "anthropic":
            return str(self.settings.anthropic_model or "claude-opus-5-5")
        return self.default_model()

    def ensure_defaults(self) -> None:
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc).isoformat()
        for seat in SEATS:
            row = self.store.fetchone("SELECT seat FROM seat_models WHERE seat = ?", (seat,))
            if row:
                continue
            self.store.execute(
                "INSERT INTO seat_models (seat, live_model, shadow_model, updated_at) VALUES (?, ?, NULL, ?)",
                (seat, self.default_model_for_seat(seat), now),
            )

    def get_seat(self, seat: str) -> dict[str, Any]:
        self.ensure_defaults()
        row = self.store.fetchone("SELECT * FROM seat_models WHERE seat = ?", (seat,))
        return dict(row or {"seat": seat, "live_model": self.default_model_for_seat(seat), "shadow_model": None})

    def list_seats(self) -> list[dict[str, Any]]:
        self.ensure_defaults()
        rows = self.store.fetchall("SELECT * FROM seat_models ORDER BY seat ASC")
        out = []
        for row in rows:
            item = dict(row)
            item["live_stats"] = self.stats_for(item["seat"], item["live_model"], "live")
            shadow = item.get("shadow_model")
            item["shadow_stats"] = self.stats_for(item["seat"], shadow, "shadow") if shadow else None
            item["shadow_available"] = self.model_available(shadow) if shadow else False
            item["live_available"] = self.model_available(item["live_model"])
            out.append(item)
        return out

    def set_seat(self, seat: str, *, live_model: str | None = None, shadow_model: str | None = None) -> dict[str, Any]:
        from datetime import datetime, timezone

        current = self.get_seat(seat)
        live = str(live_model or current.get("live_model") or self.default_model())
        shadow = current.get("shadow_model") if shadow_model is None else (str(shadow_model).strip() or None)
        self.store.execute(
            """
            INSERT INTO seat_models (seat, live_model, shadow_model, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(seat) DO UPDATE SET
                live_model = excluded.live_model,
                shadow_model = excluded.shadow_model,
                updated_at = excluded.updated_at
            """,
            (seat, live, shadow, datetime.now(timezone.utc).isoformat()),
        )
        return self.get_seat(seat)

    def promote_shadow(self, seat: str) -> dict[str, Any]:
        """Owner click only: make the shadow model the live model for this seat."""
        current = self.get_seat(seat)
        shadow = current.get("shadow_model")
        if not shadow:
            raise ValueError(f"no shadow model configured for {seat}")
        return self.set_seat(seat, live_model=str(shadow), shadow_model="")

    def model_available(self, model: str | None) -> bool:
        if not model:
            return False
        name = str(model).lower()
        if name.startswith("claude"):
            return bool(
                (getattr(self.settings, "anthropic_api_key", "") or "").strip()
                or os.environ.get("ANTHROPIC_API_KEY", "").strip()
            )
        # OpenAI-compatible path uses LLM_API_KEY or an OpenAI key. Missing keys never crash.
        return bool(
            (self.settings.llm_api_key or "").strip()
            or (getattr(self.settings, "openai_api_key", "") or "").strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
            or os.environ.get("LLM_API_KEY", "").strip()
        )

    def record_call(
        self,
        *,
        seat: str,
        model: str,
        role: str,
        schema_ok: bool,
        latency_ms: float,
        correct: bool | None = None,
    ) -> None:
        from datetime import datetime, timezone

        self.store.execute(
            """
            INSERT INTO shadow_model_calls (seat, model, role, schema_ok, correct, latency_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                seat,
                model,
                role,
                1 if schema_ok else 0,
                None if correct is None else (1 if correct else 0),
                float(latency_ms),
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    def stats_for(self, seat: str, model: str | None, role: str) -> dict[str, Any]:
        if not model:
            return {"calls": 0, "accuracy_pct": 0.0, "schema_pass_rate": 0.0, "avg_latency_ms": 0.0}
        rows = self.store.fetchall(
            "SELECT * FROM shadow_model_calls WHERE seat = ? AND model = ? AND role = ?",
            (seat, model, role),
        )
        calls = len(rows)
        if not calls:
            return {"calls": 0, "accuracy_pct": 0.0, "schema_pass_rate": 0.0, "avg_latency_ms": 0.0}
        schema_ok = sum(1 for r in rows if int(r.get("schema_ok") or 0) == 1)
        judged = [r for r in rows if r.get("correct") is not None]
        correct = sum(1 for r in judged if int(r.get("correct") or 0) == 1)
        latency = sum(float(r.get("latency_ms") or 0.0) for r in rows) / calls
        return {
            "calls": calls,
            "accuracy_pct": round((correct / len(judged) * 100.0) if judged else 0.0, 1),
            "schema_pass_rate": round(schema_ok / calls * 100.0, 1),
            "avg_latency_ms": round(latency, 1),
        }

    def dashboard_payload(self) -> dict[str, Any]:
        return {
            "default_model": self.default_model(),
            "llm_configured": bool(
                self.settings.llm_configured
                or os.environ.get("OPENAI_API_KEY", "").strip()
                or os.environ.get("ANTHROPIC_API_KEY", "").strip()
            ),
            "anthropic_configured": bool(
                (getattr(self.settings, "anthropic_api_key", "") or "").strip()
                or os.environ.get("ANTHROPIC_API_KEY", "").strip()
            ),
            "seats": self.list_seats(),
            "auto_promote": False,
        }
