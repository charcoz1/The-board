"""Deterministic Risk Manager enforcing hard capital-protection limits.

No LLM output can ever bypass these mathematical rules:
- Max 1% account equity risk per trade
- Daily loss circuit breaker (default 3%)
- Max concurrent open positions (default 5)
- Max single-position notional % of equity (default 20%)
- Per-ticker cooldown window to prevent overtrading
- Emergency kill switch
- No new entries inside the final minutes before the closing bell
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from config import Settings
from models.schemas import AccountSnapshot, RiskCheckResult, TradePlan


class RiskManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.kill_switch_active: bool = False
        self._ticker_cooldowns: dict[str, datetime] = {}

    def activate_kill_switch(self, reason: str = "manual") -> None:
        self.kill_switch_active = True

    def deactivate_kill_switch(self) -> None:
        self.kill_switch_active = False

    def record_trade_timestamp(self, symbol: str, when: datetime | None = None) -> None:
        self._ticker_cooldowns[symbol.upper()] = when or datetime.now(timezone.utc)

    def is_in_cooldown(self, symbol: str, now: datetime | None = None) -> bool:
        last = self._ticker_cooldowns.get(symbol.upper())
        if not last:
            return False
        current = now or datetime.now(timezone.utc)
        cooldown = timedelta(minutes=self.settings.ticker_cooldown_minutes)
        return (current - last) < cooldown

    def calculate_position_size(
        self,
        equity: float,
        entry_price: float,
        stop_loss: float,
    ) -> tuple[int, float, float, float]:
        """Deterministic position sizing strictly capped at <= MAX_RISK_PER_TRADE_PCT (1%).

        Returns:
            (shares, dollar_risk, risk_pct_of_equity, notional_value)
        """
        if equity <= 0 or entry_price <= 0:
            return 0, 0.0, 0.0, 0.0

        risk_per_share = abs(entry_price - stop_loss)
        if risk_per_share <= 0:
            return 0, 0.0, 0.0, 0.0

        # Hard cap: never allow > 1% even if settings were misconfigured
        effective_max_risk_pct = min(self.settings.max_risk_per_trade_pct, 1.0)
        max_dollar_risk = equity * (effective_max_risk_pct / 100.0)
        max_notional = equity * (self.settings.max_single_position_pct / 100.0)

        shares_by_risk = math.floor(max_dollar_risk / risk_per_share)
        shares_by_notional = math.floor(max_notional / entry_price)
        shares = max(0, min(shares_by_risk, shares_by_notional))

        dollar_risk = round(shares * risk_per_share, 2)
        risk_pct = round((dollar_risk / equity) * 100.0, 4) if equity > 0 else 0.0
        notional = round(shares * entry_price, 2)
        return shares, dollar_risk, risk_pct, notional

    def evaluate_trade(
        self,
        plan: TradePlan,
        account: AccountSnapshot,
        now: datetime | None = None,
    ) -> RiskCheckResult:
        """Run all deterministic pre-trade checks. Returns approved=False if any check fails."""
        reasons: list[str] = []
        current_time = now or datetime.now(timezone.utc)

        # 1. Kill switch
        if self.kill_switch_active:
            reasons.append("Emergency kill switch is ACTIVE")

        free = self.settings.free_trading  # owner paper-test switch; never true with real money
        daily_loss_pct = abs(min(0.0, account.day_pnl_pct))
        open_count = len(account.open_positions)

        if not free:
            # 2. Daily loss circuit breaker (day_pnl_pct is negative when losing)
            daily_loss_pct = abs(min(0.0, account.day_pnl_pct))
            if daily_loss_pct >= self.settings.max_daily_loss_pct:
                reasons.append(
                    f"Daily loss circuit breaker triggered ({daily_loss_pct:.2f}% >= "
                    f"{self.settings.max_daily_loss_pct:.2f}% limit)"
                )

            # 3. Max open positions
            open_count = len(account.open_positions)
            if open_count >= self.settings.max_open_positions:
                reasons.append(
                    f"Max open positions reached ({open_count}/{self.settings.max_open_positions})"
                )

        # 4. Duplicate open position on same ticker
        open_symbols = {p.symbol.upper() for p in account.open_positions}
        if plan.symbol.upper() in open_symbols:
            reasons.append(f"Already holding an open position in {plan.symbol}")

        # 5. Ticker cooldown
        if not free and self.is_in_cooldown(plan.symbol, now=current_time):
            reasons.append(
                f"{plan.symbol} is in {self.settings.ticker_cooldown_minutes}m cooldown window"
            )

        # 6. Minimum shares & 1% hard risk cap
        if plan.position_size <= 0:
            reasons.append("Computed position size is 0 shares under risk/notional caps")

        effective_max_risk_pct = min(self.settings.max_risk_per_trade_pct, 1.0)
        if account.equity > 0:
            actual_risk_pct = (plan.position_size * plan.risk_per_share) / account.equity * 100.0
            if actual_risk_pct > effective_max_risk_pct + 1e-6:
                reasons.append(
                    f"Trade risk {actual_risk_pct:.2f}% exceeds hard {effective_max_risk_pct:.2f}% equity cap"
                )
            notional_pct = (plan.position_size * plan.entry_price) / account.equity * 100.0
            if notional_pct > self.settings.max_single_position_pct + 1e-6:
                reasons.append(
                    f"Notional exposure {notional_pct:.1f}% exceeds {self.settings.max_single_position_pct:.1f}% cap"
                )

        # 7. Minimum Risk/Reward ratio
        if not free and plan.risk_reward_ratio < self.settings.min_risk_reward:
            reasons.append(
                f"Risk/Reward {plan.risk_reward_ratio:.2f} below minimum {self.settings.min_risk_reward:.2f}"
            )

        # 8. Day-trading session discipline: no fresh entries into the closing bell
        mtc = account.minutes_to_close
        cutoff = self.settings.no_new_entries_minutes_before_close
        if not free and mtc is not None and mtc <= cutoff:
            reasons.append(
                f"Closing bell in {mtc:.0f}m — no new entries inside the final {cutoff}m"
            )

        # 9. Buying power check
        if plan.notional_value > account.buying_power:
            reasons.append(
                f"Insufficient buying power (${plan.notional_value:,.2f} > ${account.buying_power:,.2f})"
            )

        return RiskCheckResult(
            approved=len(reasons) == 0,
            reasons=reasons,
            daily_loss_pct=round(daily_loss_pct, 2),
            open_positions_count=open_count,
            kill_switch_active=self.kill_switch_active,
        )
