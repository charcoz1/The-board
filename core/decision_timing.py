"""Trade-decision timing harness.

Visual / animation flags are accepted so tests can prove they never gate or
delay a decision. The flags are recorded for the log and then ignored. Risk
math, skeptic heuristics, and programmatic guardrails stay identical.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from agents.skeptic import SkepticAgent
from config import Settings
from core.risk_manager import RiskManager
from models.schemas import AccountSnapshot, CatalystReport, TradePlan, VolumeAnomaly

logger = logging.getLogger("trading_desk.decision_timing")


def run_trade_decision_pipeline(
    *,
    settings: Settings,
    anomaly: VolumeAnomaly,
    catalyst: CatalystReport,
    plan: TradePlan,
    account: AccountSnapshot,
    animations_enabled: bool = True,
    reduced_motion: bool = False,
    meeting_active: bool = False,
    running_animation: bool = False,
) -> dict[str, Any]:
    """Evaluate one candidate with the real risk gate + skeptic guardrails.

    Animation arguments exist only for the timing proof. They are never read by
    RiskManager, the Skeptic heuristic, or apply_guardrails.
    """
    visual_flags = {
        "animations_enabled": bool(animations_enabled),
        "reduced_motion": bool(reduced_motion),
        "meeting_active": bool(meeting_active),
        "running_animation": bool(running_animation),
    }
    # Touch the flags so they are part of the call signature, then ignore them.
    _unused_visual_state = tuple(visual_flags.values())
    del _unused_visual_state

    risk_manager = RiskManager(settings)
    skeptic = SkepticAgent(settings)
    started = time.perf_counter()
    risk_check = risk_manager.evaluate_trade(plan, account)
    raw = skeptic._strict_heuristic_deliberation(anomaly, catalyst, plan, risk_check)
    verdict = skeptic.apply_guardrails(
        symbol=anomaly.symbol,
        raw_command=raw.command,
        confidence=raw.confidence,
        flaws=raw.flaws_identified,
        reasoning=raw.reasoning,
        catalyst=catalyst,
        plan=plan,
        risk_check=risk_check,
    )
    decision_latency_ms = (time.perf_counter() - started) * 1000.0
    logger.info(
        "decision_latency_ms=%.3f animations_enabled=%s reduced_motion=%s meeting_active=%s running_animation=%s command=%s",
        decision_latency_ms,
        visual_flags["animations_enabled"],
        visual_flags["reduced_motion"],
        visual_flags["meeting_active"],
        visual_flags["running_animation"],
        verdict.command,
    )
    return {
        "command": verdict.command,
        "confidence": verdict.confidence,
        "guardrail_override": verdict.guardrail_override,
        "risk_approved": risk_check.approved,
        "decision_latency_ms": decision_latency_ms,
        "visual_flags": visual_flags,
        "animations_consulted": False,
    }
