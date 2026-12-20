"""Strict Pydantic v2 JSON schemas for the six desk agents + retry-once validator."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

logger = logging.getLogger("trading_desk.agent_schemas")

SeatName = Literal["cray", "alex", "aj", "aiden", "tim", "elijah"]
SEATS: tuple[SeatName, ...] = ("cray", "alex", "aj", "aiden", "tim", "elijah")
SEAT_LABELS = {
    "cray": "Cray",
    "alex": "Alex",
    "aj": "AJ",
    "aiden": "Aiden",
    "tim": "Tim",
    "elijah": "Elijah",
}
DESK_TO_SEAT = {
    "news": "cray",
    "social": "alex",
    "chart": "aj",
    "size": "aiden",
    "vet": "tim",
    "chief": "elijah",
}


class CrayNewsOutput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16)
    headline: str = Field(..., min_length=1, max_length=400)
    sentiment: int = Field(..., ge=-100, le=100)
    impact: Literal["low", "med", "high"]
    time_sensitive: bool
    reason: str = Field(..., min_length=1, max_length=600)


class AlexSocialOutput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16)
    sentiment: int = Field(..., ge=-100, le=100)
    mention_spike: float = Field(..., ge=0)
    crowd_bias: Literal["bullish", "bearish", "neutral"]
    reason: str = Field(..., min_length=1, max_length=600)


class AjChartOutput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16)
    timeframe: str = Field(..., min_length=1, max_length=8)
    setup: str = Field(..., min_length=1, max_length=80)
    direction: Literal["long", "short", "neutral"]
    entry: float
    stop: float
    target: float
    confidence: int = Field(..., ge=0, le=100)
    what_i_see: str = Field(..., min_length=3, max_length=280)

    @field_validator("what_i_see")
    @classmethod
    def one_line(cls, value: str) -> str:
        text = " ".join(str(value).split())
        if not text:
            raise ValueError("what_i_see must be a one-line chart description")
        return text


class AidenSizeOutput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16)
    size: float = Field(..., ge=0)
    risk_dollars: float = Field(..., ge=0)
    risk_pct: float = Field(..., ge=0)
    stop_distance: float = Field(..., ge=0)
    rr_ratio: float = Field(..., ge=0)
    risk_status: Literal["green", "yellow", "red"]
    reason: str = Field(..., min_length=1, max_length=600)


class TimVetOutput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16)
    verdict: Literal["approve", "reject"]
    vet_score: int = Field(..., ge=0, le=100)
    checks_passed: int = Field(..., ge=0)
    checks_total: int = Field(..., ge=1)
    reason: str = Field(..., min_length=1, max_length=600)


class ElijahChiefOutput(BaseModel):
    decision: Literal["buy", "sell", "hold"]
    ticker: str = Field(..., min_length=1, max_length=16)
    size: float = Field(..., ge=0)
    entry: float
    stop: float
    target: float
    confidence: int = Field(..., ge=0, le=100)
    main_reason: str = Field(..., min_length=1, max_length=600)
    main_risk: str = Field(..., min_length=1, max_length=600)


SCHEMA_BY_SEAT: dict[str, type[BaseModel]] = {
    "cray": CrayNewsOutput,
    "alex": AlexSocialOutput,
    "aj": AjChartOutput,
    "aiden": AidenSizeOutput,
    "tim": TimVetOutput,
    "elijah": ElijahChiefOutput,
}

SCHEMA_HINTS = {
    "cray": '{"ticker": str, "headline": str, "sentiment": int (-100..100), "impact": "low"|"med"|"high", "time_sensitive": bool, "reason": str}',
    "alex": '{"ticker": str, "sentiment": int (-100..100), "mention_spike": float, "crowd_bias": "bullish"|"bearish"|"neutral", "reason": str}',
    "aj": '{"ticker": str, "timeframe": str, "setup": str, "direction": "long"|"short"|"neutral", "entry": float, "stop": float, "target": float, "confidence": int (0..100), "what_i_see": str}',
    "aiden": '{"ticker": str, "size": float, "risk_dollars": float, "risk_pct": float, "stop_distance": float, "rr_ratio": float, "risk_status": "green"|"yellow"|"red", "reason": str}',
    "tim": '{"ticker": str, "verdict": "approve"|"reject", "vet_score": int (0..100), "checks_passed": int, "checks_total": int, "reason": str}',
    "elijah": '{"decision": "buy"|"sell"|"hold", "ticker": str, "size": float, "entry": float, "stop": float, "target": float, "confidence": int (0..100), "main_reason": str, "main_risk": str}',
}


class AgentOutputError(Exception):
    """Raised when an agent fails schema validation twice."""

    def __init__(self, seat: str, detail: str) -> None:
        super().__init__(detail)
        self.seat = seat
        self.detail = detail


def extract_json_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, BaseModel):
        return raw.model_dump()
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        raise ValueError("empty agent output")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("agent output is not JSON")
    parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("agent JSON must be an object")
    return parsed


def validate_agent_payload(seat: str, raw: Any) -> BaseModel:
    schema = SCHEMA_BY_SEAT[seat]
    payload = extract_json_object(raw)
    return schema.model_validate(payload)


def validate_or_retry_agent_output(
    seat: str,
    raw: Any,
    retry_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Parse + strictly validate. On failure retry ONCE with the schema error.

    Returns ``{"ok": True, "output": ..., "retried": bool}`` or
    ``{"ok": False, "status": "ERROR", "error": ..., "retried": True}``.
    """
    seat = str(seat).lower()
    if seat not in SCHEMA_BY_SEAT:
        raise KeyError(f"unknown seat {seat}")
    first_error = ""
    try:
        model = validate_agent_payload(seat, raw)
        return {
            "ok": True,
            "status": "OK",
            "seat": seat,
            "output": model.model_dump(),
            "retried": False,
            "error": None,
        }
    except (ValidationError, ValueError, json.JSONDecodeError, TypeError) as exc:
        first_error = str(exc)

    if retry_fn is None:
        return {
            "ok": False,
            "status": "ERROR",
            "seat": seat,
            "output": None,
            "retried": False,
            "error": first_error,
        }

    retry_prompt = (
        "Your previous JSON failed strict schema validation.\n"
        f"Exact validation error:\n{first_error}\n"
        f"Return ONLY valid JSON matching: {SCHEMA_HINTS[seat]}"
    )
    try:
        retried_raw = retry_fn(retry_prompt)
        model = validate_agent_payload(seat, retried_raw)
        return {
            "ok": True,
            "status": "OK",
            "seat": seat,
            "output": model.model_dump(),
            "retried": True,
            "error": None,
        }
    except Exception as exc:
        detail = f"retry failed after: {first_error} | retry error: {exc}"
        logger.warning("Agent %s marked ERROR: %s", seat, detail)
        return {
            "ok": False,
            "status": "ERROR",
            "seat": seat,
            "output": None,
            "retried": True,
            "error": detail,
        }
