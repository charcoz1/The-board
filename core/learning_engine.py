"""Persistent adaptive learning and market memory for the 4-agent desk.

The engine journals every executed trade and closed-position outcome, derives
rolling pattern stats, and computes *bounded* adaptive filter offsets. Hard
capital-protection limits (1% risk/trade, 3% daily loss, 5 open positions, and
the kill switch) are never relaxed.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from config import Settings

logger = logging.getLogger("trading_desk.learning")

# Bounded adaptive ranges — Skeptic veto can never be disabled.
SKEPTIC_CONF_MIN = 55
SKEPTIC_CONF_MAX = 80
RVOL_MIN = 1.3
RVOL_MAX = 3.5
RR_MIN = 1.5
RR_MAX = 2.5

# Immutable hard safety invariants.
HARD_MAX_RISK_PER_TRADE_PCT = 1.0
HARD_MAX_DAILY_LOSS_PCT = 3.0
HARD_MAX_OPEN_POSITIONS = 5

MARKET_REGIMES = ("TRENDING", "CHOPPY", "QUIET", "HIGH_VOL")
MAX_CLOSED_TRADES = 400
MAX_SCAN_SAMPLES = 80
MAX_LESSONS = 24
RECENT_WINDOW = 20


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _safe_div(num: float, den: float, default: float = 0.0) -> float:
    return num / den if den else default


class LearningEngine:
    """Deterministic trade journal + bounded market calibration persisted to disk."""

    def __init__(self, settings: Settings, db_path: str | Path | None = None) -> None:
        self.settings = settings
        raw_path = db_path or getattr(settings, "learning_db_path", None) or os.environ.get(
            "LEARNING_DB_PATH", "data/trade_memory.json"
        )
        self.db_path = Path(raw_path)
        self._lock = threading.RLock()
        self.baseline_skeptic_confidence = int(settings.min_skeptic_confidence)
        self.baseline_relative_volume = float(settings.min_relative_volume)
        self.baseline_risk_reward = float(settings.min_risk_reward)
        self.open_trades: list[dict[str, Any]] = []
        self.closed_trades: list[dict[str, Any]] = []
        self.scan_samples: list[dict[str, Any]] = []
        self.lessons: list[str] = []
        self.market_regime: str = "QUIET"
        self.updated_at: str = _utc_now_iso()
        self._load()
        self.recompute()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _empty_payload(self) -> dict[str, Any]:
        return {
            "version": 1,
            "open_trades": [],
            "closed_trades": [],
            "scan_samples": [],
            "lessons": [],
            "market_regime": "QUIET",
            "updated_at": _utc_now_iso(),
        }

    def _load(self) -> None:
        if not self.db_path.exists():
            return
        try:
            payload = json.loads(self.db_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Learning DB unreadable at %s (%s); starting fresh.", self.db_path, exc)
            return
        if not isinstance(payload, dict):
            logger.warning("Learning DB at %s is not an object; starting fresh.", self.db_path)
            return
        self.open_trades = list(payload.get("open_trades") or [])
        self.closed_trades = list(payload.get("closed_trades") or [])[-MAX_CLOSED_TRADES:]
        self.scan_samples = list(payload.get("scan_samples") or [])[-MAX_SCAN_SAMPLES:]
        self.lessons = [str(x) for x in (payload.get("lessons") or [])][-MAX_LESSONS:]
        regime = str(payload.get("market_regime") or "QUIET")
        self.market_regime = regime if regime in MARKET_REGIMES else "QUIET"
        self.updated_at = str(payload.get("updated_at") or _utc_now_iso())

    def persist(self) -> None:
        """Atomically write the journal. Safe on ephemeral disks (best-effort)."""
        payload = {
            "version": 1,
            "open_trades": self.open_trades,
            "closed_trades": self.closed_trades[-MAX_CLOSED_TRADES:],
            "scan_samples": self.scan_samples[-MAX_SCAN_SAMPLES:],
            "lessons": self.lessons[-MAX_LESSONS:],
            "market_regime": self.market_regime,
            "updated_at": self.updated_at,
        }
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix="trade_memory.",
                suffix=".tmp",
                dir=str(self.db_path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, indent=2, sort_keys=True)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_name, self.db_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except OSError as exc:
            logger.warning("Could not persist learning DB to %s (%s); continuing in-memory.", self.db_path, exc)

    # ------------------------------------------------------------------
    # Journal
    # ------------------------------------------------------------------
    def record_scan_sample(
        self,
        *,
        symbol: str,
        relative_volume: float,
        change_pct: float,
        atr_14: float | None = None,
        price: float | None = None,
    ) -> None:
        with self._lock:
            self.scan_samples.append(
                {
                    "symbol": str(symbol).upper(),
                    "relative_volume": float(relative_volume),
                    "change_pct": float(change_pct),
                    "atr_pct": round((float(atr_14) / float(price) * 100.0), 4)
                    if atr_14 and price
                    else None,
                    "timestamp": _utc_now_iso(),
                }
            )
            self.scan_samples = self.scan_samples[-MAX_SCAN_SAMPLES:]
            self.recompute()
            self.persist()

    def record_executed_trade(
        self,
        *,
        symbol: str,
        side: str,
        entry_price: float,
        qty: int = 0,
        catalyst_category: str = "none",
        rvol: float = 0.0,
        risk_reward: float = 0.0,
        skeptic_confidence: int = 0,
        notes: str = "",
        stop_loss: float | None = None,
        take_profit: float | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Record an executed fill as an open trade awaiting a close."""
        trade = {
            "id": f"{str(symbol).upper()}-{timestamp or _utc_now_iso()}",
            "symbol": str(symbol).upper(),
            "side": "sell" if str(side).lower() == "sell" else "buy",
            "entry_price": round(float(entry_price), 4),
            "exit_price": None,
            "qty": int(qty or 0),
            "pnl_dollars": None,
            "pnl_pct": None,
            "win": None,
            "catalyst_category": str(catalyst_category or "none"),
            "rvol": round(float(rvol or 0.0), 3),
            "risk_reward": round(float(risk_reward or 0.0), 3),
            "skeptic_confidence": int(skeptic_confidence or 0),
            "market_regime": self.market_regime,
            "timestamp": timestamp or _utc_now_iso(),
            "notes": notes or "",
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "status": "open",
        }
        with self._lock:
            # Replace any stale open record for the same ticker.
            self.open_trades = [t for t in self.open_trades if t.get("symbol") != trade["symbol"]]
            self.open_trades.append(trade)
            self.updated_at = _utc_now_iso()
            self.persist()
        return trade

    def record_closed_outcome(
        self,
        *,
        symbol: str,
        exit_price: float,
        side: str | None = None,
        entry_price: float | None = None,
        qty: int | None = None,
        catalyst_category: str | None = None,
        rvol: float | None = None,
        risk_reward: float | None = None,
        skeptic_confidence: int | None = None,
        notes: str = "",
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Close a matching open trade (or journal a standalone closed outcome)."""
        symbol = str(symbol).upper()
        with self._lock:
            open_trade = next((t for t in self.open_trades if t.get("symbol") == symbol), None)
            if open_trade:
                self.open_trades = [t for t in self.open_trades if t.get("symbol") != symbol]
                trade = dict(open_trade)
            else:
                trade = {
                    "id": f"{symbol}-{timestamp or _utc_now_iso()}",
                    "symbol": symbol,
                    "side": "sell" if str(side or "buy").lower() == "sell" else "buy",
                    "entry_price": round(float(entry_price or exit_price), 4),
                    "qty": int(qty or 0),
                    "catalyst_category": str(catalyst_category or "none"),
                    "rvol": round(float(rvol or 0.0), 3),
                    "risk_reward": round(float(risk_reward or 0.0), 3),
                    "skeptic_confidence": int(skeptic_confidence or 0),
                    "market_regime": self.market_regime,
                    "timestamp": timestamp or _utc_now_iso(),
                    "notes": notes or "",
                    "stop_loss": None,
                    "take_profit": None,
                }

            resolved_side = str(side or trade.get("side") or "buy").lower()
            resolved_entry = float(entry_price if entry_price is not None else trade.get("entry_price") or exit_price)
            resolved_qty = int(qty if qty is not None else trade.get("qty") or 0)
            exit_px = float(exit_price)
            direction = 1.0 if resolved_side != "sell" else -1.0
            pnl_pct = ((exit_px - resolved_entry) / resolved_entry * 100.0) * direction if resolved_entry else 0.0
            pnl_dollars = (exit_px - resolved_entry) * direction * max(resolved_qty, 1)

            trade.update(
                {
                    "side": "sell" if resolved_side == "sell" else "buy",
                    "entry_price": round(resolved_entry, 4),
                    "exit_price": round(exit_px, 4),
                    "qty": resolved_qty,
                    "pnl_dollars": round(pnl_dollars, 2),
                    "pnl_pct": round(pnl_pct, 4),
                    "win": bool(pnl_dollars > 0),
                    "catalyst_category": str(catalyst_category or trade.get("catalyst_category") or "none"),
                    "rvol": round(float(rvol if rvol is not None else trade.get("rvol") or 0.0), 3),
                    "risk_reward": round(
                        float(risk_reward if risk_reward is not None else trade.get("risk_reward") or 0.0), 3
                    ),
                    "skeptic_confidence": int(
                        skeptic_confidence
                        if skeptic_confidence is not None
                        else trade.get("skeptic_confidence") or 0
                    ),
                    "market_regime": trade.get("market_regime") or self.market_regime,
                    "closed_at": timestamp or _utc_now_iso(),
                    "notes": notes or trade.get("notes") or "",
                    "status": "closed",
                }
            )
            self.closed_trades.append(trade)
            self.closed_trades = self.closed_trades[-MAX_CLOSED_TRADES:]
            self.recompute()
            self.persist()
            return trade

    def reconcile_closed_positions(
        self,
        open_symbols: Iterable[str],
        price_by_symbol: dict[str, float] | None = None,
        default_exit_price: float | None = None,
    ) -> list[dict[str, Any]]:
        """Close journaled trades whose tickers are no longer in the live book."""
        live = {str(s).upper() for s in open_symbols}
        prices = {str(k).upper(): float(v) for k, v in (price_by_symbol or {}).items()}
        closed: list[dict[str, Any]] = []
        with self._lock:
            missing = [t for t in list(self.open_trades) if t.get("symbol") not in live]
        for trade in missing:
            symbol = str(trade.get("symbol"))
            exit_price = prices.get(symbol)
            if exit_price is None:
                exit_price = default_exit_price if default_exit_price is not None else float(trade.get("entry_price") or 0.0)
            if exit_price <= 0:
                continue
            closed.append(
                self.record_closed_outcome(
                    symbol=symbol,
                    exit_price=exit_price,
                    notes="Auto-reconciled closed position",
                )
            )
        return closed

    # ------------------------------------------------------------------
    # Stats, regime, bounded calibration
    # ------------------------------------------------------------------
    def _recent_closed(self, window: int = RECENT_WINDOW) -> list[dict[str, Any]]:
        return list(self.closed_trades[-window:])

    def rolling_win_rate(self, window: int = RECENT_WINDOW) -> float:
        recent = self._recent_closed(window)
        if not recent:
            return 0.0
        wins = sum(1 for t in recent if t.get("win"))
        return round(wins / len(recent) * 100.0, 1)

    def profit_factor(self, window: int = RECENT_WINDOW) -> float:
        recent = self._recent_closed(window)
        gains = sum(float(t.get("pnl_dollars") or 0.0) for t in recent if float(t.get("pnl_dollars") or 0.0) > 0)
        losses = abs(sum(float(t.get("pnl_dollars") or 0.0) for t in recent if float(t.get("pnl_dollars") or 0.0) < 0))
        if losses <= 0:
            return round(gains, 2) if gains > 0 else 0.0
        return round(gains / losses, 2)

    def ticker_records(self) -> dict[str, dict[str, Any]]:
        records: dict[str, dict[str, Any]] = {}
        for trade in self.closed_trades:
            symbol = str(trade.get("symbol") or "").upper()
            if not symbol:
                continue
            rec = records.setdefault(symbol, {"wins": 0, "losses": 0, "pnl_dollars": 0.0, "trades": 0})
            rec["trades"] += 1
            rec["pnl_dollars"] = round(rec["pnl_dollars"] + float(trade.get("pnl_dollars") or 0.0), 2)
            if trade.get("win"):
                rec["wins"] += 1
            else:
                rec["losses"] += 1
        for rec in records.values():
            rec["win_rate_pct"] = round(_safe_div(rec["wins"], rec["trades"]) * 100.0, 1)
        return records

    def catalyst_records(self) -> dict[str, dict[str, Any]]:
        records: dict[str, dict[str, Any]] = {}
        for trade in self.closed_trades:
            cat = str(trade.get("catalyst_category") or "none")
            rec = records.setdefault(cat, {"wins": 0, "losses": 0, "trades": 0})
            rec["trades"] += 1
            if trade.get("win"):
                rec["wins"] += 1
            else:
                rec["losses"] += 1
        for rec in records.values():
            rec["win_rate_pct"] = round(_safe_div(rec["wins"], rec["trades"]) * 100.0, 1)
        return records

    def detect_market_regime(self) -> str:
        samples = self.scan_samples[-24:]
        if len(samples) < 3:
            recent = self._recent_closed(8)
            if len(recent) >= 4:
                wr = self.rolling_win_rate(8)
                if wr >= 62:
                    return "TRENDING"
                if wr <= 38:
                    return "CHOPPY"
            return "QUIET"

        rvols = [float(s.get("relative_volume") or 0.0) for s in samples]
        changes = [float(s.get("change_pct") or 0.0) for s in samples]
        atrs = [float(s["atr_pct"]) for s in samples if s.get("atr_pct") is not None]
        avg_rvol = sum(rvols) / len(rvols)
        avg_abs_chg = sum(abs(c) for c in changes) / len(changes)
        avg_atr = (sum(atrs) / len(atrs)) if atrs else 0.0
        signed = sum(1 if c > 0.4 else -1 if c < -0.4 else 0 for c in changes)
        directional = abs(signed) / max(len(changes), 1)

        if avg_rvol >= 4.2 or avg_abs_chg >= 4.5 or avg_atr >= 3.2:
            return "HIGH_VOL"
        if avg_rvol <= 1.8 and avg_abs_chg <= 1.1:
            return "QUIET"
        if directional >= 0.62 and avg_abs_chg >= 1.6:
            return "TRENDING"
        return "CHOPPY"

    def adaptive_thresholds(self) -> dict[str, Any]:
        """Compute strictly bounded adaptive filters from recent outcomes + regime."""
        recent = self._recent_closed()
        win_rate = self.rolling_win_rate()
        pf = self.profit_factor()
        regime = self.market_regime

        conf = float(self.baseline_skeptic_confidence)
        rvol = float(self.baseline_relative_volume)
        rr = float(self.baseline_risk_reward)

        if len(recent) >= 4:
            if win_rate < 45.0 or (pf and pf < 1.0):
                conf += 6
                rvol += 0.35
                rr += 0.20
            elif win_rate < 52.0:
                conf += 3
                rvol += 0.15
                rr += 0.10
            elif win_rate >= 68.0 and pf >= 1.4:
                conf -= 4
                rvol -= 0.20
                rr -= 0.10
            elif win_rate >= 60.0 and pf >= 1.15:
                conf -= 2
                rvol -= 0.10

        if regime == "HIGH_VOL":
            conf += 4
            rvol += 0.25
            rr += 0.15
        elif regime == "CHOPPY":
            conf += 3
            rvol += 0.15
            rr += 0.10
        elif regime == "QUIET":
            rvol -= 0.25
        elif regime == "TRENDING" and win_rate >= 58.0:
            conf -= 1
            rr -= 0.05

        conf_i = int(round(_clamp(conf, SKEPTIC_CONF_MIN, SKEPTIC_CONF_MAX)))
        rvol_f = round(_clamp(rvol, RVOL_MIN, RVOL_MAX), 2)
        rr_f = round(_clamp(rr, RR_MIN, RR_MAX), 2)
        return {
            "min_skeptic_confidence": conf_i,
            "min_relative_volume": rvol_f,
            "min_risk_reward": rr_f,
            "bounds": {
                "skeptic_confidence": [SKEPTIC_CONF_MIN, SKEPTIC_CONF_MAX],
                "relative_volume": [RVOL_MIN, RVOL_MAX],
                "risk_reward": [RR_MIN, RR_MAX],
            },
        }

    def hard_limits_snapshot(self) -> dict[str, Any]:
        """Return the immutable capital-protection limits the learner must never relax."""
        return {
            "max_risk_per_trade_pct": HARD_MAX_RISK_PER_TRADE_PCT,
            "max_daily_loss_pct": HARD_MAX_DAILY_LOSS_PCT,
            "max_open_positions": HARD_MAX_OPEN_POSITIONS,
            "kill_switch_respected": True,
        }

    def enforce_hard_limits(self, settings: Settings) -> None:
        """Clamp settings so adaptive logic can never loosen hard risk rails."""
        settings.max_risk_per_trade_pct = min(float(settings.max_risk_per_trade_pct), HARD_MAX_RISK_PER_TRADE_PCT)
        settings.max_daily_loss_pct = min(float(settings.max_daily_loss_pct), HARD_MAX_DAILY_LOSS_PCT)
        settings.max_open_positions = min(int(settings.max_open_positions), HARD_MAX_OPEN_POSITIONS)

    def apply_adaptive_thresholds(self, settings: Settings) -> dict[str, Any]:
        """Write bounded adaptive filters onto runtime settings without touching hard limits."""
        thresholds = self.adaptive_thresholds()
        settings.min_skeptic_confidence = int(thresholds["min_skeptic_confidence"])
        settings.min_relative_volume = float(thresholds["min_relative_volume"])
        settings.min_risk_reward = float(thresholds["min_risk_reward"])
        self.enforce_hard_limits(settings)
        return thresholds

    def _consecutive_stops(self, symbol: str) -> int:
        streak = 0
        for trade in reversed(self.closed_trades):
            if str(trade.get("symbol") or "").upper() != symbol.upper():
                continue
            if trade.get("win"):
                break
            streak += 1
        return streak

    def _build_lessons(self) -> list[str]:
        lessons: list[str] = []
        cats = self.catalyst_records()
        for cat, rec in sorted(cats.items(), key=lambda kv: kv[1]["trades"], reverse=True):
            if rec["trades"] < 2 or cat in {"none", ""}:
                continue
            label = cat.replace("_", " ").title()
            lessons.append(f"{label} catalysts: {rec['win_rate_pct']:.0f}% win rate")

        tickers = self.ticker_records()
        for symbol, rec in sorted(tickers.items(), key=lambda kv: kv[1]["trades"], reverse=True):
            stops = self._consecutive_stops(symbol)
            high_rvol_losses = [
                t
                for t in self.closed_trades
                if str(t.get("symbol") or "").upper() == symbol
                and not t.get("win")
                and float(t.get("rvol") or 0.0) > 5.0
            ]
            if stops >= 2:
                lessons.append(f"Avoid chasing {symbol} after {stops} consecutive stops")
            elif high_rvol_losses:
                lessons.append(f"Avoid chasing RVOL > 5x on {symbol} after {len(high_rvol_losses)} stop(s)")
            elif rec["trades"] >= 2:
                lessons.append(f"{symbol} track record: {rec['wins']}W/{rec['losses']}L ({rec['win_rate_pct']:.0f}%)")

        wr = self.rolling_win_rate()
        pf = self.profit_factor()
        n = len(self._recent_closed())
        if n >= 4:
            lessons.append(f"Rolling {n}-trade win rate {wr:.0f}% · profit factor {pf:.2f}")
        lessons.append(f"Market regime {self.market_regime}: keep Skeptic veto armed")
        # Preserve insertion order while de-duplicating.
        unique: list[str] = []
        for lesson in lessons:
            if lesson not in unique:
                unique.append(lesson)
        return unique[:MAX_LESSONS]

    def adaptation_score(self) -> int:
        closed_n = len(self.closed_trades)
        sample_n = len(self.scan_samples)
        coverage = min(1.0, closed_n / 12.0) * 55.0 + min(1.0, sample_n / 16.0) * 20.0
        wr = self.rolling_win_rate()
        edge = 0.0
        if closed_n >= 4:
            edge = _clamp((wr - 50.0) * 0.5, -10.0, 15.0)
        thresholds = self.adaptive_thresholds()
        moved = (
            abs(thresholds["min_skeptic_confidence"] - self.baseline_skeptic_confidence) / 10.0
            + abs(thresholds["min_relative_volume"] - self.baseline_relative_volume)
            + abs(thresholds["min_risk_reward"] - self.baseline_risk_reward)
        )
        score = coverage + edge + min(10.0, moved * 4.0)
        return int(round(_clamp(score, 0.0, 100.0)))

    def recompute(self) -> None:
        self.market_regime = self.detect_market_regime()
        self.lessons = self._build_lessons()
        self.updated_at = _utc_now_iso()

    def top_tickers(self, limit: int = 5) -> list[dict[str, Any]]:
        records = self.ticker_records()
        ranked = sorted(records.items(), key=lambda kv: (kv[1]["trades"], kv[1]["pnl_dollars"]), reverse=True)
        out = []
        for symbol, rec in ranked[:limit]:
            out.append({"symbol": symbol, **rec})
        return out

    def learning_context(self, symbol: str | None = None) -> str:
        """Compact prompt block injected into Skeptic and Tactician deliberations."""
        thresholds = self.adaptive_thresholds()
        lines = [
            f"Market regime: {self.market_regime}",
            (
                "Active adaptive thresholds: "
                f"Skeptic confidence floor {thresholds['min_skeptic_confidence']}% "
                f"(bounded {SKEPTIC_CONF_MIN}-{SKEPTIC_CONF_MAX}), "
                f"min RVOL {thresholds['min_relative_volume']:.2f}x "
                f"(bounded {RVOL_MIN}-{RVOL_MAX}), "
                f"min R:R {thresholds['min_risk_reward']:.2f} "
                f"(bounded {RR_MIN}-{RR_MAX})."
            ),
            (
                "HARD LIMITS (never relax): max risk/trade "
                f"{HARD_MAX_RISK_PER_TRADE_PCT:.1f}%, max daily loss {HARD_MAX_DAILY_LOSS_PCT:.1f}%, "
                f"max open positions {HARD_MAX_OPEN_POSITIONS}, kill switch remains authoritative."
            ),
        ]
        if symbol:
            rec = self.ticker_records().get(symbol.upper())
            if rec:
                lines.append(
                    f"{symbol.upper()} track record: {rec['wins']}W/{rec['losses']}L "
                    f"({rec['win_rate_pct']:.0f}% win, P&L ${rec['pnl_dollars']:+.2f})."
                )
            else:
                lines.append(f"{symbol.upper()} track record: no closed trades yet.")
        lessons = self.lessons[:3] or ["No closed-trade lessons yet — stay with baseline guardrails."]
        lines.append("Top lessons: " + " | ".join(lessons))
        return "\n".join(lines)

    def summary(self) -> dict[str, Any]:
        thresholds = self.adaptive_thresholds()
        closed = self.closed_trades
        wins = sum(1 for t in closed if t.get("win"))
        losses = sum(1 for t in closed if t.get("status") == "closed" and not t.get("win"))
        return {
            "total_lessons": len(self.lessons),
            "market_regime": self.market_regime,
            "adaptive_thresholds": {
                "min_skeptic_confidence": thresholds["min_skeptic_confidence"],
                "min_relative_volume": thresholds["min_relative_volume"],
                "min_risk_reward": thresholds["min_risk_reward"],
            },
            "threshold_bounds": thresholds["bounds"],
            "top_tickers": self.top_tickers(),
            "recent_lessons": self.lessons[:5],
            "adaptation_score": self.adaptation_score(),
            "rolling_win_rate_pct": self.rolling_win_rate(),
            "profit_factor": self.profit_factor(),
            "closed_trades": len(closed),
            "open_trades": len(self.open_trades),
            "wins": wins,
            "losses": losses,
            "catalyst_win_rates": self.catalyst_records(),
            "hard_limits": self.hard_limits_snapshot(),
            "updated_at": self.updated_at,
            "db_path": str(self.db_path),
        }
