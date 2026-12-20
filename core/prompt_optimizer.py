"""Approval-gated shadow prompt optimizer. Never auto-promotes a candidate."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from config import Settings
from core.agent_schemas import SEATS, validate_agent_payload
from core.prompt_registry import FIXED_PROMPTS, PromptRegistry
from core.sqlite_store import SqliteStore


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _won(trade: dict[str, Any]) -> bool:
    return float(trade.get("result_dollars") or 0.0) > 0 or float(trade.get("result_r") or 0.0) > 0


class PromptOptimizer:
    def __init__(self, settings: Settings, db_path: str, registry: PromptRegistry) -> None:
        self.settings = settings
        self.registry = registry
        self.store = SqliteStore(db_path)
        self._init_schema()

    def _init_schema(self) -> None:
        self.store.executescript(
            """
            CREATE TABLE IF NOT EXISTS prompt_candidates (
                candidate_id TEXT PRIMARY KEY,
                seat TEXT NOT NULL,
                version TEXT NOT NULL,
                fixed_prompt TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                parent_version TEXT
            );
            CREATE TABLE IF NOT EXISTS shadow_prompt_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id TEXT NOT NULL,
                seat TEXT NOT NULL,
                ticker TEXT,
                prediction_json TEXT NOT NULL,
                schema_ok INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_accuracy_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                seat TEXT NOT NULL,
                trade_id TEXT,
                correct INTEGER NOT NULL,
                result_r REAL,
                approved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )

    def record_accuracy(self, seat: str, *, trade_id: str, correct: bool, result_r: float | None = None, approved: bool = False) -> None:
        self.store.execute(
            """
            INSERT INTO agent_accuracy_samples (seat, trade_id, correct, result_r, approved, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (seat, trade_id, 1 if correct else 0, result_r, 1 if approved else 0, utc_now_iso()),
        )

    def rolling_accuracy(self, window: int = 20) -> dict[str, Any]:
        scores = {}
        weakest = None
        weakest_score = 101.0
        for seat in SEATS:
            rows = self.store.fetchall(
                "SELECT * FROM agent_accuracy_samples WHERE seat = ? ORDER BY id DESC LIMIT ?",
                (seat, int(window)),
            )
            n = len(rows)
            correct = sum(1 for r in rows if int(r.get("correct") or 0) == 1)
            pct = round((correct / n * 100.0) if n else 0.0, 1)
            scores[seat] = {"calls": n, "correct": correct, "accuracy_pct": pct}
            rank = pct if n else 50.0
            if rank < weakest_score:
                weakest_score = rank
                weakest = seat
        return {"window": window, "agents": scores, "weakest_agent": weakest or "aj"}

    def _deterministic_candidates(self, seat: str, parent: str, base_prompt: str) -> list[dict[str, str]]:
        tweaks = [
            "Cite the pre-computed feature block explicitly in reason/what_i_see.",
            "If evidence conflicts, prefer hold/neutral/reject over a forced trade.",
            "Weigh similar past trades and recent reflections before the final JSON.",
        ]
        out = []
        for idx, tweak in enumerate(tweaks, start=1):
            version = f"v1.1-cand{idx}"
            prompt = base_prompt.rstrip() + " " + tweak
            out.append({"seat": seat, "version": version, "fixed_prompt": prompt, "parent_version": parent})
        return out

    def generate_candidates(self, seat: str | None = None) -> dict[str, Any]:
        accuracy = self.rolling_accuracy()
        target = seat or str(accuracy.get("weakest_agent") or "aj")
        active = self.registry.active_fixed(target)
        parent = str(active.get("version") or "v1.0")
        base = str(active.get("fixed_prompt") or FIXED_PROMPTS[target])
        generated = self._deterministic_candidates(target, parent, base)
        # Optional LLM improvement is skipped unless a key exists; fallback already produced 3 candidates.
        stored = []
        for item in generated:
            candidate_id = f"{target}-{item['version']}"
            self.store.execute(
                """
                INSERT OR REPLACE INTO prompt_candidates
                (candidate_id, seat, version, fixed_prompt, status, created_at, parent_version)
                VALUES (?, ?, ?, ?, 'shadow', ?, ?)
                """,
                (candidate_id, target, item["version"], item["fixed_prompt"], utc_now_iso(), parent),
            )
            self.registry.insert_candidate(target, item["version"], item["fixed_prompt"], parent)
            stored.append(
                {
                    "candidate_id": candidate_id,
                    "seat": target,
                    "version": item["version"],
                    "status": "shadow",
                    "fixed_prompt": item["fixed_prompt"],
                    "parent_version": parent,
                }
            )
        return {
            "weakest_agent": target,
            "accuracy": accuracy,
            "candidates": stored,
            "auto_promoted": False,
        }

    def list_candidates(self, status: str | None = "shadow") -> list[dict[str, Any]]:
        if status:
            return self.store.fetchall(
                "SELECT * FROM prompt_candidates WHERE status = ? ORDER BY created_at DESC",
                (status,),
            )
        return self.store.fetchall("SELECT * FROM prompt_candidates ORDER BY created_at DESC")

    def record_shadow_prediction(self, candidate_id: str, seat: str, ticker: str, payload: dict[str, Any], schema_ok: bool) -> None:
        self.store.execute(
            """
            INSERT INTO shadow_prompt_calls (candidate_id, seat, ticker, prediction_json, schema_ok, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (candidate_id, seat, ticker, json.dumps(payload), 1 if schema_ok else 0, utc_now_iso()),
        )

    def shadow_evaluate(
        self,
        *,
        seat: str,
        ticker: str,
        live_output: dict[str, Any] | None,
        fallback_fn,
    ) -> list[dict[str, Any]]:
        """Run candidate FIXED prompts in shadow. Never places trades."""
        results = []
        for cand in self.list_candidates("shadow"):
            if cand.get("seat") != seat:
                continue
            raw = fallback_fn(cand)
            schema_ok = False
            parsed: dict[str, Any]
            try:
                parsed = validate_agent_payload(seat, raw).model_dump()
                schema_ok = True
            except Exception:
                parsed = {"error": "schema_fail", "raw": raw}
            self.record_shadow_prediction(str(cand["candidate_id"]), seat, ticker, parsed, schema_ok)
            results.append(
                {
                    "candidate_id": cand["candidate_id"],
                    "schema_ok": schema_ok,
                    "output": parsed,
                    "traded": False,
                    "live_output": live_output,
                }
            )
        return results

    def candidate_stats(self, candidate_id: str) -> dict[str, Any]:
        rows = self.store.fetchall(
            "SELECT * FROM shadow_prompt_calls WHERE candidate_id = ?",
            (candidate_id,),
        )
        calls = len(rows)
        schema_ok = sum(1 for r in rows if int(r.get("schema_ok") or 0) == 1)
        return {
            "calls": calls,
            "schema_pass_rate": round((schema_ok / calls * 100.0) if calls else 0.0, 1),
            "accuracy_pct": 0.0,
            "avg_r_approved": 0.0,
        }

    def comparison(self) -> dict[str, Any]:
        live_versions = self.registry.active_versions()
        accuracy = self.rolling_accuracy()
        candidates = []
        for cand in self.list_candidates(None):
            stats = self.candidate_stats(str(cand["candidate_id"]))
            live_acc = (accuracy.get("agents") or {}).get(cand["seat"]) or {}
            candidates.append(
                {
                    **cand,
                    "live_version": live_versions.get(str(cand["seat"])),
                    "live_accuracy_pct": live_acc.get("accuracy_pct") or 0.0,
                    "live_calls": live_acc.get("calls") or 0,
                    **stats,
                }
            )
        return {
            "accuracy": accuracy,
            "live_versions": live_versions,
            "candidates": candidates,
            "auto_promote": False,
            "requires_eli_approval": True,
        }

    def promote(self, candidate_id: str) -> dict[str, Any]:
        row = self.store.fetchone("SELECT * FROM prompt_candidates WHERE candidate_id = ?", (candidate_id,))
        if not row:
            raise KeyError(f"unknown candidate {candidate_id}")
        promoted = self.registry.promote(str(row["seat"]), str(row["version"]))
        self.store.execute(
            "UPDATE prompt_candidates SET status = 'promoted' WHERE candidate_id = ?",
            (candidate_id,),
        )
        self.store.execute(
            "UPDATE prompt_candidates SET status = 'rejected' WHERE seat = ? AND candidate_id != ? AND status = 'shadow'",
            (row["seat"], candidate_id),
        )
        return {
            "promoted": True,
            "auto_promoted": False,
            "seat": row["seat"],
            "version": row["version"],
            "active": promoted,
        }
