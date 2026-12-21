"""Structured SQLite trade journal with a mirrored CSV export."""

from __future__ import annotations

import csv
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from core.guardrails import JournalValidationError, UnapprovedSetupError

APPROVED_SETUPS = (
    "ORB_BREAKOUT",
    "VWAP_RECLAIM",
    "VOLUME_SURGE_BREAKOUT",
    "CATALYST_MOMENTUM",
    "PULLBACK_CONTINUATION",
    "RANGE_BREAKOUT",
)
EXIT_REASONS = ("stop", "target", "trailing", "manual", "time", "unfilled")  # unfilled = entry order never filled
MODES = ("paper", "live", "paper_test", "paper_engine")  # paper_test = taken with the owner test switch (limits off)
SIDES = ("BUY", "SELL")
TRENDS = ("up", "down", "chop")
SESSIONS = ("Asia", "London", "NY")

JOURNAL_FIELDS = (
    "trade_id",
    "timestamp_utc",
    "mode",
    "market",
    "timeframe",
    "setup_name",
    "strategy_version",
    "side",
    "entry_price",
    "stop_price",
    "target_price",
    "exit_price",
    "exit_reason",
    "fees",
    "slippage",
    "result_r",
    "result_dollars",
    "trend_direction",
    "atr_volatility",
    "volume_vs_avg",
    "session",
    "minutes_to_major_news",
    "news_sentiment_score",
    "social_score",
    "vet_score",
    "chief_confidence",
    "prompt_versions",
)

