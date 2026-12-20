"""Alpaca Paper Trading broker client with bracket orders and tenacity retry/backoff."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from config import Settings
from models.schemas import (
    AccountSnapshot,
    OrderExecutionResult,
    PositionSnapshot,
    SkepticVerdict,
    TradePlan,
)

logger = logging.getLogger("trading_desk.broker")


class AlpacaPaperBroker:
    """Wraps alpaca-py TradingClient(paper=True) for account, clock, and bracket orders."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        if not settings.demo_mode and settings.alpaca_configured:
            from alpaca.trading.client import TradingClient

            if not settings.alpaca_paper:
                logger.warning("ALPACA_PAPER is False — be certain you intend live trading!")
            self._client = TradingClient(
                api_key=settings.alpaca_api_key,
                secret_key=settings.alpaca_secret_key,
                paper=settings.alpaca_paper,
            )

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    def get_account_snapshot(self) -> AccountSnapshot:
        """Fetch live Alpaca paper account equity, P&L, positions, and market clock."""
        if not self._client:
            raise RuntimeError("Alpaca broker client is not initialized (missing keys or demo mode)")

        acct = self._client.get_account()
        clock = self._client.get_clock()
        raw_positions = self._client.get_all_positions()

        equity = float(acct.equity)
        last_equity = float(acct.last_equity) if acct.last_equity else equity
        day_pnl = round(equity - last_equity, 2)
        day_pnl_pct = round((day_pnl / last_equity) * 100.0, 2) if last_equity > 0 else 0.0

        positions: list[PositionSnapshot] = []
        for p in raw_positions:
            qty = float(p.qty)
            positions.append(
                PositionSnapshot(
                    symbol=str(p.symbol),
                    qty=abs(qty),
                    side="long" if qty >= 0 else "short",
                    avg_entry_price=float(p.avg_entry_price),
                    current_price=float(p.current_price),
                    unrealized_pl=float(p.unrealized_pl),
                    unrealized_plpc=round(float(p.unrealized_plpc) * 100.0, 2),
                )
            )

        session = "REGULAR" if clock.is_open else "CLOSED"
        return AccountSnapshot(
            equity=round(equity, 2),
            cash=round(float(acct.cash), 2),
            buying_power=round(float(acct.buying_power), 2),
            day_pnl=day_pnl,
            day_pnl_pct=day_pnl_pct,
            daily_risk_used_pct=round(abs(min(0.0, day_pnl_pct)), 2),
            open_positions=positions,
            market_open=bool(clock.is_open),
            market_session=session,
            updated_at=datetime.now(timezone.utc),
        )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    def submit_bracket_order(
        self,
        plan: TradePlan,
        verdict: SkepticVerdict,
    ) -> OrderExecutionResult:
        """Submit an Alpaca bracket order ONLY when Skeptic explicitly outputs BUY or SELL."""
        # Hard enforcement: only Skeptic BUY or SELL can ever reach the broker.
        if verdict.command == "SKIP" or verdict.guardrail_override:
            return OrderExecutionResult(
                executed=False,
                symbol=plan.symbol,
                status="blocked_by_skeptic",
                error="Order blocked: Skeptic did not authorize BUY/SELL.",
            )

        if not self._client:
            return OrderExecutionResult(
                executed=False,
                symbol=plan.symbol,
                status="broker_not_connected",
                error="Alpaca TradingClient is not connected.",
            )

        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import (
            LimitOrderRequest,
            StopLossRequest,
            TakeProfitRequest,
        )

        side = OrderSide.BUY if verdict.command == "BUY" else OrderSide.SELL
        req = LimitOrderRequest(
            symbol=plan.symbol,
            qty=plan.position_size,
            side=side,
            limit_price=round(plan.entry_price, 2),
            time_in_force=TimeInForce.DAY,
            order_class=OrderClass.BRACKET,
            take_profit=TakeProfitRequest(limit_price=round(plan.take_profit, 2)),
            stop_loss=StopLossRequest(stop_price=round(plan.stop_loss, 2)),
        )

        order = self._client.submit_order(order_data=req)
        logger.info(
            "SUBMITTED ALPACA BRACKET ORDER | %s %s x%d @ %.2f | SL=%.2f TP=%.2f | id=%s",
            verdict.command,
            plan.symbol,
            plan.position_size,
            plan.entry_price,
            plan.stop_loss,
            plan.take_profit,
            order.id,
        )
        return OrderExecutionResult(
            executed=True,
            symbol=plan.symbol,
            side="buy" if verdict.command == "BUY" else "sell",
            qty=plan.position_size,
            entry_price=round(plan.entry_price, 2),
            stop_loss=round(plan.stop_loss, 2),
            take_profit=round(plan.take_profit, 2),
            order_id=str(order.id),
            status=str(order.status),
        )
