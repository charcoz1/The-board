"""Application configuration loaded from environment / .env via Pydantic Settings."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_WATCHLIST = (
    "NVDA,TSLA,AMD,AAPL,MSFT,META,AMZN,PLTR,COIN,MSTR,"
    "SMCI,SOFI,NFLX,AVGO,ARM,HOOD,RKLB,IONQ,MU,INTC"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Operating mode
    demo_mode: bool = Field(default=False, description="Run with simulated live market feed")

    # Alpaca Paper Trading
    alpaca_api_key: str = Field(default="", description="Alpaca API key ID")
    alpaca_secret_key: str = Field(default="", description="Alpaca API secret key")
    alpaca_paper: bool = Field(default=True, description="Must be True for paper trading")
    alpaca_data_feed: Literal["iex", "sip"] = Field(default="iex")

    # LLM configuration
    # Dual-provider defaults use the highest-volume ChatGPT and Claude models:
    # GPT-6 Luna for high-frequency scanner/news calls, Claude Opus 5.5 for
    # tactician/skeptic judgment. Legacy LLM_API_KEY still works as a fallback.
    llm_api_key: str = Field(default="", description="Legacy single-provider LLM API key")
    llm_base_url: str = Field(default="https://api.openai.com/v1")
    llm_model: str = Field(default="gpt-6-luna")
    llm_temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    llm_timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    openai_api_key: str = Field(default="", description="OpenAI / ChatGPT API key")
    openai_model: str = Field(default="gpt-6-luna", description="Highest-volume ChatGPT model")
    anthropic_api_key: str = Field(default="", description="Anthropic Claude API key")
    anthropic_model: str = Field(default="claude-opus-5-5", description="Highest-volume Claude model")

    # Secondary news feeds
    finnhub_api_key: str = Field(default="")
    sec_edgar_user_agent: str = Field(default="AutonomousTradingDesk contact@example.com")

    # Telegram notifications
    telegram_bot_token: str = Field(default="")
    telegram_chat_id: str = Field(default="")

    # Universe & scanning cadence
    watchlist: str = Field(default=DEFAULT_WATCHLIST)
    scan_interval_seconds: int = Field(default=30, ge=3, le=3600)
    off_hours_heartbeat_seconds: int = Field(default=300, ge=30, le=3600)
    min_relative_volume: float = Field(default=2.5, ge=1.0, le=50.0)
    min_price: float = Field(default=5.0, ge=1.0)
    max_spread_pct: float = Field(default=0.50, ge=0.01, le=5.0)

    # Strict Risk Management & Skeptic Guardrails
    max_risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=1.0)
    max_daily_loss_pct: float = Field(default=3.0, gt=0.0, le=20.0)
    max_open_positions: int = Field(default=10, ge=1, le=25)
    max_single_position_pct: float = Field(default=20.0, gt=1.0, le=100.0)
    ticker_cooldown_minutes: int = Field(default=15, ge=0, le=1440)
    max_evaluations_per_scan: int = Field(
        default=4, ge=1, le=10,
        description="How many fresh movers get the full news -> plan -> risk -> decision pipeline each scan",
    )
    min_skeptic_confidence: int = Field(default=65, ge=50, le=100)
    min_risk_reward: float = Field(default=1.6, ge=1.0, le=10.0)

    # Day-trading session discipline (owner-only; bots cannot change these)
    eod_flatten_minutes_before_close: int = Field(
        default=10, ge=1, le=60,
        description="Cancel open orders and flatten every position this many minutes before the bell",
    )
    no_new_entries_minutes_before_close: int = Field(
        default=20, ge=1, le=120,
        description="Block new entries inside this many minutes of the closing bell",
    )
    playbook_live_context: bool = Field(
        default=False,
        description=(
            "OWNER-ONLY (PLAYBOOK_LIVE_CONTEXT). When true, the shadow-tracked social-strategy "
            "playbook is shown to Tim and Elijah as advisory context. Bots cannot change this."
        ),
    )

    # Dashboard & Logging
    dashboard_host: str = Field(default="0.0.0.0")
    dashboard_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = Field(default="INFO")
    log_dir: str = Field(default="logs")
    learning_db_path: str = Field(
        default="data/trade_journal.db",
        description="Legacy alias for the structured trade journal path",
    )
    journal_db_path: str = Field(
        default="data/trade_journal.db",
        description="SQLite trade journal (JOURNAL_DB_PATH)",
    )
    journal_csv_path: str = Field(
        default="data/trade_journal.csv",
        description="CSV mirror of the trade journal (JOURNAL_CSV_PATH)",
    )
    drift_expectancy_drop_r: float = Field(default=0.4, ge=0.05, le=5.0)
    drift_drawdown_multiple: float = Field(default=1.5, ge=1.0, le=10.0)
    live_drift_min_trades: int = Field(default=10, ge=1, le=500)

    history_study_years: int = Field(default=3, ge=1, le=6, description="Years of 5-minute bars the history study replays")
    history_study_symbols: int = Field(default=12, ge=1, le=40, description="How many watchlist symbols the history study covers")
    momentum_paper_trading: bool = Field(
        default=True,
        description="Owner switch: momentum desk trades QQQ intraday (long and short) on PAPER while the 3-year test keeps the method.",
    )
    dip_paper_trading: bool = Field(
        default=True,
        description="Owner switch: dip desk buys short-term dips in index and sector funds on PAPER and holds them a few days.",
    )
    night_new_entries: bool = Field(
        default=False,
        description="Night desk opens trades from its hand-written chart setups. Off: they lose money in replay. Rules that pass the search still trade.",
    )
    night_paper_trading: bool = Field(
        default=True,
        description="Owner switch: night desk trades crypto 24/7 and stocks outside regular hours on PAPER. Never active with real money.",
    )
    engine_paper_trading: bool = Field(
        default=True,
        description="Owner switch: the alpha engine's locked survivors place PAPER orders. Never active with real money.",
    )
    paper_free_trading: bool = Field(
        default=True,
        description=(
            "OWNER TEST SWITCH (PAPER_FREE_TRADING). While the account is PAPER (or demo), the desk "
            "trades whenever Elijah calls BUY/SELL: no position cap, cooldown, daily-loss breaker, "
            "confidence / RVOL / reward-to-risk floors, or closing-bell entry cutoff. "
            "Ignored automatically the moment ALPACA_PAPER is false."
        ),
    )

    @property
    def momentum_trading(self) -> bool:
        """The momentum desk exists only on the Alpaca paper account (never demo, never real money)."""
        return bool(self.momentum_paper_trading and self.alpaca_paper and not self.demo_mode)

    @property
    def dip_trading(self) -> bool:
        """The dip desk exists only on the Alpaca paper account (never demo, never real money)."""
        return bool(self.dip_paper_trading and self.alpaca_paper and not self.demo_mode)

    @property
    def night_trading(self) -> bool:
        """The night desk exists only on the Alpaca paper account (never demo, never real money)."""
        return bool(self.night_paper_trading and self.alpaca_paper and not self.demo_mode)

    @property
    def engine_trading(self) -> bool:
        """Engine orders exist only on the Alpaca paper account (never demo, never real money)."""
        return bool(self.engine_paper_trading and self.alpaca_paper and not self.demo_mode)

    @property
    def free_trading(self) -> bool:
        """True only when the owner test switch is on AND no real money is involved."""
        return bool(self.paper_free_trading) and (bool(self.alpaca_paper) or bool(self.demo_mode))

    @field_validator("alpaca_paper")
    @classmethod
    def enforce_paper_safety(cls, v: bool) -> bool:
        # Paper trading is strongly encouraged; we allow config override only explicitly.
        return v

    @model_validator(mode="after")
    def honor_platform_port(self) -> "Settings":
        """Prefer Railway/Heroku-style PORT, then DASHBOARD_PORT, then 8000.

        When PORT is injected by the platform, bind 0.0.0.0 so the public proxy
        can reach the dashboard.
        """
        raw_port = os.environ.get("PORT", "").strip()
        if raw_port:
            try:
                port = int(raw_port)
            except ValueError as exc:
                raise ValueError(f"PORT must be an integer, got {raw_port!r}") from exc
            if not (1 <= port <= 65535):
                raise ValueError(f"PORT must be between 1 and 65535, got {port}")
            self.dashboard_port = port
            self.dashboard_host = "0.0.0.0"
        return self

    @property
    def watchlist_symbols(self) -> list[str]:
        return [s.strip().upper() for s in self.watchlist.split(",") if s.strip()]

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key.strip() or (
            self.llm_api_key.strip() and "openai.com" in self.llm_base_url
        ))

    @property
    def anthropic_configured(self) -> bool:
        return bool(self.anthropic_api_key.strip())

    @property
    def llm_configured(self) -> bool:
        return bool(
            self.llm_api_key.strip()
            or self.openai_api_key.strip()
            or self.anthropic_api_key.strip()
        )

    @property
    def alpaca_configured(self) -> bool:
        return bool(self.alpaca_api_key.strip() and self.alpaca_secret_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
