"""Crash-safe LLM caller for the six desk agents.

Never raises on missing optional provider keys. Demo/tests without keys use
deterministic structured fallbacks. Shadow calls never place trades.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import httpx

from config import Settings

logger = logging.getLogger("trading_desk.llm_runtime")


def resolved_openai_key(settings: Settings) -> str:
    return (
        (settings.llm_api_key or "").strip()
        or (getattr(settings, "openai_api_key", "") or "").strip()
        or os.environ.get("LLM_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
    )


def anthropic_key(settings: Settings | None = None) -> str:
    if settings is not None:
        configured = (getattr(settings, "anthropic_api_key", "") or "").strip()
        if configured:
            return configured
    return os.environ.get("ANTHROPIC_API_KEY", "").strip()


def provider_for_model(model: str) -> str:
    name = str(model or "").lower()
    if name.startswith("claude"):
        return "anthropic"
    return "openai_compatible"


def call_chat_model(
    settings: Settings,
    *,
    model: str,
    prompt: str,
    image_data_url: str | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Call a live or shadow model. Returns text or a skipped/error payload. Never throws."""
    started = time.perf_counter()
    provider = provider_for_model(model)
    try:
        if provider == "anthropic":
            text = _call_anthropic(
                model=model,
                prompt=prompt,
                image_data_url=image_data_url,
                timeout=timeout or settings.llm_timeout_seconds,
                settings=settings,
            )
        else:
            key = resolved_openai_key(settings)
            if not key:
                return {
                    "ok": False,
                    "skipped": True,
                    "text": "",
                    "error": "no LLM API key configured",
                    "latency_ms": (time.perf_counter() - started) * 1000.0,
                    "model": model,
                }
            text = _call_openai_compatible(
                settings,
                key=key,
                model=model,
                prompt=prompt,
                image_data_url=image_data_url,
                timeout=timeout or settings.llm_timeout_seconds,
            )
        return {
            "ok": True,
            "skipped": False,
            "text": text,
            "error": None,
            "latency_ms": (time.perf_counter() - started) * 1000.0,
            "model": model,
        }
    except Exception as exc:
        logger.warning("LLM call failed for model %s: %s", model, exc)
        return {
            "ok": False,
            "skipped": False,
            "text": "",
            "error": str(exc),
            "latency_ms": (time.perf_counter() - started) * 1000.0,
            "model": model,
        }


def _call_openai_compatible(
    settings: Settings,
    *,
    key: str,
    model: str,
    prompt: str,
    image_data_url: str | None,
    timeout: float,
) -> str:
    base = (settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
    content: Any
    if image_data_url:
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_data_url}},
        ]
    else:
        content = prompt
    payload = {
        "model": model,
        "temperature": settings.llm_temperature,
        "messages": [
            {"role": "system", "content": "Return only a single JSON object. No markdown."},
            {"role": "user", "content": content},
        ],
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(f"{base}/chat/completions", headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
    return str((((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or "")


def _call_anthropic(
    *,
    model: str,
    prompt: str,
    image_data_url: str | None,
    timeout: float,
    settings: Settings | None = None,
) -> str:
    key = anthropic_key(settings)
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured")
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if image_data_url and image_data_url.startswith("data:image"):
        header, b64 = image_data_url.split(",", 1)
        media = "image/png"
        if "image/" in header:
            media = header.split(";")[0].split(":")[-1]
        content.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}})
    payload = {
        "model": model,
        "max_tokens": 800,
        "messages": [{"role": "user", "content": content}],
    }
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    with httpx.Client(timeout=timeout) as client:
        resp = client.post("https://api.anthropic.com/v1/messages", headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
    parts = data.get("content") or []
    texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict)]
    return "\n".join(texts)


def parse_json_text(text: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None
