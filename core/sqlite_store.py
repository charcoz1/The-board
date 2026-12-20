"""Shared SQLite path helper for cognition, prompts, reflections, and models."""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

from config import Settings


def journal_db_path(settings: Settings | None = None, db_path: str | Path | None = None) -> Path:
    raw = (
        db_path
        or (getattr(settings, "journal_db_path", None) if settings is not None else None)
        or os.environ.get("JOURNAL_DB_PATH")
        or (getattr(settings, "learning_db_path", None) if settings is not None else None)
        or os.environ.get("LEARNING_DB_PATH")
        or "data/trade_journal.db"
    )
    path = Path(raw)
    if path.suffix.lower() == ".json":
        path = path.with_suffix(".db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


class SqliteStore:
    """Tiny thread-safe SQLite helper used by the cognition modules."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def execute(self, sql: str, args: tuple[Any, ...] | dict[str, Any] = ()) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(sql, args)
            conn.commit()

    def executemany(self, sql: str, rows: list[Any]) -> None:
        with self._lock, self.connect() as conn:
            conn.executemany(sql, rows)
            conn.commit()

    def executescript(self, sql: str) -> None:
        with self._lock, self.connect() as conn:
            conn.executescript(sql)
            conn.commit()

    def fetchone(self, sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock, self.connect() as conn:
            row = conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def fetchall(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]
