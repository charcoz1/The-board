"""Railway bind/port resolution: PORT wins, then DASHBOARD_PORT, then 8000."""

from config import Settings


def test_default_dashboard_bind_is_all_interfaces_on_8000(monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("DASHBOARD_PORT", raising=False)
    monkeypatch.delenv("DASHBOARD_HOST", raising=False)
    settings = Settings()
    assert settings.dashboard_port == 8000
    assert settings.dashboard_host == "0.0.0.0"


def test_dashboard_port_env_used_when_port_unset(monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setenv("DASHBOARD_PORT", "9001")
    settings = Settings()
    assert settings.dashboard_port == 9001


def test_railway_port_overrides_dashboard_port_and_binds_all_interfaces(monkeypatch):
    monkeypatch.setenv("PORT", "8080")
    monkeypatch.setenv("DASHBOARD_PORT", "9001")
    monkeypatch.setenv("DASHBOARD_HOST", "127.0.0.1")
    settings = Settings()
    assert settings.dashboard_port == 8080
    assert settings.dashboard_host == "0.0.0.0"


def test_calibrated_skeptic_defaults_remain_intact(monkeypatch):
    monkeypatch.delenv("MIN_SKEPTIC_CONFIDENCE", raising=False)
    monkeypatch.delenv("MIN_RISK_REWARD", raising=False)
    settings = Settings()
    assert settings.min_skeptic_confidence == 65
    assert settings.min_risk_reward == 1.6
    assert settings.max_risk_per_trade_pct == 1.0
    assert settings.max_daily_loss_pct == 3.0
    assert settings.max_open_positions == 10
