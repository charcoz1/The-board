"""Quant research desk: published, formula-based methods instead of opinions.

Nothing here predicts a winner. Each block is a known method applied to public data so
every number on the screen can be recomputed by hand:

* Trend        time-series momentum with LOOKBACKS = 1, 3, 12 months
               (Moskowitz, Ooi & Pedersen 2012, the basis of AQR-style trend following).
* Allocation   risk parity: weight each holding by 1 / volatility so each carries equal risk
               (the idea behind Bridgewater's All Weather).
* Alphas       four of the "101 Formulaic Alphas" (Kakushadze 2016, WorldQuant), ranked
               across the watchlist. Mostly short-term reversal; published edges decay.
* Sizing       Kelly criterion (Thorp): f = p - (1 - p) / b. Shown at quarter size and
               always capped by the desk's hard 1% risk rule. Zero when there is no edge.
* Volatility   VIX level and the VIX / 3-month VIX ratio (stress shows as a ratio above 1).
* Positioning  CFTC Traders in Financial Futures: net position of asset managers and
               leveraged funds in S&P 500 and Nasdaq-100 futures, with a 3-year percentile.

Research only. It places no orders and changes no rule.
"""

from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

LOOKBACKS = (1, 3, 12)          # months
DAYS_PER_MONTH = 21
VOL_WINDOW = 60                 # trading days
KELLY_FRACTION = 0.25
HARD_RISK_CAP_PCT = 1.0
PROBE_RISK_PCT = 0.1            # size used when Kelly says there is no proven edge

COT_MARKETS = {
    "S&P 500 futures": "E-MINI S&P 500 -%",
    "Nasdaq-100 futures": "NASDAQ-100 Consolidated -%",
}


# ---------------------------------------------------------------- pure maths
def tsmom(closes: list[float], lookbacks: tuple[int, ...] = LOOKBACKS) -> dict[str, Any]:
    """Return over each lookback and a blended signal in [-1, 1] (mean of the signs)."""
    returns: dict[str, float | None] = {}
    signs: list[float] = []
    for months in lookbacks:
        n = months * DAYS_PER_MONTH
        if len(closes) > n and closes[-1 - n] > 0:
            r = closes[-1] / closes[-1 - n] - 1.0
            returns[f"{months}m"] = round(r * 100.0, 2)
            signs.append(1.0 if r > 0 else -1.0 if r < 0 else 0.0)
        else:
            returns[f"{months}m"] = None
    signal = round(sum(signs) / len(signs), 2) if signs else 0.0
    return {"returns": returns, "signal": signal, "used": len(signs),
            "label": "up" if signal > 0.34 else "down" if signal < -0.34 else "mixed"}


def trend_sign(closes: list[float]) -> int:
    """+1 up, -1 down, 0 mixed or not enough history (needs at least the 3-month lookback)."""
    t = tsmom(closes)
    if t["used"] < 2:
        return 0
    return 1 if t["signal"] > 0.34 else -1 if t["signal"] < -0.34 else 0


def realized_vol(closes: list[float], window: int = VOL_WINDOW) -> float:
    """Annualised volatility (%) of daily log returns over the last `window` days."""
    tail = closes[-(window + 1):]
    rets = [math.log(b / a) for a, b in zip(tail, tail[1:]) if a > 0 and b > 0]
    if len(rets) < 10:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return round(math.sqrt(var) * math.sqrt(252) * 100.0, 2)


def risk_parity(vols: dict[str, float]) -> dict[str, float]:
    """Inverse-volatility weights (%) summing to 100. Ignores correlations (the simple form)."""
    inv = {s: 1.0 / v for s, v in vols.items() if v and v > 0}
    total = sum(inv.values())
    return {s: round(w / total * 100.0, 2) for s, w in inv.items()} if total > 0 else {}


