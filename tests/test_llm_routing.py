"""Highest-volume ChatGPT and Claude routing for the 4-agent desk."""

from agents.llm import build_chat_llm, resolve_llm_route
from config import Settings


def test_default_models_are_highest_volume_chatgpt_and_claude(monkeypatch):
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    settings = Settings()
    assert settings.openai_model == "gpt-6-luna"
    assert settings.anthropic_model == "claude-opus-5-5"


def test_scanner_and_news_route_to_gpt_luna():
    settings = Settings(
        openai_api_key="sk-openai",
        anthropic_api_key="sk-ant",
        llm_api_key="",
    )
    scan = resolve_llm_route(settings, "volume_scanner")
    news = resolve_llm_route(settings, "news_catalyst")
    assert scan["provider"] == "openai"
    assert scan["model"] == "gpt-6-luna"
    assert news["provider"] == "openai"
    assert news["model"] == "gpt-6-luna"


def test_tactician_and_skeptic_route_to_claude_opus():
    settings = Settings(
        openai_api_key="sk-openai",
        anthropic_api_key="sk-ant",
        llm_api_key="",
    )
    tactician = resolve_llm_route(settings, "tactician")
    skeptic = resolve_llm_route(settings, "skeptic")
    assert tactician["provider"] == "anthropic"
    assert tactician["model"] == "claude-opus-5-5"
    assert skeptic["provider"] == "anthropic"
    assert skeptic["model"] == "claude-opus-5-5"


def test_single_provider_fallback_when_only_one_key_is_set():
    openai_only = Settings(openai_api_key="sk-openai", anthropic_api_key="", llm_api_key="")
    claude_only = Settings(openai_api_key="", anthropic_api_key="sk-ant", llm_api_key="")
    assert resolve_llm_route(openai_only, "skeptic")["model"] == "gpt-6-luna"
    assert resolve_llm_route(claude_only, "volume_scanner")["model"] == "claude-opus-5-5"


def test_legacy_llm_key_still_configures_the_desk():
    settings = Settings(
        llm_api_key="legacy-key",
        llm_base_url="https://api.x.ai/v1",
        llm_model="grok-3",
        openai_api_key="",
        anthropic_api_key="",
    )
    assert settings.llm_configured is True
    route = resolve_llm_route(settings, "skeptic")
    assert route["provider"] == "legacy"
    assert route["model"] == "grok-3"


def test_build_chat_llm_constructs_role_clients_without_calling_apis():
    settings = Settings(
        openai_api_key="sk-openai",
        anthropic_api_key="sk-ant",
        llm_api_key="",
    )
    scan = build_chat_llm(settings, role="volume_scanner")
    skeptic = build_chat_llm(settings, role="skeptic")
    assert getattr(scan, "model_name", None) == "gpt-6-luna" or getattr(scan, "model", None) == "gpt-6-luna"
    assert getattr(skeptic, "model", None) == "claude-opus-5-5"
