# The-board: autonomous paper day-trading desk

Six bots (Aiden scout, Cray news, Alex sentiment, AJ charts, Tim risk, Elijah decision) trade US
stocks on an Alpaca **paper** account. FastAPI backend, plain-JS dashboard, deployed on Railway
from `main` (https://the-board-production-22952572.up.railway.app).

## Owner rules (never break these)

1. Paper mode stays on (`ALPACA_PAPER=true`) until the owner explicitly says to go live.
2. Bots and research code never change risk limits. Only the owner does. Always enforced:
   1% max risk per trade, kill switch, no duplicate position, buying-power check.
3. Never change trading rules after a losing streak of fewer than 50 trades.
4. Every bot output is validated with Pydantic (`core/agent_schemas.py`). On invalid JSON:
   retry once, then show a visible `ERROR` badge. Never guess silently.
5. Bots never rewrite live rules or prompts. Proposed changes wait as `pending_approval`.
6. Dashboard screens are read-only; animations never delay a trading decision.
7. Never ask the owner to paste API keys into chat. Keys live only in Railway.

Owner-enabled test switches (paper account only, impossible with real money):
`PAPER_FREE_TRADING` (lifts trade-count limits), `ENGINE_PAPER_TRADING` (engine survivors place paper orders)
and `NIGHT_PAPER_TRADING` (the night desk: crypto 24/7 and stocks outside regular hours; the owner lifted the
closed-market gate for paper only). Night trades have no broker-side stop: `core/night_desk.py` watches them
once a minute, so they stay tiny. Its setups are chart-based (support / resistance
bounces, breakouts, pullbacks) at the owner's request and lose money in replay, so they risk 0.025%.
`core/crypto_study.py` searches variations daily; only a rule that passes train, check AND sealed gets 0.10%.

`DIP_PAPER_TRADING` runs the dip desk (`core/dip_desk.py`): buys short-term dips in 45 index, sector, country and bond funds
at the close and holds them a few days at 0.5% risk. It is the only rule here that passed train, check and
sealed (20 years of daily prices). `core/momentum_study.py` tests the popular intraday momentum method on 3 years of bars after each deploy;
`core/momentum_desk.py` (`MOMENTUM_PAPER_TRADING`) trades it on QQQ, long and short, only while that test keeps it. Its positions are held overnight on purpose; the end-of-day close-out and
the night desk leave them alone. `NIGHT_NEW_ENTRIES` (default off) pauses the night desk's hand-written setups.

## How to work here

- Explain results in plain words; the owner is not a programmer.
- Report research honestly: expectancy (R per trade) over win rate, and always show the sealed
  (never-used) period. Say so when nothing has an edge.
- After any change: run the tests, check the screen at 1920x950 and 2560x1080, bump the
  cache-buster when JS/CSS changed. `/ship` does all of this.
- Research ideas go through `/test-idea` before anyone believes them.

## Commands

```bash
.venv/bin/python main.py --demo                      # local demo on http://127.0.0.1:8000
.venv/bin/python -m pytest -q --ignore=tests/test_risk_manager.py
.claude/skills/ship/scripts/check.sh                  # full test run incl. the risk tests
.venv/bin/python scripts/history_study_local.py NVDA TSLA --save-demo   # study + mutator on free 60-day data
```

## Map

| Area | Files |
|---|---|
| Trading loop, engine orders | `core/orchestrator.py` |
| Hard limits | `core/guardrails.py`, `core/risk_manager.py` (owner-only values) |
| Strategy playbook + practice ledger | `core/playbook.py` |
| 3-year history replay | `core/history_study.py` |
| Strategy mutator (train / check / sealed) | `core/mutator.py` |
| Dip desk (daily dip-buying in funds) | `core/dip_desk.py` |
| Night desk (crypto, extended-hours stocks) | `core/night_desk.py`, rule search in `core/crypto_study.py` |
| Trend, risk parity, alphas, Kelly, VIX, positioning | `core/quant.py` |
| API | `dashboard/server.py` |
| Screens | `dashboard/static/engine.*` (default), `arena.*` (guild hall), `floor.js` etc. (classic) |

## Gotchas

- Local Python is 3.9; production is 3.11. `tests/test_risk_manager.py` only collects on 3.10+,
  so `check.sh` runs it through a temporary copy with `from __future__ import annotations`.
- Railway storage is wiped on every deploy unless a volume is mounted at `data/`. The history
  study and mutator re-run by themselves (about 5 minutes) after each deploy.
- Pushing to `main` deploys. Commit as `charcoz1 <noreply@users.noreply.github.com>`.
- `data/*.db` is gitignored. Demo data goes to `data/playbook_demo.db`.
- Screenshots use Playwright from `~/code/shots/node_modules`.