def kelly(win_rate_pct: float, payoff: float, fraction: float = KELLY_FRACTION) -> dict[str, float]:
    """Kelly fraction of the account to risk. `payoff` = average win / average loss."""
    p = max(0.0, min(1.0, win_rate_pct / 100.0))
    full = p - (1.0 - p) / payoff if payoff > 0 else 0.0
    full = max(0.0, full)
    scaled = full * fraction * 100.0
    return {"full_pct": round(full * 100.0, 2), "fractional_pct": round(scaled, 2),
            "suggested_risk_pct": round(min(scaled, HARD_RISK_CAP_PCT), 2)}


def _rank(values: dict[str, float]) -> dict[str, float]:
    order = sorted(values, key=lambda s: values[s])
    n = len(order)
    return {s: (i / (n - 1) if n > 1 else 0.5) for i, s in enumerate(order)}


def formulaic_alphas(panel: dict[str, list[dict[str, float]]]) -> dict[str, dict[str, Any]]:
    """Four published formulaic alphas on the latest daily bar, ranked 0..1 across symbols."""
    raw: dict[str, dict[str, float]] = {"a101": {}, "a12": {}, "a33": {}, "a54": {}}
    for sym, bars in panel.items():
        if len(bars) < 2:
            continue
        b, prev = bars[-1], bars[-2]
        o, h, l, c, v = b["open"], b["high"], b["low"], b["close"], b["volume"]
        if min(o, h, l, c) <= 0:
            continue
        raw["a101"][sym] = (c - o) / ((h - l) + 0.001)                        # Alpha#101: intraday drive
        dv = v - prev["volume"]
        raw["a12"][sym] = (1 if dv > 0 else -1 if dv < 0 else 0) * -(c - prev["close"]) / prev["close"]   # Alpha#12 (scaled by price)
        raw["a33"][sym] = -(1.0 - o / c)                                      # Alpha#33
        raw["a54"][sym] = -((l - c) * o ** 5) / (((l - h) or -0.001) * c ** 5)  # Alpha#54
    ranks = {k: _rank(v) for k, v in raw.items() if v}
    out: dict[str, dict[str, Any]] = {}
    for sym in panel:
        got = {k: round(r[sym], 2) for k, r in ranks.items() if sym in r}
        if got:
            out[sym] = {**got, "composite": round(sum(got.values()) / len(got), 2)}
    return out


def vol_regime(vix: float | None, vix3m: float | None) -> dict[str, Any]:
    if not vix:
        return {"available": False}
    level = "calm" if vix < 15 else "normal" if vix < 22 else "elevated" if vix < 30 else "stressed"
    ratio = round(vix / vix3m, 3) if vix3m else None
    return {"available": True, "vix": round(vix, 2), "vix3m": round(vix3m, 2) if vix3m else None, "level": level,
            "ratio": ratio, "term": None if ratio is None else ("stress (near-term fear is higher)" if ratio > 1 else "normal (near-term fear is lower)")}


