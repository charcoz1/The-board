"""Agent 3: Entry & Exit Tactician Agent.

Proposes precise entry price, stop-loss, and take-profit levels using Scanner +
Catalyst outputs plus intraday ATR/VWAP/spread, then enforces deterministic Python
risk-sizing math via RiskManager so LLM arithmetic can NEVER violate the 1% equity
risk cap.
"""

from __future__ import annotations

import logging

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from agents.llm import build_chat_llm
from config import Settings
from core.risk_manager import RiskManager
from core.trade_journal import map_setup_name
from models.schemas import AccountSnapshot, CatalystReport, Direction, TradePlan, VolumeAnomaly

logger = logging.getLogger("trading_desk.agent.tactician")


class _TacticianProposal(BaseModel):
    direction: Direction
    entry_price: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    take_profit: float = Field(..., gt=0)
    setup_type: str = Field(..., max_length=80)
    tactician_notes: str = Field(..., min_length=8, max_length=450)


class TacticianAgent:
    """Agent 3: LLM trade level design + strict deterministic 1% risk-sizing engine."""

    def __init__(self, settings: Settings, risk_manager: RiskManager) -> None:
        self.settings = settings
        self.risk_manager = risk_manager
        self._prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are the Entry & Exit Tactician Agent on an institutional US equities desk. "
                    "Given the volume anomaly, VWAP, ATR(14), spread, and catalyst report, propose a clean "
                    "tactical trade plan with exact entry_price, stop_loss, and take_profit. "
                    "Place stop-loss at a logical technical invalidation level (~0.8x to 1.5x ATR away) "
                    "and aim for a realistic target with R:R >= {min_rr:.1f} when justified. Do NOT fabricate position size — "
                    "deterministic risk software will compute shares to enforce the strict 1% equity risk cap. "
                    "Never propose sizing that would violate 1% risk, 3% daily loss, or 5 open positions.\n\n"
                    "STRUCTURED LEARNING CONTEXT (read-only; never change your own rules):\n{learning_context}",
                ),
                (
                    "human",
                    "Ticker: {symbol}\n"
                    "Price: ${price:.2f} ({change_pct:+.2f}%) | VWAP: ${vwap:.2f} ({vwap_dev:+.2f}%)\n"
                    "RVOL: {rvol:.2f}x | Order Flow: {flow} | Spread: {spread:.3f}% | ATR(14): ${atr:.2f}\n"
                    "Catalyst: [{category}] (verified={verified}, sentiment={sentiment:+.2f})\n"
                    "Catalyst Summary: {catalyst_summary}\n"
                    "Governance context:\n{learning_context}\n"
                    "Propose direction, entry_price, stop_loss, take_profit, setup_type "
                    "(one of ORB_BREAKOUT, VWAP_RECLAIM, VOLUME_SURGE_BREAKOUT, CATALYST_MOMENTUM, "
                    "PULLBACK_CONTINUATION, RANGE_BREAKOUT), and tactician_notes.",
                ),
            ]
        )

    async def build_plan(
        self,
        anomaly: VolumeAnomaly,
        catalyst: CatalystReport,
        account: AccountSnapshot,
        learning_context: str = "",
    ) -> TradePlan:
        """Build a TradePlan with deterministic 1% equity risk position sizing."""
        proposal = await self._propose_levels(anomaly, catalyst, learning_context=learning_context)
        return self._finalize_plan_deterministically(proposal, anomaly, account, catalyst)

    async def _propose_levels(
        self,
        anomaly: VolumeAnomaly,
        catalyst: CatalystReport,
        learning_context: str = "",
    ) -> _TacticianProposal:
        try:
            if self.settings.llm_configured:
                llm = build_chat_llm(self.settings, role="tactician")
                chain = self._prompt | llm.with_structured_output(_TacticianProposal)
                context = learning_context or "Human-governed rules only. Do not self-modify thresholds."
                return await chain.ainvoke(
                    {
                        "symbol": anomaly.symbol,
                        "price": anomaly.price,
                        "change_pct": anomaly.change_pct,
                        "vwap": anomaly.vwap,
                        "vwap_dev": anomaly.vwap_deviation_pct,
                        "rvol": anomaly.relative_volume,
                        "flow": anomaly.order_flow_bias,
                        "spread": anomaly.bid_ask_spread_pct,
                        "atr": anomaly.atr_14,
                        "category": catalyst.catalyst_category,
                        "verified": catalyst.is_verified_catalyst,
                        "sentiment": catalyst.sentiment_score,
                        "catalyst_summary": catalyst.catalyst_summary,
                        "min_rr": self.settings.min_risk_reward,
                        "learning_context": context,
                    }
                )
        except Exception as exc:
            logger.warning("Tactician LLM failed for %s (%s); using ATR-based fallback.", anomaly.symbol, exc)

        # Deterministic ATR-based fallback
        direction: Direction = (
            "LONG"
            if (catalyst.sentiment_score >= 0 and anomaly.order_flow_bias != "BEARISH")
            else "SHORT"
        )
        stop_mult = 0.9
        target_mult = max(2.2, float(self.settings.min_risk_reward) + 0.6)
        stop_dist = max(0.10, round(anomaly.atr_14 * stop_mult, 2))
        target_dist = round(stop_dist * target_mult, 2)
        entry = round(anomaly.price, 2)
        if direction == "LONG":
            stop = round(max(0.05, entry - stop_dist), 2)
            target = round(entry + target_dist, 2)
        else:
            stop = round(entry + stop_dist, 2)
            target = round(max(0.05, entry - target_dist), 2)

        return _TacticianProposal(
            direction=direction,
            entry_price=entry,
            stop_loss=stop,
            take_profit=target,
            setup_type="VOLUME_SURGE_BREAKOUT",
            tactician_notes=(
                f"ATR-calibrated {direction} setup at ${entry:.2f} with {stop_mult:.2f}x ATR stop "
                f"(${stop:.2f}) and {target_mult:.1f}R target (${target:.2f})."
            ),
        )

    def _finalize_plan_deterministically(
        self,
        proposal: _TacticianProposal,
        anomaly: VolumeAnomaly,
        account: AccountSnapshot,
        catalyst: CatalystReport | None = None,
    ) -> TradePlan:
        """Sanitize LLM levels and compute exact shares strictly capped at <= 1% equity risk."""
        direction = proposal.direction
        entry = round(proposal.entry_price, 2)
        stop = round(proposal.stop_loss, 2)
        target = round(proposal.take_profit, 2)

        # Guard against inverted LLM levels
        if direction == "LONG" and not (stop < entry < target):
            stop_dist = max(0.10, round(anomaly.atr_14 * 0.9, 2))
            entry = round(anomaly.price, 2)
            stop = round(max(0.05, entry - stop_dist), 2)
            target = round(entry + stop_dist * 2.2, 2)
        elif direction == "SHORT" and not (target < entry < stop):
            stop_dist = max(0.10, round(anomaly.atr_14 * 0.9, 2))
            entry = round(anomaly.price, 2)
            stop = round(entry + stop_dist, 2)
            target = round(max(0.05, entry - stop_dist * 2.2), 2)

        risk_per_share = round(abs(entry - stop), 4)
        reward_per_share = round(abs(target - entry), 4)
        rr = round(reward_per_share / risk_per_share, 2) if risk_per_share > 0 else 0.0

        shares, dollar_risk, risk_pct, notional = self.risk_manager.calculate_position_size(
            equity=account.equity,
            entry_price=entry,
            stop_loss=stop,
        )

        return TradePlan(
            symbol=anomaly.symbol,
            direction=direction,
            entry_price=entry,
            stop_loss=stop,
            take_profit=target,
            risk_per_share=risk_per_share,
            reward_per_share=reward_per_share,
            risk_reward_ratio=rr,
            position_size=shares,
            dollar_risk=dollar_risk,
            risk_pct_of_equity=risk_pct,
            notional_value=notional,
            setup_type=map_setup_name(
                proposal.setup_type,
                catalyst_verified=bool(catalyst.is_verified_catalyst) if catalyst else False,
                rvol=float(anomaly.relative_volume),
                vwap_deviation_pct=float(anomaly.vwap_deviation_pct),
            ),
            tactician_notes=proposal.tactician_notes,
        )
