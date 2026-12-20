"""Shared pytest fixtures."""

import pytest


@pytest.fixture(autouse=True)
def isolate_learning_db(tmp_path, monkeypatch):
    """Keep adaptive-learning journals out of the repo data directory during tests."""
    monkeypatch.setenv("LEARNING_DB_PATH", str(tmp_path / "trade_memory.json"))
