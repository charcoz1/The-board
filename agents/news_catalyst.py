"""Agent 2: News & Catalyst Reader Agent.

Pulls real-time news via Alpaca News API with optional Finnhub, SEC EDGAR, and
Yahoo Finance RSS fallbacks, then runs a structured LangChain LLM pass to produce
a CatalystReport with summary, category, freshness, dilution flag, and sentiment.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from langchain_core.prompts import ChatPromptTemplate

from agents.llm import build_chat_llm
from config import Settings
from models.schemas import CatalystReport, VolumeAnomaly

logger = logging.getLogger("trading_desk.agent.news_catalyst")


class NewsCatalystAgent:
    """Agent 2: Real-time catalyst ingestion + structured sentiment analysis."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are the News & Catalyst Reader Agent on an institutional trading desk. "
                    "Analyze the provided headlines and market move for the ticker. "
                    "Determine WHY the stock is moving, classify the catalyst category "
                    "(earnings, fda, m_and_a, analyst, macro, product, sympathy, unverified_rumor, none), "
                    "compute sentiment_score from -1.0 (very bearish) to +1.0 (very bullish), "
                    "flag dilution_or_offering_risk=true if ANY secondary offering, ATM, S-3, warrants, "
                    "or equity dilution is mentioned, and set is_verified_catalyst=true ONLY if backed by "
                    "primary filings, earnings releases, or reputable newswires.",
                ),
                (
                    "human",
                    "Ticker: {symbol} | Price: ${price:.2f} ({change_pct:+.2f}%) | RVOL: {rvol:.1f}x\n"
                    "Recent Headlines ({headline_count}):\n{headlines_text}\n"
                    "Freshest headline age (minutes): {freshness_minutes}\n"
                    "Produce a strict CatalystReport.",
                ),
            ]
        )

    async def analyze(self, anomaly: VolumeAnomaly) -> CatalystReport:
        """Fetch real-time headlines for anomaly.symbol and return a structured CatalystReport."""
        headlines, freshness_min = await self._gather_headlines(anomaly.symbol)
        headlines_text = (
            "\n".join(f"- [{h['source']}] {h['headline']}" for h in headlines[:12])
            if headlines
            else "No fresh news headlines found in the last 24 hours."
        )
        top_titles = [h["headline"] for h in headlines[:5]]

        try:
            if self.settings.llm_configured:
                llm = build_chat_llm(self.settings, role="news_catalyst")
                chain = self._prompt | llm.with_structured_output(CatalystReport)
                report: CatalystReport = await chain.ainvoke(
                    {
                        "symbol": anomaly.symbol,
                        "price": anomaly.price,
                        "change_pct": anomaly.change_pct,
                        "rvol": anomaly.relative_volume,
                        "headline_count": len(headlines),
                        "headlines_text": headlines_text,
                        "freshness_minutes": freshness_min,
                    }
                )
                report.symbol = anomaly.symbol
                report.headline_count = len(headlines)
                if not report.top_headlines:
                    report.top_headlines = top_titles
                return report
        except Exception as exc:
            logger.warning("News Catalyst LLM failed for %s (%s); using deterministic fallback.", anomaly.symbol, exc)

        # Deterministic fallback when LLM unavailable
        combined = " ".join(top_titles).lower()
        dilution = any(w in combined for w in ("offering", "dilution", "s-3", "atm ", "secondary", "warrant"))
        if not headlines:
            return CatalystReport(
                symbol=anomaly.symbol,
                catalyst_summary="No verified news catalyst detected; price/volume spike appears technical or unconfirmed.",
                catalyst_category="none",
                freshness_minutes=999,
                sentiment_score=0.0,
                headline_count=0,
                top_headlines=[],
                dilution_or_offering_risk=False,
                is_verified_catalyst=False,
            )

        sentiment = 0.35 if anomaly.change_pct > 0 else -0.35
        return CatalystReport(
            symbol=anomaly.symbol,
            catalyst_summary=f"Latest headline: {top_titles[0][:180]}",
            catalyst_category="unverified_rumor",
            freshness_minutes=freshness_min,
            sentiment_score=sentiment,
            headline_count=len(headlines),
            top_headlines=top_titles,
            dilution_or_offering_risk=dilution,
            is_verified_catalyst=False,
        )

    async def _gather_headlines(self, symbol: str) -> tuple[list[dict[str, Any]], int]:
        """Collect headlines from Alpaca News API, then Finnhub and Yahoo RSS fallbacks."""
        items: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc)
        freshest_min = 999

        async with httpx.AsyncClient(timeout=10.0) as client:
            # 1. Alpaca News API
            if self.settings.alpaca_configured:
                try:
                    resp = await client.get(
                        "https://data.alpaca.markets/v1beta1/news",
                        params={"symbols": symbol, "limit": 10, "sort": "desc"},
                        headers={
                            "APCA-API-KEY-ID": self.settings.alpaca_api_key,
                            "APCA-API-SECRET-KEY": self.settings.alpaca_secret_key,
                        },
                    )
                    if resp.status_code == 200:
                        for n in resp.json().get("news", []):
                            created = n.get("created_at", "")
                            age = self._minutes_ago(created, now)
                            freshest_min = min(freshest_min, age)
                            items.append(
                                {
                                    "source": n.get("source", "AlpacaNews"),
                                    "headline": n.get("headline", "").strip(),
                                    "age_min": age,
                                }
                            )
                except Exception as exc:
                    logger.debug("Alpaca News fetch error for %s: %s", symbol, exc)

            # 2. Optional Finnhub company news
            if self.settings.finnhub_api_key:
                try:
                    from_date = (now - timedelta(days=2)).strftime("%Y-%m-%d")
                    to_date = now.strftime("%Y-%m-%d")
                    resp = await client.get(
                        "https://finnhub.io/api/v1/company-news",
                        params={
                            "symbol": symbol,
                            "from": from_date,
                            "to": to_date,
                            "token": self.settings.finnhub_api_key,
                        },
                    )
                    if resp.status_code == 200:
                        for n in resp.json()[:8]:
                            ts = n.get("datetime", 0)
                            age = max(0, int((now.timestamp() - ts) / 60)) if ts else 999
                            freshest_min = min(freshest_min, age)
                            items.append(
                                {
                                    "source": n.get("source", "Finnhub"),
                                    "headline": n.get("headline", "").strip(),
                                    "age_min": age,
                                }
                            )
                except Exception as exc:
                    logger.debug("Finnhub news fetch error for %s: %s", symbol, exc)

            # 3. Yahoo Finance RSS fallback if still empty
            if not items:
                try:
                    resp = await client.get(
                        f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={symbol}&region=US&lang=en-US",
                        headers={"User-Agent": self.settings.sec_edgar_user_agent},
                    )
                    if resp.status_code == 200:
                        root = ET.fromstring(resp.text)
                        for item in root.findall(".//item")[:6]:
                            title = (item.findtext("title") or "").strip()
                            if title:
                                items.append({"source": "YahooRSS", "headline": title, "age_min": 60})
                                freshest_min = min(freshest_min, 60)
                except Exception as exc:
                    logger.debug("Yahoo RSS fallback error for %s: %s", symbol, exc)

        # Deduplicate headlines
        seen: set[str] = set()
        deduped = []
        for it in items:
            key = it["headline"].lower()
            if key and key not in seen:
                seen.add(key)
                deduped.append(it)
        return deduped, freshest_min

    @staticmethod
    def _minutes_ago(iso_str: str, now: datetime) -> int:
        if not iso_str:
            return 999
        try:
            dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
            return max(0, int((now - dt).total_seconds() / 60))
        except ValueError:
            return 999
