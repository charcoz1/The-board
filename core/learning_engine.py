"""Structured Learning & Human-Governed Strategy System.

Bots never change their own rules. The engine journals every trade, computes
statistics, and stores proposed rule changes as pending_approval until Eli
explicitly approves or rejects them. Hard risk rails stay locked.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from config import Settings
from core.guardrails import (
    DRIFT_DRAWDOWN_MULTIPLE,
    DRIFT_EXPECTANCY_DROP_R,
    HARD_MAX_DAILY_LOSS_PCT,
    HARD_MAX_OPEN_POSITIONS,
    HARD_MAX_RISK_PER_TRADE_PCT,
    LIVE_DRIFT_MIN_TRADES,
    MIN_SAMPLE_SIZE,
    SHADOW_MIN_DAYS,
    SHADOW_MIN_TRADES,
    PromotionGateError,
    RiskGuardrailViolation,
    assert_rule_change_allowed,
    drift_should_pause,
    hard_limits_snapshot,
    losing_streak_blocks_proposal,
)
from core.stats_engine import annotate_bucket, bucket_metrics, compute_stats
from core.trade_journal import (
    APPROVED_SETUPS,
    TradeJournal,
    map_setup_name,
    session_from_timestamp,
    trend_from_change,
    utc_now_iso,
    validate_setup_name,
)

logger = logging.getLogger("trading_desk.learning")

DEFAULT_RULES = {
    "min_skeptic_confidence": 65,
    "min_relative_volume": 2.5,
    "min_risk_reward": 1.6,
    "blocked_setups": [],
    "allowed_sessions": ["Asia", "London", "NY"],
    "require_trend": False,
    "min_volume_vs_avg": 2.5,
}


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _next_version(current: str) -> str:
    token = str(current or "v1.0").split("-")[0]
    try:
        major_s, minor_s = token.lstrip("v").split(".")
        return f"v{int(major_s)}.{int(minor_s) + 1}"
    except ValueError:
        return "v1.1"


class LearningEngine:
    """Journal + stats + weekly proposals + version control. Never auto-tunes rules."""

    def __init__(self, settings: Settings, db_path: str | Path | None = None) -> None:
        self.settings = settings
        raw_path = (
            db_path
            or getattr(settings, "journal_db_path", None)
            or os.environ.get("JOURNAL_DB_PATH")
            or getattr(settings, "learning_db_path", None)
            or os.environ.get("LEARNING_DB_PATH")
            or "data/trade_journal.db"
        )
        path = Path(raw_path)
        if path.suffix.lower() == ".json":
            path = path.with_suffix(".db")
        csv_path = getattr(settings, "journal_csv_path", None) or os.environ.get("JOURNAL_CSV_PATH")
        if not csv_path:
            csv_path = path.with_name("trade_journal.csv") if path.name == "trade_journal.db" else path.with_suffix(".csv")
        self.journal = TradeJournal(path, csv_path=csv_path)
        self.db_path = self.journal.db_path
        self.csv_path = self.journal.csv_path
        self._ensure_baseline_version()

    # ------------------------------------------------------------------
    # Compatibility surface used by orchestrator / desks
    # ------------------------------------------------------------------
    @property
    def open_trades(self) -> list[dict[str, Any]]:
        rows = self.journal.open_trades(include_shadow=False)
        # Orchestrator historically keyed open trades by symbol.
        out = []
        for row in rows:
            item = dict(row)
            item["symbol"] = row.get("market")
            out.append(item)
        return out

    @property
    def closed_trades(self) -> list[dict[str, Any]]:
        return [
            t
            for t in self.journal.list_trades(closed_only=True, include_shadow=False)
        ]

    def record_scan_sample(self, **_kwargs: Any) -> None:
        """Scan samples are observational only and never retune rules."""
        return None

    def apply_adaptive_thresholds(self, settings: Settings) -> dict[str, Any]:
        """Deprecated no-op: bots never self-modify thresholds. Applies the active human-approved version."""
        return self.apply_active_rules(settings)

    def adaptive_thresholds(self) -> dict[str, Any]:
        rules = self.active_rules()
        return {
            "min_skeptic_confidence": int(rules["min_skeptic_confidence"]),
            "min_relative_volume": float(rules["min_relative_volume"]),
            "min_risk_reward": float(rules["min_risk_reward"]),
            "auto_adjust": False,
        }

    def enforce_hard_limits(self, settings: Settings) -> None:
        settings.max_risk_per_trade_pct = min(float(settings.max_risk_per_trade_pct), HARD_MAX_RISK_PER_TRADE_PCT)
        settings.max_daily_loss_pct = min(float(settings.max_daily_loss_pct), HARD_MAX_DAILY_LOSS_PCT)
        settings.max_open_positions = min(int(settings.max_open_positions), HARD_MAX_OPEN_POSITIONS)

    def hard_limits_snapshot(self) -> dict[str, Any]:
        return hard_limits_snapshot(kill_switch=False)

    # ------------------------------------------------------------------
    # Versions / rules
    # ------------------------------------------------------------------
    def _ensure_baseline_version(self) -> None:
        with self.journal.connect() as conn:
            row = conn.execute("SELECT version FROM strategy_versions WHERE status = 'active'").fetchone()
            if row:
                return
            rules = dict(DEFAULT_RULES)
            rules["min_skeptic_confidence"] = int(self.settings.min_skeptic_confidence)
            rules["min_relative_volume"] = float(self.settings.min_relative_volume)
            rules["min_risk_reward"] = float(self.settings.min_risk_reward)
            rules["min_volume_vs_avg"] = float(self.settings.min_relative_volume)
            now = utc_now_iso()
            conn.execute(
                """
                INSERT INTO strategy_versions(version, rules_json, status, created_at, parent_version, proposal_id, shadow_started_at, backtest_json)
                VALUES (?, ?, 'active', ?, NULL, NULL, NULL, NULL)
                """,
                ("v1.0", json.dumps(rules), now),
            )
            conn.execute(
                """
                INSERT INTO changelog(version, what_changed, why, date, before_metrics, after_metrics, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "v1.0",
                    "Baseline human-governed strategy",
                    "Initial locked production rules; bots cannot self-modify",
                    now,
                    json.dumps({}),
                    json.dumps({}),
                    "active",
                ),
            )
            conn.commit()
        self.journal.set_meta("active_version", "v1.0")
        self.journal.set_meta("drift_paused", False)
        self.journal.set_meta("drift_reason", "OK")

    def list_versions(self) -> list[dict[str, Any]]:
        with self.journal.connect() as conn:
            rows = conn.execute("SELECT * FROM strategy_versions ORDER BY created_at ASC").fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["rules"] = json.loads(item.pop("rules_json") or "{}")
            if item.get("backtest_json"):
                item["backtest"] = json.loads(item["backtest_json"])
            else:
                item["backtest"] = None
            item.pop("backtest_json", None)
            out.append(item)
        return out

    def get_version(self, version: str) -> dict[str, Any] | None:
        for item in self.list_versions():
            if item["version"] == version:
                return item
        return None

    def active_version(self) -> str:
        with self.journal.connect() as conn:
            row = conn.execute("SELECT version FROM strategy_versions WHERE status = 'active'").fetchone()
        return str(row["version"]) if row else "v1.0"

    def shadow_version(self) -> dict[str, Any] | None:
        for item in self.list_versions():
            if item["status"] == "shadow_testing":
                return item
        return None

    def active_rules(self) -> dict[str, Any]:
        version = self.get_version(self.active_version())
        rules = dict(DEFAULT_RULES)
        if version:
            rules.update(version.get("rules") or {})
        return rules

    def apply_active_rules(self, settings: Settings) -> dict[str, Any]:
        """Copy the human-approved active rule set onto runtime settings. Never invents new values."""
        rules = self.active_rules()
        settings.min_skeptic_confidence = int(rules["min_skeptic_confidence"])
        settings.min_relative_volume = float(rules["min_relative_volume"])
        settings.min_risk_reward = float(rules["min_risk_reward"])
        self.enforce_hard_limits(settings)
        return rules

    def changelog(self) -> list[dict[str, Any]]:
        with self.journal.connect() as conn:
            rows = conn.execute("SELECT * FROM changelog ORDER BY id DESC").fetchall()
        out = []
        for row in rows:
            item = dict(row)
            for key in ("before_metrics", "after_metrics"):
                try:
                    item[key] = json.loads(item.get(key) or "{}")
                except json.JSONDecodeError:
                    item[key] = {}
            out.append(item)
        return out

    def _append_changelog(
        self,
        *,
        version: str,
        what_changed: str,
        why: str,
        status: str,
        before_metrics: dict[str, Any] | None = None,
        after_metrics: dict[str, Any] | None = None,
    ) -> None:
        with self.journal.connect() as conn:
            conn.execute(
                """
                INSERT INTO changelog(version, what_changed, why, date, before_metrics, after_metrics, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version,
                    what_changed,
                    why,
                    utc_now_iso(),
                    json.dumps(before_metrics or {}),
                    json.dumps(after_metrics or {}),
                    status,
                ),
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Journal wiring
    # ------------------------------------------------------------------
    def _agent_flags(
        self,
        *,
        side: str,
        news_sentiment_score: float,
        social_score: float,
        vet_score: float,
        chief_confidence: float,
    ) -> dict[str, bool]:
        buy = str(side).upper() == "BUY"
        return {
            "news_agreed": (news_sentiment_score >= 0) if buy else (news_sentiment_score <= 0),
            "social_agreed": (social_score >= 0) if buy else (social_score <= 0),
            "vet_agreed": vet_score >= 50,
            "chief_agreed": chief_confidence >= float(self.active_rules()["min_skeptic_confidence"]),
        }

    def record_executed_trade(self, **kwargs: Any) -> dict[str, Any]:
        """Open a structured journal row for an executed paper/live fill."""
        timestamp = kwargs.get("timestamp") or kwargs.get("timestamp_utc") or utc_now_iso()
        side_raw = str(kwargs.get("side") or "buy")
        side = "SELL" if side_raw.lower() in {"sell", "short"} else "BUY"
        setup_raw = kwargs.get("setup_name") or kwargs.get("setup_type") or ""
        try:
            setup = validate_setup_name(str(setup_raw)) if str(setup_raw).upper() in APPROVED_SETUPS else map_setup_name(
                str(setup_raw),
                catalyst_verified=bool(kwargs.get("catalyst_verified")),
                rvol=float(kwargs.get("rvol") or kwargs.get("volume_vs_avg") or 0.0),
                vwap_deviation_pct=float(kwargs.get("vwap_deviation_pct") or 0.0),
            )
        except Exception:
            setup = map_setup_name(
                str(setup_raw),
                catalyst_verified=bool(kwargs.get("catalyst_verified")),
                rvol=float(kwargs.get("rvol") or kwargs.get("volume_vs_avg") or 0.0),
                vwap_deviation_pct=float(kwargs.get("vwap_deviation_pct") or 0.0),
            )
        news = float(kwargs.get("news_sentiment_score") or 0.0)
        social = float(kwargs.get("social_score") or 0.0)
        vet = float(kwargs.get("vet_score") or 0.0)
        chief = float(kwargs.get("chief_confidence") or kwargs.get("skeptic_confidence") or 0.0)
        flags = self._agent_flags(
            side=side,
            news_sentiment_score=news,
            social_score=social,
            vet_score=vet,
            chief_confidence=chief,
        )
        mode = str(kwargs.get("mode") or ("live" if not self.settings.alpaca_paper and not self.settings.demo_mode else "paper"))
        if self.settings.demo_mode:
            mode = "paper"
        payload = {
            "trade_id": kwargs.get("trade_id") or uuid.uuid4().hex,
            "timestamp_utc": timestamp,
            "mode": mode if mode in {"paper", "live", "paper_test", "paper_engine"} else "paper",
            "market": str(kwargs.get("market") or kwargs.get("symbol") or "").upper(),
            "timeframe": kwargs.get("timeframe") or "5m",
            "setup_name": setup,
            "strategy_version": kwargs.get("strategy_version") or self.active_version(),
            "side": side,
            "entry_price": float(kwargs.get("entry_price") or 0.0),
            "stop_price": float(kwargs.get("stop_price") or kwargs.get("stop_loss") or 0.0),
            "target_price": float(kwargs.get("target_price") or kwargs.get("take_profit") or 0.0),
            "fees": float(kwargs.get("fees") or 0.0),
            "slippage": float(kwargs.get("slippage") or 0.0),
            "trend_direction": kwargs.get("trend_direction")
            or trend_from_change(float(kwargs.get("change_pct") or 0.0), str(kwargs.get("order_flow") or "NEUTRAL")),
            "atr_volatility": float(kwargs.get("atr_volatility") or kwargs.get("atr_14") or 0.0),
            "volume_vs_avg": float(kwargs.get("volume_vs_avg") or kwargs.get("rvol") or 0.0),
            "session": kwargs.get("session") or session_from_timestamp(timestamp),
            "minutes_to_major_news": kwargs.get("minutes_to_major_news"),
            "news_sentiment_score": news,
            "social_score": social,
            "vet_score": vet,
            "chief_confidence": chief,
            "qty": int(kwargs.get("qty") or 1),
            "prompt_versions": kwargs.get("prompt_versions")
            or {"cray": "v1.0", "alex": "v1.0", "aj": "v1.0", "aiden": "v1.0", "tim": "v1.0", "elijah": "v1.0"},
            **flags,
        }
        opened = self.journal.record_open_trade(payload)
        self._maybe_open_shadow_trade(opened, kwargs)
        return opened

    def _candidate_accepts(self, trade: dict[str, Any], rules: dict[str, Any]) -> bool:
        if float(trade.get("volume_vs_avg") or 0.0) < float(rules.get("min_relative_volume") or rules.get("min_volume_vs_avg") or 0.0):
            return False
        if float(trade.get("chief_confidence") or 0.0) < float(rules.get("min_skeptic_confidence") or 0.0):
            return False
        blocked = {str(x).upper() for x in (rules.get("blocked_setups") or [])}
        if str(trade.get("setup_name") or "").upper() in blocked:
            return False
        allowed = rules.get("allowed_sessions") or ["Asia", "London", "NY"]
        if str(trade.get("session") or "") not in allowed:
            return False
        if rules.get("require_trend") and str(trade.get("trend_direction") or "") == "chop":
            return False
        return True

    def _maybe_open_shadow_trade(self, production: dict[str, Any], source_kwargs: dict[str, Any]) -> None:
        candidate = self.shadow_version()
        if not candidate:
            return
        rules = candidate.get("rules") or {}
        if not self._candidate_accepts(production, rules):
            return
        shadow_payload = dict(production)
        shadow_payload["trade_id"] = uuid.uuid4().hex
        shadow_payload["strategy_version"] = candidate["version"]
        shadow_payload["shadow"] = True
        shadow_payload["parent_trade_id"] = production["trade_id"]
        self.journal.record_open_trade(shadow_payload)

    def record_closed_outcome(self, **kwargs: Any) -> dict[str, Any]:
        market = str(kwargs.get("market") or kwargs.get("symbol") or "").upper()
        exit_price = float(kwargs.get("exit_price") or 0.0)
        reason = str(kwargs.get("exit_reason") or kwargs.get("reason") or "manual").lower()
        reason_map = {
            "aged": "time",
            "rotated": "time",
            "target hit": "target",
            "stop": "stop",
            "stopped": "stop",
            "time": "time",
            "manual": "manual",
            "trailing": "trailing",
            "target": "target",
        }
        exit_reason = reason_map.get(reason, reason if reason in {"stop", "target", "trailing", "manual", "time"} else "manual")
        try:
            closed = self.journal.close_trade(
                trade_id=kwargs.get("trade_id"),
                market=market or None,
                exit_price=exit_price,
                exit_reason=exit_reason,
                fees=kwargs.get("fees"),
                slippage=kwargs.get("slippage"),
                shadow=False,
            )
        except Exception:
            # Standalone close with no matching open row: persist a structured closed record.
            setup = kwargs.get("setup_name") or "VOLUME_SURGE_BREAKOUT"
            closed = self.journal.record_closed_trade(
                {
                    "market": market or "UNKNOWN",
                    "setup_name": setup if str(setup).upper() in APPROVED_SETUPS else "VOLUME_SURGE_BREAKOUT",
                    "side": "SELL" if str(kwargs.get("side") or "buy").lower() in {"sell", "short"} else "BUY",
                    "entry_price": float(kwargs.get("entry_price") or exit_price or 1.0),
                    "stop_price": float(kwargs.get("stop_price") or kwargs.get("stop_loss") or max(0.01, float(kwargs.get("entry_price") or exit_price or 1.0) * 0.98)),
                    "target_price": float(kwargs.get("target_price") or kwargs.get("take_profit") or max(0.02, float(kwargs.get("entry_price") or exit_price or 1.0) * 1.04)),
                    "exit_price": exit_price,
                    "exit_reason": exit_reason,
                    "qty": int(kwargs.get("qty") or 1),
                    "mode": "paper",
                    "timeframe": "5m",
                    "strategy_version": self.active_version(),
                    "trend_direction": "chop",
                    "atr_volatility": 1.0,
                    "volume_vs_avg": float(kwargs.get("rvol") or 0.0),
                    "session": session_from_timestamp(),
                    "news_sentiment_score": 0.0,
                    "social_score": 0.0,
                    "vet_score": 50.0,
                    "chief_confidence": float(kwargs.get("skeptic_confidence") or 0.0),
                    "fees": float(kwargs.get("fees") or 0.0),
                    "slippage": float(kwargs.get("slippage") or 0.0),
                }
            )
        # Close matching shadow child if present.
        parent_id = closed.get("trade_id")
        for shadow in self.journal.open_trades(include_shadow=True):
            if shadow.get("parent_trade_id") == parent_id or (
                shadow.get("shadow") and shadow.get("market") == market and shadow.get("status") == "open"
            ):
                try:
                    self.journal.close_trade(
                        trade_id=shadow["trade_id"],
                        exit_price=exit_price,
                        exit_reason=exit_reason,
                        fees=kwargs.get("fees"),
                        slippage=kwargs.get("slippage"),
                    )
                except Exception as exc:
                    logger.warning("Could not close shadow trade %s: %s", shadow.get("trade_id"), exc)
        self.evaluate_drift()
        return closed

    def record_closed_trade(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.journal.record_closed_trade(payload)

    def reconcile_closed_positions(
        self,
        open_symbols: Iterable[str],
        price_by_symbol: dict[str, float] | None = None,
        default_exit_price: float | None = None,
        fallback_reason: str = "manual",
        reason_by_symbol: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        live = {str(s).upper() for s in open_symbols}
        known_reasons = {str(k).upper(): str(v) for k, v in (reason_by_symbol or {}).items()}
        prices = {str(k).upper(): float(v) for k, v in (price_by_symbol or {}).items()}
        closed: list[dict[str, Any]] = []
        for trade in list(self.open_trades):
            symbol = str(trade.get("market") or trade.get("symbol") or "").upper()
            if symbol in live:
                continue
            exit_price = prices.get(symbol)
            if exit_price is None:
                exit_price = default_exit_price if default_exit_price is not None else float(trade.get("entry_price") or 0.0)
            if exit_price <= 0:
                continue
            closed.append(
                self.record_closed_outcome(
                    trade_id=trade.get("trade_id"),
                    symbol=symbol,
                    exit_price=exit_price,
                    exit_reason=known_reasons.get(symbol) or infer_exit_reason(trade, exit_price, fallback=fallback_reason),
                )
            )
        return closed

    # ------------------------------------------------------------------
    # Stats / weekly / proposals
    # ------------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        return compute_stats(self.journal.list_trades(include_shadow=False))

    def journal_rows(self, **filters: Any) -> list[dict[str, Any]]:
        rows = self.journal.list_trades(include_shadow=True)
        setup = filters.get("setup_name")
        market = filters.get("market")
        session = filters.get("session")
        if setup:
            rows = [r for r in rows if r.get("setup_name") == setup]
        if market:
            rows = [r for r in rows if r.get("market") == str(market).upper()]
        if session:
            rows = [r for r in rows if r.get("session") == session]
        return rows

    def list_proposals(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.journal.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM proposals WHERE status = ? ORDER BY created_at DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM proposals ORDER BY created_at DESC").fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["exact_rule_change"] = json.loads(item["exact_rule_change"])
            item["supporting_data"] = json.loads(item["supporting_data"])
            item["expected_impact"] = json.loads(item["expected_impact"])
            if item.get("backtest_json"):
                item["backtest"] = json.loads(item["backtest_json"])
            out.append(item)
        return out

    def _eligible_ranked(self, buckets: dict[str, dict[str, Any]], reverse: bool) -> list[dict[str, Any]]:
        eligible = [
            b
            for b in buckets.values()
            if int(b.get("trades") or 0) >= MIN_SAMPLE_SIZE and b.get("split_half_passed")
        ]
        eligible.sort(key=lambda b: float(b.get("expectancy") or 0.0), reverse=reverse)
        return eligible[:3]

    def _store_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]:
        assert_rule_change_allowed(proposal["exact_rule_change"], source="weekly proposal")
        if int(proposal["sample_size"]) < MIN_SAMPLE_SIZE:
            raise ValueError("Proposals require sample_size >= 50")
        with self.journal.connect() as conn:
            conn.execute(
                """
                INSERT INTO proposals(
                    proposal_id, title, exact_rule_change, supporting_data, sample_size,
                    expected_impact, status, created_at, decided_at, candidate_version, backtest_json
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending_approval', ?, NULL, NULL, NULL)
                """,
                (
                    proposal["proposal_id"],
                    proposal["title"],
                    json.dumps(proposal["exact_rule_change"]),
                    json.dumps(proposal["supporting_data"]),
                    int(proposal["sample_size"]),
                    json.dumps(proposal["expected_impact"]),
                    utc_now_iso(),
                ),
            )
            conn.commit()
        proposal["status"] = "pending_approval"
        return proposal

    def generate_weekly_report(self, *, persist_proposals: bool = True) -> dict[str, Any]:
        stats = self.stats()
        closed_n = int(stats["closed_trades"])
        overall = stats["overall"]
        losing_streak = int(overall.get("longest_losing_streak") or 0)

        combined = {}
        combined.update({f"setup:{k}": v for k, v in stats["setups"].items()})
        combined.update({f"market:{k}": v for k, v in stats["markets"].items()})
        combined.update({f"session:{k}": v for k, v in stats["sessions"].items()})
        combined.update({f"condition:{k}": v for k, v in stats["conditions"].items()})

        best = self._eligible_ranked(combined, reverse=True)
        worst = self._eligible_ranked(combined, reverse=False)
        not_enough = closed_n < MIN_SAMPLE_SIZE or not best

        agents_not_adding = []
        for agent, payload in stats["agents"].items():
            if payload.get("sample_status") == "NOT ENOUGH DATA":
                agents_not_adding.append(
                    {
                        "agent": agent,
                        "status": "NOT ENOUGH DATA",
                        "label": payload.get("label"),
                    }
                )
            elif payload.get("split_half_passed") and not payload.get("adds_value"):
                agents_not_adding.append(
                    {
                        "agent": agent,
                        "status": "NOT ADDING VALUE",
                        "value_add_delta": payload.get("value_add_delta"),
                        "agreed_expectancy": payload["agreed"]["expectancy"],
                        "disagreed_expectancy": payload["disagreed"]["expectancy"],
                    }
                )

        proposals: list[dict[str, Any]] = []
        # Losing-streak guard: never propose from a streak when sample < 50.
        blocked_by_streak = losing_streak_blocks_proposal(closed_n, losing_streak)
        if persist_proposals and not blocked_by_streak and closed_n >= MIN_SAMPLE_SIZE:
            rules = self.active_rules()
            for bucket in worst:
                if int(bucket.get("trades") or 0) < MIN_SAMPLE_SIZE or not bucket.get("split_half_passed"):
                    continue
                name = str(bucket.get("name") or "")
                if name.startswith("setup:") or bucket.get("name") in stats["setups"]:
                    setup_name = name.split(":", 1)[-1]
                    if setup_name in APPROVED_SETUPS and setup_name not in (rules.get("blocked_setups") or []):
                        change = {
                            "key": "blocked_setups",
                            "current_value": list(rules.get("blocked_setups") or []),
                            "proposed_value": list(rules.get("blocked_setups") or []) + [setup_name],
                        }
                        proposal = {
                            "proposal_id": uuid.uuid4().hex[:12],
                            "title": f"Block underperforming setup {setup_name}",
                            "exact_rule_change": change,
                            "supporting_data": {
                                "bucket": bucket,
                                "split_half_passed": True,
                                "metrics": {
                                    "trades": bucket["trades"],
                                    "win_rate": bucket["win_rate"],
                                    "expectancy": bucket["expectancy"],
                                    "profit_factor": bucket["profit_factor"],
                                    "max_drawdown": bucket["max_drawdown"],
                                },
                            },
                            "sample_size": int(bucket["trades"]),
                            "expected_impact": {
                                "expectancy_delta": round(abs(float(bucket["expectancy"])), 4),
                                "drawdown_delta": round(-abs(float(bucket["max_drawdown_r"])), 4),
                            },
                        }
                        proposals.append(self._store_proposal(proposal))
                if name.startswith("condition:Low Volume") or bucket.get("name") == "Low Volume":
                    current_rvol = float(rules.get("min_relative_volume") or 2.5)
                    proposed = round(min(5.0, current_rvol + 0.3), 2)
                    if proposed != current_rvol:
                        change = {
                            "key": "min_relative_volume",
                            "current_value": current_rvol,
                            "proposed_value": proposed,
                        }
                        proposal = {
                            "proposal_id": uuid.uuid4().hex[:12],
                            "title": "Raise minimum relative volume after weak low-volume expectancy",
                            "exact_rule_change": change,
                            "supporting_data": {"bucket": bucket, "split_half_passed": True},
                            "sample_size": int(bucket["trades"]),
                            "expected_impact": {
                                "expectancy_delta": round(abs(float(bucket["expectancy"])) * 0.25, 4),
                                "drawdown_delta": round(-0.1, 4),
                            },
                        }
                        proposals.append(self._store_proposal(proposal))

        report = {
            "generated_at": utc_now_iso(),
            "min_sample_size": MIN_SAMPLE_SIZE,
            "closed_trades": closed_n,
            "top_best": best if best else [],
            "top_worst": worst if worst else [],
            "ranking_status": (
                "NOT ENOUGH DATA (need 50+ trades)"
                if not_enough
                else "OK"
            ),
            "agents_not_adding_value": agents_not_adding,
            "proposals": proposals if persist_proposals else [],
            "pending_proposals": self.list_proposals("pending_approval"),
            "losing_streak": losing_streak,
            "losing_streak_guard": {
                "blocked": blocked_by_streak,
                "reason": (
                    "Losing-streak rule changes are forbidden below 50 trades"
                    if blocked_by_streak
                    else "OK"
                ),
            },
            "auto_applied": False,
        }
        report_id = uuid.uuid4().hex[:12]
        with self.journal.connect() as conn:
            conn.execute(
                "INSERT INTO weekly_reports(report_id, generated_at, payload_json) VALUES (?, ?, ?)",
                (report_id, report["generated_at"], json.dumps(report)),
            )
            conn.commit()
        report["report_id"] = report_id
        self.journal.set_meta("last_weekly_report_at", report["generated_at"])
        return report

    def latest_weekly_report(self) -> dict[str, Any] | None:
        with self.journal.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM weekly_reports ORDER BY generated_at DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        return json.loads(row["payload_json"])

    def maybe_generate_weekly_report(self) -> dict[str, Any] | None:
        last = _parse_iso(self.journal.get_meta("last_weekly_report_at"))
        now = datetime.now(timezone.utc)
        if last and (now - last) < timedelta(days=7):
            return None
        return self.generate_weekly_report()

    def reject_proposal(self, proposal_id: str) -> dict[str, Any]:
        with self.journal.connect() as conn:
            row = conn.execute("SELECT * FROM proposals WHERE proposal_id = ?", (proposal_id,)).fetchone()
            if not row:
                raise KeyError(f"Unknown proposal {proposal_id}")
            conn.execute(
                "UPDATE proposals SET status = 'rejected', decided_at = ? WHERE proposal_id = ?",
                (utc_now_iso(), proposal_id),
            )
            conn.commit()
        return next(p for p in self.list_proposals() if p["proposal_id"] == proposal_id)

    def _apply_rule_change(self, rules: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
        assert_rule_change_allowed(change, source="approval")
        updated = dict(rules)
        key = change.get("key")
        if key not in DEFAULT_RULES and key not in {"blocked_setups", "allowed_sessions", "require_trend", "min_volume_vs_avg"}:
            # Still allow known mutable keys only.
            from core.guardrails import MUTABLE_RULE_KEYS

            if key not in MUTABLE_RULE_KEYS:
                raise RiskGuardrailViolation(f"Unknown or locked rule key {key!r}", key=str(key))
        updated[key] = change.get("proposed_value")
        if key == "min_relative_volume":
            updated["min_volume_vs_avg"] = change.get("proposed_value")
        return updated

    def run_backtest(self, rules: dict[str, Any]) -> dict[str, Any]:
        trades = [
            t
            for t in self.journal.list_trades(closed_only=True, include_shadow=False)
            if self._candidate_accepts(t, rules)
        ]
        metrics = bucket_metrics(trades)
        passed = int(metrics["trades"]) >= 1
        return {
            "backtest_expectancy": metrics["expectancy"],
            "backtest_drawdown": metrics["max_drawdown_r"],
            "backtest_drawdown_dollars": metrics["max_drawdown_dollars"],
            "backtest_trades": metrics["trades"],
            "passed": passed,
            "metrics": metrics,
        }

    def approve_proposal(self, proposal_id: str) -> dict[str, Any]:
        proposals = {p["proposal_id"]: p for p in self.list_proposals()}
        proposal = proposals.get(proposal_id)
        if not proposal:
            raise KeyError(f"Unknown proposal {proposal_id}")
        if proposal["status"] != "pending_approval":
            raise ValueError(f"Proposal {proposal_id} is {proposal['status']}, not pending_approval")
        change = proposal["exact_rule_change"]
        assert_rule_change_allowed(change, source="approval")
        current_rules = self.active_rules()
        candidate_rules = self._apply_rule_change(current_rules, change)
        backtest = self.run_backtest(candidate_rules)
        parent = self.active_version()
        candidate_version = f"{_next_version(parent)}-candidate"
        now = utc_now_iso()
        with self.journal.connect() as conn:
            # Only one shadow candidate at a time.
            conn.execute(
                "UPDATE strategy_versions SET status = 'archived' WHERE status = 'shadow_testing'"
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO strategy_versions(
                    version, rules_json, status, created_at, parent_version, proposal_id, shadow_started_at, backtest_json
                ) VALUES (?, ?, 'shadow_testing', ?, ?, ?, ?, ?)
                """,
                (
                    candidate_version,
                    json.dumps(candidate_rules),
                    now,
                    parent,
                    proposal_id,
                    now,
                    json.dumps(backtest),
                ),
            )
            conn.execute(
                """
                UPDATE proposals SET status = 'approved_shadow_testing', decided_at = ?, candidate_version = ?, backtest_json = ?
                WHERE proposal_id = ?
                """,
                (now, candidate_version, json.dumps(backtest), proposal_id),
            )
            conn.commit()
        self._append_changelog(
            version=candidate_version,
            what_changed=json.dumps(change),
            why=proposal["title"],
            status="shadow_testing",
            before_metrics=self.stats()["overall"],
            after_metrics=backtest,
        )
        return {
            "proposal_id": proposal_id,
            "status": "approved_shadow_testing",
            "backtest": backtest,
            "candidate_version": candidate_version,
            "shadow_testing": self.shadow_progress(),
        }

    def shadow_progress(self) -> dict[str, Any]:
        candidate = self.shadow_version()
        if not candidate:
            return {
                "active": False,
                "candidate_version": None,
                "days": 0,
                "trades": 0,
                "required_days": SHADOW_MIN_DAYS,
                "required_trades": SHADOW_MIN_TRADES,
                "gate_sample_or_time": False,
                "progress_pct": 0.0,
            }
        started = _parse_iso(candidate.get("shadow_started_at")) or datetime.now(timezone.utc)
        days = max(0, (datetime.now(timezone.utc) - started).days)
        shadow_trades = self.journal.list_trades(
            closed_only=True, strategy_version=candidate["version"], shadow=True
        )
        n = len(shadow_trades)
        time_pct = min(100.0, days / SHADOW_MIN_DAYS * 100.0)
        trade_pct = min(100.0, n / SHADOW_MIN_TRADES * 100.0)
        cand_metrics = bucket_metrics(shadow_trades)
        active_metrics = bucket_metrics(
            self.journal.list_trades(closed_only=True, include_shadow=False, strategy_version=self.active_version())
            or self.journal.list_trades(closed_only=True, include_shadow=False)
        )
        return {
            "active": True,
            "candidate_version": candidate["version"],
            "parent_version": candidate.get("parent_version"),
            "days": days,
            "trades": n,
            "required_days": SHADOW_MIN_DAYS,
            "required_trades": SHADOW_MIN_TRADES,
            "gate_sample_or_time": days >= SHADOW_MIN_DAYS or n >= SHADOW_MIN_TRADES,
            "progress_pct": round(max(time_pct, trade_pct), 1),
            "candidate_metrics": cand_metrics,
            "active_metrics": active_metrics,
            "backtest": candidate.get("backtest"),
            "beats_expectancy": float(cand_metrics["expectancy"]) > float(active_metrics["expectancy"]),
            "beats_drawdown": float(cand_metrics["max_drawdown_r"]) < float(active_metrics["max_drawdown_r"]),
        }

    def promotion_gates(self, version: str) -> dict[str, Any]:
        candidate = self.get_version(version)
        if not candidate:
            raise KeyError(f"Unknown version {version}")
        progress = self.shadow_progress()
        backtest = candidate.get("backtest") or {}
        reasons = []
        if candidate.get("status") != "shadow_testing":
            reasons.append(f"Version {version} is not in shadow_testing")
        if not backtest.get("passed"):
            reasons.append("Historical backtest has not passed")
        if not progress.get("gate_sample_or_time"):
            reasons.append("Side-by-side paper testing needs >= 14 days OR >= 50 trades")
        cand = progress.get("candidate_metrics") or {}
        active = progress.get("active_metrics") or {}
        if not (float(cand.get("expectancy") or 0.0) > float(active.get("expectancy") or 0.0)):
            reasons.append("Candidate expectancy does not beat the active version")
        if not (float(cand.get("max_drawdown_r") or 0.0) < float(active.get("max_drawdown_r") or 0.0)):
            reasons.append("Candidate max drawdown is not lower than the active version")
        return {
            "version": version,
            "passed": len(reasons) == 0,
            "reasons": reasons,
            "progress": progress,
            "backtest": backtest,
        }

    def promote_version(self, version: str) -> dict[str, Any]:
        gates = self.promotion_gates(version)
        if not gates["passed"]:
            raise PromotionGateError("; ".join(gates["reasons"]))
        live_name = version.replace("-candidate", "")
        candidate = self.get_version(version)
        assert candidate is not None
        before = self.stats()["overall"]
        now = utc_now_iso()
        with self.journal.connect() as conn:
            conn.execute("UPDATE strategy_versions SET status = 'archived' WHERE status = 'active'")
            conn.execute(
                "UPDATE strategy_versions SET version = ?, status = 'active' WHERE version = ?",
                (live_name, version),
            )
            conn.commit()
        self.journal.set_meta("active_version", live_name)
        self.apply_active_rules(self.settings)
        after = self.stats()["overall"]
        self._append_changelog(
            version=live_name,
            what_changed=f"Promoted {version} to active {live_name}",
            why="Backtest passed, shadow gate met, candidate beat active on expectancy and drawdown",
            status="active",
            before_metrics=before,
            after_metrics=after,
        )
        return {"active_version": live_name, "gates": gates}

    def rollback_version(self, version: str) -> dict[str, Any]:
        target = self.get_version(version)
        if not target:
            # Allow rolling back to archived live names.
            raise KeyError(f"Unknown version {version}")
        if target["status"] == "shadow_testing":
            raise PromotionGateError("Cannot roll back to a shadow candidate; promote or reject it first")
        current = self.active_version()
        before = self.stats()["overall"]
        with self.journal.connect() as conn:
            conn.execute(
                "UPDATE strategy_versions SET status = 'rolled_back' WHERE status = 'active'"
            )
            conn.execute(
                "UPDATE strategy_versions SET status = 'archived' WHERE status = 'shadow_testing'"
            )
            conn.execute(
                "UPDATE strategy_versions SET status = 'active' WHERE version = ?",
                (version,),
            )
            conn.commit()
        self.journal.set_meta("active_version", version)
        self.apply_active_rules(self.settings)
        after = self.stats()["overall"]
        self._append_changelog(
            version=version,
            what_changed=f"Rolled back from {current} to {version}",
            why="Owner one-click rollback",
            status="rolled_back",
            before_metrics=before,
            after_metrics=after,
        )
        # Mark restored version active in changelog as well.
        self._append_changelog(
            version=version,
            what_changed=f"Restored {version} as active",
            why="Rollback complete",
            status="active",
            before_metrics=before,
            after_metrics=after,
        )
        return {"active_version": version, "previous_version": current}

    # ------------------------------------------------------------------
    # Drift + owner risk override
    # ------------------------------------------------------------------
    @property
    def drift_paused(self) -> bool:
        raw = self.journal.get_meta_json("drift_paused", False)
        return bool(raw)

    def evaluate_drift(self) -> dict[str, Any]:
        live = [
            t
            for t in self.journal.list_trades(closed_only=True, include_shadow=False)
            if t.get("mode") == "live"
        ]
        paper = [
            t
            for t in self.journal.list_trades(closed_only=True, include_shadow=False)
            if t.get("mode") == "paper"
        ]
        live_m = bucket_metrics(live)
        paper_m = bucket_metrics(paper) if paper else bucket_metrics(
            self.journal.list_trades(closed_only=True, include_shadow=False)
        )
        paused, reason = drift_should_pause(
            live_trades=int(live_m["trades"]),
            live_expectancy=float(live_m["expectancy"]),
            baseline_expectancy=float(paper_m["expectancy"]),
            live_drawdown=float(live_m["max_drawdown_r"]),
            baseline_drawdown=float(paper_m["max_drawdown_r"]),
            expectancy_drop_r=float(getattr(self.settings, "drift_expectancy_drop_r", DRIFT_EXPECTANCY_DROP_R)),
            drawdown_multiple=float(getattr(self.settings, "drift_drawdown_multiple", DRIFT_DRAWDOWN_MULTIPLE)),
            min_live_trades=int(getattr(self.settings, "live_drift_min_trades", LIVE_DRIFT_MIN_TRADES)),
        )
        previously = self.drift_paused
        resume_at = _parse_iso(self.journal.get_meta("drift_resume_at"))
        if paused and resume_at:
            live_after_resume = [
                t
                for t in live
                if (_parse_iso(t.get("closed_at") or t.get("timestamp_utc")) or datetime.min.replace(tzinfo=timezone.utc))
                > resume_at
            ]
            if not live_after_resume:
                paused = False
                reason = "Resumed by owner"
        if paused:
            self.journal.set_meta("drift_paused", True)
            self.journal.set_meta("drift_reason", reason)
        status = {
            "drift_paused": self.drift_paused,
            "status": "DRIFT PAUSED" if self.drift_paused else ("NOT ENOUGH DATA" if reason == "NOT ENOUGH DATA" else "OK"),
            "reason": self.journal.get_meta("drift_reason") or reason,
            "live": live_m,
            "baseline": paper_m,
            "newly_paused": bool(paused and not previously),
        }
        return status

    def resume_from_drift(self) -> dict[str, Any]:
        """Owner resume clears the pause. Drift is re-checked only after later live closes."""
        self.journal.set_meta("drift_paused", False)
        self.journal.set_meta("drift_reason", "Resumed by owner")
        self.journal.set_meta("drift_resume_at", utc_now_iso())
        return {
            "drift_paused": False,
            "status": "OK",
            "reason": "Resumed by owner",
        }

    def owner_update_risk_limits(
        self,
        *,
        owner: str,
        max_risk_per_trade_pct: float | None = None,
        max_daily_loss_pct: float | None = None,
        kill_switch: bool | None = None,
    ) -> dict[str, Any]:
        if str(owner or "").strip().lower() not in {"eli", "owner"}:
            raise RiskGuardrailViolation("Only the human owner can change locked risk limits")
        if max_risk_per_trade_pct is not None:
            self.settings.max_risk_per_trade_pct = float(max_risk_per_trade_pct)
        if max_daily_loss_pct is not None:
            self.settings.max_daily_loss_pct = float(max_daily_loss_pct)
        self.enforce_hard_limits(self.settings)
        snapshot = hard_limits_snapshot(kill_switch=bool(kill_switch) if kill_switch is not None else False)
        snapshot["max_risk_per_trade_pct"] = float(self.settings.max_risk_per_trade_pct)
        snapshot["max_daily_loss_pct"] = float(self.settings.max_daily_loss_pct)
        self.journal.set_meta("owner_risk_limits", snapshot)
        return snapshot

    def attempt_rule_or_risk_change(self, change: dict[str, Any], *, source: str = "bot") -> None:
        assert_rule_change_allowed(change, source=source)
        raise RiskGuardrailViolation(
            "Bots never change their own rules. Submit a weekly proposal for owner approval.",
        )

    # ------------------------------------------------------------------
    # Prompt context + dashboard summary
    # ------------------------------------------------------------------
    def learning_context(self, symbol: str | None = None) -> str:
        stats = self.stats()
        overall = stats["overall"]
        n = int(overall.get("trades") or 0)
        sample = (
            f"{n} / {MIN_SAMPLE_SIZE} trades — NOT ENOUGH DATA"
            if n < MIN_SAMPLE_SIZE
            else f"{n} closed journal trades"
        )
        rules = self.active_rules()
        lines = [
            "STRUCTURED LEARNING (human-governed): bots NEVER change their own rules.",
            f"Active strategy version: {self.active_version()}",
            (
                "Locked production filters: "
                f"Skeptic confidence floor {int(rules['min_skeptic_confidence'])}%, "
                f"min RVOL {float(rules['min_relative_volume']):.2f}x, "
                f"min R:R {float(rules['min_risk_reward']):.2f}."
            ),
            (
                "HARD LIMITS (never relax): max risk/trade "
                f"{HARD_MAX_RISK_PER_TRADE_PCT:.1f}%, max daily loss {HARD_MAX_DAILY_LOSS_PCT:.1f}%, "
                f"max open positions {HARD_MAX_OPEN_POSITIONS}, kill switch remains authoritative."
            ),
            f"Journal sample: {sample}. No conclusions below {MIN_SAMPLE_SIZE} trades.",
        ]
        if self.drift_paused:
            lines.append("DRIFT PAUSED: live performance drifted below paper/backtest baseline. Trading is paused.")
        if symbol:
            market = stats["markets"].get(symbol.upper())
            if market:
                lines.append(f"{symbol.upper()} bucket: {market.get('sample_label')} expectancy {market.get('expectancy')}")
            else:
                lines.append(f"{symbol.upper()} track record: no closed trades yet.")
        return "\n".join(lines)

    def summary(self) -> dict[str, Any]:
        stats = self.stats()
        overall = stats["overall"]
        closed = self.closed_trades
        wins = sum(1 for t in closed if float(t.get("result_dollars") or 0.0) > 0)
        losses = sum(1 for t in closed if float(t.get("result_dollars") or 0.0) <= 0)
        pending = self.list_proposals("pending_approval")
        drift = {
            "drift_paused": self.drift_paused,
            "status": "DRIFT PAUSED" if self.drift_paused else "OK",
            "reason": self.journal.get_meta("drift_reason") or "OK",
        }
        n = int(overall.get("trades") or 0)
        lessons = []
        if n < MIN_SAMPLE_SIZE:
            lessons.append(f"{n} / {MIN_SAMPLE_SIZE} trades — NOT ENOUGH DATA")
        else:
            lessons.append(
                f"Journal {n} trades · win {overall['win_rate']:.1f}% · expectancy {overall['expectancy']:.2f}R"
            )
        lessons.append("Rules stay locked until Eli approves a proposal.")
        top_tickers = []
        for name, bucket in stats["markets"].items():
            top_tickers.append(
                {
                    "symbol": name,
                    "trades": bucket["trades"],
                    "wins": int(round(bucket["trades"] * bucket["win_rate"] / 100.0)),
                    "losses": bucket["trades"] - int(round(bucket["trades"] * bucket["win_rate"] / 100.0)),
                    "win_rate_pct": bucket["win_rate"],
                    "pnl_dollars": round(
                        sum(
                            float(t.get("result_dollars") or 0.0)
                            for t in closed
                            if t.get("market") == name
                        ),
                        2,
                    ),
                    "sample_label": bucket.get("sample_label"),
                }
            )
        last_trend = "QUIET"
        if closed:
            last_trend = {"up": "TRENDING", "down": "TRENDING", "chop": "CHOPPY"}.get(
                str(closed[-1].get("trend_direction") or "chop"), "QUIET"
            )
        return {
            "system": "structured_learning_governance",
            "active_strategy_version": self.active_version(),
            "journal_trade_count": n,
            "pending_proposals": len(pending),
            "pending_proposal_ids": [p["proposal_id"] for p in pending],
            "drift": drift,
            "drift_paused": self.drift_paused,
            "min_sample_size": MIN_SAMPLE_SIZE,
            "auto_adjust": False,
            "total_lessons": len(lessons),
            "market_regime": last_trend,
            "adaptive_thresholds": self.adaptive_thresholds(),
            "locked_rules": self.active_rules(),
            "top_tickers": top_tickers[:5],
            "recent_lessons": lessons,
            "adaptation_score": 0,
            "rolling_win_rate_pct": overall.get("win_rate") or 0.0,
            "profit_factor": overall.get("profit_factor") or 0.0,
            "expectancy": overall.get("expectancy") or 0.0,
            "closed_trades": n,
            "open_trades": int(stats.get("open_trades") or 0),
            "wins": wins,
            "losses": losses,
            "hard_limits": self.hard_limits_snapshot(),
            "shadow": self.shadow_progress(),
            "updated_at": utc_now_iso(),
            "db_path": str(self.db_path),
            "csv_path": str(self.csv_path),
        }

    def dashboard_payload(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "stats": self.stats(),
            "journal": self.journal_rows(),
            "weekly_report": self.latest_weekly_report(),
            "proposals": self.list_proposals(),
            "versions": self.list_versions(),
            "changelog": self.changelog(),
            "shadow": self.shadow_progress(),
            "guardrails": {
                "hard_limits": self.hard_limits_snapshot(),
                "min_sample_size": MIN_SAMPLE_SIZE,
                "drift": self.evaluate_drift(),
            },
        }


def infer_exit_reason(trade: dict[str, Any], exit_price: float, fallback: str = "manual") -> str:
    """Classify why a bracket position left the book from where it exited.

    A position that vanished within the last quarter of the stop distance was stopped out;
    one that reached the last quarter of the target distance hit its target. Anything in
    between was closed by something else (EOD flatten -> "time", owner -> "manual").
    Without this every exit journals as "manual" and the stats engine cannot tell stop-outs
    from winners hitting target.
    """
    try:
        entry = float(trade.get("entry_price") or 0.0)
        stop = float(trade.get("stop_price") or 0.0)
        target = float(trade.get("target_price") or 0.0)
        exit_px = float(exit_price)
    except (TypeError, ValueError):
        return fallback
    if entry <= 0 or stop <= 0 or target <= 0 or exit_px <= 0:
        return fallback
    sign = -1.0 if str(trade.get("side") or "BUY").upper() in {"SELL", "SHORT"} else 1.0
    risk = (entry - stop) * sign
    reward = (target - entry) * sign
    if risk <= 0 or reward <= 0:
        return fallback
    move = (exit_px - entry) * sign
    if move <= -0.75 * risk:
        return "stop"
    if move >= 0.75 * reward:
        return "target"
    return fallback