def positioning(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Net positions as % of open interest, newest first in `rows`, with a percentile vs history."""
    series = []
    for r in rows:
        try:
            oi = float(r["open_interest_all"])
            am = (float(r["asset_mgr_positions_long"]) - float(r["asset_mgr_positions_short"])) / oi * 100.0
            lf = (float(r["lev_money_positions_long"]) - float(r["lev_money_positions_short"])) / oi * 100.0
            series.append((str(r["report_date_as_yyyy_mm_dd"])[:10], am, lf))
        except (KeyError, ValueError, ZeroDivisionError):
            continue
    if len(series) < 8:
        return None
    pct = lambda vals: round(sum(1 for v in vals if v <= vals[0]) / len(vals) * 100.0)   # noqa: E731
    return {"date": series[0][0], "weeks": len(series),
            "asset_managers_net_pct": round(series[0][1], 1), "asset_managers_percentile": pct([s[1] for s in series]),
            "leveraged_funds_net_pct": round(series[0][2], 1), "leveraged_funds_percentile": pct([s[2] for s in series])}


def survivor_sizing(mutations: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Kelly sizing for each locked survivor, from its SEALED record (never used to pick it).

    No edge on sealed data means Kelly says risk nothing; the engine then trades a small
    probe size only, to keep collecting live evidence.
    """
    out = []
    for c in sorted((c for c in (mutations or {}).get("candidates", []) if c.get("status") == "locked"), key=lambda c: c.get("slot", 99)):
        chk = c["sealed"]
        p = chk["win_rate"] / 100.0
        payoff = chk["profit_factor"] * (1 - p) / p if 0 < p < 1 else 0.0     # avg win / avg loss
        k = kelly(chk["win_rate"], payoff) if chk["trades"] >= 20 else kelly(0.0, 0.0)
        out.append({"id": c["id"], "name": c["name"], "win_rate": chk["win_rate"], "payoff": round(payoff, 2),
                    "trades": chk["trades"], **k,
                    "engine_risk_pct": k["suggested_risk_pct"] if k["suggested_risk_pct"] > 0 else PROBE_RISK_PCT,
                    "probe": k["suggested_risk_pct"] <= 0})
    return out


def build_report(panel: dict[str, list[dict[str, float]]], *, vix: float | None = None, vix3m: float | None = None,
                 cot: dict[str, list[dict[str, Any]]] | None = None, mutations: dict[str, Any] | None = None) -> dict[str, Any]:
    closes = {s: [b["close"] for b in bars if b["close"] > 0] for s, bars in panel.items()}
    vols = {s: realized_vol(c) for s, c in closes.items()}
    weights = risk_parity(vols)
    alphas = formulaic_alphas(panel)
    rows = []
    for sym, c in closes.items():
        if len(c) < 30:
            continue
        t = tsmom(c)
        rows.append({"symbol": sym, "price": round(c[-1], 2), "trend": t, "vol_pct": vols[sym],
                     "weight_pct": weights.get(sym), "alpha": alphas.get(sym)})
    rows.sort(key=lambda r: -r["trend"]["signal"])
    ups = sum(1 for r in rows if r["trend"]["label"] == "up")
    return {
        "status": "done" if rows else "no_data",
        "lookbacks": list(LOOKBACKS),
        "symbols": rows,
        "breadth": {"up": ups, "down": sum(1 for r in rows if r["trend"]["label"] == "down"), "total": len(rows)},
        "volatility": vol_regime(vix, vix3m),
        "positioning": {name: positioning(r) for name, r in (cot or {}).items()},
        "sizing": survivor_sizing(mutations),
        "kelly_fraction": KELLY_FRACTION,
        "not_covered": ["Institutional filings (13F): the SEC asks automated readers to identify themselves with contact details, so this is off until the owner provides one."],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------- public data (no keys)
def _get_json(url: str, timeout: float = 25.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def fetch_daily(symbol: str, years: int = 2) -> list[dict[str, float]]:
    data = _get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?interval=1d&range={years}y")
    res = data["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return [
        {"ts": t, "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": float(v or 0)}
        for t, o, h, l, c, v in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"])
        if None not in (o, h, l, c)
    ]


def fetch_cot(pattern: str, weeks: int = 156) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({
        "$where": f"market_and_exchange_names like '{pattern}'",
        "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": weeks,
    })
    return _get_json(f"https://publicreporting.cftc.gov/resource/gpe5-46if.json?{query}")


def gather(symbols: list[str], mutations: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fetch everything and build the report. Each source fails on its own, never the whole report."""
    panel: dict[str, list[dict[str, float]]] = {}
    for sym in symbols:
        try:
            panel[sym] = fetch_daily(sym)
        except Exception:
            continue
    last = {}
    for key, sym in (("vix", "^VIX"), ("vix3m", "^VIX3M")):
        try:
            last[key] = fetch_daily(sym, years=1)[-1]["close"]
        except Exception:
            last[key] = None
    cot = {}
    for name, pattern in COT_MARKETS.items():
        try:
            cot[name] = fetch_cot(pattern)
        except Exception:
            cot[name] = []
    return build_report(panel, vix=last["vix"], vix3m=last["vix3m"], cot=cot, mutations=mutations)
