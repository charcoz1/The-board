"""LLM factory for the highest-volume ChatGPT and Claude models.

Scanner and News run on GPT-6 Luna, OpenAI's highest-volume ChatGPT model.
Tactician and Skeptic run on Claude Opus 5.5, Anthropic's highest-volume Claude
model. If only one provider key is present, every agent uses that provider.
Legacy LLM_API_KEY / LLM_BASE_URL / LLM_MODEL still work as a single-provider
fallback.
"""

from __future__ import annotations

from typing import Any, Literal

from langchain_openai import ChatOpenAI

from config import Settings

AgentRole = Literal["volume_scanner", "news_catalyst", "tactician", "skeptic", "default"]

# High-frequency desks use the highest-volume ChatGPT model.
# Judgment desks use the highest-volume Claude model.
ROLE_PROVIDER: dict[str, str] = {
    "volume_scanner": "openai",
    "news_catalyst": "openai",
    "tactician": "anthropic",
    "skeptic": "anthropic",
    "default": "openai",
}


def resolve_llm_route(settings: Settings, role: AgentRole = "default") -> dict[str, str]:
    """Pick provider, model, and key for one agent role."""
    preferred = ROLE_PROVIDER.get(role, "openai")
    openai_key = settings.openai_api_key.strip() or (
        settings.llm_api_key.strip() if "openai.com" in settings.llm_base_url else ""
    )
    anthropic_key = settings.anthropic_api_key.strip()
    legacy_key = settings.llm_api_key.strip()

    if preferred == "anthropic" and anthropic_key:
        return {
            "provider": "anthropic",
            "model": settings.anthropic_model,
            "api_key": anthropic_key,
            "base_url": "https://api.anthropic.com",
        }
    if preferred == "openai" and openai_key:
        return {
            "provider": "openai",
            "model": settings.openai_model,
            "api_key": openai_key,
            "base_url": "https://api.openai.com/v1",
        }
    if anthropic_key:
        return {
            "provider": "anthropic",
            "model": settings.anthropic_model,
            "api_key": anthropic_key,
            "base_url": "https://api.anthropic.com",
        }
    if openai_key:
        return {
            "provider": "openai",
            "model": settings.openai_model,
            "api_key": openai_key,
            "base_url": "https://api.openai.com/v1",
        }
    if legacy_key:
        return {
            "provider": "legacy",
            "model": settings.llm_model,
            "api_key": legacy_key,
            "base_url": settings.llm_base_url,
        }
    raise RuntimeError(
        "No LLM key configured. Set OPENAI_API_KEY and/or ANTHROPIC_API_KEY, "
        "or legacy LLM_API_KEY, or run with --demo."
    )


def build_chat_llm(
    settings: Settings,
    temperature: float | None = None,
    role: AgentRole = "default",
) -> Any:
    """Create a ChatOpenAI or ChatAnthropic client for the requested agent role."""
    if not settings.llm_configured:
        raise RuntimeError(
            "LLM_API_KEY is not configured. Set it in .env or run with --demo."
        )
    route = resolve_llm_route(settings, role=role)
    timeout = settings.llm_timeout_seconds

    if route["provider"] == "anthropic":
        from langchain_anthropic import ChatAnthropic

        # Claude 4.7+ rejects temperature below 1 on some compatibility paths.
        # Native ChatAnthropic can omit temperature and keep provider defaults.
        return ChatAnthropic(
            api_key=route["api_key"],
            model=route["model"],
            timeout=timeout,
            max_retries=2,
        )

    return ChatOpenAI(
        api_key=route["api_key"],
        base_url=route["base_url"],
        model=route["model"],
        temperature=settings.llm_temperature if temperature is None else temperature,
        timeout=timeout,
        max_retries=2,
    )
