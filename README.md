# Autonomous 24/7 4-Agent US Stock Trading Desk

A production-structured, 24/7 autonomous US equities paper-trading system built with **Python 3.11+**, **Pydantic v2**, **LangChain** (highest-volume **GPT-6 Luna** and **Claude Opus 5.5**, with a legacy OpenAI-compatible fallback), **Alpaca Paper Trading (`alpaca-py`)**, **Telegram alerts**, and a real-time **Pixel-Art Trading Floor Dashboard** (FastAPI + WebSockets + HTML5 Canvas).

---

## 1. Architecture: Strictly 4 Specialized AI Agents

Every candidate ticker flows through a deterministic + LLM pipeline where **only the Skeptic Agent can authorize a trade**:

1. **Volume Scanner Agent (`agents/volume_scanner.py`)**
   - Scans liquid US equities via Alpaca Market Data API (`IEX` or `SIP`) for unusual volume spikes (`RVOL > 2.5x`), VWAP deviation, bid/ask spread, and order-flow imbalance (bid/ask size ratio).
   - Combines quantitative pre-filtering with a structured LangChain LLM review to score anomaly quality (0–100) and drop low-quality noise.
2. **News & Catalyst Reader Agent (`agents/news_catalyst.py`)**
   - Pulls real-time headlines via Alpaca News API with optional Finnhub and Yahoo Finance RSS fallbacks.
   - Outputs a strict `CatalystReport` with catalyst summary, category (`earnings`, `fda`, `m_and_a`, `analyst`, `product`, `unverified_rumor`, `none`), freshness, sentiment score (`-1.0` to `+1.0`), verification flag, and **dilution/offering risk detection**.
3. **Entry & Exit Tactician Agent (`agents/tactician.py`)**
   - Proposes precise `entry_price`, `stop_loss`, and `take_profit` levels calibrated to intraday ATR & VWAP.
   - **Deterministic Risk Math**: After the LLM proposes price levels, `RiskManager.calculate_position_size()` computes exact share count in pure Python so LLM arithmetic can **never** violate the **max 1% account equity risk per trade** or single-position notional cap.
4. **Skeptic Agent (`agents/skeptic.py`) — Sole Final Decision Maker**
   - Prompted as a disciplined institutional risk committee / devil's advocate: it hunts for bull/bear traps, VWAP chasing, wide spreads, dilution/offering overhang, unverified rumors, and weak R:R, and hard-vetoes real deal-breakers (dilution on a BUY, pure unverified rumors with no volume/price confirmation, extreme parabolic chasing with wide spreads, R:R below 1.6). It is calibrated **not** to demand perfection: routine intraday noise or minor imperfections only lower confidence modestly, so aligned setups (RVOL > 2.5x, catalyst or confirmed momentum, risk-capped sizing, R:R >= 1.6) are approved with realistic confidence (~68–85%) instead of paralyzing the desk.
   - Outputs strictly `BUY`, `SELL`, or `SKIP` with confidence (0–100), `flaws_identified`, and detailed reasoning.
   - **Hard Programmatic Guardrails**: Even if the LLM outputs `BUY` or `SELL`, code automatically downgrades it to `SKIP` if:
     - `confidence < MIN_SKEPTIC_CONFIDENCE` (default `65`)
     - `risk_reward_ratio < MIN_RISK_REWARD` (default `1.6`)
     - `RiskManager.evaluate_trade()` fails (daily 3% loss circuit breaker, max 5 open positions, ticker cooldown, duplicate ticker, buying power, or active kill switch)
     - `dilution_or_offering_risk` is flagged on a `BUY`

---

## 2. Quick Start (Zero-Key Demo Mode)

Launch the full 4-agent pipeline and live pixel-art trading floor dashboard immediately using simulated US stock ticks:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python main.py --demo
```

Open **http://127.0.0.1:8000** in your browser. The dashboard is a **pixel-art trading floor** view. You will see:
- A 16-bit trading room with six live desks — NEWS, SOCIAL, CHART, SIZE/RISK, VET, and CHIEF — plus a giant wall screen showing the active stock's real candlesticks
- Each desk monitor binds to its own real source: Yahoo/Google/Alpaca news, Stocktwits + Reddit, multi-timeframe Yahoo/Alpaca candles, ATR sizing, a live vetting checklist, and the paper/demo order book
- A scrolling watchlist ticker tape driven by live/recent quotes
- Compact bot status cards plus a bright green **BALANCE · TOTAL MONEY** card with equity curve
- Structured Learning System sidebar card (active version, journal count, pending proposals, drift status) plus a Learning & Governance lab
- Click any desk to zoom its full-size live monitors; click a ticker to put it on the Big Screen

---

## 3. Running Live Paper Trading on Alpaca

### Step 1: Get Alpaca Paper Trading Keys
1. Sign up free at [alpaca.markets](https://alpaca.markets/) and switch to **Paper Trading** in the dashboard.
2. Generate an **API Key** and **Secret Key** (Paper account starts with $100,000 simulated equity).

### Step 2: Configure `.env`
```bash
cp .env.example .env
```
Fill in:
- `ALPACA_API_KEY` & `ALPACA_SECRET_KEY` (keep `ALPACA_PAPER=true`)
- `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` for the dual-model desk
  - Scanner + News: `OPENAI_MODEL=gpt-6-luna` (highest-volume ChatGPT model)
  - Tactician + Skeptic: `ANTHROPIC_MODEL=claude-opus-5-5` (highest-volume Claude model)
  - If only one of those keys is set, every agent uses that provider
  - Legacy fallback: `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`
- *(Optional)* `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` for instant mobile alerts:
  1. Message `@BotFather` on Telegram → `/newbot` → copy token.
  2. Message your bot, then visit `https://api.telegram.org/bot<TOKEN>/getUpdates` to get your `chat_id`.

