"""Agent 4: Skeptic Agent (Most Important — Sole Final Decision Maker).

Plays ruthless devil's advocate over the Volume Scanner, News & Catalyst, and
Entry & Exit Tactician outputs. Hunts for traps, chasing, wide spreads, dilution,
unverified rumors, poor R:R, and portfolio risk.

Hard programmatic guardrails guarantee that even if the LLM outputs BUY or SELL,
it is automatically downgraded to SKIP unless ALL institutional criteria pass.
"""

from __future__ import annotations

import logging

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from agents.llm import build_chat_llm
from config import Settings
from models.schemas import (
    AccountSnapshot,
    CatalystReport,
    RiskCheckResult,
    SkepticCommand,
    SkepticVerdict,
    TradePlan,
    VolumeAnomaly,
)

logger = logging.getLogger("trading_desk.agent.skeptic")


class _SkepticLLMOutput(BaseModel):
    command: SkepticCommand
    confidence: int = Field(..., ge=0, le=100)
    flaws_identified: list[str] = Field(default_factory=list, max_length=8)
    reasoning: str = Field(..., min_length=15, max_length=1100)


class SkepticAgent:
    """Agent 4: Extremely strict devil's advocate & sole execution authority."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are the SKEPTIC AGENT — the disciplined Chief Risk Officer and final decision maker "
                    "on an autonomous US equities trading desk. You are the ONLY agent authorized to issue "
                    "BUY or SELL. Be skeptical and look for real problems, but do NOT demand perfection: "
                    "routine intraday noise and minor imperfections are normal and are not reasons to SKIP.\n\n"
                    "HARD VETOES (deal-breakers -> SKIP):\n"
                    "1. Dilution / offering risk (secondary offering, ATM, S-3, warrants) on a LONG/BUY.\n"
                    "2. A pure unverified rumor or no catalyst at all, with NO volume/price confirmation "
                    "(weak RVOL, price not moving in the trade direction, or order flow opposing it).\n"
                    "3. Extreme parabolic chasing: price far stretched from VWAP (about 4%+ in the trade direction) "
                    "combined with a wide bid/ask spread (> 0.30%).\n"
                    "4. Broken risk/reward: R:R below {min_rr:.1f}, or a stop-loss clearly placed inside normal noise.\n"
                    "5. The deterministic risk gate rejected the trade (daily loss limit, max positions, cooldown, kill switch).\n\n"
                    "SOFT CONCERNS (note them in flaws_identified, reduce confidence modestly, but do not SKIP on their own):\n"
                    "- Moderate extension from VWAP (roughly 2.5-4%), a somewhat wider spread (0.20-0.30%), "
                    "mildly stale news, a missing headline when the volume/price move itself confirms momentum, "
                    "neutral (not opposing) order flow, normal intraday volatility.\n\n"
                    "CALIBRATION:\n"
                    "- When the volume anomaly (RVOL > 2.5x), a catalyst or confirmed momentum, and risk-capped sizing "
                    "(<= 1% equity risk, R:R >= {min_rr:.1f}) align and there is no hard veto, APPROVE the trade: "
                    "BUY for a LONG plan or SELL for a SHORT plan, with realistic confidence around 68-85%. "
                    "A good-but-imperfect setup deserves approval, not a skip.\n"
                    "- Use SKIP when a hard veto applies or the evidence is genuinely conflicting, and give low confidence (< {min_conf}%).\n"
                    "- Confidence below {min_conf}% will be downgraded to SKIP by programmatic guardrails.\n"
                    "- NEVER relax hard risk rails: 1% max risk per trade, 3% daily loss circuit breaker, "
                    "max 5 open positions, and the kill switch.\n\n"
                    "LIVE MARKET MEMORY (adapt using these lessons, but never ignore a hard veto):\n"
                    "{learning_context}\n\n"
                    "Output ONLY one command: BUY (only for LONG plan), SELL (only for SHORT plan), or SKIP. "
                    "List genuine flaws honestly in flaws_identified and explain your decision in reasoning.",
                ),
                (
                    "human",
                    "Ticker: {symbol} | Price: ${price:.2f} ({change_pct:+.2f}%) | RVOL: {rvol:.2f}x\n"
                    "VWAP: ${vwap:.2f} ({vwap_dev:+.2f}%) | Spread: {spread:.3f}% | Flow: {flow}\n"
                    "Catalyst: [{category}] verified={verified} sentiment={sentiment:+.2f} dilution={dilution}\n"
                    "Plan: {direction} {shares}sh @ ${entry:.2f} SL ${stop_loss:.2f} TP ${target:.2f} | "
                    "R:R {rr:.2f} | risk {risk_pct:.2f}%\n"
                    "Risk gate approved={risk_approved} reasons={risk_reasons}\n"
                    "Account equity=${equity:,.0f} day P&L {day_pnl_pct:+.2f}% open {open_pos}/{max_pos}\n"
                    "Market memory:\n{learning_context}\n"
                    "Render your strict Skeptic verdict (BUY, SELL, or SKIP).",
                ),
            ]
        )

    async def deliberate(
        self,
        anomaly: VolumeAnomaly,
        catalyst: CatalystReport,
        plan: TradePlan,
        account: AccountSnapshot,
        risk_check: RiskCheckResult,
        learning_context: str = "",
    ) -> SkepticVerdict:
        """Run Skeptic LLM deliberation, then enforce hard programmatic guardrails."""
        raw_out = await self._invoke_llm_or_heuristic(
            anomaly, catalyst, plan, account, risk_check, learning_context=learning_context
        )
        return self.apply_guardrails(
            symbol=anomaly.symbol,
            raw_command=raw_out.command,
            confidence=raw_out.confidence,
            flaws=raw_out.flaws_identified,
            reasoning=raw_out.reasoning,
            catalyst=catalyst,
            plan=plan,
            risk_check=risk_check,
        )

    async def _invoke_llm_or_heuristic(
        self,
        anomaly: VolumeAnomaly,
        catalyst: CatalystReport,
        plan: TradePlan,
        account: AccountSnapshot,
        risk_check: RiskCheckResult,
        learning_context: str = "",
    ) -> _SkepticLLMOutput:
        try:
            if self.settings.llm_configured:
                llm = build_chat_llm(self.settings, temperature=0.05, role="skeptic")
                chain = self._prompt | llm.with_structured_output(_SkepticLLMOutput)
                context = learning_context or "No closed-trade lessons yet — stay with baseline guardrails."
                return await chain.ainvoke(
                    {
                        "symbol": anomaly.symbol,
                        "price": anomaly.price,
                        "change_pct": anomaly.change_pct,
                        "rvol": anomaly.relative_volume,
                        "vwap": anomaly.vwap,
                        "vwap_dev": anomaly.vwap_deviation_pct,
                        "spread": anomaly.bid_ask_spread_pct,
                        "ba_ratio": anomaly.bid_ask_size_ratio,
                        "flow": anomaly.order_flow_bias,
                        "anomaly_score": anomaly.anomaly_score,
                        "scanner_summary": anomaly.scanner_summary,
                        "category": catalyst.catalyst_category,
                        "verified": catalyst.is_verified_catalyst,
                        "freshness": catalyst.freshness_minutes,
                        "sentiment": catalyst.sentiment_score,
                        "dilution": catalyst.dilution_or_offering_risk,
                        "catalyst_summary": catalyst.catalyst_summary,
                        "min_rr": self.settings.min_risk_reward,
                        "min_conf": self.settings.min_skeptic_confidence,
                        "direction": plan.direction,
                        "entry": plan.entry_price,
                        "stop_loss": plan.stop_loss,
                        "target": plan.take_profit,
                        "rr": plan.risk_reward_ratio,
                        "shares": plan.position_size,
                        "dollar_risk": plan.dollar_risk,
                        "risk_pct": plan.risk_pct_of_equity,
                        "setup_type": plan.setup_type,
                        "tactician_notes": plan.tactician_notes,
                        "equity": account.equity,
                        "day_pnl_pct": account.day_pnl_pct,
                        "open_pos": len(account.open_positions),
                        "max_pos": self.settings.max_open_positions,
                        "risk_approved": risk_check.approved,
                        "risk_reasons": "; ".join(risk_check.reasons) or "None",
                        "learning_context": context,
                    }
                )
        except Exception as exc:
            logger.warning("Skeptic LLM failed for %s (%s); defaulting to strict heuristic.", anomaly.symbol, exc)

        # Strict deterministic fallback
        return self._strict_heuristic_deliberation(
            anomaly, catalyst, plan, risk_check, learning_context=learning_context
        )

    def _strict_heuristic_deliberation(
        self,
        anomaly: VolumeAnomaly,
        catalyst: CatalystReport,
        plan: TradePlan,
        risk_check: RiskCheckResult,
        learning_context: str = "",
    ) -> _SkepticLLMOutput:
        """Calibrated rule-based fallback (used in --demo or if the LLM is unavailable).

        Hard vetoes are reserved for real deal-breakers; routine imperfections only
        shave a few confidence points so aligned setups still get approved.
        """
        min_conf = self.settings.min_skeptic_confidence
        min_rr = self.settings.min_risk_reward
        is_long = plan.direction == "LONG"
        flaws: list[str] = []
        vetoes: list[str] = []
        score = 84

        vwap_dev = anomaly.vwap_deviation_pct
        chase = vwap_dev if is_long else -vwap_dev  # positive = stretched in trade direction
        spread = anomaly.bid_ask_spread_pct

        # Hard veto: extreme parabolic chase + wide spread
        if chase > 4.0 and spread > 0.30:
            vetoes.append(f"Extreme parabolic chase: {vwap_dev:+.1f}% from VWAP with wide {spread:.2f}% spread")
        elif chase > 2.5:
            flaws.append(f"Moderately extended {vwap_dev:+.1f}% from VWAP (acceptable with momentum)")
            score -= 6

        # Catalyst quality
        weak_catalyst = (not catalyst.is_verified_catalyst) or catalyst.catalyst_category in ("none", "unverified_rumor")
        price_confirms = (anomaly.change_pct > 0.5) if is_long else (anomaly.change_pct < -0.5)
        flow_confirms = anomaly.order_flow_bias != ("BEARISH" if is_long else "BULLISH")
        volume_price_confirmed = anomaly.relative_volume >= 2.5 and price_confirms and flow_confirms
        if weak_catalyst:
            if not volume_price_confirmed:
                vetoes.append(
                    f"Unverified catalyst ({catalyst.catalyst_category}) with no volume/price confirmation"
                )
            else:
                flaws.append(
                    f"Catalyst not verified ({catalyst.catalyst_category}), but {anomaly.relative_volume:.1f}x RVOL "
                    f"and {anomaly.change_pct:+.1f}% move confirm momentum"
                )
                score -= 8
        elif catalyst.freshness_minutes > 240:
            flaws.append(f"Catalyst is somewhat stale ({catalyst.freshness_minutes}m old)")
            score -= 4

        # Hard veto: dilution on LONG
        if catalyst.dilution_or_offering_risk and is_long:
            vetoes.append("Active dilution/offering overhang detected on LONG setup")

        if spread > 0.30 and chase <= 4.0:
            flaws.append(f"Wide bid/ask spread ({spread:.2f}%)")
            score -= 7
        elif 0.20 < spread <= 0.30:
            flaws.append(f"Slightly wider bid/ask spread ({spread:.2f}%)")
            score -= 3

        # Hard veto: broken R:R
        if plan.risk_reward_ratio < min_rr:
            vetoes.append(f"Insufficient R:R ({plan.risk_reward_ratio:.2f} < {min_rr:.2f})")

        # Order-flow divergence is a soft concern
        if is_long and anomaly.order_flow_bias == "BEARISH":
            flaws.append("Order-flow divergence: bearish tape contradicts LONG plan")
            score -= 10
        if not is_long and anomaly.order_flow_bias == "BULLISH":
            flaws.append("Order-flow divergence: bullish tape contradicts SHORT plan")
            score -= 10

        # Hard veto: deterministic risk gate
        if not risk_check.approved:
            vetoes.extend(risk_check.reasons)

        lesson_note = ""
        if learning_context:
            lowered = learning_context.lower()
            ticker_token = anomaly.symbol.lower()
            if f"avoid chasing {ticker_token}" in lowered or (
                ticker_token in lowered and "consecutive stops" in lowered
            ):
                flaws.append(f"Market memory flags recent {anomaly.symbol} stop-outs")
                score -= 8
            if "high_vol" in lowered:
                flaws.append("HIGH_VOL regime — require cleaner confirmation")
                score -= 4
            if "choppy" in lowered:
                score -= 3
            lesson_note = " Adapted using live market memory."

        if vetoes:
            confidence = max(12, min(min_conf - 1, score - 30))
            return _SkepticLLMOutput(
                command="SKIP",
                confidence=confidence,
                flaws_identified=vetoes + flaws,
                reasoning=(
                    f"Rejecting {anomaly.symbol} {plan.direction} setup due to {len(vetoes)} deal-breaker(s): "
                    f"{'; '.join(vetoes[:2])}. Capital preservation takes priority.{lesson_note}"
                ),
            )

        confidence = max(12, min(92, score))
        if confidence < min_conf:
            return _SkepticLLMOutput(
                command="SKIP",
                confidence=confidence,
                flaws_identified=flaws,
                reasoning=(
                    f"Skipping {anomaly.symbol} {plan.direction}: accumulated concerns leave conviction at "
                    f"{confidence}% (minimum {min_conf}%): {'; '.join(flaws[:2])}."
                ),
            )

        cmd: SkepticCommand = "BUY" if is_long else "SELL"
        flaw_note = f" Noted minor concerns: {'; '.join(flaws[:2])}." if flaws else ""
        return _SkepticLLMOutput(
            command=cmd,
            confidence=confidence,
            flaws_identified=flaws or ["Minor intraday volatility noise; monitor VWAP hold"],
            reasoning=(
                f"Approving {anomaly.symbol} {plan.direction}: {anomaly.relative_volume:.1f}x RVOL with "
                f"{catalyst.catalyst_category} catalyst (sentiment {catalyst.sentiment_score:+.2f}), "
                f"{plan.risk_reward_ratio:.2f}R reward/risk (>= {min_rr:.1f}), and risk capped at "
                f"{plan.risk_pct_of_equity:.2f}% equity. No deal-breakers found.{flaw_note}{lesson_note}"
            ),
        )

    def apply_guardrails(
        self,
        symbol: str,
        raw_command: SkepticCommand,
        confidence: int,
        flaws: list[str],
        reasoning: str,
        catalyst: CatalystReport,
        plan: TradePlan,
        risk_check: RiskCheckResult,
    ) -> SkepticVerdict:
        """Hard programmatic guardrails — cannot be overridden by any LLM response."""
        override_reasons: list[str] = []

        if raw_command in ("BUY", "SELL"):
            if confidence < self.settings.min_skeptic_confidence:
                override_reasons.append(
                    f"Confidence {confidence}% < minimum {self.settings.min_skeptic_confidence}%"
                )
            if plan.risk_reward_ratio < self.settings.min_risk_reward:
                override_reasons.append(
                    f"R:R {plan.risk_reward_ratio:.2f} < minimum {self.settings.min_risk_reward:.2f}"
                )
            if not risk_check.approved:
                override_reasons.append(
                    f"RiskManager rejected trade: {'; '.join(risk_check.reasons)}"
                )
            if plan.position_size <= 0:
                override_reasons.append("Position size is 0 shares")
            if raw_command == "BUY" and catalyst.dilution_or_offering_risk:
                override_reasons.append("Hard block: dilution/offering risk on BUY")
            if raw_command == "BUY" and plan.direction != "LONG":
                override_reasons.append("Direction mismatch: BUY command vs SHORT plan")
            if raw_command == "SELL" and plan.direction != "SHORT":
                override_reasons.append("Direction mismatch: SELL command vs LONG plan")

        if override_reasons:
            reason_str = " | ".join(override_reasons)
            combined_flaws = list(flaws) + [f"[GUARDRAIL] {r}" for r in override_reasons]
            return SkepticVerdict(
                symbol=symbol,
                command="SKIP",
                raw_llm_command=raw_command,
                confidence=confidence,
                flaws_identified=combined_flaws,
                reasoning=f"[PROGRAMMATIC GUARDRAIL OVERRIDE -> SKIP: {reason_str}] {reasoning}",
                guardrail_override=True,
                guardrail_reason=reason_str,
            )

        return SkepticVerdict(
            symbol=symbol,
            command=raw_command,
            raw_llm_command=raw_command,
            confidence=confidence,
            flaws_identified=flaws,
            reasoning=reasoning,
            guardrail_override=False,
            guardrail_reason=None,
        )