SETUP_ALIASES = {
    "ORB": "ORB_BREAKOUT",
    "ORB_BREAKOUT": "ORB_BREAKOUT",
    "VWAP_RECLAIM": "VWAP_RECLAIM",
    "VWAP": "VWAP_RECLAIM",
    "VWAP_RVOL_MOMENTUM": "VOLUME_SURGE_BREAKOUT",
    "VOLUME_SURGE": "VOLUME_SURGE_BREAKOUT",
    "VOLUME_SURGE_BREAKOUT": "VOLUME_SURGE_BREAKOUT",
    "MOMENTUM_BREAKOUT": "VOLUME_SURGE_BREAKOUT",
    "MOMENTUM": "CATALYST_MOMENTUM",
    "CATALYST": "CATALYST_MOMENTUM",
    "CATALYST_MOMENTUM": "CATALYST_MOMENTUM",
    "PULLBACK": "PULLBACK_CONTINUATION",
    "PULLBACK_CONTINUATION": "PULLBACK_CONTINUATION",
    "RANGE_BREAKOUT": "RANGE_BREAKOUT",
    "BREAKOUT": "RANGE_BREAKOUT",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def session_from_timestamp(timestamp_utc: str | datetime | None = None) -> str:
    if isinstance(timestamp_utc, datetime):
        dt = timestamp_utc if timestamp_utc.tzinfo else timestamp_utc.replace(tzinfo=timezone.utc)
    elif timestamp_utc:
        raw = str(timestamp_utc).replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            dt = datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = datetime.now(timezone.utc)
    hour = dt.astimezone(timezone.utc).hour
    if 0 <= hour < 8:
        return "Asia"
    if 8 <= hour < 13:
        return "London"
    if 13 <= hour < 21:
        return "NY"
    return "Asia"


def trend_from_change(change_pct: float, order_flow: str = "NEUTRAL") -> str:
    chg = float(change_pct or 0.0)
    flow = str(order_flow or "NEUTRAL").upper()
    if abs(chg) < 0.6 and flow == "NEUTRAL":
        return "chop"
    if chg > 0.4 or flow == "BULLISH":
        return "up"
    if chg < -0.4 or flow == "BEARISH":
        return "down"
    return "chop"


def map_setup_name(
    raw: str | None,
    *,
    catalyst_verified: bool = False,
    rvol: float = 0.0,
    vwap_deviation_pct: float = 0.0,
) -> str:
    token = str(raw or "").strip().upper().replace(" ", "_").replace("-", "_")
    if token in APPROVED_SETUPS:
        return token
    if token in SETUP_ALIASES:
        mapped = SETUP_ALIASES[token]
        if mapped == "VOLUME_SURGE_BREAKOUT" and abs(float(vwap_deviation_pct or 0.0)) < 0.4:
            return "VWAP_RECLAIM"
        return mapped
    if catalyst_verified:
        return "CATALYST_MOMENTUM"
    if float(rvol or 0.0) >= 2.5:
        return "VOLUME_SURGE_BREAKOUT"
    if abs(float(vwap_deviation_pct or 0.0)) <= 0.5:
        return "VWAP_RECLAIM"
    raise UnapprovedSetupError(
        f"Unapproved setup name {raw!r}. Allowed: {', '.join(APPROVED_SETUPS)}"
    )


def validate_setup_name(setup_name: str) -> str:
    name = str(setup_name or "").strip().upper()
    if name not in APPROVED_SETUPS:
        raise UnapprovedSetupError(
            f"Unapproved setup name {setup_name!r}. Allowed: {', '.join(APPROVED_SETUPS)}"
        )
    return name


def compute_results(
    *,
    side: str,
    entry_price: float,
    stop_price: float,
    exit_price: float,
    qty: int,
    fees: float = 0.0,
    slippage: float = 0.0,
) -> tuple[float, float]:
    direction = 1.0 if str(side).upper() == "BUY" else -1.0
    shares = max(int(qty or 0), 1)
    gross = (float(exit_price) - float(entry_price)) * direction * shares
    net = gross - float(fees or 0.0) - float(slippage or 0.0)
    risk_per_share = abs(float(entry_price) - float(stop_price))
    risk_dollars = risk_per_share * shares
    result_r = (net / risk_dollars) if risk_dollars > 0 else 0.0
    return round(result_r, 4), round(net, 4)


def _as_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    return float(value)


def _as_int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


class TradeJournal:
    """Every paper/live trade is a structured SQLite row plus a CSV mirror."""

    def __init__(
        self,
        db_path: str | Path,
        csv_path: str | Path | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        if csv_path:
            self.csv_path = Path(csv_path)
        else:
            env_csv = os.environ.get("JOURNAL_CSV_PATH", "").strip()
            self.csv_path = Path(env_csv) if env_csv else self.db_path.with_suffix(".csv")
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS trades (
                    trade_id TEXT PRIMARY KEY,
                    timestamp_utc TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    market TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    setup_name TEXT NOT NULL,
                    strategy_version TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    stop_price REAL NOT NULL,
                    target_price REAL NOT NULL,
                    exit_price REAL,
                    exit_reason TEXT,
                    fees REAL NOT NULL DEFAULT 0,
                    slippage REAL NOT NULL DEFAULT 0,
                    result_r REAL,
                    result_dollars REAL,
                    trend_direction TEXT NOT NULL,
                    atr_volatility REAL NOT NULL,
                    volume_vs_avg REAL NOT NULL,
                    session TEXT NOT NULL,
                    minutes_to_major_news INTEGER,
                    news_sentiment_score REAL NOT NULL,
                    social_score REAL NOT NULL,
                    vet_score REAL NOT NULL,
                    chief_confidence REAL NOT NULL,
                    qty INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'open',
                    shadow INTEGER NOT NULL DEFAULT 0,
                    parent_trade_id TEXT,
                    closed_at TEXT,
                    news_agreed INTEGER NOT NULL DEFAULT 0,
                    social_agreed INTEGER NOT NULL DEFAULT 0,
                    vet_agreed INTEGER NOT NULL DEFAULT 0,
                    chief_agreed INTEGER NOT NULL DEFAULT 0,
                    prompt_versions TEXT
                );
                CREATE TABLE IF NOT EXISTS strategy_versions (
                    version TEXT PRIMARY KEY,
                    rules_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    parent_version TEXT,
                    proposal_id TEXT,
                    shadow_started_at TEXT,
                    backtest_json TEXT
                );
                CREATE TABLE IF NOT EXISTS proposals (
                    proposal_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    exact_rule_change TEXT NOT NULL,
                    supporting_data TEXT NOT NULL,
                    sample_size INTEGER NOT NULL,
                    expected_impact TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    candidate_version TEXT,
                    backtest_json TEXT
                );
                CREATE TABLE IF NOT EXISTS changelog (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    version TEXT NOT NULL,
                    what_changed TEXT NOT NULL,
                    why TEXT NOT NULL,
                    date TEXT NOT NULL,
                    before_metrics TEXT,
                    after_metrics TEXT,
                    status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS weekly_reports (
                    report_id TEXT PRIMARY KEY,
                    generated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
            if "prompt_versions" not in cols:
                conn.execute("ALTER TABLE trades ADD COLUMN prompt_versions TEXT")
            conn.commit()
        self.export_csv()

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: Any) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value) if not isinstance(value, str) else value),
            )
            conn.commit()

    def get_meta_json(self, key: str, default: Any = None) -> Any:
        raw = self.get_meta(key)
        if raw is None:
            return default
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def _validate_open_fields(self, payload: dict[str, Any]) -> dict[str, Any]:
        mode = str(payload.get("mode") or "paper").lower()
        if mode not in MODES:
            raise JournalValidationError(f"mode must be paper|live, got {mode!r}")
        side = str(payload.get("side") or "").upper()
        if side not in SIDES:
            raise JournalValidationError(f"side must be BUY|SELL, got {side!r}")
        setup = validate_setup_name(str(payload.get("setup_name") or ""))
        trend = str(payload.get("trend_direction") or "chop").lower()
        if trend not in TRENDS:
            raise JournalValidationError(f"trend_direction must be up|down|chop, got {trend!r}")
        session = str(payload.get("session") or session_from_timestamp(payload.get("timestamp_utc")))
        if session not in SESSIONS:
            raise JournalValidationError(f"session must be Asia|London|NY, got {session!r}")
        news = float(payload.get("news_sentiment_score") or 0.0)
        social = float(payload.get("social_score") or 0.0)
        vet = float(payload.get("vet_score") or 0.0)
        chief = float(payload.get("chief_confidence") or 0.0)
        if not -100 <= news <= 100:
            raise JournalValidationError("news_sentiment_score must be between -100 and +100")
        if not -100 <= social <= 100:
            raise JournalValidationError("social_score must be between -100 and +100")
        if not 0 <= vet <= 100:
            raise JournalValidationError("vet_score must be between 0 and 100")
        if not 0 <= chief <= 100:
            raise JournalValidationError("chief_confidence must be between 0 and 100")
        minutes = payload.get("minutes_to_major_news")
        record = {
            "trade_id": str(payload.get("trade_id") or uuid.uuid4().hex),
            "timestamp_utc": str(payload.get("timestamp_utc") or utc_now_iso()),
            "mode": mode,
            "market": str(payload.get("market") or "").upper(),
            "timeframe": str(payload.get("timeframe") or "5m"),
            "setup_name": setup,
            "strategy_version": str(payload.get("strategy_version") or "v1.0"),
            "side": side,
            "entry_price": _as_float(payload.get("entry_price")),
            "stop_price": _as_float(payload.get("stop_price")),
            "target_price": _as_float(payload.get("target_price")),
            "exit_price": payload.get("exit_price"),
            "exit_reason": payload.get("exit_reason"),
            "fees": _as_float(payload.get("fees"), 0.0),
            "slippage": _as_float(payload.get("slippage"), 0.0),
            "result_r": payload.get("result_r"),
            "result_dollars": payload.get("result_dollars"),
            "trend_direction": trend,
            "atr_volatility": _as_float(payload.get("atr_volatility"), 0.0),
            "volume_vs_avg": _as_float(payload.get("volume_vs_avg"), 0.0),
            "session": session,
            "minutes_to_major_news": _as_int_or_none(minutes),
            "news_sentiment_score": news,
            "social_score": social,
            "vet_score": vet,
            "chief_confidence": chief,
            "qty": int(payload.get("qty") or 1),
            "status": str(payload.get("status") or "open"),
            "shadow": 1 if payload.get("shadow") else 0,
            "parent_trade_id": payload.get("parent_trade_id"),
            "closed_at": payload.get("closed_at"),
            "news_agreed": 1 if payload.get("news_agreed") else 0,
            "social_agreed": 1 if payload.get("social_agreed") else 0,
            "vet_agreed": 1 if payload.get("vet_agreed") else 0,
            "chief_agreed": 1 if payload.get("chief_agreed") else 0,
            "prompt_versions": (
                payload.get("prompt_versions")
                if isinstance(payload.get("prompt_versions"), str)
                else json.dumps(payload.get("prompt_versions") or {})
            ),
        }
        if not record["market"]:
            raise JournalValidationError("market is required")
        if record["entry_price"] <= 0 or record["stop_price"] <= 0 or record["target_price"] <= 0:
            raise JournalValidationError("entry_price, stop_price, and target_price must be > 0")
        return record

    def record_open_trade(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = self._validate_open_fields(payload)
        record["status"] = "open"
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO trades (
                    trade_id, timestamp_utc, mode, market, timeframe, setup_name, strategy_version,
                    side, entry_price, stop_price, target_price, exit_price, exit_reason, fees, slippage,
                    result_r, result_dollars, trend_direction, atr_volatility, volume_vs_avg, session,
                    minutes_to_major_news, news_sentiment_score, social_score, vet_score, chief_confidence,
                    qty, status, shadow, parent_trade_id, closed_at, news_agreed, social_agreed, vet_agreed, chief_agreed,
                    prompt_versions
                ) VALUES (
                    :trade_id, :timestamp_utc, :mode, :market, :timeframe, :setup_name, :strategy_version,
                    :side, :entry_price, :stop_price, :target_price, :exit_price, :exit_reason, :fees, :slippage,
                    :result_r, :result_dollars, :trend_direction, :atr_volatility, :volume_vs_avg, :session,
                    :minutes_to_major_news, :news_sentiment_score, :social_score, :vet_score, :chief_confidence,
                    :qty, :status, :shadow, :parent_trade_id, :closed_at, :news_agreed, :social_agreed, :vet_agreed, :chief_agreed,
                    :prompt_versions
                )
                """,
                record,
            )
            conn.commit()
        self.export_csv()
        return record

    def close_trade(
        self,
        *,
        trade_id: str | None = None,
        market: str | None = None,
        exit_price: float,
        exit_reason: str,
        fees: float | None = None,
        slippage: float | None = None,
        closed_at: str | None = None,
        strategy_version: str | None = None,
        shadow: bool | None = None,
    ) -> dict[str, Any]:
        reason = str(exit_reason or "").strip().lower()
        if reason not in EXIT_REASONS:
            raise JournalValidationError(
                f"exit_reason must be one of {EXIT_REASONS}, got {exit_reason!r}"
            )
        with self._lock, self.connect() as conn:
            row = None
            if trade_id:
                row = conn.execute("SELECT * FROM trades WHERE trade_id = ?", (trade_id,)).fetchone()
            elif market:
                clauses = ["market = ?", "status = 'open'"]
                args: list[Any] = [str(market).upper()]
                if strategy_version:
                    clauses.append("strategy_version = ?")
                    args.append(strategy_version)
                if shadow is not None:
                    clauses.append("shadow = ?")
                    args.append(1 if shadow else 0)
                row = conn.execute(
                    f"SELECT * FROM trades WHERE {' AND '.join(clauses)} ORDER BY timestamp_utc DESC LIMIT 1",
                    args,
                ).fetchone()
            if row is None:
                raise JournalValidationError("No matching open trade to close")
            trade = dict(row)
            fee_v = float(fees if fees is not None else trade.get("fees") or 0.0)
            slip_v = float(slippage if slippage is not None else trade.get("slippage") or 0.0)
            result_r, result_dollars = compute_results(
                side=trade["side"],
                entry_price=float(trade["entry_price"]),
                stop_price=float(trade["stop_price"]),
                exit_price=float(exit_price),
                qty=int(trade.get("qty") or 1),
                fees=fee_v,
                slippage=slip_v,
            )
            closed_ts = closed_at or utc_now_iso()
            conn.execute(
                """
                UPDATE trades SET exit_price = ?, exit_reason = ?, fees = ?, slippage = ?,
                    result_r = ?, result_dollars = ?, status = 'closed', closed_at = ?
                WHERE trade_id = ?
                """,
                (float(exit_price), reason, fee_v, slip_v, result_r, result_dollars, closed_ts, trade["trade_id"]),
            )
            conn.commit()
            updated = dict(conn.execute("SELECT * FROM trades WHERE trade_id = ?", (trade["trade_id"],)).fetchone())
        self.export_csv()
        return updated

    def record_closed_trade(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Insert a fully closed structured trade (used by tests and backfills)."""
        reason = str(payload.get("exit_reason") or "").strip().lower()
        if reason not in EXIT_REASONS:
            raise JournalValidationError(
                f"exit_reason must be one of {EXIT_REASONS}, got {payload.get('exit_reason')!r}"
            )
        if payload.get("exit_price") in (None, ""):
            raise JournalValidationError("exit_price is required for a closed trade")
        record = self._validate_open_fields(payload)
        result_r, result_dollars = compute_results(
            side=record["side"],
            entry_price=record["entry_price"],
            stop_price=record["stop_price"],
            exit_price=float(payload["exit_price"]),
            qty=record["qty"],
            fees=record["fees"],
            slippage=record["slippage"],
        )
        record.update(
            {
                "exit_price": float(payload["exit_price"]),
                "exit_reason": reason,
                "result_r": result_r,
                "result_dollars": result_dollars,
                "status": "closed",
                "closed_at": str(payload.get("closed_at") or payload.get("timestamp_utc") or utc_now_iso()),
            }
        )
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO trades (
                    trade_id, timestamp_utc, mode, market, timeframe, setup_name, strategy_version,
                    side, entry_price, stop_price, target_price, exit_price, exit_reason, fees, slippage,
                    result_r, result_dollars, trend_direction, atr_volatility, volume_vs_avg, session,
                    minutes_to_major_news, news_sentiment_score, social_score, vet_score, chief_confidence,
                    qty, status, shadow, parent_trade_id, closed_at, news_agreed, social_agreed, vet_agreed, chief_agreed,
                    prompt_versions
                ) VALUES (
                    :trade_id, :timestamp_utc, :mode, :market, :timeframe, :setup_name, :strategy_version,
                    :side, :entry_price, :stop_price, :target_price, :exit_price, :exit_reason, :fees, :slippage,
                    :result_r, :result_dollars, :trend_direction, :atr_volatility, :volume_vs_avg, :session,
                    :minutes_to_major_news, :news_sentiment_score, :social_score, :vet_score, :chief_confidence,
                    :qty, :status, :shadow, :parent_trade_id, :closed_at, :news_agreed, :social_agreed, :vet_agreed, :chief_agreed,
                    :prompt_versions
                )
                """,
                record,
            )
            conn.commit()
        self.export_csv()
        return record

    def list_trades(
        self,
        *,
        closed_only: bool = False,
        include_shadow: bool = True,
        strategy_version: str | None = None,
        shadow: bool | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        args: list[Any] = []
        if closed_only:
            clauses.append("status = 'closed'")
        if not include_shadow:
            clauses.append("shadow = 0")
        if strategy_version:
            clauses.append("strategy_version = ?")
            args.append(strategy_version)
        if shadow is not None:
            clauses.append("shadow = ?")
            args.append(1 if shadow else 0)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM trades {where} ORDER BY timestamp_utc ASC, trade_id ASC",
                args,
            ).fetchall()
        return [dict(r) for r in rows]

    def open_trades(self, *, include_shadow: bool = False) -> list[dict[str, Any]]:
        trades = self.list_trades(include_shadow=include_shadow)
        return [t for t in trades if t.get("status") == "open"]

    def export_csv(self) -> Path:
        rows = self.list_trades(include_shadow=True)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        with self.csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(JOURNAL_FIELDS), extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({k: row.get(k) if row.get(k) is not None else "" for k in JOURNAL_FIELDS})
        return self.csv_path

    def csv_text(self) -> str:
        self.export_csv()
        return self.csv_path.read_text(encoding="utf-8")
