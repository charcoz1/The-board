"""LangChain ChatOpenAI factory supporting OpenAI, xAI Grok, OpenRouter, and local endpoints."""

from __future__ import annotations

from langchain_openai import ChatOpenAI

from config import Settings


def build_chat_llm(settings: Settings, temperature: float | None = None) -> ChatOpenAI:
    """Create a configured ChatOpenAI instance using LLM_BASE_URL and LLM_MODEL."""
    if not settings.llm_configured:
        raise RuntimeError(
            "LLM_API_KEY is not configured. Set it in .env or run with --demo."
        )
    return ChatOpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        temperature=settings.llm_temperature if temperature is None else temperature,
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
    )
