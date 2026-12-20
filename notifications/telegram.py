"""Async Telegram alert notifier for 24/7 monitoring."""

from __future__ import annotations

import logging
import httpx

from config import Settings
from models.schemas import DecisionRecord

logger = logging.getLogger("trading_desk.telegram")


class TelegramNotifier:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.enabled = settings.telegram_enabled
        self._base_url = (
            f"https://api.telegram.org/bot{settings.telegram_bot_token}"
            if self.enabled
            else ""
        )

    async def send_message(self, text: str) -> bool:
        if not self.enabled:
            return False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{self._base_url}/sendMessage",
                    json={
                        "chat_id": self.settings.telegram_chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                )
                if resp.status_code != 200:
                    logger.warning("Telegram API returned %s: %s", resp.status_code, resp.text[:200])
                    return False
                return True
        except Exception as exc:
            logger.warning("Telegram notification failed: %s", exc)
            return False

    async def send_decision_alert(self, record: DecisionRecord) -> bool:
        v = record.verdict
        p = record.plan
        a = record.anomaly
        c = record.catalyst

        emoji = {"BUY": "🟢", "SELL": "🔴", "SKIP": "⚪"}.get(v.command, "⚪")
        flaws = "\n".join(f"  • {f}" for f in v.flaws_identified[:4]) or "  • None"
        exec_line = (
            f"Executed: <b>{record.execution.status}</b> (ID: {record.execution.order_id})"
            if record.execution and record.execution.executed
            else "Executed: No (SKIP / Guardrail)"
        )
        msg = (
            f"{emoji} <b>SKEPTIC VERDICT: {v.command} {record.symbol}</b> ({v.confidence}%)\n"
            f"Price: <code>${a.price:.2f}</code> ({a.change_pct:+.2f}%) | RVOL: <code>{a.relative_volume:.1f}x</code>\n"
            f"Catalyst: {c.catalyst_category} (sentiment {c.sentiment_score:+.2f})\n"
            f"Plan: {p.direction} {p.position_size} sh @ ${p.entry_price:.2f} | "
            f"SL ${p.stop_loss:.2f} | TP ${p.take_profit:.2f} | R:R {p.risk_reward_ratio:.2f}\n"
            f"Risk: ${p.dollar_risk:.2f} ({p.risk_pct_of_equity:.2f}% equity)\n"
            f"Flaws:\n{flaws}\n"
            f"Reasoning: {v.reasoning[:300]}\n"
            f"{exec_line}"
        )
        return await self.send_message(msg)
