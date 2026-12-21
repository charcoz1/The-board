---
name: morning-check
description: Pre-market and intraday health check of the live paper desk. Reports desk health, kill switch, market regime, engine survivors, recent engine orders and anything that looks wrong. Use when the owner asks how the desk is doing, whether it is trading, why it has not traded, or for a morning check.
---

Give the owner a short status of the live desk. Read-only: this skill never changes anything.

1. Run `python3 .claude/skills/morning-check/scripts/brief.py` (add `--json` for the raw data).
2. Read the output and report, in plain words and in this order:
   - **Is it healthy?** Mode must be PAPER, kill switch off. Anything else goes first.
   - **Is it trading?** Market session, open positions, today's P&L, engine orders placed / blocked / rejected.
   - **Why not, if not.** Use the "Reading the output" notes below.
   - **Research state.** Survivors, how many held up on sealed data, market trend breadth, VIX.
3. Only raise a problem you can see in the data. If something is unknown, say it is unknown.

## Reading the output

- `market closed`: nothing trades. US regular hours are 9:30-16:00 Eastern, Monday to Friday; check for holidays and early closes.
- `study: running` or `mutator: not_run`: the desk redeployed recently; survivors come back in about 5 minutes. No engine orders until then.
- Engine order `blocked`: the note is the risk gate's reason (kill switch, duplicate position, buying power). That is the gate working, not a bug.
- Engine order `rejected`: the broker refused it. Quote the note; common causes are a stock that cannot be shorted or a stop too close to the price.
- Market open for over an hour, survivors present, zero engine orders: usually a quiet tape (survivors need above-normal volume). Say so, and say it cannot be confirmed without the Railway logs.
- `journal trades: 0` after days of trading: storage was wiped by a deploy (no Railway volume). Remind the owner.
