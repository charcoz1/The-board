"""Shared pytest fixtures."""

import pytest


@pytest.fixture(autouse=True)
def isolate_learning_db(tmp_path, monkeypatch):
    """Keep structured journals out of the repo data directory during tests."""
    monkeypatch.setenv("JOURNAL_DB_PATH", str(tmp_path / "trade_journal.db"))
    monkeypatch.setenv("JOURNAL_CSV_PATH", str(tmp_path / "trade_journal.csv"))
    monkeypatch.setenv("LEARNING_DB_PATH", str(tmp_path / "trade_journal.db"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    # The existing suite verifies the full guardrails; the paper test switch gets its own tests.
    monkeypatch.setenv("PAPER_FREE_TRADING", "false")
