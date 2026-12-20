# Autonomous 24/7 4-Agent US Stock Trading Desk

A production-structured, 24/7 autonomous US equities paper-trading system built with **Python 3.11+**, **Pydantic v2**, **LangChain** (OpenAI or any OpenAI-compatible provider like **xAI Grok**), **Alpaca Paper Trading (`alpaca-py`)**, **Telegram alerts**, and a real-time **Dark-Mode Trading City HQ Dashboard** (FastAPI + WebSockets + HTML5 Canvas).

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

Launch the full 4-agent pipeline and live City HQ dashboard immediately using simulated US stock ticks:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python main.py --demo
```

Open **http://127.0.0.1:8000** in your browser. The dashboard is a single **CITY HQ** view. You will see:
- Animated neon **Trading City HQ** with the President (Skeptic) and three district offices, typing agents, speech bubbles, courier packets, and Alpaca execution beams
- Desk earnings: Total P&amp;L, Day P&amp;L, Win Rate, Executed Trades, Current Equity
- **Adaptive Brain & Learned Lessons** with live market regime, bounded adaptive thresholds, and recent trade lessons
- **Department Calibration & Update Status** with live Health % and Update Needed % from runtime telemetry
- Live Balance History equity area chart
- Live Market Tape (candlesticks + volume bars) & Unusual Volume Scanner feed (`RVOL > 2.5x`)
- 4 Agent Status Cards + live **Skeptic Decision & Flaw Audit Log**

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
- `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`
  - For OpenAI: `LLM_BASE_URL=https://api.openai.com/v1`, `LLM_MODEL=gpt-4o-mini` (or `gpt-4o`)
  - For xAI Grok: `LLM_BASE_URL=https://api.x.ai/v1`, `LLM_MODEL=grok-3`
- *(Optional)* `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` for instant mobile alerts:
  1. Message `@BotFather` on Telegram → `/newbot` → copy token.
  2. Message your bot, then visit `https://api.telegram.org/bot<TOKEN>/getUpdates` to get your `chat_id`.

### Step 3: Run Paper Mode
```bash
python main.py --paper
```
The orchestrator is **market-hours aware**: it actively scans & trades during US market hours and switches to low-frequency health heartbeats off-hours. Closed Alpaca paper positions are reconciled into the learning journal automatically each cycle.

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
- Expose the platform port for the live City HQ Dashboard (use a reverse proxy or VPN/Tailscale to protect access if running publicly).
- Without Alpaca keys, start in demo mode by setting the service command to `--demo` (or `DEMO_MODE=true`).

---

## 5. How the Dark-Mode City HQ Dashboard Works

The dashboard (`dashboard/server.py` + `dashboard/static/`) achieves the dark trading-desk aesthetic without heavy frontend build steps:
- **FastAPI + WebSocket (`/ws`)**: The `EventBus` streams every agent state change, volume anomaly, candlestick update, pipeline stage handoff, Skeptic decision, earnings snapshot, and department health telemetry in real time.
- **CITY HQ**: 60 FPS HTML5 Canvas living city on a 2400×1500 world map. Drag, scroll-zoom, WASD/arrows, `+`/`-` zoom, `0` overview, minimap, and jump buttons pan across glass-front Scanner / Catalyst / Tactician / Capitol offices plus the AI Memory Vault, Bull & Bear Plaza, Maglev Monorail, coffee/ramen stalls, and waterfront harbor. Click or tap any landmark to zoom and open an inspector card. Keyboard, screen-reader (`aria-live`), touch, and Reduced Motion / Cyber Rain toggles are supported. A **SIMULATE TRADE** button runs a client-side visual demo with a `VISUAL SIM` badge and no broker side effects. Static assets are cache-busted (`?v=5`) and served with `Cache-Control: no-cache, must-revalidate`.
- **Adaptive Learning**: `core/learning_engine.py` journals executed trades and closed outcomes to `data/trade_memory.json` (override with `LEARNING_DB_PATH`). It tracks win rate, profit factor, per-ticker and per-catalyst stats, detects market regime, and injects bounded lessons into the Skeptic and Tactician. Adaptive Skeptic confidence stays within 55–80, RVOL within 1.3–3.5, and R:R within 1.5–2.5. Hard rails never move: 1% risk/trade, 3% daily loss, 5 open positions, and the kill switch.
- **Department Calibration**: `core/department_health.py` computes each desk's Health % and Update Needed % from scan hit rate / zero-anomaly streak, catalyst verification and error rate, average R:R vs target, Skeptic skip/guardrail ratios, and broker connectivity.
- **HTML5 Canvas Rendering (`app.js` + `city.js`)**:
  - **City HQ camera**: whole-city overview through 2.2× close-ups of each agent's desk, plus Fullscreen.
  - **Equity Area Chart**: Smooth emerald curve with linear gradient fill and live tip indicator.
  - **Market Tape**: Real-time 5-minute candlesticks + synchronized volume histogram alongside the live `RVOL > 2.5x` scanner table.

---

## 6. Running Tests

```bash
pytest -v
```

> **Disclaimer**: This software is provided for educational and paper-trading experimentation. Always thoroughly paper-test any strategy before ever considering live capital.
