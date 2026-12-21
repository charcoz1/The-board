"""Immutable risk rails, losing-streak proposal guards, and live-vs-paper drift."""

from __future__ import annotations

from typing import Any

HARD_MAX_RISK_PER_TRADE_PCT = 1.0
HARD_MAX_DAILY_LOSS_PCT = 3.0
HARD_MAX_OPEN_POSITIONS = 10  # raised from 5 by the owner on 2026-12-20 (more trades allowed)
MIN_SAMPLE_SIZE = 50
SHADOW_MIN_DAYS = 14
SHADOW_MIN_TRADES = 50
DRIFT_EXPECTANCY_DROP_R = 0.4
DRIFT_DRAWDOWN_MULTIPLE = 1.5
LIVE_DRIFT_MIN_TRADES = 10

LOCKED_RISK_KEYS = frozenset(
    {
        "max_risk_per_trade_pct",
        "max_daily_loss_pct",
        "kill_switch",
        "kill_switch_active",
        "max_open_positions",
    }
)

MUTABLE_RULE_KEYS = frozenset(
    {
        "min_skeptic_confidence",
        "min_relative_volume",
        "min_risk_reward",
        "blocked_setups",
        "allowed_sessions",
        "require_trend",
        "min_volume_vs_avg",
    }
)


class RiskGuardrailViolation(Exception):
    """Raised when a bot, proposal, or non-owner caller tries to touch locked risk rails."""

    def __init__(self, message: str, key: str | None = None) -> None:
        super().__init__(message)
        self.key = key
        self.message = message


class UnapprovedSetupError(ValueError):
    """Raised when a trade uses a setup name outside APPROVED_SETUPS."""


class JournalValidationError(ValueError):
    """Raised when a trade journal record fails schema validation."""


class PromotionGateError(ValueError):
    """Raised when a candidate version fails a promotion gate."""


def assert_not_locked_risk_key(key: str, *, source: str = "proposal") -> None:
    normalized = str(key or "").strip()
    if normalized in LOCKED_RISK_KEYS:
        raise RiskGuardrailViolation(
            f"RiskGuardrailViolation: {source} cannot change locked risk parameter '{normalized}'. "
            "max_risk_per_trade_pct (1%), max_daily_loss_pct (3%), and kill_switch are owner-only.",
            key=normalized,
        )


def assert_rule_change_allowed(rule_change: dict[str, Any], *, source: str = "proposal") -> None:
    if not isinstance(rule_change, dict):
        raise RiskGuardrailViolation("RiskGuardrailViolation: rule change must be an object.")
    key = str(rule_change.get("key") or rule_change.get("parameter") or "")
    if key:
        assert_not_locked_risk_key(key, source=source)
    for nested in rule_change.keys():
        assert_not_locked_risk_key(str(nested), source=source)
    proposed = rule_change.get("proposed_value")
    if isinstance(proposed, dict):
        for nested_key in proposed.keys():
            assert_not_locked_risk_key(str(nested_key), source=source)


def hard_limits_snapshot(*, kill_switch: bool = False) -> dict[str, Any]:
    return {
        "max_risk_per_trade_pct": HARD_MAX_RISK_PER_TRADE_PCT,
        "max_daily_loss_pct": HARD_MAX_DAILY_LOSS_PCT,
        "max_open_positions": HARD_MAX_OPEN_POSITIONS,
        "kill_switch": bool(kill_switch),
        "kill_switch_respected": True,
        "locked": True,
        "owner_only": True,
    }


def losing_streak_blocks_proposal(sample_size: int, losing_streak: int) -> bool:
    """Never allow a losing-streak-triggered rule change below the 50-trade minimum."""
    return int(sample_size) < MIN_SAMPLE_SIZE and int(losing_streak) > 0


def drift_should_pause(
    *,
    live_trades: int,
    live_expectancy: float,
    baseline_expectancy: float,
    live_drawdown: float,
    baseline_drawdown: float,
    expectancy_drop_r: float = DRIFT_EXPECTANCY_DROP_R,
    drawdown_multiple: float = DRIFT_DRAWDOWN_MULTIPLE,
    min_live_trades: int = LIVE_DRIFT_MIN_TRADES,
) -> tuple[bool, str]:
    if live_trades < min_live_trades:
        return False, "NOT ENOUGH DATA"
    expectancy_drop = float(baseline_expectancy) - float(live_expectancy)
    if expectancy_drop > float(expectancy_drop_r):
        return True, (
            f"Live expectancy {live_expectancy:.3f}R drifted {expectancy_drop:.3f}R below "
            f"baseline {baseline_expectancy:.3f}R (limit {expectancy_drop_r:.2f}R)"
        )
    baseline_dd = abs(float(baseline_drawdown) or 0.0)
    live_dd = abs(float(live_drawdown) or 0.0)
    if baseline_dd > 0 and live_dd > baseline_dd * float(drawdown_multiple):
        return True, (
            f"Live max drawdown {live_dd:.3f} exceeds {drawdown_multiple:.2f}× "
            f"baseline {baseline_dd:.3f}"
        )
    if baseline_dd == 0 and live_dd > 0 and live_trades >= min_live_trades and live_expectancy < 0:
        return True, f"Live max drawdown {live_dd:.3f} appeared against a flat baseline"
    return False, "OK"