### Step 3: Run Paper Mode
```bash
python main.py --paper
```
The orchestrator is **market-hours aware**: it actively scans & trades during US market hours and switches to low-frequency health heartbeats off-hours. Every executed and closed paper/live trade is written to the structured Trade Journal (`data/trade_journal.db` + CSV). Bots never change their own rules; proposed changes wait for owner approval.

---

## 4. Running 24/7 (Docker, systemd, or Cloud)

### Option A: Docker Compose (Recommended for Local or VPS)
```bash
docker compose up -d --build
docker compose logs -f trading-desk
```

### Option B: Linux `systemd` Daemon (24/7 Auto-Restart)
```bash
sudo cp deploy/trading-desk.service /etc/systemd/system/
# Edit paths & User in /etc/systemd/system/trading-desk.service if needed
sudo systemctl daemon-reload
sudo systemctl enable --now trading-desk
sudo systemctl status trading-desk
```

### Option C: Cloud (Railway / Fly.io / Render / DigitalOcean)
- Deploy directly from the included `Dockerfile` (Railway auto-detects it, and `railway.toml` points health checks at `/api/health`).
- Set your `.env` variables in the cloud provider's Secrets/Environment tab.
- Railway injects `PORT`. The app binds `0.0.0.0` on `PORT` when that variable is set, otherwise it falls back to `DASHBOARD_PORT` or `8000`.
- Expose the platform port for the live trading floor dashboard (use a reverse proxy or VPN/Tailscale to protect access if running publicly).
- Without Alpaca keys, start in demo mode by setting the service command to `--demo` (or `DEMO_MODE=true`).

---

## 5. How the Pixel-Art Trading Floor Dashboard Works

The dashboard (`dashboard/server.py` + `dashboard/static/`) achieves the dark trading-desk aesthetic without heavy frontend build steps:
- **FastAPI + WebSocket (`/ws`)**: The `EventBus` streams every agent state change, volume anomaly, candlestick update, pipeline stage handoff, Skeptic decision, earnings snapshot, department health, learning summary, and market-screen telemetry in real time.
- **Real market screens**: `/api/market-screen` (also included on `/api/state`) refreshes watchlist quotes and ~40 recent OHLCV bars. Alpaca is used when keys exist; otherwise Yahoo Finance public chart/spark data, then Stooq, then clearly flagged demo candles. Startup never crashes if a source is down.
- **Live desks**: `/api/live-desks` (also pushed on `/ws`) aggregates NEWS, SOCIAL, CHART, SIZE/RISK, VET, and CHIEF payloads from keyless public feeds plus Alpaca when configured. Each source is cached, timed out, and flagged `live` / `cached` / `degraded` so Railway, `--demo`, and tests stay crash-safe.
- **Pixel floor**: HTML5 Canvas 16-bit room with ribbed walls, neon trim, giant candlestick wall screen, and six independently paced desks. Click a desk to zoom full-size monitors. A **SIMULATE TRADE** button runs a client-side visual demo with a `VISUAL SIM` badge and no broker side effects. Static assets are cache-busted (`?v=15`) and served with `Cache-Control: no-cache, must-revalidate`. Click **CALL MEETING** to inspect the corner huddle; **REDUCED MOTION** disables walks, play, and paper-run cosmetics. Meeting notes are exposed at `/api/meetings/notes` and never apply learning proposals.
- **Structured Learning & Governance**: `core/learning_engine.py` writes every trade to SQLite (`JOURNAL_DB_PATH`, default `data/trade_journal.db`) and mirrors `data/trade_journal.csv` (`GET /api/learning/journal.csv`). Stats, weekly proposals, shadow testing, promotion gates, changelog, and one-click rollback are owner-governed. Bots never auto-tune Skeptic confidence, RVOL, or R:R. Hard rails never move: 1% risk/trade, 3% daily loss, 5 open positions, and the kill switch.
- **Department Calibration**: `core/department_health.py` computes each desk's Health % and Update Needed % from scan hit rate / zero-anomaly streak, catalyst verification and error rate, average R:R vs target, Skeptic skip/guardrail ratios, and broker connectivity.

---

## 6. Running Tests

```bash
pytest -v
```

> **Disclaimer**: This software is provided for educational and paper-trading experimentation. Always thoroughly paper-test any strategy before ever considering live capital.
