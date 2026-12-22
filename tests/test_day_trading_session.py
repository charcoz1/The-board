"""Day-trading session discipline: EOD flatten, closing-bell entry cutoff, candidate filtering,
and exit-reason inference for the learning journal."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import Settings
from core.broker import minutes_until
from core.event_bus import EventBus
from core.learning_engine import infer_exit_reason
from core.orchestrator import TradingOrchestrator
from core.risk_manager import RiskManager
from models.schemas import AccountSnapshot, PositionSnapshot, TradePlan, VolumeAnomaly


def _settings(tmp_path: Path, **overrides) -> Settings:
    payload = dict(
        demo_mode=False,
        alpaca_api_key="",
        alpaca_secret_key="",
        llm_api_key="",
        telegram_bot_token="",
        journal_db_path=str(tmp_path / "trade_journal.db"),
        journal_csv_path=str(tmp_path / "trade_journal.csv"),
        learning_db_path=str(tmp_path / "trade_journal.db"),
        scan_interval_seconds=3,
    )
    payload.update(overrides)
    return Settings(**payload)


def _account(minutes_to_close=None, symbols=()) -> AccountSnapshot:
    return AccountSnapshot(
        equity=100_000.0,
        cash=100_000.0,
        buying_power=200_000.0,
        day_pnl=0.0,
        day_pnl_pct=0.0,
        open_positions=[
            PositionSnapshot(
                symbol=s, qty=10, side="long", avg_entry_price=100.0, current_price=101.0,
                unrealized_pl=10.0, unrealized_plpc=1.0,
            )
            for s in symbols
        ],
        market_open=True,
        market_session="REGULAR",
        minutes_to_close=minutes_to_close,
    )


def _plan(rm: RiskManager, symbol="NVDA") -> TradePlan:
    shares, dollar_risk, risk_pct, notional = rm.calculate_position_size(100_000.0, 100.0, 98.0)
    return TradePlan(
        symbol=symbol, direction="LONG", entry_price=100.0, stop_loss=98.0, take_profit=105.0,
        risk_per_share=2.0, reward_per_share=5.0, risk_reward_ratio=2.5, position_size=shares,
        dollar_risk=dollar_risk, risk_pct_of_equity=risk_pct, notional_value=notional,
        setup_type="VOLUME_SURGE_BREAKOUT", tactician_notes="test plan for session rules",
    )


def _anomaly(symbol: str, score: int = 80) -> VolumeAnomaly:
    return VolumeAnomaly(
        symbol=symbol, price=100.0, change_pct=3.0, current_volume=3_000_000, avg_volume=1_000_000,
        relative_volume=3.0, vwap=99.0, vwap_deviation_pct=1.0, bid_ask_spread_pct=0.05,
        atr_14=2.0, anomaly_score=score, scanner_summary="test anomaly for filtering",
    )


class FakeBroker:
    def pending_order_symbols(self):
        return set()

    def __init__(self, account: AccountSnapshot) -> None:
        self.account = account
        self.flatten_calls = 0

    @property
    def is_connected(self) -> bool:
        return True

    def get_account_snapshot(self) -> AccountSnapshot:
        return self.account

    def flatten_all(self, keep_crypto: bool = False, keep_symbols=()) -> dict:
        self.flatten_calls += 1
        closed = len(self.account.open_positions)
        self.account = self.account.model_copy(update={"open_positions": []})
        return {"positions": closed, "errors": 0}


def _orchestrator(tmp_path: Path, account: AccountSnapshot) -> tuple[TradingOrchestrator, FakeBroker]:
    settings = _settings(tmp_path)
    broker = FakeBroker(account)
    orch = TradingOrchestrator(settings, EventBus(), broker=broker)  # type: ignore[arg-type]

    async def no_sleep(_seconds: float) -> None:
        return None

    orch._sleep_interruptible = no_sleep  # type: ignore[assignment]
    return orch, broker


# --- risk gate ---------------------------------------------------------------

def test_risk_gate_blocks_new_entries_near_the_bell(tmp_path):
    rm = RiskManager(_settings(tmp_path))
    plan = _plan(rm)
    blocked = rm.evaluate_trade(plan, _account(minutes_to_close=15))
    assert not blocked.approved
    assert any("Closing bell" in r for r in blocked.reasons)
    assert rm.evaluate_trade(plan, _account(minutes_to_close=90)).approved
    # Demo / unknown clock: no session cutoff applied
    assert rm.evaluate_trade(plan, _account(minutes_to_close=None)).approved


def test_minutes_until_handles_aware_and_missing_timestamps():
    soon = datetime.now(timezone.utc) + timedelta(minutes=30)
    assert 29.0 <= minutes_until(soon) <= 30.0
    assert minutes_until(None) is None


# --- orchestrator ------------------------------------------------------------

async def test_eod_flatten_closes_book_and_skips_scanning(tmp_path):
    orch, broker = _orchestrator(tmp_path, _account(minutes_to_close=8, symbols=["NVDA", "TSLA"]))
    scanned = []

    async def scan_universe():
        scanned.append(True)
        return []

    orch.volume_scanner.scan_universe = scan_universe  # type: ignore[assignment]
    await orch.run_paper_cycle()
    assert broker.flatten_calls == 1
    assert broker.account.open_positions == []
    assert scanned == []
    # Already flat: later cycles in the window do not spam the broker
    await orch.run_paper_cycle()
    assert broker.flatten_calls == 1


async def test_no_scanning_inside_entry_cutoff(tmp_path):
    orch, broker = _orchestrator(tmp_path, _account(minutes_to_close=15))
    scanned = []

    async def scan_universe():
        scanned.append(True)
        return []

    orch.volume_scanner.scan_universe = scan_universe  # type: ignore[assignment]
    await orch.run_paper_cycle()
    assert scanned == []
    assert broker.flatten_calls == 0


async def test_held_and_cooldown_names_do_not_consume_evaluation_slots(tmp_path):
    orch, _ = _orchestrator(tmp_path, _account(minutes_to_close=200, symbols=["NVDA"]))
    orch.risk_manager.record_trade_timestamp("TSLA")

    async def scan_universe():
        return [_anomaly("NVDA", 95), _anomaly("TSLA", 90), _anomaly("AMD", 85), _anomaly("PLTR", 80)]

    evaluated: list[str] = []

    async def evaluate(anomaly, prebuilt_catalyst=None, is_demo=False):
        evaluated.append(anomaly.symbol)

    orch.volume_scanner.scan_universe = scan_universe  # type: ignore[assignment]
    orch.volume_scanner.fetch_intraday_candles = lambda symbol: []  # type: ignore[assignment]
    orch._evaluate_candidate = evaluate  # type: ignore[assignment]
    await orch.run_paper_cycle()
    assert evaluated == ["AMD", "PLTR"]


# --- learning journal --------------------------------------------------------

def test_infer_exit_reason_long_and_short():
    long_trade = {"side": "BUY", "entry_price": 100.0, "stop_price": 98.0, "target_price": 105.0}
    assert infer_exit_reason(long_trade, 98.05) == "stop"
    assert infer_exit_reason(long_trade, 104.9) == "target"
    assert infer_exit_reason(long_trade, 101.0) == "manual"
    assert infer_exit_reason(long_trade, 101.0, fallback="time") == "time"

    short_trade = {"side": "SELL", "entry_price": 100.0, "stop_price": 102.0, "target_price": 95.0}
    assert infer_exit_reason(short_trade, 101.9) == "stop"
    assert infer_exit_reason(short_trade, 95.2) == "target"
    assert infer_exit_reason({"side": "BUY"}, 100.0) == "manual"


def test_crew_layer_is_wired_and_cosmetic_only():
    root = Path(__file__).resolve().parents[1] / "dashboard" / "static"
    html = (root / "index.html").read_text(encoding="utf-8")
    crew = (root / "crew.js").read_text(encoding="utf-8")
    assert '/static/crew.js?v=42' in html
    assert html.index("floor.js?v=42") < html.index("crew.js?v=42")
    for hook in ("CREW COMMS", "DESK SCOREBOARD", "WHO'S CARRYING", "/api/learning/stats", "floorOnPipeline"):
        assert hook in crew
    # Cosmetic layer must never call order / kill-switch / rule-changing endpoints.
    for forbidden in ("/api/kill-switch", "/approve", "/promote", "/risk-limits", "method: \"POST\"", "method:'POST'"):
        assert forbidden not in crew


def test_holo_walls_are_wired_and_read_only():
    root = Path(__file__).resolve().parents[1] / "dashboard" / "static"
    html = (root / "index.html").read_text(encoding="utf-8")
    holo = (root / "holo.js").read_text(encoding="utf-8")
    floor = (root / "floor.js").read_text(encoding="utf-8")
    assert html.index("crew.js?v=42") < html.index("holo.js?v=42")
    assert "window.holoOnBuild" in floor and "window.holoOnUpdate" in floor
    for title in ("OPPORTUNITY BOARD", "CATALYST WIRE", "CROWD PULSE", "RISK BUDGET", "ELIJAH'S CALL", "MEMORY"):
        assert title in holo
    for forbidden in ("fetch(", "/api/kill-switch", "/approve", "/promote", "/risk-limits"):
        assert forbidden not in holo
    # similar_trades arrives as {"trades": [...]}; the Risk cockpit must not assume a list.
    assert "function similarTradeList()" in floor
