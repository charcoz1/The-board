"""Similar-situation memory: top-5 past setups ranked before Tim/Elijah decide."""

from __future__ import annotations

from typing import Any

TICKER_CATEGORY = {
    "NVDA": "semis",
    "AMD": "semis",
    "AVGO": "semis",
    "ARM": "semis",
    "MU": "semis",
    "INTC": "semis",
    "SMCI": "semis",
    "TSM": "semis",
    "AAPL": "mega-cap tech",
    "MSFT": "mega-cap tech",
    "META": "mega-cap tech",
    "AMZN": "mega-cap tech",
    "GOOG": "mega-cap tech",
    "GOOGL": "mega-cap tech",
    "NFLX": "mega-cap tech",
    "TSLA": "mega-cap tech",
    "QQQ": "ETF",
    "SPY": "ETF",
    "IWM": "ETF",
    "GLD": "ETF",
    "SLV": "ETF",
    "BTC": "crypto",
    "BTC-USD": "crypto",
    "ETH": "crypto",
    "ETH-USD": "crypto",
    "COIN": "crypto",
    "MSTR": "crypto",
    "NQ": "futures",
    "NQ=F": "futures",
    "ES": "futures",
    "ES=F": "futures",
}


def ticker_category(symbol: str | None) -> str:
    token = str(symbol or "").upper()
    if token in TICKER_CATEGORY:
        return TICKER_CATEGORY[token]
    if token.endswith("-USD") or token in {"BTC", "ETH"}:
        return "crypto"
    if token.endswith("=F"):
        return "futures"
    return "other"


def _norm_trend(value: Any) -> str:
    token = str(value or "chop").strip().lower()
    if token in {"up", "bull", "bullish"}:
        return "up"
    if token in {"down", "bear", "bearish"}:
        return "down"
    return "chop"


def _vol_regime(volume_vs_avg: float) -> str:
    if volume_vs_avg >= 2.5:
        return "high"
    if volume_vs_avg >= 1.2:
        return "normal"
    return "low"


def _atr_regime(atr: float, price: float) -> str:
    if price <= 0:
        return "unknown"
    pct = atr / price * 100.0
    if pct >= 2.0:
        return "high"
    if pct >= 0.8:
        return "normal"
    return "low"


def similarity_score(setup: dict[str, Any], trade: dict[str, Any]) -> float:
    score = 0.0
    setup_ticker = str(setup.get("ticker") or setup.get("market") or "").upper()
    trade_ticker = str(trade.get("market") or trade.get("ticker") or "").upper()
    if setup_ticker and setup_ticker == trade_ticker:
        score += 4.0
    elif ticker_category(setup_ticker) == ticker_category(trade_ticker) and ticker_category(setup_ticker) != "other":
        score += 2.0
    if str(setup.get("setup_name") or "").upper() == str(trade.get("setup_name") or "").upper() and setup.get("setup_name"):
        score += 3.0
    if _norm_trend(setup.get("trend_direction") or setup.get("trend_5m")) == _norm_trend(trade.get("trend_direction")):
        score += 1.5
    setup_vol = _vol_regime(float(setup.get("volume_vs_avg") or setup.get("volume_vs_20bar_avg") or 0.0))
    trade_vol = _vol_regime(float(trade.get("volume_vs_avg") or 0.0))
    if setup_vol == trade_vol:
        score += 1.0
    setup_atr = _atr_regime(float(setup.get("atr_14") or setup.get("atr_volatility") or 0.0), float(setup.get("last") or setup.get("entry_price") or 0.0) or 1.0)
    trade_atr = _atr_regime(float(trade.get("atr_volatility") or 0.0), float(trade.get("entry_price") or 0.0) or 1.0)
    if setup_atr == trade_atr:
        score += 0.5
    if str(setup.get("session") or "") == str(trade.get("session") or "") and setup.get("session"):
        score += 1.5
    return round(score, 3)


def format_similar_banner(trades: list[dict[str, Any]]) -> str:
    n = len(trades)
    if n == 0:
        return "0 similar past trades"
    wins = sum(1 for t in trades if float(t.get("result_dollars") or 0.0) > 0 or float(t.get("result_r") or 0.0) > 0)
    losses = n - wins
    noun = "trade" if n == 1 else "trades"
    return f"{n} similar past {noun}: {wins}W {losses}L"


def find_similar_trades(
    setup: dict[str, Any],
    journal_rows: list[dict[str, Any]],
    *,
    limit: int = 5,
) -> dict[str, Any]:
    closed = [
        row
        for row in journal_rows
        if str(row.get("status") or "") == "closed" and not int(row.get("shadow") or 0)
    ]
    ranked = sorted(
        closed,
        key=lambda row: (similarity_score(setup, row), str(row.get("timestamp_utc") or "")),
        reverse=True,
    )
    top = ranked[: max(0, int(limit))]
    wins = sum(1 for t in top if float(t.get("result_dollars") or 0.0) > 0 or float(t.get("result_r") or 0.0) > 0)
    losses = len(top) - wins
    compact = []
    for row in top:
        compact.append(
            {
                "trade_id": row.get("trade_id"),
                "market": row.get("market"),
                "setup_name": row.get("setup_name"),
                "session": row.get("session"),
                "trend_direction": row.get("trend_direction"),
                "result_r": row.get("result_r"),
                "result_dollars": row.get("result_dollars"),
                "exit_reason": row.get("exit_reason"),
                "score": similarity_score(setup, row),
                "category": ticker_category(str(row.get("market") or "")),
            }
        )
    return {
        "trades": compact,
        "count": len(compact),
        "wins": wins,
        "losses": losses,
        "banner": format_similar_banner(compact),
        "record": f"{wins}W {losses}L" if compact else "0W 0L",
    }
